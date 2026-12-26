F="src/populace_dynamics/open_population/own_children.py src/populace_dynamics/open_population/entrant_histories.py tests/open_population/test_own_children.py tests/open_population/test_entrant_histories.py"
nproc
for t in own_children entrant_histories; do
  echo "== $t"; python -B -m pytest -q -p no:cacheprovider --tb=short tests/open_population/test_$t.py --durations=3 2>&1 | tail -25
done
echo "== the changed tests on the module as last reviewed"
for t in own_children entrant_histories; do
  p=src/populace_dynamics/open_population/$t.py; cp $p mine/keep.py; cp old/$p $p
  python -B -m pytest -q -p no:cacheprovider -p no:warnings --tb=no -rf tests/open_population/test_$t.py 2>&1 | grep -E "^FAILED|passed|failed" | sed -E 's/\[.*//; s/ - .*//' | sort | uniq -c | tail -25
  cp mine/keep.py $p
done
rm mine/keep.py
echo "== style"; python -m black -q --check -l 79 $F && echo black ok
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -8
echo "== cases"; python -B mine/my_cases.py 2>&1 | tail -30
echo "== faults"; python -B mine/faults.py 2>&1 | tail -70
