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
F="src/populace_dynamics/insured_awards.py tests/test_insured_awards.py"
T="python -m pytest -q -p no:cacheprovider -p no:warnings"
bad=0
echo "== 1 all tests of the piece"
$T --tb=short --durations=4 tests/test_insured_awards.py > mine/a.txt 2>&1 || bad=1
grep -vE '^\.+ *\[' mine/a.txt | cut -c1-200 | tail -40
echo "== 2 Black and Ruff"
python -m black -q --diff -l 79 $F | head -60
python -m black -q --check -l 79 $F || { echo "Black: no"; bad=1; }
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -20 || bad=1
echo "== 3 the new tests on the module before the last repair"
cp src/populace_dynamics/insured_awards.py mine/now.txt
python mine/before.py
$T --tb=line tests/test_insured_awards.py -k "did_not_write" > mine/b.txt 2>&1 && { echo "nothing failed"; bad=1; }
grep -E "^FAILED|^E  |passed|failed" mine/b.txt | cut -c1-200 | tail -20
cp mine/now.txt src/populace_dynamics/insured_awards.py
echo "== 4 planted faults"
python mine/faults.py || bad=1
cmp mine/now.txt src/populace_dynamics/insured_awards.py && echo "module is back as it was"
echo "== 5 tests of the steps beside it"
$T --tb=line tests/test_di_entitlement_domains.py tests/test_entrant_domains.py tests/test_m6_engine_di_entitlement.py tests/test_claiming_by_month.py tests/test_old_claiming_step.py tests/test_claim_months.py tests/test_claim_response.py tests/test_claim_table_tests.py tests/baselines/test_claiming_rule.py tests/baselines/test_track_a_inputs.py > mine/c.txt 2>&1 || echo "some failed"
grep -E "^FAILED|passed|failed" mine/c.txt | cut -c1-200 | tail -12
exit $bad
