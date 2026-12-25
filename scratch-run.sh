export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
M=src/populace_dynamics/income_resources/starting_wealth.py
T=tests/income_resources/test_starting_wealth.py
python mine/texts.py
echo "== the old module with the new tests"
cp $M mine/new.py; cp mine/old.py $M
python -m pytest -q --tb=no -p no:cacheprovider -rfE $T 2>&1 | grep -E "^FAILED|^ERROR|passed|failed" | cut -c1-260 | tail -40
cp mine/new.py $M
echo "== the new module"
python -m pytest -q --tb=short -p no:cacheprovider -rfE $T 2>&1 | tail -40
echo "== faults"
python mine/faults.py
echo "== lint"
black --check -l 79 $M $T || black --diff -q -l 79 $M $T
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T
echo "== the tests of the readers"
timeout 600 python -m pytest -q --tb=no -p no:cacheprovider -rfE tests/data/test_employer_dc.py tests/data/test_family_income.py tests/income_resources/test_psid_income_items.py tests/income_resources/test_psid_income_items_metadata.py tests/income_resources/test_psid_income_wealth.py tests/income_resources/test_psid_income_wealth_metadata.py 2>&1 | tail -8
