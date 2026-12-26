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
R=src/populace_dynamics/track_b/ret_params.py
[ -e $R ] || { cp mine/stand_in.py $R; echo "stand-in for ret_params"; }
T=tests/joined/test_opening_records.py
S=src/populace_dynamics/joined/opening_records.py
black -q --diff -l 79 $T $S | head -40
ruff check --select E,W,F,I,B,UP --ignore E501 $T $S | tail -30
for f in $T tests/joined/test_run_calendar.py tests/joined/test_yearly_table.py; do echo "== $f"; python -m pytest -q --tb=short -p no:cacheprovider $f > out.txt 2>&1; r=$?; [ $f = $T ] && ok=$r; grep -E "^E  |^FAILED|^ERROR|^SKIPPED|^tests/.*: in|passed|failed" out.txt | cut -c1-170 | tail -40; done
echo "== new tests on the old module"
cp $S keep.py; cp old/$S $S
python -m pytest -q --tb=no -p no:cacheprovider $T 2>&1 | grep -E "^FAILED|^ERROR|passed|failed" | sed "s/ - .*//; s/.*:://" | tail -60
cp keep.py $S
[ $ok = 0 ] && time python mine/faults.py
