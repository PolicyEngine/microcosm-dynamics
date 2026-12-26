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
python mine/invent.py || exit 3
T="tests/test_projected_deaths_check.py tests/test_disabled_worker_deaths_check.py"
C="old/src/populace_dynamics old/tests"
find old -type f | sort
black -q --check -l 79 src/populace_dynamics/*_check.py $T && echo black ok
ruff check --select E,W,F,I,B,UP --ignore E501 src/populace_dynamics/*_check.py $T | tail -15
echo "== new code, new tests"
for f in $T; do python -m pytest -q --tb=line -p no:warnings $f 2>&1 | grep -vE '^\.|^$' | cut -c1-220 | tail -45; done
cp -r src /tmp/new_src; cp -r tests /tmp/new_tests
echo "== old code, new tests"
cp old/src/populace_dynamics/*_check.py src/populace_dynamics/
for f in $T; do python -m pytest -q --tb=no -p no:warnings $f 2>&1 | grep -E '^FAILED|^ERROR|passed|failed' | cut -c1-170 | tail -70; done
echo "== old code, old tests"
cp old/tests/*.py tests/
for f in $T; do python -m pytest -q --tb=no -p no:warnings $f 2>&1 | grep -E '^FAILED|^ERROR|passed|failed' | cut -c1-170 | tail -20; done
