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
F="src/populace_dynamics/insured_awards.py tests/test_insured_awards.py"
T="python -m pytest -q -p no:cacheprovider -p no:warnings"
bad=0
echo "== 1 all tests of the piece"
$T --tb=short tests/test_insured_awards.py > mine/a.txt 2>&1 || bad=1
grep -E "^FAILED|^E  |passed|failed" mine/a.txt | cut -c1-200 | tail -20
echo "== 2 Black and Ruff"
python -m black -q --check -l 79 $F && echo "Black: yes" || { echo "Black: no"; bad=1; }
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -20 || bad=1
echo "== 3 planted faults"
cp src/populace_dynamics/insured_awards.py mine/now.txt
python mine/faults.py > mine/f.txt 2>&1 || bad=1
grep -E "NOT CAUGHT|any rule|Error" mine/f.txt; tail -1 mine/f.txt
cmp mine/now.txt src/populace_dynamics/insured_awards.py && echo "module is back as it was"
N="tests/test_old_claiming_step.py tests/baselines/test_track_a_inputs.py"
echo "== 4 four neighbor tests with this piece"
$T --tb=short $N > mine/c.txt 2>&1
grep -E "^FAILED|passed|failed" mine/c.txt | cut -c1-110
grep -E "^E  " mine/c.txt | grep -oE "Extra items.*|'[a-z_/]*(tests|src|scripts|baselines)[A-Za-z0-9_/.]*'|[A-Za-z0-9_.-]+'$" | sort | uniq -c | head -30
echo "== 5 the same without this piece"
mkdir mine/away; mv $F mine/away/
$T --tb=line $N > mine/d.txt 2>&1
grep -E "^FAILED|passed|failed" mine/d.txt | cut -c1-110
exit $bad
