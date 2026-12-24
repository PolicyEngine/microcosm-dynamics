export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
set -u
T=tests/open_population/test_entrant_histories.py
M=src/populace_dynamics/open_population/entrant_histories.py
Q="python -m pytest -q -p no:cacheprovider"
python -c "import sys, numpy, pandas; print(sys.version.split()[0], numpy.__version__, pandas.__version__)"
echo "== before the code"
mv $M mine/kept.py; $Q $T 2>&1 | tail -4; mv mine/kept.py $M
echo "== the new tests"
$Q --tb=short --durations=6 $T 2>&1 | tail -c 7000
echo "== format"
black --version; black --check -l 79 $M $T
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T && ruff check $M $T
echo "== the faults"
python mine/faults.py
echo "== other seeds"
python mine/more_seeds.py 2>&1 | tail -30
echo "== the tests of the modules that it calls"
$Q tests/test_entrant_domains.py tests/test_entrant_schedule.py tests/test_track_b_insured_status.py tests/open_population/test_gates.py 2>&1 | tail -4
