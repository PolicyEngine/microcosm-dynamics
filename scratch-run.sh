export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
set -u
export COLUMNS=200
M=src/populace_dynamics/open_population/entrant_histories.py
T=tests/open_population/test_entrant_histories.py
echo "--- style"
black --version | head -1; ruff --version
black --check -l 79 $M $T; echo "black exit $?"
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T; echo "ruff exit $?"
echo "--- the docstring and the numbers"
python mine/check.py; echo "exit $?"
echo "--- the draft's tests"
python -m pytest -q -p no:cacheprovider $T > a.txt 2>&1; echo "exit $?"; tail -3 a.txt
echo "--- the modules that the draft calls"
timeout 700 python -m pytest -q -p no:cacheprovider tests/test_entrant_domains.py tests/test_entrant_schedule.py \
  tests/test_track_b_insured_status.py tests/test_track_b_insured_status_contract.py > d.txt 2>&1; echo "exit $?"; tail -4 d.txt
