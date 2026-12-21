"""init's default baseline is a uniform sample of fixed size (docs/adr/0147 §2).

Written from the ADR, through init's `--run` as the shell gate calls it, with
the fake host of test_init (nothing runs, nothing needs an engine):

- the size is n = ceil(z^2 * 0.25 / h^2), z = 1.96 (95 %), h the
  MUTATION_MARGIN init reads before the run; h = 0 means the whole
  population;
- the runner hears MUTATION_SAMPLE=<n> and MUTATION_SEED=<the full HEAD sha>
  in front of the `timeout` that already wraps MUTATION_CMD; an explicit
  `--baseline-mode full` has neither, and the contract's MUTATION_CMD never
  carries them, so the gate cannot sample;
- a runner line with `population` is recorded as a sample in the provenance
  comment: n of P, the seed's first 12 characters, killed/scored and the
  95 % half-width w = z * 0.5 / sqrt(scored), rounded up to two decimals,
  said to be wider than the margin when it is; a line without `population`
  is the whole population, recorded as before.
"""

import math
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

from core.tests.test_init import InitWithoutABaselineBase, _done, _margin, parse

Z = 1.96


def size(h):
    return math.ceil(Z * Z * 0.25 / (h * h))


def half_width(scored):
    return math.ceil(Z * 0.5 / math.sqrt(scored) * 100) / 100


def _seen_by(cmd):
    """CMD run by a shell whose `timeout` is a fake that records the sample
    variables it was started with, and runs nothing: (n, seed), or None
    when CMD never called `timeout`."""
    tmp = tempfile.mkdtemp()
    try:
        os.makedirs(os.path.join(tmp, "bin"))
        fake = os.path.join(tmp, "bin", "timeout")
        with open(fake, "w", encoding="utf-8") as fh:
            fh.write(f'#!/bin/sh\nprintf "%s\\n%s\\n" "${{MUTATION_SAMPLE-unset}}" "${{MUTATION_SEED-unset}}" > {tmp}/seen\nexit 124\n')
        os.chmod(fake, 0o755)
        env = {"PATH": os.path.join(tmp, "bin") + os.pathsep + os.environ["PATH"]}
        subprocess.run(["sh", "-c", cmd], cwd=tmp, env=env, capture_output=True, text=True, check=False)
        try:
            with open(os.path.join(tmp, "seen"), encoding="utf-8") as fh:
                n, seed = fh.read().split("\n")[:2]
                return n, seed
        except FileNotFoundError:
            return None
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def _line(total, killed, population=None):
    score = killed / total
    extra = "" if population is None else f', "population": {population}'
    return _done(0, f'{{"total": {total}, "killed": {killed}, "survived": {total - killed}, "score": {score}{extra}}}\n')


class TheRunnerHearsTheSampleTest(InitWithoutABaselineBase):
    def measured(self, argv=()):
        r = self.drive(argv, baseline=_line(20, 10))
        self.assertEqual(r.rc, 0, r.out)
        values, _ = parse(r.workload_env)
        return r, r.host.baseline_envs[0]["MUTATION_CMD"], values["MUTATION_CMD"]

    def test_the_default_draws_n_from_the_margin_and_seeds_it_with_the_full_head_sha(self):
        r, run, _ = self.measured()
        seen = _seen_by(run)
        self.assertIsNotNone(seen, f"the command never calls timeout: {run!r}")
        n, seed = seen
        self.assertEqual(n, str(size(_margin())))
        self.assertEqual(seed, r.repo.git("rev-parse", "HEAD"))
        self.assertRegex(seed, r"^[0-9a-f]{40}$")

    def test_at_the_platform_margin_the_sample_is_97(self):
        """The arithmetic of ADR 0147's numbers table, at h = 0.10."""
        self.assertEqual(size(0.10), 97)
        if _margin() == 0.10:
            _, run, _ = self.measured()
            self.assertEqual(_seen_by(run)[0], "97")

    def test_the_sample_follows_the_margin_init_reads(self):
        for h, want in ((0.05, str(size(0.05))), (0.2, str(size(0.2)))):
            with self.subTest(h=h), mock.patch("core.init._policy_margin", return_value=h):
                _, run, _ = self.measured()
                self.assertEqual(_seen_by(run)[0], want)

    def test_a_margin_of_zero_is_the_whole_population(self):
        with mock.patch("core.init._policy_margin", return_value=0.0):
            _, run, _ = self.measured()
        seen = _seen_by(run)
        self.assertIsNotNone(seen, "the default keeps its time limit")
        self.assertEqual(seen, ("unset", "unset"))

    def test_an_explicit_full_baseline_draws_no_sample(self):
        _, run, _ = self.measured(["--baseline-mode", "full"])
        self.assertNotIn("MUTATION_SAMPLE", run)
        self.assertNotIn("MUTATION_SEED", run)

    def test_the_contract_never_carries_the_sample(self):
        for argv in ((), ("--baseline-mode", "full")):
            with self.subTest(argv=argv):
                _, _, contract = self.measured(argv)
                self.assertNotIn("MUTATION_SAMPLE", contract)
                self.assertNotIn("MUTATION_SEED", contract)

    def test_the_time_limit_still_wraps_the_contract_s_command(self):
        _, run, contract = self.measured()
        words = shlex.split(run)
        self.assertIn("timeout", words)
        after = words[words.index("timeout") + 1:]
        self.assertRegex(after[0], r"^900s?$")
        self.assertTrue(after[1:] == shlex.split(contract) or after[-1] == contract, after)


