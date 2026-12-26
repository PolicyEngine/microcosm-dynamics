grep -rn "ret_params" src tests | cut -c1-200
grep -n "ret_params" -B12 -A25 src/populace_dynamics/track_b/gross_benefits.py | head -120
python -m pytest -q --tb=long -p no:cacheprovider "tests/joined/test_opening_records.py::test_births_on_the_first_belong_to_the_month_and_year_before" 2>&1 | grep -E "^(src|tests).*: |^E" | head -30
