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
set -u
S="two_ratio_mortality_check survey_exposure banded_mortality"
D=src/populace_dynamics
echo "--- 1 every test of the four files, final code"
for t in two_ratio_mortality_check survey_exposure banded_mortality old_survey_deaths; do
  timeout 240 python -B -m pytest -q -p no:cacheprovider -p no:warnings --tb=short tests/test_$t.py > log.txt 2>&1; c=$?
  echo "$t exit $c: $(tail -1 log.txt)"; grep -E '^(FAILED|ERROR)' log.txt | cut -c1-170
done
echo "--- 2 good inputs, before and after"
python -B scripts/report_two_ratio_mortality_check.py --out new.json > /dev/null; echo "new $?"
mkdir now; cp $D/two_ratio_mortality_check.py now/; cp old/$D/two_ratio_mortality_check.py $D/
python -B scripts/report_two_ratio_mortality_check.py --out old.json > /dev/null; echo "old $?"
cp now/two_ratio_mortality_check.py $D/
python -B mine/same.py 2>&1 | tail -12
echo "--- 3 faults"
timeout 240 python -B mine/plant.py 708 $(seq -s, 0 29) > f.txt; grep -v CAUGHT f.txt; echo "708 caught $(grep -c CAUGHT f.txt)"; grep -E "count as|counts as" f.txt | cut -c1-170
timeout 240 python -B mine/plant.py 759 $(seq -s, 0 22) > f.txt; grep -v CAUGHT f.txt; echo "759 caught $(grep -c CAUGHT f.txt)"; tail -7 f.txt | cut -c1-170
echo "--- 4 form"
F="$(for m in $S; do echo $D/$m.py tests/test_$m.py; done)"
python -m black -q --check -l 79 $F || python -m black -q --diff -l 79 $F | head -40; echo "black done"
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -15
