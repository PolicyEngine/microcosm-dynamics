export PYTHONPATH=$PWD/mine:$PWD/src:$PWD
T=tests/fra68_track/test_payable_under_either_law.py
cp mine/made_up_runner.py tests/fra68_track/test_runner.py
cp old/$T tests/fra68_track/test_before.py
black -q --check -l 79 $T; echo "black $?"; black -q --diff -l 79 $T | head -40
ruff check -q --select E,W,F,I,B,UP --ignore E501 $T | tail -20; echo "ruff ${PIPESTATUS[0]}"
python -c "import standin, populace_dynamics.fra68_track.runner; print('placeholders:', len(standin.MADE), *standin.MADE)" 2>&1 | tail -5
echo "--- new"; python -m pytest -q -p standin -p no:cacheprovider $T 2>&1 | tail -60
echo "--- old"; python -m pytest -q -p standin -p no:cacheprovider tests/fra68_track/test_before.py 2>&1 | tail -15
python mine/faults.py 2>&1 | cut -c1-900
