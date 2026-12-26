F="src/populace_dynamics/track_b/ret_years.py src/populace_dynamics/baselines/labelled_run.py tests/test_track_b_ret_years.py tests/baselines/test_labelled_run.py"
for f in tests/test_track_b_ret_years.py tests/baselines/test_labelled_run.py tests/baselines/test_invented_smoke.py; do
  echo "== $f"; s=$SECONDS
  timeout 330 python -B -m pytest -q -p no:cacheprovider -p no:warnings --tb=no -rf --durations=4 $f 2>&1 | cut -c1-190 | tail -45
  echo "seconds $((SECONDS - s))"
done
PYTHONPATH=$PWD/src:$PWD timeout 120 python -B mine/lastdigits.py 2>&1 | tail -3
black -q --check -l 79 $F && echo black ok
ruff check --no-cache --select E,W,F,I,B,UP --ignore E501 --config 'lint.isort.known-first-party=["populace_dynamics"]' $F | tail -8
