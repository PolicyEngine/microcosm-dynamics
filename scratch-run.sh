export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
F="src/populace_dynamics/open_population/immigration_gate_cells.py tests/open_population/test_immigration_gate_cells.py"
python --version; python -c "import numpy, pandas; print(numpy.__version__, pandas.__version__)"
echo "--- black and ruff"
black --check -l 79 $F; echo "black exit $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $F; echo "ruff exit $?"
echo "--- new tests"
python -m pytest -q -p no:cacheprovider --durations=6 tests/open_population/test_immigration_gate_cells.py 2>&1 | tail -40
echo "--- tests of the modules it calls"
python -m pytest -q -p no:cacheprovider tests/open_population/test_acs_reader.py tests/open_population/test_acs_bridge.py tests/open_population/test_conventions.py tests/test_entrant_domains.py 2>&1 | tail -8
echo "--- planted faults"
python mine/faults.py
echo "--- time at a survey's size"
python mine/timing.py
