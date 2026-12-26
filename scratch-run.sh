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
echo "--- style"; black -q --check -l 79 $CHANGED $TESTS || black -q --diff -l 79 $CHANGED $TESTS | head -60
ruff check --select E,W,F,I,B,UP --ignore E501 $CHANGED $TESTS | tail -15
for t in $TESTS; do echo $t; timeout 300 python -m pytest -q -p no:cacheprovider $t 2>&1 | tail -2; done
mkdir /tmp/before; cp -r src data tests pyproject.toml /tmp/before/; cp -r old/src/. /tmp/before/src/
python mine/numbers_of.py > /tmp/new.json 2>/dev/null
HOME_OF=$PWD; (cd /tmp/before && PYTHONPATH=/tmp/before/src python $HOME_OF/mine/numbers_of.py > /tmp/old.json 2>/dev/null)
python mine/compare.py /tmp/old.json /tmp/new.json
