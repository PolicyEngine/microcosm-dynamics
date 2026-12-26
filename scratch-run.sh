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
T="tests/joined/test_run_calendar.py tests/joined/test_yearly_table.py"
M=src/populace_dynamics/joined
black -q --check -l 79 $M/run_calendar.py $M/yearly_table.py $T; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T 2>&1 | tail -5
R=src/populace_dynamics/track_b/ret_params.py
# This copy lacks a module that another one asks for by five names alone.
test -f $R || { echo "a stand-in for ret_params.py"; printf 'from dataclasses import dataclass\n\n' > $R; for n in ParameterValue ProjectionInputs RETParameters RETYear SourcePin; do printf '\n@dataclass(frozen=True)\nclass %s:\n    pass\n' $n >> $R; done; }
for f in run_calendar yearly_table; do echo "$f"; python -m pytest -q -p no:cacheprovider --tb=short -rs --durations=6 tests/joined/test_$f.py 2>&1 | tail -40 | cut -c1-200; done
echo "the code as it was"; . mine/old_code.sh
timeout 700 python mine/faults.py
