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
python -m pytest -q -p no:cacheprovider --tb=short tests/joined 2>&1 | tail -30 | cut -c1-260
echo "--- the module before the last repair"
cp $M mine/now.keep; patch -s -p1 < mine/back.patch; echo "patch $?"
python -m pytest -q -p no:cacheprovider --tb=short $T -k "hears_of_nobody or needs_no_name or leaves_and_dies" 2>&1 | grep -E "^(E |FAILED|[0-9]+ )" | cut -c1-260
cp mine/now.keep $M
echo "--- planted faults, one at a time"
timeout 300 python mine/plant.py mine/state.json 2>&1 | grep -v '^caught' | tail -20 | cut -c1-260
python -c "import json; d = json.load(open('mine/state.json')); [print(k, '->', v.get('caught', 'LIVES')[:110]) for k, v in d.items() if 'for the step' in k or '_waits' in k or '_rule' in k]"
echo "--- wild histories"
wild() { for how in mix one early "mix dense" "one dense"; do
  BUDGET=$1 timeout 140 python mine/wild.py $2 9000 $how 2>&1 | cut -c1-900 | tail -4
done; }
echo "--- open cases"; python mine/open_cases.py 2>&1 | cut -c1-300 | tail -12
wild 50 6000
echo "--- with the tables of the next draft"
mkdir next; cd next; git init -q; U=https://github.com/PolicyEngine/microcosm-dynamics.git; Y=src/populace_dynamics/joined/yearly_table.py
for ref in 552c7a359a7c06b98e4cba5950f141e14acc4367 refs/pull/783/head HEAD; do git fetch -q --depth 1 $U $ref; echo "$ref $(git rev-parse FETCH_HEAD) tables: $(git rev-parse -q --verify FETCH_HEAD:$Y || echo none)"; done
git fetch -q --depth 1 $U refs/pull/783/head; cd ..
for p in $Y src/populace_dynamics/joined/run_calendar.py tests/joined/test_yearly_table.py tests/joined/test_run_calendar.py; do git -C next show FETCH_HEAD:$p > next/file && cp next/file $p; done
python mine/expect.py
python -m pytest -q -p no:cacheprovider --tb=short tests/joined 2>&1 | grep -E '^(E  |FAILED|ERROR|[0-9]+ (passed|failed))' | cut -c1-260 | tail -60
python mine/open_cases.py 2>&1 | cut -c1-300 | tail -12
wild 30 7000
