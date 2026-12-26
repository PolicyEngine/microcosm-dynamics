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
export PYTHONPATH=$PWD/mine:$PWD/src:$PWD
T=tests/fra68_track/test_payable_under_either_law.py
cp mine/made_up_runner.py tests/fra68_track/test_runner.py
cp old/$T tests/fra68_track/test_before.py
black -q --check -l 79 $T; echo "black $?"; black -q --diff -l 79 $T | head -40
ruff check -q --select E,W,F,I,B,UP --ignore E501 $T | tail -20; echo "ruff ${PIPESTATUS[0]}"
python -c "import standin, populace_dynamics.fra68_track.runner; print('placeholders:', len(standin.MADE), *standin.MADE)" 2>&1 | tail -5
echo "--- new"; python -m pytest -q -p standin -p no:cacheprovider $T 2>&1 | tail -60
echo "--- old"; python -m pytest -q -p standin -p no:cacheprovider tests/fra68_track/test_before.py 2>&1 | tail -15
python mine/faults.py 2>&1 | cut -c1-900
