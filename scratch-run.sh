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
T="tests/test_two_ratio_mortality_check.py tests/test_survey_exposure.py tests/test_banded_mortality.py tests/test_old_survey_deaths.py"
S="two_ratio_mortality_check survey_exposure banded_mortality"
D=src/populace_dynamics
test_all() { timeout "$1" python -B -m pytest -q -p no:cacheprovider -p no:warnings --tb=line --durations=3 $T > log.txt 2>&1; echo "exit $?"; tail -1 log.txt; }
names() { grep -E '^(FAILED|ERROR)' log.txt | sed -E 's/ - .*//; s/^[A-Z]+ [^:]*:://; s/\[.*//' | sort | uniq -c; }
python -c "import sys, numpy, pandas; print(sys.version.split()[0], numpy.__version__, pandas.__version__)"
ls old/$D old/tests
mkdir now
for m in $S; do cp $D/$m.py now/; done
echo "--- 1 today's tests on the pushed code"
for m in $S; do cp old/$D/$m.py $D/; done
test_all 330; names
for m in $S; do cp now/$m.py $D/; done
echo "--- 2 today's tests on the present code"
test_all 240; grep -E '^(FAILED|ERROR)' log.txt | cut -c1-170
echo "--- cases, present code"
python -B mine/cases.py 2>&1 | tail -40
echo "--- 3 with the further repairs"
python -B mine/edit.py && test_all 240; grep -E '^(FAILED|ERROR)' log.txt | cut -c1-170; grep -A4 slowest log.txt
echo "--- cases, repaired"
python -B mine/cases.py 2>&1 | tail -40
echo "--- 4 faults"
timeout 200 python -B mine/plant.py 708 $(seq -s, 0 28) | cut -c1-210
timeout 150 python -B mine/plant.py 759 $(seq -s, 0 18) | cut -c1-210
echo "--- 5 form"
F="$(for m in $S; do echo $D/$m.py tests/test_$m.py; done)"
python -m black -q --check -l 79 $F; echo "black $?"
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -15
