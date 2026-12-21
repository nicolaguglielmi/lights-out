// SPDX-License-Identifier: Apache-2.0
//
// Zero-dependency Go mutation runner (ADR 0015 §3, ADR 0102): parses Go AST
// under <scope>, filters by MUTATION_LINES, generates source-offset mutants,
// runs <test command> in an isolated copy with 10x clean timeout (floor 1s),
// prints {"total","killed","survived","score"} JSON on stdout and
// "SURVIVOR file:line mutator" lines on stderr.
//
// docs/adr/0147: a whole-scope run leaves out files Go marks as generated;
// MUTATION_SAMPLE=<n> with MUTATION_SEED=<seed> scores a uniform sample of
// n mutants (and the JSON line then names the population); MUTATION_SHARDS
// (default: the processors) runs the mutants in that many copies at once,
// with one sequential run's score and survivors.
package main

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"go/ast"
	"go/parser"
	"go/token"
	"io"
	"io/fs"
	"os"
	"os/exec"
	"path/filepath"
	"regexp"
	"runtime"
	"sort"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"
)

type lineRange struct {
	Start int
	End   int
}

type mutant struct {
	File        string
	Line        int
	Mutator     string
	StartOff    int
	EndOff      int
	Replacement string
}

type scoreOutput struct {
	Total      int      `json:"total"`
	Killed     int      `json:"killed"`
	Survived   int      `json:"survived"`
	Score      *float64 `json:"score"`
	Population *int     `json:"population,omitempty"`
}

// Go's marker for a generated file (go.dev/s/generatedcode), on a line
// before the package clause.
var generatedMarker = regexp.MustCompile(`^// Code generated .* DO NOT EDIT\.$`)

func isGenerated(src []byte) bool {
	for _, line := range strings.Split(string(src), "\n") {
		line = strings.TrimRight(line, "\r")
		if strings.HasPrefix(line, "package ") {
			return false
		}
		if generatedMarker.MatchString(line) {
			return true
		}
	}
	return false
}

// positiveEnv reads a positive integer, or def when unset; anything else
// stops the runner before anything runs.
func positiveEnv(name string, def int) int {
	raw, set := os.LookupEnv(name)
	if !set || raw == "" {
		return def
	}
	n, err := strconv.Atoi(raw)
	if err != nil || n < 1 || strings.HasPrefix(raw, "+") || strings.HasPrefix(raw, "0") {
		fmt.Fprintf(os.Stderr, "mutation.sh: %s=%s is not a positive integer\n", name, raw)
		os.Exit(1)
	}
	return n
}

// mutantKey describes a mutant the same way whatever order the mutants are
// listed in (docs/adr/0147 §2).
func mutantKey(m mutant) string {
	return fmt.Sprintf("%s:%d:%d:%s:%s", m.File, m.StartOff, m.EndOff, m.Mutator, m.Replacement)
}

// drawSample keeps the n mutants whose SHA-256 of "<seed>:<key>" is lowest.
func drawSample(mutants []mutant, n int, seed string) []mutant {
	type ranked struct {
		rank string
		m    mutant
	}
	all := make([]ranked, len(mutants))
	for i, m := range mutants {
		sum := sha256.Sum256([]byte(seed + ":" + mutantKey(m)))
		all[i] = ranked{hex.EncodeToString(sum[:]), m}
	}
	sort.Slice(all, func(i, j int) bool { return all[i].rank < all[j].rank })
	kept := make([]mutant, n)
	for i := 0; i < n; i++ {
		kept[i] = all[i].m
	}
	return kept
}

