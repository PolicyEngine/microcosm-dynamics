export PYTHONPATH=src:.:mine/standin
T=tests/joined/test_pay_start_2024.py
F="src/populace_dynamics/joined/pay_start_2024.py scripts/fit_pay_law_2024.py $T"
sha256sum $F; sha256sum $F > before.txt
python -m black -q --check -l 79 $F; echo "black $?"
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F > ruff.txt; echo "ruff $?"; tail -12 ruff.txt
echo "== planted faults"; python mine/faults.py 2>&1 | cut -c1-170
sha256sum -c before.txt
echo "== whole runs against a separate book"; python mine/oracle.py 5000 60 2>&1 | tail -2 | cut -c1-300
echo "== all tests"; python -m pytest -q -p no:cacheprovider -p no:xdist -p no:warnings --tb=short -rs $T 2>&1 | tail -30
