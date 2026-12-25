export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
code=0
F="src/populace_dynamics/award_share_score.py tests/test_award_share_score.py"
echo "== format"; black --check -l 79 $F || { code=1; black --diff -q -l 79 $F; }
ruff check --select E,W,F,I,B,UP --ignore E501 $F || code=1
echo "== new tests on the new module"; python -m pytest -q -p no:cacheprovider --tb=short tests/test_award_share_score.py || code=1
echo "== new tests on the old module (one has to fail)"
cp src/populace_dynamics/award_share_score.py /tmp/new_module.py
cp mine/old/award_share_score.py src/populace_dynamics/award_share_score.py
python -m pytest -q -p no:cacheprovider --tb=short -rfE tests/test_award_share_score.py | tail -25
cp /tmp/new_module.py src/populace_dynamics/award_share_score.py
echo "== the fault"; python mine/plant.py mine/faults.py || code=1
echo "== the called modules"; python -m pytest -q -p no:cacheprovider --tb=short tests/test_claiming.py tests/baselines/test_asfr_and_claim_tables.py tests/test_m6_engine_steps.py tests/test_m6_claiming_successor.py || code=1
echo "== all done, code $code"; exit $code
