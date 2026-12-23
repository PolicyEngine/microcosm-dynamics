# The register file's planted faults and twenty other seeds, each with a temporary folder of its own.
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 TMPDIR=$(mktemp -d) PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1
mkdir -p w/in w/out w/trials
ln -s "$PWD/src" w/in/src; ln -s "$PWD/data" w/in/data
cp tests/group_breakdowns/test_compared_tables.py tests/group_breakdowns/test_source_groups.py w/out/
cp mine/mutants.py mine/hand.py w/trials/
cd w/in
python ../trials/mutants.py 200 hand ct
python ../trials/mutants.py 250 seeds ct 20
python ../trials/mutants.py 500 seeds sg 20
cd ../..
for f in $(find w -name 'results-*.txt'); do echo "== $(basename $f): $(wc -l < $f) lines"; cut -c1-200 $f; done
