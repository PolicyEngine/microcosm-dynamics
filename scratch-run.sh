export PYTHONPATH=$PWD/src PYTHONDONTWRITEBYTECODE=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1
echo "=== the script's output ==="
GB=src/populace_dynamics/estimates/group_breakdown.py; AP=src/populace_dynamics/estimates/cola_age_profile.py; T=tests/group_breakdowns/test_respondents.py
python mine/check.py main
patch -s -p1 < mine/draft.patch; python mine/check.py draft
echo "--- the draft before, new tests"
python -m pytest -q -rf --tb=line -p no:cacheprovider $T | grep -vE "^E  |^/home" | tail -9 | cut -c1-220
patch -s -p1 < mine/new.patch; python mine/check.py new
echo "--- the draft now"
python -m pytest -q -rf --tb=short -p no:cacheprovider $T | tail -5
echo "--- black, ruff"
F="$GB $AP src/populace_dynamics/group_breakdowns/respondents.py $T"
black --check -l 79 $F || black --diff -q -l 79 $F; ruff check --select E,W,F,I,B,UP --ignore E501 $F
echo "--- planted"
python mine/plant.py mine/plants.json; python mine/check.py new
echo end
