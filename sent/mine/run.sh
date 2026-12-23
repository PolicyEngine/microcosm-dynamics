# Both files as they stand, ten seeds, the changes to the modules one at a time, each with a temporary folder of its own, and inputs made for the changes that make no difference to a test.
export OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 TMPDIR=$(mktemp -d) PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1
sha256sum tests/group_breakdowns/test_*.py
black --check --diff tests/group_breakdowns 2>&1 | cut -c1-200 | head -80
ruff check tests/group_breakdowns 2>&1 | cut -c1-200 | head -40
python -m pytest -q -p no:cacheprovider --tb=short --durations=3 tests/group_breakdowns/test_compared_tables.py tests/group_breakdowns/test_source_groups.py | cut -c1-240 | tail -60
mkdir -p w/in w/out w/trials
ln -s "$PWD/src" w/in/src; ln -s "$PWD/data" w/in/data
cp tests/group_breakdowns/test_compared_tables.py tests/group_breakdowns/test_source_groups.py w/out/
cp mine/mutants.py mine/missed.py mine/probe.py w/trials/
cd w/in
try() {
  python ../trials/mutants.py "$@"
  sort -n ../trials/results-$2-$3.txt | cut -c1-250
}
try 60 missed ct
try 200 missed sg
try 60 seeds ct 21 30
try 200 seeds sg 21 30
timeout 60 python -W ignore ../trials/probe.py ct 2>&1 | cut -c1-260 | tail -150
timeout 200 python -W ignore ../trials/probe.py sg 2>&1 | cut -c1-260 | tail -250
try 60 narrow sg
try 240 rest sg 55
