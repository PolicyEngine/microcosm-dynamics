export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
NEW="src/populace_dynamics/income_resources/ssi/account_values.py src/populace_dynamics/income_resources/ssi/person_status.py tests/income_resources/test_ssi_account_values.py tests/income_resources/test_ssi_person_status.py"
code=0
python --version; python -c "import numpy, pandas, pytest; print(numpy.__version__, pandas.__version__, pytest.__version__)"
echo "--- black and ruff"
black --check -l 79 $NEW mine/test_second_check.py 2>&1 || code=1
ruff check --select E,W,F,I,B,UP --ignore E501 $NEW || code=1
echo "--- the new tests"
python -m pytest -q tests/income_resources/test_ssi_account_values.py tests/income_resources/test_ssi_person_status.py 2>&1 | tail -15; [ ${PIPESTATUS[0]} = 0 ] || code=1
echo "--- the second check's own tests"
cp mine/test_second_check.py tests/income_resources/
python -m pytest -q tests/income_resources/test_second_check.py 2>&1 | tail -15; [ ${PIPESTATUS[0]} = 0 ] || code=1
rm tests/income_resources/test_second_check.py
echo "--- the second check's faults, with the tests as they were"
python mine/faults.py mine/before; echo "(misses here are findings)"
echo "--- the same faults, with the tests as they are"
python mine/faults.py tests/income_resources || code=1
echo "--- the builder's faults, with the tests as they are"
python mine/builder_faults.py | grep -v '^     ' ; [ ${PIPESTATUS[0]} = 0 ] || code=1
echo "--- the tests of the modules that they call"
python -m pytest -q tests/income_resources/test_retirement_resources.py tests/income_resources/test_retirement_rule_composition.py tests/income_resources/test_ssi_runner_unit.py tests/income_resources/test_ssi_contract.py tests/income_resources/test_ssi_inventory.py 2>&1 | tail -8; [ ${PIPESTATUS[0]} = 0 ] || code=1
echo "code $code"; exit $code