class TheSampleInTheProvenanceTest(InitWithoutABaselineBase):
    def comment(self, baseline):
        r = self.drive(baseline=baseline)
        self.assertEqual(r.rc, 0, r.out)
        values, _ = parse(r.workload_env)
        return r, values, " ".join(ln for ln in r.provenance().splitlines() if ln.startswith("# "))

    def test_a_sample_says_n_of_p_the_seed_the_kills_and_the_half_width(self):
        n = size(_margin())
        r, values, text = self.comment(_line(n, 80, population=1343))
        seed = r.repo.git("rev-parse", "HEAD")
        self.assertEqual(values["MUTATION_BASELINE"], str(80 / n))
        self.assertIn(f"sample of {n} of 1343 mutants", text)
        self.assertIn(seed[:12], text)
        self.assertNotIn(seed, text, "the comment names the seed's first 12 characters")
        self.assertIn(f"80/{n} killed", text)
        self.assertIn(f"±{half_width(n):.2f} at 95 %", text)
        self.assertNotIn("wider than", text)

    def test_unscored_mutants_widen_the_half_width_and_the_comment_says_so(self):
        n = size(_margin())
        scored = n - 7
        _, _, text = self.comment(_line(scored, 60, population=1343))
        w = half_width(scored)
        self.assertGreater(w, _margin())
        self.assertIn(f"60/{scored} killed", text)
        self.assertIn(f"±{w:.2f} at 95 %", text)
        self.assertIn("wider than", text)

    def test_a_line_without_population_is_the_whole_population(self):
        _, values, text = self.comment(_line(59, 16))
        self.assertEqual(values["MUTATION_BASELINE"], str(16 / 59))
        self.assertNotIn("sample of", text)
        self.assertNotIn("±", text)
        self.assertRegex(text, r"\b59 mutants\b")

    def test_a_sample_at_or_under_the_margin_is_still_no_baseline(self):
        n = size(_margin())
        r, values, _ = self.comment(_line(n, 0, population=1343))
        self.assertEqual(values["MUTATION_BASELINE"], "")
        self.assertIn("no mutation baseline", r.out)

    def test_a_sample_that_runs_out_of_time_writes_nothing_partial(self):
        r = self.drive(baseline=_done(124, '{"total": 5, "killed": 4, "survived": 1, "score": 0.8, "population": 900}\n'))
        values, _ = parse(r.workload_env)
        self.assertEqual(r.rc, 0, r.out)
        self.assertEqual(values["MUTATION_BASELINE"], "")
        self.assertIn("out of time", r.out)
        self.assertNotIn("900 mutants", r.workload_env)

    def test_the_line_says_the_baseline_was_sampled(self):
        n = size(_margin())
        r, _, _ = self.comment(_line(n, 80, population=1343))
        self.assertEqual(len(r.out.splitlines()), 1, r.out)
        self.assertTrue(re.search(rf"\b80/{n} mutants killed\b", r.out), r.out)
        self.assertIn("of 1343", r.out)


if __name__ == "__main__":
    unittest.main()
