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
mkdir -p logs
echo "--- the ten known failures: why"
timeout 500 python -m pytest -q -p no:cacheprovider --tb=line tests/open_population/test_stream_injection.py $(find tests -name 'test_*pension_cola*.py' -o -name 'test_*track_a_inputs*.py' -o -name 'test_*invented_smoke*.py' -o -name 'test_*rank_refresh*.py') 2>&1 | grep -E "^(FAILED|E  |[0-9]+ (failed|passed))|Error" | cut -c1-260 | sort -u | head -34
echo "--- own cases"
cp mine/test_zz_mine.py tests/open_population/test_zz_mine.py
timeout 300 python -m pytest -q -p no:cacheprovider --tb=short -rP tests/open_population/test_zz_mine.py 2>&1 | grep -vE "^$|Captured|^___" | cut -c1-200 | tail -90
rm tests/open_population/test_zz_mine.py
echo "--- faults"
timeout 500 python mine/faults.py
