ours="src/populace_dynamics/mortality_ses/earnings_check.py src/populace_dynamics/mortality_ses/earnings_check_cases.py tests/mortality_ses/test_earnings_check.py"
begun=$SECONDS
sha256sum $ours
python -m black --check --diff $ours 2>&1 | head -60
python -m ruff check --no-cache $ours
python mine/take_out.py check
echo "--- all tests on the program as it was before"
mkdir ../before && cp -R . ../before/top
cp mine/before_check.txt ../before/top/src/populace_dynamics/mortality_ses/earnings_check.py
cp mine/before_cases.txt ../before/top/src/populace_dynamics/mortality_ses/earnings_check_cases.py
words="-p no:warnings -p no:cacheprovider -o tmp_path_retention_policy=none tests/mortality_ses/test_earnings_check.py"
(cd ../before/top && PYTHONPATH=$PWD/src python -m pytest -q --tb=no $words > ../../before.txt 2>&1) &
python -m pytest -q $words --durations=6 > ../now.txt 2>&1 &
for part in ratios rates chances "chances per 1,000" wide later wrong; do python mine/long_run.py "$part" > "../long-$part.txt" 2>&1 & done
wait
grep "^FAILED\|^ERROR" ../before.txt | sed "s/^.*:://" | cut -c1-110
tail -1 ../before.txt
echo "--- all tests now, $((SECONDS - begun)) seconds in"
tail -60 ../now.txt
echo "--- the right prints in all years, the wrong tables"
cat ../long-*.txt
echo "--- lines taken out, $((SECONDS - begun)) seconds in"
python mine/take_out.py $((960 - SECONDS + begun))
echo "$((SECONDS - begun)) seconds in all"
