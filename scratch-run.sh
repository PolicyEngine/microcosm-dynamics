export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
F="tests/known_answers"
echo "== format"
black --check -l 79 $F 2>&1 | tail -3; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $F | tail -20; echo "ruff $?"
echo "== the new tests, as they will run in the project"
python -m pytest $F -q --tb=short -p no:cacheprovider --junitxml=mine/out.xml > mine/said.txt 2>&1; echo "pytest $?"; tail -12 mine/said.txt | cut -c1-300
python mine/words.py mine/out.xml
echo "== faults and trial repairs"
timeout 600 python -u mine/trials.py; echo "trials $?"
