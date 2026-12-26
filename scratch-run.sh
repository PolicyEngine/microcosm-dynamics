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
P="python -m pytest -q -p no:cacheprovider -p no:warnings --tb=line -rf"
F="src/populace_dynamics/open_population/living_marriages.py tests/open_population/test_living_marriages.py src/populace_dynamics/joined/yearly_table.py src/populace_dynamics/open_population/marital_merge.py tests/joined/test_yearly_table.py tests/open_population/test_marital_merge.py"
sha256sum $F | cut -c1-12,65-
python -m black --check -l 79 $F 2>&1 | tail -1
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -1
for f in open_population/test_living_marriages open_population/test_marital_merge joined/test_yearly_table joined/test_run_calendar joined/test_lives_book open_population/test_arrivals open_population/test_relational open_population/test_harness; do
  x=$(ls tests/$f.py 2>/dev/null) || { echo "no $f"; continue; }
  echo "$f: $($P $x 2>&1 | grep -E '^(FAILED|ERROR|[0-9]+ (passed|failed))' | cut -c1-170)"; done
x=$(find tests -name test_outside_spouses.py); echo "$x: $($P $x 2>&1 | tail -1)"
python mine/faults.py | cut -c1-200
