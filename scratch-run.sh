export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
M=src/populace_dynamics/cola_track_a/outside_spouses.py
T=tests/cola_track_a/test_outside_spouses.py
C=tests/open_population/test_stream_injection.py
Q="-q --tb=no -p no:cacheprovider -rfE"
git hash-object $C
echo "== the old module with the new tests"
cp $M mine/new.py; cp mine/old_outside_spouses.py $M
python -m pytest -q --tb=line -p no:cacheprovider -rfE $T 2>&1 | tail -30
cp mine/new.py $M
echo "== the new module"
python -m pytest -q --tb=short -p no:cacheprovider -rfE $T 2>&1 | tail -40
echo "== the census without the entry"
python -m pytest $Q $C -k "test_every_stream_reader_is_run_or_named" 2>&1 | tail -5
python mine/census.py $C
echo "== the census with the entry"
timeout 420 python -m pytest -q --tb=short -p no:cacheprovider -rfE $C -k "stream_reader" 2>&1 | tail -30
echo "== faults"
python mine/faults.py
echo "== lint"
black --check -l 79 $M $T $C
ruff check --select E,W,F,I,B,UP --ignore E501 $M $T
ruff check --select F,I $C
echo "== the tests of called modules"
timeout 420 python -m pytest $Q tests/cola_track_a/test_assembly.py tests/test_m6_engine_loop.py tests/test_m6_engine_di_entitlement.py tests/cohorts/test_psid2010.py 2>&1 | tail -15
