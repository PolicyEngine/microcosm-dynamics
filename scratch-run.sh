export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
M=src/populace_dynamics/award_share_score.py
T=tests/test_award_share_score.py
sha256sum $M $T
echo "--- black"; black --version; black --check -l 79 $M $T || black --diff -q -l 79 $M $T
echo "--- ruff"; ruff check --select E,W,F,I,B,UP --ignore E501 $M $T
echo "--- the piece's tests"; python -m pytest -q -p no:cacheprovider --durations=5 $T 2>&1 | tail -40
echo "--- the tests of the modules it calls"
(cd tests && python -m pytest -q -p no:cacheprovider test_claiming.py -k "not heldout" 2>&1 | tail -8
python -m pytest -q -p no:cacheprovider test_ssa_claim_ages_2026.py test_m6_engine_steps.py baselines/test_asfr_and_claim_tables.py baselines/test_isolation.py 2>&1 | tail -12)
echo "--- faults"; python mine/faults.py
