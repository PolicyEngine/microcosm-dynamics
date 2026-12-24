"""Fault 2 once more, past the file's own year check: 2010's table for 2011."""
import subprocess, sys
from pathlib import Path

ONE = Path("src/populace_dynamics/projected_deaths_check.py")
NAMED = "tests/test_projected_deaths_check.py::test_nchs_has_no_table_for_2011"
PATHS = '    year: _EXTERNAL / f"nchs_life_tables_{year}.json" for year in (2010, 2023)\n}'
ROWS = '{table["vintage_year"]: table["tables"][sex]}[year]'
before = ONE.read_text(encoding="utf-8")
assert before.count(PATHS) == before.count(ROWS) == 1
after = before.replace(PATHS, PATHS + "\nNCHS_PATHS[2011] = NCHS_PATHS[2010]")
after = after.replace(ROWS, ROWS.replace("[year]", "[2010 if year == 2011 else year]"))


def run():
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-vv", "-p", "no:cacheprovider", "--tb=short", NAMED], capture_output=True, text=True)
    print(done.stdout[-1800:])
    return done.returncode


print("--- clean", run())
ONE.write_text(after, encoding="utf-8")
try:
    wrong = run()
finally:
    ONE.write_text(before, encoding="utf-8")
print("--- with the fault", "caught" if wrong == 1 else "MISSED", wrong)
print("--- clean again", run())
