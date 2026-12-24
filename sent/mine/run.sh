ours="src/populace_dynamics/mortality_ses/earnings_check.py src/populace_dynamics/mortality_ses/earnings_check_cases.py tests/mortality_ses/test_earnings_check.py"
sha256sum $ours
python -m black --check --diff $ours 2>&1 | head -60
python -m ruff check --no-cache $ours
for part in ratios rates chances wrong; do python mine/long_run.py $part > ../long-$part.txt 2>&1 & done
wait
cat ../long-*.txt
time python -m pytest -q -p no:warnings -p no:cacheprovider -o tmp_path_retention_policy=none tests/mortality_ses/test_earnings_check.py --durations=8 2>&1 | tail -90
time python mine/take_out.py
