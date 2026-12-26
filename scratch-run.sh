set -u
f=tests/test_track_b_insured_career_fra_schedule.py
python -m pytest -q -p no:cacheprovider $f tests/test_track_b_insured_status_fra_schedule.py 2>&1 | tail -4
black -q --check -l 79 $f && echo black ok
ruff check --select E,W,F,I,B,UP --ignore E501 $f | tail -3
# the fault that it has to catch: the career drops the person's own schedule
grep -n "fra_months_by_birth_year" src/populace_dynamics/track_b/insured_status.py | head -5
python -m pytest -q --collect-only $f 2>/dev/null | tail -2
