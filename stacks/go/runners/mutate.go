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
//
// docs/adr/0148: when the test command is `go test [flags] ./...`, a mutant
// runs only the test packages whose test binary links its package: its own
// package first, then the others, each `go test` under -failfast and a
// -timeout of 10 x the packages' clean time (floor 1 s). MUTATION_SELECT=off
// runs the whole command for every mutant, as before.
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
	selectMode := os.Getenv("MUTATION_SELECT")
	if selectMode != "" && selectMode != "on" && selectMode != "off" {
		fmt.Fprintf(os.Stderr, "mutation.sh: MUTATION_SELECT=%s is neither on nor off\n", selectMode)
		os.Exit(1)
	}

	// Clean run in cwd first: proves the baseline passes and measures timeout.
	// -count=1: a cached result measures nothing (docs/adr/0148 §2).
	cleanStart := time.Now()
	cleanErr, cleanStdout, cleanStderr := runCmd(cwd, "sh", []string{"-c", testCmd}, withCountOne(os.Environ()), 0)
	cleanOut := append(append([]byte{}, cleanStdout...), cleanStderr...)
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

	var sel *selection
	reason := "MUTATION_SELECT=off"
	if selectMode != "off" {
		if flags, ok := selectableFlags(testCmd); !ok {
			reason = "the test command is not go test [flags] ./..."
		} else {
			sel, reason = buildSelection(cwd, flags, cleanStdout, timeout)
		}
	}
	if sel == nil {
		fmt.Fprintf(os.Stderr, "mutation.sh: every mutant runs the whole test command: %s (docs/adr/0148 §1)\n", reason)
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
	outcomes := make([]int, len(mutants))
	paths := make([]int, len(mutants))
	pkgTimeouts := make([]bool, len(mutants))
	took := make([]time.Duration, len(mutants))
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
				start := time.Now()
				if sel != nil {
					outcomes[i], paths[i], pkgTimeouts[i] = sel.judge(workDir, m, timeout)
				} else {
					outcomes[i] = runWhole(workDir, testCmd, timeout)
				}
				took[i] = time.Since(start)
				if werr := os.WriteFile(target, orig, 0644); werr != nil {
					fail(fmt.Errorf("restore %s: %w", m.File, werr))
					continue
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

	if sel != nil {
		var byPath [pathOthers + 1]int
		timeouts := 0
		for i := range mutants {
			byPath[paths[i]]++
			if pkgTimeouts[i] {
				timeouts++
			}
		}
		fmt.Fprintf(os.Stderr, "mutation.sh: by package (docs/adr/0148): %d ran nothing, %d only compiled, %d ran their own package only, %d ran their own package and the others, %d ran the others only; %d package timeout(s)\n",
			byPath[pathNothing], byPath[pathCompiled], byPath[pathOwn], byPath[pathOwnOthers], byPath[pathOthers], timeouts)
	}
	slowest := 0
	for i := range mutants {
		if took[i] > took[slowest] {
			slowest = i
		}
	}
	fmt.Fprintf(os.Stderr, "mutation.sh: slowest mutant %s:%d %s, %.1f s\n", mutants[slowest].File, mutants[slowest].Line, mutants[slowest].Mutator, took[slowest].Seconds())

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

// runCmd runs one command in its own process group, its output in files so
// that a process left behind cannot hold the run open. Whatever is left of
// the group is killed when the command ends, not only at a timeout
// (docs/adr/0148 §5). A timeout returns context.DeadlineExceeded.
func runCmd(dir, name string, args, env []string, timeout time.Duration) (error, []byte, []byte) {
	outF, err := os.CreateTemp("", "lights-out-go-mutate-out-*")
	if err != nil {
		return err, nil, nil
	}
	defer os.Remove(outF.Name())
	defer outF.Close()
	errF, err := os.CreateTemp("", "lights-out-go-mutate-err-*")
	if err != nil {
		return err, nil, nil
	}
	defer os.Remove(errF.Name())
	defer errF.Close()

	cmd := exec.Command(name, args...)
	cmd.Dir = dir
	if env != nil {
		cmd.Env = env
	}
	cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	cmd.Stdout = outF
	cmd.Stderr = errF
	if err := cmd.Start(); err != nil {
		return err, nil, nil
	}
	pgid := cmd.Process.Pid
	done := make(chan error, 1)
	go func() {
		done <- cmd.Wait()
	}()
	var result error
	if timeout > 0 {
		timer := time.NewTimer(timeout)
		defer timer.Stop()
		select {
		case result = <-done:
		case <-timer.C:
			_ = syscall.Kill(-pgid, syscall.SIGKILL)
			<-done
			result = context.DeadlineExceeded
		}
	} else {
		result = <-done
	}
	_ = syscall.Kill(-pgid, syscall.SIGKILL)
	stdout, _ := os.ReadFile(outF.Name())
	stderr, _ := os.ReadFile(errF.Name())
	return result, stdout, stderr
}

// withCountOne adds -count=1 to GOFLAGS (docs/adr/0148 §2).
func withCountOne(env []string) []string {
	out := make([]string, 0, len(env)+1)
	flags := "-count=1"
	for _, kv := range env {
		if v, ok := strings.CutPrefix(kv, "GOFLAGS="); ok {
			if strings.TrimSpace(v) != "" {
				flags = v + " -count=1"
			}
			continue
		}
		out = append(out, kv)
	}
	return append(out, "GOFLAGS="+flags)
}

// runWhole judges a mutant by the whole test command, as before ADR 0148.
func runWhole(workDir, testCmd string, timeout time.Duration) int {
	err, stdout, stderr := runCmd(workDir, "sh", []string{"-c", testCmd}, nil, timeout)
	switch {
	case errors.Is(err, context.DeadlineExceeded):
		return outKilled
	case err == nil:
		return outSurvived
	case isCompileFailure(append(stdout, stderr...)):
		return outExcluded
	default:
		return outKilled
	}
}

// What a mutant ran under selection (docs/adr/0148 §6).
const (
	pathWhole = iota
	pathNothing
	pathCompiled
	pathOwn
	pathOwnOthers
	pathOthers
)

const (
	outKilled = iota + 1
	outSurvived
	outExcluded
)

type goListPackage struct {
	ImportPath   string
	Dir          string
	Name         string
	TestGoFiles  []string
	XTestGoFiles []string
	Deps         []string
	Match        []string
}

type pkgInfo struct {
	importPath string
	isMain     bool
	hasTests   bool
	linkedBy   []string // the other test packages whose test binary links it
}

type selection struct {
	flags []string
	byDir map[string]*pkgInfo      // slash-separated directory, relative to the tree
	clean map[string]time.Duration // a test package's clean test time
}

// selectableFlags returns the flags of `go test [flags] ./...`, every flag a
// single token (docs/adr/0148 §1).
func selectableFlags(testCmd string) ([]string, bool) {
	f := strings.Fields(testCmd)
	if len(f) < 3 || f[0] != "go" || f[1] != "test" || f[len(f)-1] != "./..." {
		return nil, false
	}
	flags := f[2 : len(f)-1]
	for _, x := range flags {
		if !strings.HasPrefix(x, "-") {
			return nil, false
		}
	}
	return flags, true
}

var okLine = regexp.MustCompile(`(?m)^ok\s+(\S+)\s+([0-9]+(?:\.[0-9]+)?)s\b`)

func realDir(dir string) string {
	if r, err := filepath.EvalSymlinks(dir); err == nil {
		return r
	}
	return dir
}

// buildSelection reads the clean run's time per test package and the link
// map from one `go list` (docs/adr/0148 §2, §3). nil and a reason when
// selection cannot apply.
func buildSelection(cwd string, flags []string, cleanStdout []byte, timeout time.Duration) (*selection, string) {
	clean := make(map[string]time.Duration)
	for _, m := range okLine.FindAllSubmatch(cleanStdout, -1) {
		secs, err := strconv.ParseFloat(string(m[2]), 64)
		if err == nil {
			clean[string(m[1])] = time.Duration(secs * float64(time.Second))
		}
	}
	args := append([]string{"list", "-test", "-deps", "-json"}, flags...)
	args = append(args, "./...")
	err, stdout, stderr := runCmd(cwd, "go", args, nil, timeout)
	if err != nil {
		os.Stderr.Write(stderr)
		return nil, "go list refused the command's flags"
	}
	var pkgs []goListPackage
	testDeps := make(map[string][]string)
	dec := json.NewDecoder(bytes.NewReader(stdout))
	for {
		var p goListPackage
		if err := dec.Decode(&p); err == io.EOF {
			break
		} else if err != nil {
			return nil, "go list printed what the runner cannot read"
		}
		if strings.Contains(p.ImportPath, " ") {
			continue // a package recompiled for a test: "p [q.test]"
		}
		if t, ok := strings.CutSuffix(p.ImportPath, ".test"); ok && len(p.Match) == 0 {
			testDeps[t] = p.Deps
			continue
		}
		if len(p.Match) > 0 {
			pkgs = append(pkgs, p)
		}
	}

	root := realDir(cwd)
	s := &selection{flags: flags, byDir: make(map[string]*pkgInfo), clean: make(map[string]time.Duration)}
	byPath := make(map[string]*pkgInfo)
	var tests []string
	for _, p := range pkgs {
		info := &pkgInfo{
			importPath: p.ImportPath,
			isMain:     p.Name == "main",
			hasTests:   len(p.TestGoFiles)+len(p.XTestGoFiles) > 0,
		}
		if info.hasTests {
			t, ok := clean[p.ImportPath]
			if !ok {
				return nil, "the clean run printed no time for " + p.ImportPath
			}
			s.clean[p.ImportPath] = t
			tests = append(tests, p.ImportPath)
		}
		rel, err := filepath.Rel(root, realDir(p.Dir))
		if err != nil {
			return nil, "go list named a directory outside the tree"
		}
		s.byDir[filepath.ToSlash(filepath.Clean(rel))] = info
		byPath[p.ImportPath] = info
	}
	sort.Strings(tests)
	for _, t := range tests {
		seen := make(map[string]bool)
		for _, d := range testDeps[t] {
			if i := strings.Index(d, " ["); i >= 0 {
				d = d[:i]
			}
			if info, ok := byPath[d]; ok && d != t && !seen[d] {
				seen[d] = true
				info.linkedBy = append(info.linkedBy, t)
			}
		}
	}
	return s, ""
}

// judge runs what a mutant can reach (docs/adr/0148 §4): an outcome, what it
// ran, and whether a package's -timeout fired.
func (s *selection) judge(workDir string, m mutant, timeout time.Duration) (int, int, bool) {
	info, ok := s.byDir[filepath.ToSlash(filepath.Dir(m.File))]
	if !ok {
		return outSurvived, pathNothing, false
	}
	if !info.hasTests && len(info.linkedBy) == 0 {
		args := append([]string{"build"}, s.flags...)
		if info.isMain {
			args = append(args, "-o", os.DevNull)
		}
		args = append(args, info.importPath)
		err, _, _ := runCmd(workDir, "go", args, nil, timeout)
		switch {
		case errors.Is(err, context.DeadlineExceeded):
			return outKilled, pathCompiled, false
		case err != nil:
			return outExcluded, pathCompiled, false
		}
		return outSurvived, pathCompiled, false
	}
	path := pathOthers
	if info.hasTests {
		path = pathOwn
		if out, pto := s.goTest(workDir, []string{info.importPath}, timeout); out != outSurvived {
			return out, path, pto
		}
	}
	if len(info.linkedBy) > 0 {
		if info.hasTests {
			path = pathOwnOthers
		}
		if out, pto := s.goTest(workDir, info.linkedBy, timeout); out != outSurvived {
			return out, path, pto
		}
	}
	return outSurvived, path, false
}

// goTest runs packages in one `go test` with -failfast and -timeout 10 x the
// largest of their clean times, floor 1 s.
func (s *selection) goTest(workDir string, pkgs []string, timeout time.Duration) (int, bool) {
	bound := time.Second
	for _, p := range pkgs {
		if c := s.clean[p]; c > bound {
			bound = c
		}
	}
	args := append([]string{"test"}, s.flags...)
	args = append(args, "-failfast", "-timeout="+(10*bound).String())
	args = append(args, pkgs...)
	err, stdout, stderr := runCmd(workDir, "go", args, nil, timeout)
	out := append(stdout, stderr...)
	switch {
	case err == nil:
		return outSurvived, false
	case errors.Is(err, context.DeadlineExceeded):
		return outKilled, false
	case isCompileFailure(out):
		return outExcluded, false
	default:
		return outKilled, bytes.Contains(out, []byte("panic: test timed out after"))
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
