export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
export HYPOTHESIS_STORAGE_DIRECTORY=$PWD/../hyp
F="src/populace_dynamics/baselines/labelled_run.py tests/baselines/test_labelled_run.py"
black --diff -q -l 79 $F; black --check -l 79 $F; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $F; echo "ruff $?"
T=tests/baselines/test_labelled_run.py
for c in plant p756 p769; do cp -r "$PWD" ../$c; done
( cd ../plant; PYTHONPATH=$PWD/src TMPDIR=$(mktemp -d) timeout 1000 python mine/plant.py mine/cases.py > ../plant.txt 2>&1; echo "plant $?" >> ../plant.txt ) &
( cd ../p756; cp mine/p756/*.py src/populace_dynamics/baselines/; export PYTHONPATH=$PWD/src TMPDIR=$(mktemp -d)
  python -c "import populace_dynamics.baselines.base as b; print(b.__file__.split('/')[-5:], b.AGE_FOOTINGS)" > ../p756.txt
  timeout 500 python -m pytest -q --tb=short -rf -p no:cacheprovider $T 2>&1 | tail -12 >> ../p756.txt
  timeout 500 python mine/plant.py mine/cases756.py >> ../p756.txt 2>&1 ) &
( cd ../p769; cp -r mine/p769/. src/populace_dynamics/; export PYTHONPATH=$PWD/src TMPDIR=$(mktemp -d)
  grep -c "claiming: str" src/populace_dynamics/baselines/track_a.py > ../p769.txt
  timeout 500 python -m pytest -q --tb=short -rf -p no:cacheprovider $T 2>&1 | tail -12 >> ../p769.txt ) &
( mkdir ../t1; TMPDIR=$PWD/../t1 timeout 1000 python -m pytest -q --tb=short -rf -p no:cacheprovider $T --durations=4 > ../s1.txt 2>&1
  TMPDIR=$PWD/../t1 timeout 700 python -m pytest -q --tb=short -rfs -p no:cacheprovider tests/baselines tests/cola_track_a --deselect $T $(grep -lE "scenario_benefits|cola_age_profile" tests/*.py tests/estimates/*.py | grep -v birth_evidence | head -8) > ../s2.txt 2>&1; echo "exit $?" >> ../s2.txt ) &
wait
for n in 1 2; do echo "== suite $n"; tail -9 ../s$n.txt | cut -c1-220; done
echo "== with 756's baselines"; cut -c1-230 ../p756.txt
echo "== with 769's claiming"; cut -c1-230 ../p769.txt
cut -c1-230 ../plant.txt
