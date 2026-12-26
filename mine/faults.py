import re
import subprocess
import sys

SRC = "src/populace_dynamics/award_share_score.py"
right = open(SRC).read()
FAULTS = {
    "only the constant is masked": ("np.ma.is_masked(year)", "year is np.ma.masked"),
    "masked years dropped": ("given = tuple(years)", "given = tuple(y for y in years if not np.ma.is_masked(y))"),
    "0-d row taken as one year": ("given = tuple(years)", "given = tuple(np.atleast_1d(years)) if isinstance(years, np.ndarray) else tuple(years)"),
    "first named year compared": ("if last_year_used >= min(years)", "if last_year_used >= years[0]"),
    "last year handed on as given": ("last_year_used=last_year_used,", "last_year_used=forecast.last_year_used,"),
    "NaT isn't missing": (" or share is pd.NaT", ""),
    "NA isn't missing": ("share is None or share is pd.NA or", "share is None or"),
    "fit years unchecked": ("fit_years = _checked_years(fit_years, at_least=3)", "fit_years = tuple(fit_years)"),
    "mean over all rows": ("sum(misplaced) / len(misplaced)", "sum(misplaced) / len(rows)"),
    "earlier rows unchecked": ("    for sex, year in schedule.pmf:\n        _schedule_shares(schedule, sex, year)\n", ""),
    "a billionth itself refused": ("abs(total - 1) > _FLOAT_ROUNDING", "abs(total - 1) >= _FLOAT_ROUNDING"),
    "0 and 1 outside a trend": ("0 <= share <= 1 for share", "0 < share < 1 for share"),
    "67 to 69 as 67": ("(67, 68, 69), 68)", "(67, 68, 69), 67)"),
    "different last years allowed": (" or len(set(last.values())) != 1", ""),
}
caught = 0
for name, (old, new) in FAULTS.items():
    if right.count(old) != 1:
        print("NOT PLANTED", name, right.count(old))
        continue
    open(SRC, "w").write(right.replace(old, new))
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "standins", "--tb=no", "-k",
         "not polyfit and not committed_outcome", "tests/test_award_share_score.py"],
        capture_output=True, text=True,
    )
    failed = sorted(set(re.findall(r"^(?:FAILED|ERROR) \S+?::(\w+)", done.stdout, re.M)))
    caught += done.returncode == 1 and bool(failed)
    print(name, "|", done.returncode, "|", done.stdout.strip().splitlines()[-1][:60], "|", ", ".join(failed[:4]))
open(SRC, "w").write(right)
print("caught", caught, "of", len(FAULTS))
