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
python -m black -q --check -l 79 $F && echo "Black: yes" || { python -m black -q --diff -l 79 $F | head -30; bad=1; }
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -20 || bad=1
cp src/populace_dynamics/insured_awards.py mine/now.txt
echo "== 3 more cases"
timeout 300 python -W ignore mine/probe.py 2>&1 | tail -50
echo "== 4 the module before the last repairs"
python mine/before.py || bad=1
echo "== 5 planted faults"
python mine/faults.py || bad=1
cmp mine/now.txt src/populace_dynamics/insured_awards.py && echo "module is back as it was"
exit $bad
