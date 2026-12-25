export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
P="src/populace_dynamics/open_population/gate_scoring.py tests/open_population/test_gate_scoring.py"
echo "## Black and Ruff"
black --check --diff -l 79 $P 2>&1 | head -80
ruff check --select E,W,F,I,B,UP --ignore E501 $P 2>&1 | tail -30
python mine/check.py
echo
echo "## the two modules that it uses"
python -m pytest -q -p no:cacheprovider tests/open_population/test_acs_reader.py tests/open_population/test_conventions.py 2>&1 | tail -4
