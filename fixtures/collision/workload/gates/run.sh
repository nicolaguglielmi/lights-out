# The judge of ci/collision.sh's workload: its unittest suite, run on the
# tree as checked out, one line on stdout and verdict.env as core/mainline.py
# reads it. Every run is logged to RUNS_LOG, so the gate can count them.
set -eu
base=$1 head=$2 gates=$3 out=$4
mkdir -p "$out"
printf '%s %s %s\n' "$base" "$head" "$gates" >> "$RUNS_LOG"
if PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s tests -t . > "$out/test.details" 2>&1; then
  printf 'GATES=GO\n' > "$out/verdict.env"
  printf 'GO: gates\n'
else
  printf 'GATES=NO-GO\nFAILED=test\n' > "$out/verdict.env"
  printf 'NO-GO: gates — test: the suite fails at %s\n' "$head"
fi
