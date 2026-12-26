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
M=src/populace_dynamics/open_population/coming_of_age.py; T=tests/open_population/test_coming_of_age.py
P="python -B -m pytest -q -p no:cacheprovider --tb=short"
echo "-- without the module"; mv $M mine/module.txt; $P $T 2>&1 | tail -4 | cut -c1-200; mv mine/module.txt $M
echo "-- with it"; $P $T --durations=6 2>&1 | tail -70 | cut -c1-200
echo "-- plain path"; PYTHONPATH=src $P $T -k first_year_in 2>&1 | tail -3 | cut -c1-200
for f in tests/joined/test_*.py tests/test_claiming_by_month*.py tests/test_di_entitlement_domains.py tests/test_m6_engine_di_entitlement.py tests/*entrant*.py tests/open_population/test_*.py; do
  [ -f "$f" ] && [ "$f" != "$T" ] && echo "$f: $(timeout 150 $P $f 2>&1 | tail -1 | cut -c1-150)"; done
F="$M $T src/populace_dynamics/joined/yearly_table.py tests/joined/test_yearly_table.py"
echo "-- Black"; python -m black -q --diff -l 79 $F | grep '^[+-]' | head -60
echo "-- Ruff"; python -m ruff check --no-cache --output-format concise --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -15
echo "-- sweep"; timeout 200 python -B mine/sweep.py 2>&1 | tail -30 | cut -c1-260
echo "-- faults"; timeout 420 python -B mine/faults.py 2>&1 | cut -c1-420
