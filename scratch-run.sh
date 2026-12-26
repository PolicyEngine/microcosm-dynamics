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
T="tests/joined/test_run_calendar.py tests/joined/test_yearly_table.py"
M=src/populace_dynamics/joined
black -q --check -l 79 $M/run_calendar.py $M/yearly_table.py $T; echo "black $?"
black -q -l 79 --diff $M/run_calendar.py $M/yearly_table.py $T 2>&1 | grep '^[+-]' | head -20
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T 2>&1 | tail -5
for f in run_calendar yearly_table; do echo $f; python -m pytest -q -p no:cacheprovider --tb=short -rs tests/joined/test_$f.py 2>&1 | tail -25; done
python -m mine.cases 2>&1 | tail -60
timeout 900 python mine/faults.py
echo "== new tests on the first code"
git init -q was && git -C was fetch -q --depth 1 https://github.com/PolicyEngine/microcosm-dynamics.git 5d6c6d8c20c3657e485f0615a862d10a90713aea
for f in run_calendar yearly_table; do git -C was show FETCH_HEAD:$M/$f.py > $M/$f.py; done
git hash-object $M/run_calendar.py $M/yearly_table.py
python -m pytest -q -p no:cacheprovider --tb=no -rf $T 2>&1 | grep -E '^FAILED|passed|failed' | sed 's/ - .*//;s/^FAILED tests.joined.//' | sed 's/\[.*//' | sort | uniq -c
