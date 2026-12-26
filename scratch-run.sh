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
M=src/populace_dynamics/open_population/origins.py; T=tests/open_population/test_origins.py
F="$M $T src/populace_dynamics/joined/yearly_table.py tests/joined/test_yearly_table.py"
echo "--- black, ruff"; python -m black -q --check -l 79 $F; echo "black $?"
python -m black -l 79 --diff -q $F | head -40
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -8
PYTHONPATH=src pytest -q -p no:cacheprovider -p no:warnings --tb=short $T 2>&1 | tail -30 | cut -c1-220
export PYTHONPATH=$PWD/src:$PWD
O="tests/joined/test_lives_book.py tests/joined/test_yearly_table.py tests/open_population/test_stream_injection.py"
names() { timeout 400 python -m pytest -q -p no:cacheprovider -p no:warnings --tb=line $O 2>&1 | grep '^FAILED\|^ERROR\|passed\|failed' | cut -c1-230; }
echo "--- three files now"; names
echo "--- the same without the change"; patch -R -s -p1 < mine/mine.patch; echo "patch $?"; mv $M mine/away.py.keep; mv $T mine/awayt.keep
names
mv mine/away.py.keep $M; mv mine/awayt.keep $T; patch -s -p1 < mine/mine.patch; echo "back $?"
echo "--- odd inputs"; timeout 120 python -W ignore mine/sweep.py 2>&1 | tail -40 | cut -c1-220
echo "--- faults"; sum=$(sha256sum $M); DIRECT=1 timeout 700 python mine/faults.py 2>&1 | cut -c1-330
[ "$sum" = "$(sha256sum $M)" ] && echo "module as before"