func main() {
	if len(os.Args) != 3 {
		fmt.Fprintln(os.Stderr, `usage: mutate <scope> "<test command>"`)
		os.Exit(2)
	}
	scope := filepath.Clean(os.Args[1])
	testCmd := os.Args[2]

	cwd, err := os.Getwd()
	if err != nil {
		fmt.Fprintf(os.Stderr, "mutate: getwd: %v\n", err)
		os.Exit(1)
	}
	scopeAbs, err := filepath.Abs(scope)
	if err != nil {
		fmt.Fprintf(os.Stderr, "mutate: abs %s: %v\n", scope, err)
		os.Exit(1)
	}
	info, err := os.Stat(scopeAbs)
	if err != nil || !info.IsDir() {
		fmt.Fprintf(os.Stderr, "mutate: %s is not a directory\n", scope)
		os.Exit(1)
	}

	scoped, rangesByFile, err := parseMutationLines(os.Getenv("MUTATION_LINES"))
	if err != nil {
		fmt.Fprintf(os.Stderr, "mutate: invalid MUTATION_LINES: %v\n", err)
		os.Exit(1)
	}
	sample := positiveEnv("MUTATION_SAMPLE", 0)
	seed := os.Getenv("MUTATION_SEED")
	if sample > 0 && seed == "" {
		fmt.Fprintln(os.Stderr, "mutation.sh: MUTATION_SAMPLE needs MUTATION_SEED, the commit the sample is drawn for")
		os.Exit(1)
	}
	shards := positiveEnv("MUTATION_SHARDS", runtime.NumCPU())

	// Clean run in cwd first: proves the baseline passes and measures timeout.
	cleanStart := time.Now()
	cleanErr, cleanOut := runSuite(cwd, testCmd, 0)
	if len(cleanOut) > 0 {
		os.Stderr.Write(cleanOut)
	}
	if cleanErr != nil {
		fmt.Fprintf(os.Stderr, "mutation.sh: the unmutated test suite does not pass (%s); not a mutation score\n", testCmd)
		os.Exit(1)
	}
	elapsed := time.Since(cleanStart)
	if elapsed < time.Second {
		elapsed = time.Second
	}
	timeout := 10 * elapsed

	originals := make(map[string][]byte)
	var mutants []mutant

	err = filepath.WalkDir(scopeAbs, func(path string, d fs.DirEntry, walkErr error) error {
		if walkErr != nil {
			return walkErr
		}
		name := d.Name()
		if d.IsDir() {
			if path != scopeAbs && (strings.HasPrefix(name, ".") || name == "vendor" || name == "testdata") {
				return filepath.SkipDir
			}
			return nil
		}
		if !strings.HasSuffix(name, ".go") || strings.HasSuffix(name, "_test.go") {
			return nil
		}
		rel, rerr := filepath.Rel(cwd, path)
		if rerr != nil {
			return rerr
		}
		rel = filepath.ToSlash(filepath.Clean(rel))
		if scoped {
			if _, ok := rangesByFile[rel]; !ok {
				return nil
			}
		}
		src, rerr := os.ReadFile(path)
		if rerr != nil {
			return rerr
		}
		if !scoped && isGenerated(src) {
			// Not the repository's own code: a whole-scope run leaves it
			// out; a run over changed lines never does (docs/adr/0147 §1).
			return nil
		}
		fileMutants, perr := generateMutants(rel, src)
		if perr != nil {
			return fmt.Errorf("parse %s: %w", rel, perr)
		}
		if scoped {
			rs := rangesByFile[rel]
			var kept []mutant
			for _, m := range fileMutants {
				if inRanges(m.Line, rs) {
					kept = append(kept, m)
				}
			}
			fileMutants = kept
		}
		if len(fileMutants) > 0 {
			originals[rel] = src
			mutants = append(mutants, fileMutants...)
		}
		return nil
	})
	if err != nil {
		fmt.Fprintf(os.Stderr, "mutate: %v\n", err)
		os.Exit(1)
	}

	if len(mutants) == 0 {
		emitScore(0, 0, 0, nil, nil)
		return
	}

	var population *int
	if sample > 0 && len(mutants) > sample {
		p := len(mutants)
		population = &p
		mutants = drawSample(mutants, sample, seed)
		fmt.Fprintf(os.Stderr, "mutation.sh: a sample of %d of %d mutants (docs/adr/0147 §2)\n", sample, p)
	}

	sort.Slice(mutants, func(i, j int) bool {
		if mutants[i].File != mutants[j].File {
			return mutants[i].File < mutants[j].File
		}
		if mutants[i].Line != mutants[j].Line {
			return mutants[i].Line < mutants[j].Line
		}
		if mutants[i].StartOff != mutants[j].StartOff {
			return mutants[i].StartOff < mutants[j].StartOff
		}
		return mutants[i].Mutator < mutants[j].Mutator
	})

	if shards > len(mutants) {
		shards = len(mutants)
	}
	// Each shard tests its mutants in its own copy of the tree; the
	// outcomes are kept by the mutant's place in the sorted list, so the
	// score and the survivors are one sequential run's (docs/adr/0147 §3).
	const (
		outKilled = iota + 1
		outSurvived
		outExcluded
	)
	outcomes := make([]int, len(mutants))
	jobs := make(chan int)
	var wg sync.WaitGroup
	var failMu sync.Mutex
	var failure error
	fail := func(e error) {
		failMu.Lock()
		if failure == nil {
			failure = e
		}
		failMu.Unlock()
	}
	workDirs := make([]string, shards)
	for w := 0; w < shards; w++ {
		dir, err := os.MkdirTemp("", "lights-out-go-mutate-*")
		if err != nil {
			fmt.Fprintf(os.Stderr, "mutate: mktemp: %v\n", err)
			os.Exit(1)
		}
		defer os.RemoveAll(dir)
		if err := copyTree(cwd, dir); err != nil {
			fmt.Fprintf(os.Stderr, "mutate: copy workspace: %v\n", err)
			os.Exit(1)
		}
		workDirs[w] = dir
	}
	if shards > 1 {
		fmt.Fprintf(os.Stderr, "mutation.sh: %d mutants in %d shards\n", len(mutants), shards)
	}
	for w := 0; w < shards; w++ {
		wg.Add(1)
		go func(workDir string) {
			defer wg.Done()
			for i := range jobs {
				m := mutants[i]
				orig := originals[m.File]
				mutated := make([]byte, 0, len(orig)-(m.EndOff-m.StartOff)+len(m.Replacement))
				mutated = append(mutated, orig[:m.StartOff]...)
				mutated = append(mutated, m.Replacement...)
				mutated = append(mutated, orig[m.EndOff:]...)

				target := filepath.Join(workDir, filepath.FromSlash(m.File))
				if err := os.WriteFile(target, mutated, 0644); err != nil {
					fail(fmt.Errorf("write %s: %w", m.File, err))
					continue
				}
				merr, out := runSuite(workDir, testCmd, timeout)
				if werr := os.WriteFile(target, orig, 0644); werr != nil {
					fail(fmt.Errorf("restore %s: %w", m.File, werr))
					continue
				}
				switch {
				case errors.Is(merr, context.DeadlineExceeded):
					outcomes[i] = outKilled
				case merr == nil:
					outcomes[i] = outSurvived
				case isCompileFailure(out):
					outcomes[i] = outExcluded
				default:
					outcomes[i] = outKilled
				}
			}
		}(workDirs[w])
	}
	for i := range mutants {
		jobs <- i
	}
	close(jobs)
	wg.Wait()
	if failure != nil {
		fmt.Fprintf(os.Stderr, "mutate: %v\n", failure)
		os.Exit(1)
	}

	killed := 0
	survived := 0
	excluded := 0
	var survivors []string
	for i, m := range mutants {
		switch outcomes[i] {
		case outKilled:
			killed++
		case outSurvived:
			survived++
			survivors = append(survivors, fmt.Sprintf("SURVIVOR %s:%d %s", m.File, m.Line, m.Mutator))
		default:
			excluded++
		}
	}

	emitScore(killed, survived, excluded, survivors, population)
}

