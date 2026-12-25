export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
C=tests/open_population/test_stream_injection.py
python mine/census.py $C
git hash-object $C
timeout 1000 python -m pytest -q --tb=short -p no:cacheprovider -rfE -W ignore $C tests/open_population/test_streams.py 2>&1 | tail -30
black --check -l 79 $C
ruff check --select E,W,F,I,B,UP --ignore E501 $C
