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
M=src/populace_dynamics/joined/lives_book.py; T=tests/joined/test_lives_book.py
export PYTHONPATH=$PWD/src:$PWD
echo "--- black, ruff"; python -m black -q --check -l 79 $M $T; echo "black $?"
python -m black -l 79 --diff -q $M $T | head -40
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $M $T | tail -15
echo "--- the tests"
python -m pytest -q -p no:cacheprovider --tb=short $T 2>&1 | grep -E "^(E  |FAILED|[0-9]+ )" | cut -c1-260 | tail -40
echo "--- the new tests on the module before"
cp $M mine/now.keep; patch -s -p1 < mine/back.patch; echo "patch $?"
python -m pytest -q -p no:cacheprovider --tb=short $T -k "says_its_year or couple_that_arrives or unknown_marriage or died_abroad or no_later_award" 2>&1 | grep -E "^(E |FAILED|[0-9]+ )" | cut -c1-200
echo "--- the second account on the module before"; timeout 100 python mine/oracle.py 1 5000 60 2>&1 | tail -6 | cut -c1-600
cp mine/now.keep $M
echo "--- values"; timeout 200 python mine/probe.py 2>&1 | cut -c1-230
echo "--- the second account"
timeout 200 python mine/oracle.py 1 5000 100 2>&1 | tail -8 | cut -c1-800
timeout 200 python mine/oracle.py 5000 9000 70 one 2>&1 | tail -8 | cut -c1-800
echo "--- planted"; timeout 420 python mine/plant.py
