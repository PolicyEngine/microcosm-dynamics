rm src/populace_dynamics/joined/abroad_paid.py tests/joined/test_abroad_paid.py
grep -rl abroad_paid src tests scripts docs 2>/dev/null | head
for f in price_group payments lives_book; do
  echo "== $f"; timeout 420 python -m pytest -q -p no:cacheprovider --tb=short tests/joined/test_$f.py > o.txt 2>&1
  grep -E "^(FAILED|ERROR|E  )" o.txt | cut -c1-200 | head -14; tail -1 o.txt
done
ls scripts | head -20
