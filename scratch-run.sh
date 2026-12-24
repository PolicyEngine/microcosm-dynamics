export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
F="src/populace_dynamics/trust_fund_feed.py tests/test_trust_fund_feed.py"
python --version; black --version | head -1; ruff --version
echo "== the tests before the code"
mv src/populace_dynamics/trust_fund_feed.py mine/aside.txt
python -m pytest tests/test_trust_fund_feed.py -q -p no:cacheprovider 2>&1 | tail -4
mv mine/aside.txt src/populace_dynamics/trust_fund_feed.py
echo "== format"
black --check -l 79 $F; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $F; echo "ruff $?"
echo "== the new tests"
python -m pytest tests/test_trust_fund_feed.py -q -rf --tb=short --durations=3 -p no:cacheprovider 2>&1 | tail -40
echo "== the second check's own tests"
python -m pytest mine/test_check_feed.py -q -rf --tb=short --durations=3 -p no:cacheprovider 2>&1 | tail -40
echo "== the tests of the called modules"
python -m pytest tests/test_trust_fund_accounts.py tests/test_trust_fund_summary.py tests/test_covered_payroll.py -q -rf --tb=short -p no:cacheprovider 2>&1 | tail -8
echo "== the faults"
timeout 840 python mine/plant_all.py; echo "plant $?"
