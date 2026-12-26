python mine/invent.py || exit 3
T="tests/test_projected_deaths_check.py tests/test_disabled_worker_deaths_check.py"
black --version | head -1
black -q --diff -l 79 src/populace_dynamics/*_check.py $T
black -q --diff -l 79 old/src/populace_dynamics/*_check.py old/tests/*.py | wc -l
python mine/faults.py 2>&1 | cut -c1-420
