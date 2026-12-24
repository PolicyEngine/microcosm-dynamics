export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
new=tests/open_population/test_birth_gate_cells.py
code=src/populace_dynamics/open_population/birth_gate_cells.py
bad=0
note() { echo "--- $1: exit $2"; [ "$2" -eq 0 ] || bad=1; }
python --version; python -c "import numpy, pandas; print(numpy.__version__, pandas.__version__)"
mv $code /tmp/kept.py
timeout 200 python -m pytest -q -p no:cacheprovider --tb=line $new 2>&1 | tail -4
echo "--- without the module (should fail)"
mv /tmp/kept.py $code
black --check -l 79 $code $new; note black $?
ruff check --select E,W,F,I,B,UP --ignore E501 $code $new; note ruff $?
ruff check $code $new; note "ruff, the project's settings" $?
timeout 300 python -m pytest -q -p no:cacheprovider --durations=3 $new > /tmp/new.txt 2>&1; note "new tests" $?; tail -40 /tmp/new.txt
timeout 420 python mine/faults.py; note faults $?
timeout 420 python -m pytest -q -p no:cacheprovider --tb=short tests/open_population/test_gates.py tests/open_population/test_harness.py tests/open_population/test_events.py tests/open_population/test_births.py tests/open_population/test_conventions.py tests/open_population/test_newborn.py tests/test_m6_engine_steps.py tests/test_m6_stock_flow.py > /tmp/near.txt 2>&1; note "tests of the modules used" $?; tail -8 /tmp/near.txt
exit $bad
