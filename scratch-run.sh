#!/bin/bash
# Peak memory and time of each coverage test file, one at a time.
mkdir -p out-ce3
for f in tests/income_resources/test_coverage_*.py; do
  python - "$f" >> out-ce3/summary.txt <<'P'
import resource, subprocess, sys, time
t = time.time(); r = subprocess.run([sys.executable, "-m", "pytest", sys.argv[1], "-q", "-p", "no:cacheprovider"], capture_output=True, text=True)
print(sys.argv[1].split("/")[-1], "exit", r.returncode, round(time.time() - t), "s", round(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss / 1024), "MB", r.stdout.strip().splitlines()[-1][:80])
P
done
cat out-ce3/summary.txt
