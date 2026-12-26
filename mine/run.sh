M=src/populace_dynamics/joined/abroad_paid.py; T=tests/joined/test_abroad_paid.py
python -m black --check --diff -q -l 79 $M $T | head -60; echo "black ${PIPESTATUS[0]}"
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' --output-format concise $M $T | tail -15
one() { echo "$1: $(timeout $2 python -m pytest -q -p no:cacheprovider --tb=line $1 2>&1 | tail -4 | tr '\n' ' ')"; }
one $T 400
for f in run_calendar yearly_table payments lives_book; do one tests/joined/test_$f.py 200; done
one tests/joined/test_price_group.py 420
cp $M clean.txt
sed -i 's/^    _check_nothing_lost(payments, split)$/    pass/' $M; cmp -s $M clean.txt && echo "no fault planted"
python -m pytest -q -p no:cacheprovider --tb=no $T -k "last_check or lost_row" 2>&1 | tail -3
cp clean.txt $M
