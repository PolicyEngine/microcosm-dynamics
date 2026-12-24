T="tests/from_2024"; S="src/populace_dynamics/from_2024"; bad=0
note() { echo "$1 exit $2"; [ "$2" = 0 ] || bad=1; }
echo "--- versions"; python --version; python -c "import numpy, pandas; print(numpy.__version__, pandas.__version__)"
echo "--- lint"
black --quiet --line-length 79 --check $S $T; note black $?
ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' $S $T; note ruff $?
echo "--- hashes"; sha256sum $S/*.py $T/*.py
echo "--- tests"; python -m pytest $T -q -p no:cacheprovider --tb=short; note pytest $?
echo "--- first fail"; timeout 200 python mine/first_fail.py; note "first fail" $?
echo "--- example"; python mine/example.py; note example $?
echo "--- probe"; timeout 240 python mine/probe.py only every_cell last_ages alone rows_and_numbers in_the_gate the_object other_specs stationary; note probe $?
echo "--- faults"; timeout 660 python mine/faults.py; note faults $?
echo "--- a second test_deaths.py elsewhere"
mkdir -p tests/elsewhere; printf 'def test_other():\n    pass\n' > tests/elsewhere/test_deaths.py
python -m pytest tests -q -p no:cacheprovider --collect-only 2>&1 | grep -v "::" | tail -6
printf '"""Tests of the projection from 2024."""\n' > $T/__init__.py
python -m pytest tests -q -p no:cacheprovider 2>&1 | tail -2
rm $T/__init__.py
echo "--- hashes after"; sha256sum $S/*.py $T/*.py
exit $bad
