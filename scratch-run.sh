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
CH="src/populace_dynamics/aligned_run.py src/populace_dynamics/baselines/base.py src/populace_dynamics/baselines/common2026.py src/populace_dynamics/income_resources/ssi/records.py src/populace_dynamics/income_resources/ssi/year_overrides.py src/populace_dynamics/open_population/alignment.py src/populace_dynamics/open_population/exits.py src/populace_dynamics/open_population/harness.py src/populace_dynamics/open_population/live_fertility.py"
TCH="tests/baselines/test_age_footing.py tests/baselines/test_baseline_invariants.py tests/income_resources/test_ssi_year_overrides.py tests/open_population/test_live_fertility.py tests/open_population/test_later_generations.py tests/open_population/test_marital_merge.py tests/open_population/test_stream_injection.py tests/test_aligned_run.py tests/test_axiom_benefit_bridge.py"
MORE="tests/open_population/test_newborn.py tests/open_population/test_gates.py tests/open_population/test_harness.py tests/open_population/test_arrivals.py tests/open_population/test_relational.py"
echo "--- style"
black -q --diff -l 79 $CH $TCH | grep -E '^[-+@]' | head -40
black -q --check -l 79 $CH $TCH && echo "black clean"
ruff check --select E,W,F,I,B,UP --ignore E501 $CH $TCH | tail -20
echo "--- the changed test files and their neighbors"
one() { python -m pytest -q -p no:cacheprovider --tb=line "$1" > "logs/$(echo $1 | tr / _).txt" 2>&1; echo "$1: $(tail -1 "logs/$(echo $1 | tr / _).txt")"; }
mkdir -p logs; export -f one
echo $TCH $MORE | tr ' ' '\n' | timeout 500 xargs -P 4 -I{} bash -c 'one {}'
grep -hE '^(FAILED|ERROR)' logs/*.txt | cut -c1-200 | head -30
echo "--- the old code and its own tests"
python mine/faults.py old tests/test_m6_engine_rank_refresh.py tests/open_population/test_stream_injection.py tests/baselines/test_invented_smoke.py tests/baselines/test_track_a_inputs.py tests/income_resources/test_pension_cola.py
python -m pytest -q -p no:cacheprovider --tb=short tests/test_m6_engine_rank_refresh.py 2>&1 | grep -E "Error|No such" | cut -c1-200 | tail -5
echo "--- merging on a trailing NUL"
python - <<'P'
import numpy as np, pandas as pd
print("pandas", pd.__version__, "numpy", np.__version__)
for kind in (object, "str"):
    left = pd.DataFrame({"k": pd.Series(["x", "x\0"], dtype=kind), "a": [1, 2]})
    right = pd.DataFrame({"k": pd.Series(["x", "x\0"], dtype=kind), "b": [3, 4]})
    print(kind, len(left.merge(right, on="k", how="outer")), "rows, 2 are right")
P
echo "--- faults"
timeout 420 python mine/faults.py
