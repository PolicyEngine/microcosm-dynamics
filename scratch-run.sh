export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
new=tests/open_population/test_birth_gate_cells.py
code=src/populace_dynamics/open_population/birth_gate_cells.py
bad=0
note() { echo "--- $1: exit $2"; [ "$2" -eq 0 ] || bad=1; }
few() { timeout $1 python -m pytest -q -p no:cacheprovider --tb=short "${@:3}" > /tmp/$2.txt 2>&1; note $2 $?; grep -E '^(FAILED|ERROR)' /tmp/$2.txt | cut -c1-200 | head -20; tail -3 /tmp/$2.txt | cut -c1-300; }
python --version; python -c "import numpy, pandas; print(numpy.__version__, pandas.__version__)"
black --check -l 79 $code $new; note black $?
ruff check --select E,W,F,I,B,UP --ignore E501 $code $new; note ruff $?
ruff check $code $new; note "ruff, the project's settings" $?
few 120 new $new
few 240 own mine/test_second_check.py
timeout 300 python mine/faults.py; note faults $?
few 240 used tests/open_population/test_gates.py tests/open_population/test_harness.py tests/open_population/test_events.py tests/open_population/test_births.py tests/open_population/test_conventions.py tests/open_population/test_newborn.py tests/open_population/test_alignment.py tests/test_m6_engine_steps.py tests/test_m6_stock_flow.py
few 200 scans tests/test_barred_imports.py tests/test_anchor_provenance_erratum.py tests/test_registry_compatibility.py tests/test_gate2b_registry_compatibility.py tests/baselines/test_isolation.py tests/ss/test_statutory_aime.py
exit $bad
