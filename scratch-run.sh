set -u
f=tests/test_track_b_insured_career_fra_schedule.py
python -m pytest -q -p no:cacheprovider $f 2>&1 | tail -1
python - <<'P'
import pathlib
p = pathlib.Path("src/populace_dynamics/track_b/insured_career.py"); s = p.read_text()
a = s.index("def career_insured_status("); b = s.index('"""', s.index('"""', a) + 3) + 3
p.write_text(s[:b] + "\n    import dataclasses\n    person = dataclasses.replace(person, fra_months_by_birth_year=None)" + s[b:])
P
git diff --stat | tail -1
echo "with the schedule dropped:"; python -m pytest -q -p no:cacheprovider --tb=line $f 2>&1 | tail -3
