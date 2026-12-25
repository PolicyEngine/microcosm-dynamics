export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
export HYPOTHESIS_STORAGE_DIRECTORY=$PWD/../hyp
M=src/populace_dynamics/aligned_run.py
T=tests/open_population/test_stream_injection.py
cp $M ../new.py
echo "== with the module"; PYTHONPATH=$PWD/src:$PWD python mine/scan.py
for which in old none; do
  echo "== $which module"
  if [ $which = old ]; then cp mine/old_module.py $M; else rm $M; fi
  timeout 400 python -m pytest -q --tb=no -rf -p no:cacheprovider $T -k "test_sealed_code_holds_only or test_every_stream_reader" 2>&1 | tail -4 | cut -c1-200
done
cp ../new.py $M
timeout 600 python -m pytest -q --tb=short -p no:cacheprovider tests/test_aligned_run.py tests/open_population/test_alignment.py tests/open_population/test_alignment_controls.py 2>&1 | tail -3
