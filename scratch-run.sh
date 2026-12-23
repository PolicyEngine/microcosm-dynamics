# Every small change to one module, one at a time: does the new test file notice?
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 TMPDIR=$(mktemp -d) PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1
mkdir -p w/in w/out w/trials
ln -s "$PWD/src" w/in/src; ln -s "$PWD/data" w/in/data
cp tests/group_breakdowns/test_compared_tables.py tests/group_breakdowns/test_source_groups.py w/out/
cp mine/mutants.py mine/hand.py w/trials/
cd w/in
python ../trials/mutants.py 3000 auto sg
cd ../..
f=w/trials/results-auto-sg.txt
echo "caught $(grep -c '=> caught' $f), imports that fail $(grep -c '=> import' $f), of $(wc -l < $f)"
grep -v -e '=> caught' -e '=> import' $f | cut -c1-240
