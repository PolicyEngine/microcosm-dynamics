# Everything on the code as it stands. PY 3.14.
export PYTHONPATH=src:.:mine/standin
T=tests/joined/test_pay_start_2024.py
M=src/populace_dynamics/joined/pay_start_2024.py
F="$M scripts/fit_pay_law_2024.py $T"
python -m black -q --diff -l 79 $F | head -30; python -m black -q --check -l 79 $F; echo "black $?"
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F > ruff.txt; echo "ruff $?"; tail -12 ruff.txt
run() { python -m pytest -q -p no:cacheprovider -p no:xdist -p no:warnings "$@"; }
echo "== all tests"; run --tb=short --durations=4 $T 2>&1 | tail -45
echo "== the added group: OLD fails, NEW passes"
for v in OLD NEW; do python mine/later_group.py $v 2>&1 | tail -3 | cut -c1-160; done
echo "== the first draft's module: what fails"
cp $M new.py; ls -l old/$M | wc -l
{ cat old/$M; printf '\nPAY_AFTER_RECOVERY = "pay_after_recovery_follows_last_pay"\ndef wages_of(years, index):\n    return years.map(lambda y: float(index.get(int(y), np.nan)))\n'; } > $M
run --tb=no $T 2>&1 | grep -E "^FAILED|passed|failed" | sed 's/^FAILED [^:]*:://' | cut -c1-90 | awk -F'[[]' '{n[$1]++} END {for (k in n) print n[k], k}' | sort -k2 | head -50
cp new.py $M
echo "== whole runs against a separate book"; python mine/oracle.py 1 90 2>&1 | tail -2 | cut -c1-300
echo "== odd inputs"; python mine/cases.py rules 2>&1 | tail -40; python mine/cases.py tables 2>&1 | tail -50
python mine/sweep.py > sweep.txt 2>&1; echo "sweep $?"; grep -c . sweep.txt; grep '!!' sweep.txt | head
echo "== planted faults"; python mine/faults.py 2>&1 | cut -c1-170
cmp new.py $M && echo "module as sent"
