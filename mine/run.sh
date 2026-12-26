export PYTHONPATH=$PWD/src:$PWD
S=scripts/compare_tax_on_benefits_releases.py
T="tests/test_tax_on_benefits_releases.py tests/test_tax_on_benefits_releases_oracle.py"
black -q --diff -l 79 $S $T | head -80
black -q --check -l 79 $S $T && echo "black clean"
ruff check --select E,W,F,I,B,UP --ignore E501 $S $T | tail -30
ruff check $S $T | tail -5
for t in $T tests/test_tax_on_benefits_oracle.py tests/test_section86_oracle.py; do echo "== $t"; python -m pytest -q -p no:cacheprovider --tb=short $t 2>&1 | tail -60 | cut -c1-180; done
mkdir -p new; cp $S new/script.py
cp old/$S $S
echo "== today's tests on the script as it was"
python -m pytest -q -p no:cacheprovider --tb=line tests/test_tax_on_benefits_releases.py 2>&1 | grep -E "^FAILED|passed|failed" | cut -c1-170
cp new/script.py $S
python mine/faults.py