func emitScore(killed, survived, excluded int, survivors []string, population *int) {
	for _, s := range survivors {
		fmt.Fprintln(os.Stderr, s)
	}
	fmt.Fprintf(os.Stderr, "score: %d mutant(s) excluded from the population (CompileError)\n", excluded)
	total := killed + survived
	var score *float64
	if total > 0 {
		v := float64(killed) / float64(total)
		score = &v
	}
	b, _ := json.Marshal(scoreOutput{
		Total:      total,
		Killed:     killed,
		Survived:   survived,
		Score:      score,
		Population: population,
	})
	fmt.Println(string(b))
}

func parseMutationLines(raw string) (bool, map[string][]lineRange, error) {
	trimmed := strings.TrimSpace(raw)
	if trimmed == "" || trimmed == "all" {
		return false, nil, nil
	}
	result := make(map[string][]lineRange)
	for _, group := range strings.Fields(trimmed) {
		eq := strings.IndexByte(group, '=')
		if eq < 0 {
			continue
		}
		file := filepath.ToSlash(filepath.Clean(group[:eq]))
		for _, r := range strings.Split(group[eq+1:], ",") {
			if r == "" {
				continue
			}
			dash := strings.IndexByte(r, '-')
			if dash < 0 {
				n, err := strconv.Atoi(r)
				if err != nil {
					return false, nil, err
				}
				result[file] = append(result[file], lineRange{Start: n, End: n})
			} else {
				a, err1 := strconv.Atoi(r[:dash])
				b, err2 := strconv.Atoi(r[dash+1:])
				if err1 != nil || err2 != nil {
					return false, nil, fmt.Errorf("bad range %q", r)
				}
				result[file] = append(result[file], lineRange{Start: a, End: b})
			}
		}
	}
	return true, result, nil
}

