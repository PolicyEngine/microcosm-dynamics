export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
set -u
T=tests/test_older_earnings.py
M=src/populace_dynamics/older_earnings.py
python -V; python -c "import numpy, pandas, scipy, sklearn; print(numpy.__version__, pandas.__version__, scipy.__version__, sklearn.__version__)"
echo "--- the new tests"
python -m pytest -q --tb=short --durations=4 -p no:cacheprovider $T 2>&1 | tail -30
echo "--- the second checker's own tests"
python -m pytest -q --tb=short -p no:cacheprovider mine/test_check.py 2>&1 | tail -30
echo "--- the new tests on the module before its repair"
cp $M /tmp/kept.py; cp mine/before_module.py $M; python -m pytest -q --tb=no -rf -p no:cacheprovider $T 2>&1 | tail -8; cp /tmp/kept.py $M
echo "--- the tests of the modules that it calls"
python -m pytest -q --tb=line -p no:cacheprovider tests/test_m6_engine_forward_earnings.py tests/test_m6_engine_correlated_refresh.py tests/test_m6_engine_rank_refresh.py tests/test_m6_earnings_domain.py tests/test_m6_engine_steps.py tests/test_m6_engine_loop.py tests/test_m6_engine_assembly.py 2>&1 | tail -6
echo "--- format"
black --check --diff -l 79 $M $T; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T; echo "ruff $?"
echo "--- five faults"
timeout 240 python mine/five_faults.py; echo "five $?"
echo "--- the first sixteen faults again"
timeout 400 python mine/first_faults.py | grep -v '^       '; echo "first $?"
echo "--- tests that read every source file"
timeout 240 python -m pytest -q --tb=line -p no:cacheprovider tests/test_track_b_exposure_inventory.py tests/test_anchor_provenance_erratum.py -k "agree or rebuilt or committed or old_label" 2>&1 | tail -8
