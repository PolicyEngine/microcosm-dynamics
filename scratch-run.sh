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
M=src/populace_dynamics/joined/living_homes.py; T=tests/joined/test_living_homes.py
YS=src/populace_dynamics/joined/yearly_table.py; YT=tests/joined/test_yearly_table.py
export PYTHONPATH=$PWD/src:$PWD
Q="python -m pytest -q -p no:cacheprovider -p no:warnings"
echo "--- black, ruff"; python -m black -q --check -l 79 $M $T $YS $YT; echo "black $?"
python -m black -l 79 --diff -q $M $T $YS $YT | cut -c1-120 | head -40
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $M $T $YS $YT | tail -12
echo "--- the piece's tests"
timeout 300 $Q --tb=short -k "not drawn_towns" $T 2>&1 | tail -20 | cut -c1-200
timeout 500 $Q --tb=short --maxfail=4 --durations=2 -k drawn_towns $T 2>&1 | tail -60 | cut -c1-200
echo "--- yearly table"; timeout 300 $Q --tb=line $YT 2>&1 | tail -6 | cut -c1-200
echo "--- a test of the draft below, without the two new tables"
cp $YS mine/ys.keep
python - <<'EOP'
from pathlib import Path
p = Path("src/populace_dynamics/joined/yearly_table.py"); s = p.read_text()
i = s.index('    "home_people": {'); j = s.index("}\n_AMOUNT_KEY")
s = s[:i] + s[j:]
s = s.replace('    "home_people": ("person_id", "year"),\n    "home_changes": ("household_id",),\n', "").replace(', "family_id"', "")
p.write_text(s)
EOP
$Q --tb=line tests/joined/test_lives_book.py -k knows_nothing_of 2>&1 | tail -4 | cut -c1-200
cp mine/ys.keep $YS
echo "--- faults"; timeout 600 python mine/plant.py 2>&1 | cut -c1-430
