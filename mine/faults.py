"""Plant one fault at a time, run its test, take it out again."""
import hashlib
import re
import subprocess
import sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/award_share_score.py")
TESTS = "tests/test_award_share_score.py"
CLEAN = MODULE.read_text()
MEN = "test_men_2023_by_hand"
UNPUBLISHED = "test_unpublished_years_are_counted_and_left_out"
TREND = "test_trend_line_and_its_range"
FIT = "year: published_shares(reference, sex, year) for year in fit_years"
PMF = """    from populace_dynamics.claiming import claim_age_pmf

    pmf = claim_age_pmf(sex, year, reference=outcome)
    published = {
        group: Fraction(sum(pmf[age] for age in ages))
        for group, (_, ages, _) in _GROUPS.items()
    }
"""


def percentages(divisor):
    return FIT.replace(
        "published_shares(reference, sex, year)",
        "{g: Fraction(str(reference.row(sex, year)['categories'][g])) / "
        f"{divisor} for g in CLAIM_GROUPS}}",
    )


BRIEF = [
    ("1 outcome read through claim_age_pmf", MEN,
     "    published = published_shares(outcome, sex, year)\n", PMF),
    ("2 conversions left in the sum", MEN,
     "claims = total - percent[_CONVERSIONS]", "claims = total"),
    ("3 subtracted the other way round", MEN,
     "given[group] - published[group]", "published[group] - given[group]"),
    ("4 unpublished year counted as 0", UNPUBLISHED,
     "[row.misplaced for row in rows if row.state == SCORED]",
     "[row.misplaced or 0 for row in rows]"),
    ("5 trend on printed percentages", TREND, FIT, percentages(1)),
    ("5b trend on printed percentages over 100", TREND, FIT, percentages(100)),
]
OWN = []


def tests(*names):
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "--tb=short", *names],
        capture_output=True, text=True,
    )
    return done.returncode, done.stdout


def values():
    done = subprocess.run([sys.executable, "mine/values.py"],
                          capture_output=True, text=True)
    print(done.stdout.rstrip() or "  " + done.stderr.strip()[-200:])


def planted(old, new):
    assert CLEAN.count(old) == 1, (CLEAN.count(old), old)
    MODULE.write_text(CLEAN.replace(old, new))


named = [f"{TESTS}::{name}" for name in (MEN, UNPUBLISHED, TREND)]
code, output = tests(*named)
print("clean:", output.strip().splitlines()[-1])
assert code == 0
values()
try:
    for title, name, old, new in BRIEF:
        planted(old, new)
        code, output = tests(f"{TESTS}::{name}")
        hit = f"FAILED {TESTS}::{name}" in output
        print(f"fault {title}: {name}", "CAUGHT" if code == 1 and hit else "MISSED")
        print("\n".join("  " + line for line in output.splitlines()
                        if line.startswith("E  "))[:400])
        values()
    for title, old, new in OWN:
        planted(old, new)
        code, output = tests(TESTS)
        failed = re.findall(r"^FAILED \S+::(\S+)", output, re.M)
        print(f"own fault {title}:", "CAUGHT" if code == 1 and failed else "MISSED",
              len(failed), failed[:3])
finally:
    MODULE.write_text(CLEAN)
code, output = tests(TESTS)
print("clean again:", output.strip().splitlines()[-1],
      hashlib.sha256(MODULE.read_bytes()).hexdigest())
