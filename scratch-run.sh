export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
M=src/populace_dynamics/open_population/gate_scoring.py
T=tests/open_population/test_gate_scoring.py
python -m black --check -l 79 $M $T; echo "black $?"
python -m ruff check --select E,W,F,I,B,UP --ignore E501 $M $T; echo "ruff $?"
python -m pytest -q -p no:cacheprovider --tb=short --durations=4 $T; echo "own tests $?"
DRAWS=400 python -m pytest -q -s -p no:cacheprovider --tb=short mine/test_from_brief.py; echo "tests written from the brief $?"
python -m pytest -q -p no:cacheprovider --tb=short tests/open_population/test_acs_reader.py tests/open_population/test_conventions.py | tail -3; echo "tests of the modules called ${PIPESTATUS[0]}"
python -m pytest -q -p no:cacheprovider --tb=short tests/open_population/test_gates.py -k "closure or alignment" | tail -3; echo "import closure of the gates ${PIPESTATUS[0]}"
cp $M mine/repaired.py; cp mine/builder_module.py $M
echo "--- the new tests on the first version of the module"
python -m pytest -q -p no:cacheprovider --tb=no $T -k "cannot_read or only_a_plan" | tail -7
echo "--- my faults on the first version and its own tests"
timeout 420 python mine/my_faults.py $M mine/test_builder.py; echo "before $?"
cp mine/repaired.py $M
echo "--- my faults on the repaired version"
timeout 300 python mine/my_faults.py $M $T -x; echo "after $?"
cmp $M mine/repaired.py && echo "the module is back"
timeout 400 python mine/named_faults.py; echo "the brief's five and the builder's fifteen $?"
git status --short | head
