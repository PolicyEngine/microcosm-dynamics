import re
import subprocess
import sys

SRC = "src/populace_dynamics/award_share_score.py"
right = open(SRC).read()
FAULTS = {
    "mask of a year ignored": (" or np.ma.is_masked(year)", ""),
    "true taken for a year": ("isinstance(year, bool) or ", ""),
    "int() of a year": ("return operator.index(year)", "return int(year)"),
    "array of years leaks": (
        "    except TypeError as error:\n        raise AwardShareScoreError(\n            BAD_YEARS, f\"{years!r} aren't",
        "    except KeyError as error:\n        raise AwardShareScoreError(\n            BAD_YEARS, f\"{years!r} aren't",
    ),
    "mask of a share ignored": ("np.ma.is_masked(row[age])", "False"),
    "mask only at 62": ("for age in CLAIM_AGES):", "for age in CLAIM_AGES[:1]):"),
    "mask only in later rows": ("if any(np.ma.is_masked(row[age])", "if year == 2022 and any(np.ma.is_masked(row[age])"),
    "mask only for men": ("if any(np.ma.is_masked(row[age])", "if sex == 'male' and any(np.ma.is_masked(row[age])"),
    "array compared with itself": ("isinstance(share, Real) and share != share", "share != share"),
    "nan not missing": ("isinstance(share, Real) and share != share", "False"),
    "last year itself allowed": ("if last_year_used >= min(years)", "if last_year_used > min(years)"),
    "latest scored year compared": ("if last_year_used >= min(years)", "if last_year_used >= max(years)"),
    "first schedule year named": ("last[sex] = max(year", "last[sex] = min(year"),
    "first fit year named": ("LINEAR_TREND, max(fit_years)", "LINEAR_TREND, min(fit_years)"),
    "reasons unchecked": ("    _check_refusals(forecast)\n", ""),
    "unpublished after refused": ("if _table_row(outcome, sex, year) is None:", "if _table_row(outcome, sex, year) is None and (sex, year) not in forecast.refused:"),
    "short floats kept": ("    return float(share)\n", "    return share\n"),
}
caught = 0
for name, (old, new) in FAULTS.items():
    if right.count(old) != 1:
        print("NOT PLANTED", name, right.count(old))
        continue
    open(SRC, "w").write(right.replace(old, new))
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", "-k",
         "not polyfit and not committed_outcome", "tests/test_award_share_score.py"],
        capture_output=True, text=True,
    )
    failed = sorted(set(re.findall(r"^(?:FAILED|ERROR) \S+?::(\w+)", done.stdout, re.M)))
    caught += done.returncode == 1 and bool(failed)
    print(name, "|", done.returncode, "|", done.stdout.strip().splitlines()[-1], "|", ", ".join(failed[:4]))
open(SRC, "w").write(right)
print("caught", caught, "of", len(FAULTS))
