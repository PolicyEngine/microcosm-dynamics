export PYTHONPATH=$PWD/mine:$PWD/src:$PWD
T=tests/fra68_track/test_payable_under_either_law.py
cp mine/made_up_runner.py tests/fra68_track/test_runner.py
cp old/$T tests/fra68_track/test_before.py
black -q --check -l 79 $T; echo "black $?"; black -q --diff -l 79 $T | head -40
ruff check -q --select E,W,F,I,B,UP --ignore E501 $T | tail -20; echo "ruff ${PIPESTATUS[0]}"
echo "--- probe"; python -c "import standin, runpy; runpy.run_path('mine/probe.py')" 2>&1 | tail -40
echo "--- new"; python -m pytest -q -p standin -p no:cacheprovider $T 2>&1 | tail -30
echo "--- new test with the earlier amount"; sed 's/863\.6), (2029/860.5), (2029/' $T > tests/fra68_track/test_earlier_amount.py
python -m pytest -q -p standin -p no:cacheprovider tests/fra68_track/test_earlier_amount.py 2>&1 | grep -E "^E  |FAILED|passed" | head -8; rm tests/fra68_track/test_earlier_amount.py
python mine/faults.py 2>&1 | cut -c1-600
