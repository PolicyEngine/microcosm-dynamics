set -u
S=src/populace_dynamics/income_resources/ssi
T=tests/income_resources
echo "--- probe"; timeout 500 python mine/probe.py 2>&1 | tail -45
echo "--- new tests on the code as it is"
cat mine/extra_accounts.py >> $T/test_ssi_account_values.py
cat mine/extra_status.py >> $T/test_ssi_person_status.py
timeout 300 python -m pytest -q -p no:cacheprovider --tb=line $T/test_ssi_account_values.py $T/test_ssi_person_status.py 2>&1 | tail -12
