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
F="src/populace_dynamics/joined/year_store.py src/populace_dynamics/open_population/harness.py tests/joined/test_year_store.py tests/open_population/test_stream_injection.py"
python -B mine/left.py 2>&1 | cut -c1-200 | head -60
for f in tests/joined/test_run_calendar.py tests/joined/test_yearly_table.py tests/joined/test_lives_book.py tests/joined/test_year_store.py tests/open_population/test_stream_injection.py; do echo $f; done | timeout 900 xargs -P 4 -I{} sh -c 'python -B -m pytest -q -p no:cacheprovider --tb=line -W ignore {} > /tmp/$(basename {}).txt 2>&1; echo "{}: $(tail -1 /tmp/$(basename {}).txt)"'
grep -hE "^(FAILED|ERROR)" /tmp/test_*.txt | cut -c1-200
python -m ruff check --no-cache --output-format concise --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -20
python -m black -q --diff -l 79 $F && echo "black ran"
