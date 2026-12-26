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
set -u
CHANGED="src/populace_dynamics/benefit_parameter_path.py src/populace_dynamics/track_b/insured_career.py src/populace_dynamics/track_b/quarter_amounts.py"
TESTS="tests/test_benefit_parameter_path.py tests/test_track_b_insured_career.py tests/test_track_b_quarter_amounts.py"
echo "--- style"; black -q --check -l 79 $CHANGED $TESTS && echo black ok; ruff check --select E,W,F,I,B,UP --ignore E501 $CHANGED $TESTS | tail -5
for t in $TESTS; do timeout 300 python -m pytest -q -p no:cacheprovider --tb=short $t 2>&1 | tail -8; done
echo "--- cases"; timeout 200 python mine/cases.py 2>&1 | tail -60
echo "--- new tests that pass on the old code"
mkdir -p /tmp/new; for f in $CHANGED; do cp $f /tmp/new/$(basename $f); cp old/$f $f; done
timeout 400 python -m pytest -q -p no:cacheprovider --tb=no -rA $TESTS > /tmp/old.txt 2>&1
tail -1 /tmp/old.txt
for f in $CHANGED; do cp /tmp/new/$(basename $f) $f; done
for t in $TESTS; do ls old/$t; grep -o '^def test_[a-z0-9_]*' $t | sort > /tmp/a; grep -o '^def test_[a-z0-9_]*' old/$t | sort > /tmp/b; comm -23 /tmp/a /tmp/b | sed 's/def //' | while read n; do echo "$n: old fails $(grep -c "^FAILED.*::$n\b" /tmp/old.txt), passes $(grep -c "^PASSED.*::$n\b" /tmp/old.txt)"; done; done
echo "--- faults"
timeout 600 python mine/faults.py
