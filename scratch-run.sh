export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
M=src/populace_dynamics/award_share_score.py
T=tests/test_award_share_score.py
sha256sum $M $T
git status --short | head -20
echo "--- black"; black --check -l 79 $M $T || black --diff -q -l 79 $M $T
echo "--- ruff"; ruff check --select E,W,F,I,B,UP --ignore E501 $M $T; echo "ruff $?"
echo "--- the piece's tests"; python -m pytest -q -p no:cacheprovider $T 2>&1 | tail -30
echo "--- the second check's own tests"; python -m pytest -q -p no:cacheprovider mine/test_second_look.py 2>&1 | tail -30
echo "--- faults in the sum check"; timeout 240 python mine/sum_faults.py; echo "faults $?"
echo "--- the tests of the modules it calls"
(cd tests && timeout 240 python -m pytest -q -rs -p no:cacheprovider test_claiming.py -k "not heldout" 2>&1 | tail -8
timeout 240 python -m pytest -q -rs -p no:cacheprovider test_ssa_claim_ages_2026.py test_m6_engine_steps.py baselines/test_asfr_and_claim_tables.py baselines/test_isolation.py 2>&1 | tail -12)
echo "--- the second check's faults"; timeout 200 python mine/second_faults.py
echo "--- the brief's faults"; timeout 200 python mine/faults.py | grep -E "^(clean|fault)"
sha256sum $M $T
echo "end"