func inRanges(line int, ranges []lineRange) bool {
	for _, r := range ranges {
		if line >= r.Start && line <= r.End {
			return true
		}
	}
	return false
}

func runSuite(dir, testCmd string, timeout time.Duration) (error, []byte) {
	ctx := context.Background()
	var cancel context.CancelFunc
	if timeout > 0 {
		ctx, cancel = context.WithTimeout(ctx, timeout)
		defer cancel()
	}
	cmd := exec.Command("sh", "-c", testCmd)
	cmd.Dir = dir
	cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	var buf bytes.Buffer
	cmd.Stdout = &buf
	cmd.Stderr = &buf
	if err := cmd.Start(); err != nil {
		return err, buf.Bytes()
	}
	done := make(chan error, 1)
	go func() {
		done <- cmd.Wait()
	}()
	select {
	case err := <-done:
		return err, buf.Bytes()
	case <-ctx.Done():
		if cmd.Process != nil {
			_ = syscall.Kill(-cmd.Process.Pid, syscall.SIGKILL)
		}
		<-done
		return ctx.Err(), buf.Bytes()
	}
}

func isCompileFailure(out []byte) bool {
	return bytes.Contains(out, []byte("[build failed]")) ||
		bytes.Contains(out, []byte("[setup failed]"))
}

