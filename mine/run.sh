export PYTHONPATH=$PWD/src:$PWD
T="tests/test_career_coverage.py tests/test_old_careers.py tests/test_pay_state.py tests/test_wage_path.py tests/group_breakdowns/test_respondents.py"
M="src/populace_dynamics/career_coverage.py src/populace_dynamics/estimates/cola_age_profile.py src/populace_dynamics/estimates/group_breakdown.py src/populace_dynamics/group_breakdowns/respondents.py"
black -q --diff -l 79 $T $M | grep -E '^[-+ @]' | head -150
ruff check --select E,W,F,I,B,UP --ignore E501 $T $M | tail -30
echo "--- new"; python mine/dump.py
python -m pytest -q -p no:cacheprovider --durations=5 $T 2>&1 | grep -vE '^\.+ ' | tail -60
echo "--- old"
mkdir keep; for f in $M; do cp $f keep/$(basename $f); cp old/$f $f; done
python mine/dump.py
timeout 420 python -m pytest -q -p no:cacheprovider --tb=no $T 2>&1 | grep -E '^FAILED|passed|failed' | cut -c1-150 | sed 's/ - .*//' | sort | uniq | head -90
