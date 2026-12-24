export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
sha256sum src/populace_dynamics/projected_deaths_check.py tests/test_projected_deaths_check.py
python mine/fault2.py
