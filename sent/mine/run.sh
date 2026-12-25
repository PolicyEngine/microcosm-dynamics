ours="src/populace_dynamics/mortality_ses/earnings_check.py src/populace_dynamics/mortality_ses/earnings_check_cases.py tests/mortality_ses/test_earnings_check.py"
begun=$SECONDS
sha256sum $ours
python -m black --check --diff $ours 2>&1 | head -60
python -m ruff check --no-cache $ours
python mine/take_out.py check
echo "--- the new tests on the program as it was before"
mkdir ../before && cp -R . ../before/top
cp mine/before_check.txt ../before/top/src/populace_dynamics/mortality_ses/earnings_check.py
cp mine/before_cases.txt ../before/top/src/populace_dynamics/mortality_ses/earnings_check_cases.py
(cd ../before/top && PYTHONPATH=$PWD/src python -m pytest -q --tb=no -p no:warnings -p no:cacheprovider -o tmp_path_retention_policy=none tests/mortality_ses/test_earnings_check.py -k "contradicts_itself or lines_u_and_k or at_most_one_point or goes_past or size_zero or awkward_as or reads_any_rate or show_more_faults or joiners_own" 2>&1 | tail -30)
echo "--- all tests now, $((SECONDS - begun)) seconds in"
python -m pytest -q -p no:warnings -p no:cacheprovider -o tmp_path_retention_policy=none tests/mortality_ses/test_earnings_check.py --durations=8 2>&1 | tail -90
echo "--- the right prints in all years, the wrong tables, the five faults, $((SECONDS - begun)) seconds in"
for part in ratios rates chances "chances per 1,000" wrong; do python mine/long_run.py "$part" > "../long-$part.txt" 2>&1 & done
python mine/faults.py > ../long-zz-faults.txt 2>&1 &
wait
cat ../long-*.txt
echo "--- lines taken out, $((SECONDS - begun)) seconds in"
python mine/take_out.py $((900 - SECONDS + begun))
echo "$((SECONDS - begun)) seconds in all"
