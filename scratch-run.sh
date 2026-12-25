export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
F="tests/known_answers"
echo "== format"
black --check -l 79 $F 2>&1 | tail -3; echo "black $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $F | tail -20; echo "ruff $?"
echo "== the new tests"
python -m pytest $F -q --runxfail --tb=short -p no:cacheprovider --junitxml=mine/out.xml > mine/said.txt 2>&1; tail -1 mine/said.txt
grep -i "error" mine/said.txt | grep -v "AssertionError" | sort | uniq -c | sort -rn | head -12 | cut -c1-240
python mine/report.py mine/out.xml
echo "== faults and trial repairs"
timeout 600 python -u mine/trials.py; echo "trials $?"
