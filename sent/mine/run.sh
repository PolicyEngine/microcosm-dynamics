# Both new test files as they stand, then the planted faults of each.
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 TMPDIR=$(mktemp -d) PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1
mkdir -p w/in w/out w/trials
ln -s "$PWD/src" w/in/src; ln -s "$PWD/data" w/in/data
cp tests/group_breakdowns/test_compared_tables.py tests/group_breakdowns/test_source_groups.py w/out/
cp mine/mutants.py mine/hand.py w/trials/
cd w/in
python -m pytest -q -p no:cacheprovider -p no:warnings --tb=line ../out | tail -n 15 | cut -c1-240
python ../trials/mutants.py 400 hand ct
python ../trials/mutants.py 480 hand sg
python ../trials/mutants.py 60 seeds ct 10
python ../trials/mutants.py 90 seeds sg 10
cd ../..
for f in $(find w -name 'results-*.txt'); do echo "== $(basename $f): $(wc -l < $f) lines"; cut -c1-200 $f; done
black -l 79 --check tests/group_breakdowns/test_compared_tables.py tests/group_breakdowns/test_source_groups.py
ruff check tests/group_breakdowns/test_compared_tables.py tests/group_breakdowns/test_source_groups.py
