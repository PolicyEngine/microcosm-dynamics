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
export PYTHONPATH=$PWD/src:$PWD
T="python -B -m pytest -q -p no:cacheprovider --tb=short -W ignore"
nproc; python -c "import sys,numpy,pandas;print(sys.version.split()[0],numpy.__version__,pandas.__version__)"
S=src/populace_dynamics/joined/year_store.py
F="$S src/populace_dynamics/open_population/harness.py tests/joined/test_year_store.py"
mkdir out
mv $S out/kept.py; $T tests/joined/test_year_store.py -k same_bytes 2>&1 | tail -4 | cut -c1-200; mv out/kept.py $S
timeout 900 $T tests/joined/test_year_store.py --durations=5 > out/a 2>&1 &
timeout 900 $T tests/open_population > out/b 2>&1 &
timeout 900 $T tests/joined/test_lives_book.py tests/joined/test_run_calendar.py tests/joined/test_yearly_table.py > out/c 2>&1 &
timeout 900 $T -s mine/test_sweep.py > out/d 2>&1 &
wait
echo "== store"; grep -E "^(E  |FAILED|ERROR|_____|tests.*Error)|passed|failed|s call" out/a | cut -c1-190 | head -110
echo "== open_population"; tail -8 out/b | cut -c1-200
echo "== joined others"; tail -5 out/c | cut -c1-200
echo "== sweep"; grep -vE "^(  |$)" out/d | tail -60 | cut -c1-260
echo "== ruff"; python -m ruff check --no-cache --output-format concise --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -20
echo "== black"; python -m black -q --diff -l 79 $F | grep -v "^ "
