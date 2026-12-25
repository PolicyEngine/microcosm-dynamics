"""Plant one fault at a time and name the tests that fail."""

import subprocess
import sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/open_population/immigrant_families.py")
TESTS = "tests/open_population/test_immigrant_families.py"
FAULTS = [
    (
        "infants count in their year's sum",
        'whole = math.fsum(one.persons["weight"])',
        'whole = math.fsum([*one.persons["weight"], *one.infants["weight"]])',
        "test_two_survey_years_give_one_cohort",
    ),
    (
        "infants keep their own weight",
        "(one.infants.assign(entry_age=-1), infants),",
        '(one.infants.assign(entry_age=-1, weight=one.infants["weight"]'
        " * whole), infants),",
        "test_an_infant_is_divided_like_everybody_of_the_year",
    ),
    (
        "a share who are older passes",
        " or age_rule.older_share > 0:",
        ":",
        "test_only_31_december_before_the_survey_year_counts",
    ),
    (
        "infants aren't handed on",
        "pd.concat([*immigrants, *infants], ignore_index=True)",
        "pd.concat(immigrants, ignore_index=True)",
        "test_infants_come_last_among_the_donors",
    ),
    (
        "a carried column is overwritten",
        "        if taken:\n",
        "        if False:\n",
        "test_a_column_that_would_be_lost_is_refused",
    ),
    (
        "a count for an unknown donor passes",
        "if not _whole(person) or person not in known:",
        "if not _whole(person):",
        "test_births_that_name_nobody_clearly_are_refused",
    ),
    (
        "two rules in one pool pass",
        "if any(one.rule != years[0].rule for one in years):",
        "if False:",
        "test_years_that_form_no_pool_are_refused",
    ),
]
good = MODULE.read_text()
missed = 0
for name, old, new, test in FAULTS:
    if good.count(old) != 1:
        print("FAULT NOT PLANTED", name, good.count(old))
        missed += 1
        continue
    MODULE.write_text(good.replace(old, new))
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--tb=no", "-rf", TESTS],
        capture_output=True,
        text=True,
    )
    failed = {
        line.split("::")[1].split(" ")[0].split("[")[0]
        for line in done.stdout.splitlines()
        if line.startswith("FAILED")
    }
    missed += test not in failed
    print("caught" if test in failed else "MISSED", "|", name, "|")
    print("   ", *sorted(failed))
MODULE.write_text(good)
print("faults missed:", missed)
