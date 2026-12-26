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
M=src/populace_dynamics/open_population/living_marriages.py; T=tests/open_population/test_living_marriages.py
ALL="$M $T src/populace_dynamics/joined/yearly_table.py src/populace_dynamics/open_population/marital_merge.py tests/joined/test_yearly_table.py tests/open_population/test_marital_merge.py"
P="python -m pytest -q -p no:cacheprovider -p no:warnings"
echo "--- black, ruff"; python -m black -q --check -l 79 $ALL; echo "black $?"; python -m black -l 79 --diff -q $ALL | head -60
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $ALL | tail -25
echo "--- the new tests"; $P --tb=short $T 2>&1 | grep -v '^[.F]*\s*\[' | tail -60 | cut -c1-220
echo "--- the other tests"
for f in tests/open_population/test_marital_merge.py tests/joined/test_yearly_table.py tests/open_population/test_newborn.py tests/open_population/test_live_fertility.py tests/open_population/test_stream_injection.py tests/test_aligned_run.py; do echo "$f:"; timeout 240 $P --tb=line -rf $f 2>&1 | grep -E '^(FAILED|ERROR|[0-9]+ (passed|failed))' | tail -8 | cut -c1-250; done
echo "--- the first test alone"; $P --tb=short $T -k test_the_village_in_2026 2>&1 | tail -1
