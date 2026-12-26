python - <<'EOF_KEEP' || exit 99
import json, os, shutil, subprocess
told = json.load(open("mine/told.json"))
for sha, paths in told["old"].items():
    subprocess.run(["git", "fetch", "-q", "--depth", "1", "origin", sha], check=True)
    for path in paths:
        found = subprocess.run(["git", "show", f"FETCH_HEAD:{path}"], capture_output=True)
        if found.returncode == 0:
            os.makedirs(os.path.dirname("old/" + path), exist_ok=True); open("old/" + path, "wb").write(found.stdout)
keep = set(told["keep"])
every = [p for p in subprocess.run(["git", "ls-files", "-z"], capture_output=True, text=True, check=True).stdout.split("\0") if p]
gone = [p for p in every if p not in keep and not p.startswith("mine/")]
for p in gone: os.remove(p)
shutil.rmtree(".git")
print(len(every) - len(gone), "files kept,", len(gone), "removed")
EOF_KEEP
export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
S=src/populace_dynamics
CODE="$S/open_population/live_fertility.py $S/open_population/labor_alignment.py $S/earnings_record.py"
O=tests/open_population
CHANGED="$O/test_live_fertility.py $O/test_marital_merge.py $O/test_labor_alignment.py tests/test_earnings_record.py"
black -q --check -l 79 $CODE $CHANGED; echo "black $?"
black -q -l 79 --diff $CODE $CHANGED 2>&1 | grep '^[+-]' | head -60
ruff check --select E,W,F,I,B,UP --ignore E501 $CODE $CHANGED 2>&1 | tail -30
ls tests/baselines
for f in $CHANGED $O/test_newborn.py $O/test_harness.py $O/test_stream_injection.py tests/baselines/test_fertility.py; do
  echo "--- $f"
  timeout 420 python -m pytest -q -x --maxfail=12 -p no:cacheprovider --tb=short $f 2>&1 | grep -v "^\s*$" | cut -c1-180 | tail -25
done
echo "=== the new tests on the old code"
cp old/$S/open_population/live_fertility.py $S/open_population/live_fertility.py
cp old/$S/labor_alignment.py $S/open_population/labor_alignment.py
cp old/$S/earnings_record.py $S/earnings_record.py
for f in $CHANGED; do
  echo "--- $f"
  timeout 300 python -m pytest -q -p no:cacheprovider --tb=no -rf $f 2>&1 | grep "^FAILED\|passed\|failed" | sed 's/ - \(.\{60\}\).*/ - \1/; s/^FAILED [^:]*:://' | cut -c1-190 | tail -75
done