func generateMutants(rel string, src []byte) ([]mutant, error) {
	fset := token.NewFileSet()
	file, err := parser.ParseFile(fset, rel, src, 0)
	if err != nil {
		return nil, err
	}
	var out []mutant
	addTok := func(pos token.Pos, oldTok, newTok, mutator string) {
		p := fset.Position(pos)
		out = append(out, mutant{
			File:        rel,
			Line:        p.Line,
			Mutator:     mutator,
			StartOff:    p.Offset,
			EndOff:      p.Offset + len(oldTok),
			Replacement: newTok,
		})
	}

	var walk func(node ast.Node, inConst bool)
	walk = func(node ast.Node, inConst bool) {
		if node == nil {
			return
		}
		switch n := node.(type) {
		case *ast.GenDecl:
			childConst := inConst || n.Tok == token.CONST
			for _, spec := range n.Specs {
				walk(spec, childConst)
			}
			return
		case *ast.BinaryExpr:
			if !inConst {
				switch n.Op {
				case token.ADD:
					if !hasStringOrCharLit(n.X) && !hasStringOrCharLit(n.Y) {
						addTok(n.OpPos, "+", "-", "ArithmeticOperator")
					}
				case token.SUB:
					addTok(n.OpPos, "-", "+", "ArithmeticOperator")
				case token.MUL:
					addTok(n.OpPos, "*", "/", "ArithmeticOperator")
				case token.QUO:
					addTok(n.OpPos, "/", "*", "ArithmeticOperator")
				case token.REM:
					addTok(n.OpPos, "%", "*", "ArithmeticOperator")
				case token.EQL:
					addTok(n.OpPos, "==", "!=", "EqualityOperator")
				case token.NEQ:
					addTok(n.OpPos, "!=", "==", "EqualityOperator")
				case token.LSS:
					addTok(n.OpPos, "<", "<=", "RelationalOperator")
					addTok(n.OpPos, "<", ">", "RelationalOperator")
				case token.LEQ:
					addTok(n.OpPos, "<=", "<", "RelationalOperator")
					addTok(n.OpPos, "<=", ">", "RelationalOperator")
				case token.GTR:
					addTok(n.OpPos, ">", ">=", "RelationalOperator")
					addTok(n.OpPos, ">", "<", "RelationalOperator")
				case token.GEQ:
					addTok(n.OpPos, ">=", ">", "RelationalOperator")
					addTok(n.OpPos, ">=", "<", "RelationalOperator")
				case token.LAND:
					addTok(n.OpPos, "&&", "||", "LogicalOperator")
				case token.LOR:
					addTok(n.OpPos, "||", "&&", "LogicalOperator")
				}
			}
		case *ast.UnaryExpr:
			if !inConst {
				if n.Op == token.NOT {
					addTok(n.OpPos, "!", "", "UnaryOperator")
				} else if n.Op == token.SUB {
					addTok(n.OpPos, "-", "+", "UnaryOperator")
				}
			}
		case *ast.IncDecStmt:
			if n.Tok == token.INC {
				addTok(n.TokPos, "++", "--", "IncDec")
			} else if n.Tok == token.DEC {
				addTok(n.TokPos, "--", "++", "IncDec")
			}
		case *ast.AssignStmt:
			switch n.Tok {
			case token.ADD_ASSIGN:
				addTok(n.TokPos, "+=", "-=", "AssignOperator")
			case token.SUB_ASSIGN:
				addTok(n.TokPos, "-=", "+=", "AssignOperator")
			case token.MUL_ASSIGN:
				addTok(n.TokPos, "*=", "/=", "AssignOperator")
			case token.QUO_ASSIGN:
				addTok(n.TokPos, "/=", "*=", "AssignOperator")
			}
		case *ast.Ident:
			if !inConst {
				if n.Name == "true" {
					addTok(n.Pos(), "true", "false", "BooleanLiteral")
				} else if n.Name == "false" {
					addTok(n.Pos(), "false", "true", "BooleanLiteral")
				}
			}
			return
		case *ast.SelectorExpr:
			walk(n.X, inConst)
			return
		case *ast.KeyValueExpr:
			walk(n.Value, inConst)
			return
		}
		ast.Inspect(node, func(child ast.Node) bool {
			if child == nil || child == node {
				return true
			}
			walk(child, inConst)
			return false
		})
	}
	walk(file, false)
	return out, nil
}

func hasStringOrCharLit(expr ast.Expr) bool {
	lit, ok := expr.(*ast.BasicLit)
	return ok && (lit.Kind == token.STRING || lit.Kind == token.CHAR)
}

func copyTree(srcRoot, dstRoot string) error {
	return filepath.WalkDir(srcRoot, func(path string, d fs.DirEntry, walkErr error) error {
		if walkErr != nil {
			return walkErr
		}
		rel, err := filepath.Rel(srcRoot, path)
		if err != nil {
			return err
		}
		if rel == "." {
			return nil
		}
		name := d.Name()
		if d.IsDir() && (name == ".git" || name == ".crew") {
			return filepath.SkipDir
		}
		dst := filepath.Join(dstRoot, rel)
		if d.Type()&os.ModeSymlink != 0 {
			target, err := os.Readlink(path)
			if err != nil {
				return err
			}
			return os.Symlink(target, dst)
		}
		if d.IsDir() {
			info, err := d.Info()
			if err != nil {
				return err
			}
			return os.MkdirAll(dst, info.Mode().Perm())
		}
		return copyFile(path, dst, d)
	})
}

func copyFile(src, dst string, d fs.DirEntry) error {
	info, err := d.Info()
	if err != nil {
		return err
	}
	in, err := os.Open(src)
	if err != nil {
		return err
	}
	defer in.Close()
	out, err := os.OpenFile(dst, os.O_CREATE|os.O_WRONLY|os.O_TRUNC, info.Mode().Perm())
	if err != nil {
		return err
	}
	defer out.Close()
	_, err = io.Copy(out, in)
	return err
}
