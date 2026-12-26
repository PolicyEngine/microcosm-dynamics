export PYTHONPATH=$PWD/mine:$PWD/src:$PWD
T=tests/fra68_track/test_payable_under_either_law.py
cp mine/made_up_runner.py tests/fra68_track/test_runner.py
black -q --check -l 79 $T; echo "black $?"
ruff check -q --select E,W,F,I,B,UP --ignore E501 $T | tail -20; echo "ruff ${PIPESTATUS[0]}"
python -m pytest -q -p standin -p no:cacheprovider $T 2>&1 | tail -30
