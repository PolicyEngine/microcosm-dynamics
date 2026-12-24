T="tests/from_2024"; S="src/populace_dynamics/from_2024"; bad=0
say() { echo "$1: exit $2, $SECONDS s"; [ "$2" = "${3:-0}" ] || { echo "NOT AS WANTED: $1"; bad=1; }; }
cp -r mine/data/external/fr_2026_21796 data/external/
python -c "import sys, numpy, pandas, pytest; print(sys.version.split()[0], numpy.__version__, pandas.__version__, pytest.__version__)"
echo "--- hashes"; sha256sum $S/*.py $T/*.py data/external/fr_2026_21796/*
echo "--- lint"
black --line-length 79 --check $S $T; say black $?
ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 --config 'lint.isort.known-first-party=["populace_dynamics"]' $S $T; say ruff $?
awk 'length > 79 {print FILENAME":"FNR": "$0}' $S/*.py $T/*.py
echo "--- the tests"; timeout 400 python -W error::FutureWarning -m pytest $T -q -p no:cacheprovider --tb=short -rs; say tests $?
echo "--- the same tests on the pieces as they came"
mkdir -p old && cp -r src tests old/ && ln -s $PWD/data old/data && cp mine/before/*.py old/$S/
(cd old && PYTHONPATH=$PWD/src timeout 300 python -m pytest $T/test_from_2024_{runner,start_invented,widowing,yearly_tables}.py -q -p no:cacheprovider --tb=no -rfE | grep "^FAILED\|passed" | cut -c1-140); echo "$SECONDS s"
echo "--- the worked example, by cell"; timeout 60 python mine/cells.py > cells.txt; r=$?; grep -A200 "no cell differs\|: .*, not " cells.txt; say cells $r
echo "--- 100,000 households"; timeout 400 python mine/big.py 100000 1 > big.txt; r=$?; sed '/^What the run leaves out/,/^The lines with/d' big.txt; say big $r
echo "--- 20,000 households with more events"; timeout 200 python mine/big.py 20000 2 mixed > mixed.txt; r=$?; sed '/^What the run leaves out/,/^The lines with/d' mixed.txt | grep -v " 0          0.00"; say mixed $r
echo "--- faults"
timeout 600 python mine/faults.py 560 seams runner; say "faults, seams and runner" $?
timeout $((1170 - SECONDS)) python mine/faults.py $((1140 - SECONDS)) widowing payments; say "faults, widowing and payments" $?
exit $bad
