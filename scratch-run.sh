export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
export HYPOTHESIS_STORAGE_DIRECTORY=$PWD/../hyp
F="src/populace_dynamics/aligned_run.py src/populace_dynamics/open_population/alignment.py tests/test_aligned_run.py tests/open_population/test_alignment.py tests/open_population/test_alignment_controls.py"
black --diff -q -l 79 $F; black --check -l 79 $F; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $F; echo "ruff $?"
cp -r "$PWD" ../copy
( cd ../copy; PYTHONPATH=$PWD/src TMPDIR=$(mktemp -d) timeout 1000 python mine/plant.py mine/cases.py > ../plant.txt 2>&1; echo "plant $?" >> ../plant.txt ) &
suite() { n=$1; shift; mkdir -p ../t$n; TMPDIR=$PWD/../t$n timeout 900 python -m pytest -q --tb=short -p no:cacheprovider --basetemp=../t$n/base "$@" > ../s$n.txt 2>&1; echo "suite $n exit $?" >> ../s$n.txt; }
suite 1 tests/test_aligned_run.py --durations=5 &
suite 2 tests/open_population &
wait
for n in 1 2; do echo "== suite $n"; grep -E "^(FAILED|ERROR)" ../s$n.txt | head -20; tail -9 ../s$n.txt; done
head -c 9000 ../plant.txt; echo; tail -2 ../plant.txt
