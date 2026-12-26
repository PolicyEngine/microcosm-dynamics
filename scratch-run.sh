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
S="src/populace_dynamics/projected_deaths_check.py src/populace_dynamics/disabled_worker_deaths_check.py scripts/report_disabled_worker_deaths.py"
black --check -l 79 $S $T 2>&1 | tail -3
ruff check --select E,W,F,I,B,UP --ignore E501 --output-format concise $S $T | tail -4
echo "== final code"
for f in $T; do python -m pytest -q --tb=no -p no:warnings $f 2>&1 | grep -E '^FAILED|^ERROR|passed|failed' | cut -c1-130; done
python mine/same.py
cp -r src keep_src
cp old/src/populace_dynamics/*_check.py src/populace_dynamics/
echo "== old code"; python mine/same.py
for f in $T; do python -m pytest -q --tb=no -p no:warnings $f 2>&1 | grep -E '^FAILED|^ERROR|passed|failed' > o.txt; tail -1 o.txt; grep -o '::[a-z_0-9A-Z]*' o.txt | sort | uniq -c; done
rm -r src; cp -r keep_src src
echo "== the old pair put back"; python mine/pair.py
python -m pytest -q --tb=no -p no:warnings tests/test_disabled_worker_deaths_check.py 2>&1 | grep -oE '^FAILED.*::[a-z_0-9A-Z]*|.*passed.*' | sort | uniq -c
