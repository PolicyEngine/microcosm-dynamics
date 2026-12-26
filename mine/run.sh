export PYTHONPATH=src:.:mine/standin
T=tests/joined/test_pay_start_2024.py
M=src/populace_dynamics/joined/pay_start_2024.py
sha256sum $M scripts/fit_pay_law_2024.py $T > before.txt
echo "== a later group in the roster: OLD fails, NEW passes"
for v in OLD NEW; do python mine/later_group.py $v 2>&1 | tail -2 | cut -c1-160; done
echo "== planted faults"; python mine/faults.py 2>&1 | cut -c1-170
sha256sum -c before.txt
echo "== all tests"; python -m pytest -q -p no:cacheprovider -p no:xdist -p no:warnings --tb=short $T 2>&1 | tail -4
