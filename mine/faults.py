"""Put one fault at a time into the module and see the named test fail."""

import hashlib
import re
import subprocess
import sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/open_population/entrant_histories.py")
TESTS = "tests/open_population/test_entrant_histories.py"
CLEAN = MODULE.read_text()

FAULTS = (
    (
        "1 unknown years read as zero",
        "test_caro_has_unknown_years_not_zeros",
        "        elif zero_id is None:\n"
        "            record[year] = _UNKNOWN_YEAR\n"
        "        else:\n"
        "            record[year] = _zero_year(year, zero_id)\n",
        "        else:\n"
        '            record[year] = _zero_year(year, zero_id or "none")\n',
    ),
    (
        "2 the zero assumption rules out earlier disability",
        "test_ben_may_have_had_an_earlier_disability_under_zero_too",
        "    record = open_record(entrant, zero_id=zero_id)\n",
        "    record = open_record(entrant, zero_id=zero_id)\n"
        "    if zero_id and entrant.disability_periods is None:\n"
        "        import dataclasses\n\n"
        "        entrant = dataclasses.replace(entrant, disability_periods=())\n",
    ),
    (
        "3 a noncitizen taken as exempt",
        "test_dev_may_have_got_a_number_too_late",
        '        facts["alien_worker"] = True\n',
        '        facts["sspa211_applies"] = False\n'
        '        facts["sspa211_provenance"] = EarningsProvenance.OBSERVED\n',
    ),
    (
        "4 unknown blindness read as sighted",
        "test_fay_is_disability_insured_only_if_blind",
        "        sights = (False, True)\n",
        "        sights = (False,)\n",
    ),
    (
        "5 one birth date for the year",
        "test_gus_needs_a_quarter_more_if_born_on_new_year_s_day",
        "        for born in entrant.birth_dates\n",
        "        for born in entrant.birth_dates[:1]\n",
    ),
    (
        "6 blindness named before the birth date",
        "test_dates_come_before_blindness_when_both_decide",
        "BIRTH_DATE_UNKNOWN if dates_differ else",
        "BLINDNESS_UNKNOWN if dates_differ else",
    ),
    (
        "7 a later month's answer stands in for this one's",
        "test_ben_counts_as_refused_though_one_month_is_answered",
        "        if day == month and way",
        "        if day >= month and way",
    ),
    (
        "8 the last month alone settles",
        "test_ben_counts_as_refused_though_one_month_is_answered",
        "    for answer in answers:\n        if answer.state == REFUSED:",
        "    for answer in answers[-1:]:\n        if answer.state == REFUSED:",
    ),
    (
        "9 months checked against the earliest birth date",
        "test_an_entrant_is_refused",
        "self._months(who, births[-1])",
        "self._months(who, births[0])",
    ),
    (
        "10 a birth's citizenship left open",
        "test_entrants_come_from_a_schedule_and_from_births",
        '            "citizenship": CITIZEN_BY_BIRTH,\n',
        '            "citizenship": None,\n',
    ),
    (
        "11 the last refusal's reason",
        "test_the_first_refusal_gives_the_reason",
        "    for outcome in outcomes:\n        if not outcome.supported:",
        "    for outcome in outcomes[::-1]:\n        if not outcome.supported:",
    ),
    (
        "12 a missing person passes as not insured",
        "test_domains_hold_each_entrant_and_no_incumbent",
        'EXCLUDED = "excluded"',
        'EXCLUDED = "not_insured"',
    ),
)


def pytest(name):
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
        + ["--tb=short", f"{TESTS}::{name}"],
        capture_output=True,
        text=True,
    )
    lines = done.stdout.splitlines()
    why = [line for line in lines if line.startswith("E  ")][:2]
    return done.returncode, lines[-1] if lines else "", why


missed = 0
for name in sorted({fault[1] for fault in FAULTS}):
    code, last, _ = pytest(name)
    missed += code != 0
    print("clean", code, name, re.sub(r" in .*", "", last))
for title, name, old, new in FAULTS:
    if CLEAN.count(old) != 1:
        print("NOT PLANTED", title, CLEAN.count(old))
        missed += 1
        continue
    MODULE.write_text(CLEAN.replace(old, new))
    try:
        code, last, why = pytest(name)
    finally:
        MODULE.write_text(CLEAN)
    caught = code == 1 and "failed" in last
    missed += not caught
    print("caught" if caught else "MISSED", title, "|", name, "|", last)
    print("     ", " ".join(why)[:220])
assert MODULE.read_text() == CLEAN
print("missed:", missed, hashlib.sha256(CLEAN.encode()).hexdigest()[:16])
sys.exit(missed)
