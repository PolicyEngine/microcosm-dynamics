export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
code=0
M=src/populace_dynamics/harness/career_change_score.py
T=tests/harness/test_career_change_score.py
echo "== format"; black --check -l 79 $M $T || { code=1; black --diff -q -l 79 $M $T; }
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T || code=1
echo "== new tests on the new module"; python -m pytest -q -p no:cacheprovider --tb=short $T || code=1
echo "== the cases on the new module"; python mine/old_numbers.py; python mine/ties.py || code=1
echo "== new tests on the old module"
cp $M /tmp/new_module.py; cp mine/old/career_change_score.py $M
python mine/old_numbers.py
python -m pytest -q -p no:cacheprovider --tb=line -rfE $T | grep -v '^\.\|^$' | cut -c1-220
cp /tmp/new_module.py $M
echo "== faults"; python mine/plant.py mine/faults.py || code=1
echo "== the called modules"; python -m pytest -q -p no:cacheprovider --tb=short tests/harness/test_epuf_cells.py tests/harness/test_moments.py || code=1
echo "== all done, code $code"; exit $code
