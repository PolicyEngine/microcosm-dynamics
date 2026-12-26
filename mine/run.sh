export PYTHONPATH=$PWD/src:$PWD
P="python -m pytest -q -p no:cacheprovider -p no:warnings"
F="src/populace_dynamics/open_population/living_marriages.py tests/open_population/test_living_marriages.py src/populace_dynamics/joined/yearly_table.py src/populace_dynamics/open_population/marital_merge.py tests/joined/test_yearly_table.py tests/open_population/test_marital_merge.py"
python -m black -q --diff -l 79 $F | head -30; python -m black --check -l 79 $F 2>&1 | tail -3
python -m ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -5
python -c "import pandas,numpy;print(pandas.__version__,numpy.__version__)"
echo "--- more cases by hand"; python mine/hand.py 2>&1 | tail -20 | cut -c1-260
echo "--- the piece's tests"; $P --tb=short -rf tests/open_population/test_living_marriages.py 2>&1 | tail -15 | cut -c1-240
echo "--- planted faults"; timeout 900 python mine/faults.py 2>&1 | tail -20 | cut -c1-260
git status --short 2>/dev/null | head -5
