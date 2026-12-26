"""Plant one fault at a time and name the tests that fail."""

import re
import subprocess
import sys
from pathlib import Path

SRC = Path("src/populace_dynamics")
MONTHS, RESPONSE = "claim_months.py", "claim_response.py"
TABLE, CHANCES = "claim_table_tests.py", "monthly_claiming.py"
CACHED = (
    "from populace_dynamics.claiming import load_claim_age_reference as c\n"
)
LEFT_OUT = "        if person.chances is None:\n            continue\n"
FAULTS = [
    (
        "1 no FRA check in ClaimMonths",
        MONTHS,
        "        _check_fra(self.fra)\n",
        "",
    ),
    ("1b FRA 840 allowed", MONTHS, "fra >= _LAST", "fra > _LAST"),
    ("1c FRA 756 allowed", MONTHS, "fra <= _AGE_63", "fra < _AGE_63"),
    (
        "1d FRA type",
        MONTHS,
        "if type(fra) is not int:",
        "if not isinstance(fra, int):",
    ),
    (
        "1e no FRA check in Law",
        RESPONSE,
        "        _check_fra(self.fra)\n",
        "",
    ),
    (
        "2 shared rows of 2026",
        TABLE,
        "    return _load(TABLE_2026_PATH)\n",
        f"    {CACHED}\n    return c(TABLE_2026_PATH)\n",
    ),
    (
        "2b shared rows of 2023",
        TABLE,
        "    old = _load(_DEFAULT_REFERENCE)\n",
        f"    {CACHED}\n    old = c()\n",
    ),
    ("3 int(after)", RESPONSE, ": run.after,", ": int(run.after),"),
    ("3b after takes before", RESPONSE, ": run.after,", ": run.before,"),
    ("4 gap <", TABLE, "gap <= _ACROSS_LIMIT", "gap < _ACROSS_LIMIT"),
    (
        "4b false age <=",
        TABLE,
        "rise < _FALSE_AGE_LIMIT",
        "rise <= _FALSE_AGE_LIMIT",
    ),
    (
        "5 months any type",
        CHANCES,
        "all(type(month) is int for month in self.chances)",
        "True",
    ),
    (
        "5b years any type",
        CHANCES,
        "all(type(year) is int for year in rows)",
        "True",
    ),
    (
        "5c last_row any type",
        CHANCES,
        "last_row is None or type(last_row) is int",
        "True",
    ),
    (
        "5d ages any type (726)",
        CHANCES,
        "all(type(age) is int for age in table)\n        and ",
        "",
    ),
    (
        "5e ages any type (728)",
        MONTHS,
        "        and all(type(age) is int for age in table)\n",
        "",
    ),
    (
        "6 not sorted",
        CHANCES,
        "dict(sorted(self.chances.items()))",
        "dict(self.chances)",
    ),
    (
        "6b stored unsorted",
        CHANCES,
        "MappingProxyType(chances))",
        "MappingProxyType(dict(self.chances)))",
    ),
    (
        "7 any birth date",
        CHANCES,
        "chances.birth_date in (None, person.birth_date)",
        "True",
    ),
    (
        "7b single rows refused",
        CHANCES,
        "chances.birth_date in (None, person.birth_date)",
        "chances.birth_date == person.birth_date",
    ),
    (
        "7c the refusal shows the date",
        CHANCES,
        '            "birth date",\n',
        '            f"birth date, {chances.birth_date}",\n',
    ),
    (
        "7d last_row alone",
        CHANCES,
        "(last_row is None) == (birth_date is None)",
        "True",
    ),
    (
        "7e birth date of another first month",
        CHANCES,
        "_first_age(birth_date) == first_age,",
        "bool(_first_age(birth_date)),",
    ),
    (
        "8 weight of the preceding person",
        CHANCES,
        "+= person.weight",
        "+= people[len(rows) - 1].weight",
    ),
    (
        "R1 missing chances skipped",
        CHANCES,
        "        row = _answer(person, month, seed)\n",
        LEFT_OUT + "        row = _answer(person, month, seed)\n",
    ),
    (
        "R2 unknown disability is none if insured",
        CHANCES,
        "    if person.disability_beneficiary is None:\n",
        "    if person.disability_beneficiary is None and not person.insured:\n",
    ),
    (
        "R3 entry month left out",
        CHANCES,
        "            if month >= entry_age\n",
        "            if month > entry_age or entry_age == first_age\n",
    ),
    (
        "R3c nobody asked in the month of entry",
        CHANCES,
        "or age >= chances.entry_age",
        "or age > chances.entry_age",
    ),
    (
        "R5 unknown history is none if insured",
        CHANCES,
        "    if person.already_claimed is None:\n",
        "    if person.already_claimed is None and not person.insured:\n",
    ),
    (
        "R6 no insured status is not insured",
        CHANCES,
        "        return refused(ClaimRefusal.INSURED_STATUS_MISSING)\n",
        "        return told(ClaimState.NOT_INSURED)\n",
    ),
    (
        "7f birth years only",
        CHANCES,
        "chances.birth_date in (None, person.birth_date)",
        "chances.birth_date is None"
        " or chances.birth_date.year == person.birth_date.year",
    ),
    (
        "R3b entry month left out of the rows",
        CHANCES,
        "in range(entry_age, _AGE_70 + 1):",
        "in range(entry_age + 1, _AGE_70 + 1):",
    ),
    (
        "R4 age from the month of birth",
        CHANCES,
        "_index(month) - _attainment_index(birth_date, 0)",
        "_index(month) - _index(birth_date)",
    ),
    (
        "S no source",
        MONTHS,
        "        _check_source(self.source)\n",
        "",
    ),
]
wanted = sys.argv[1:]
for name, file, old, new in FAULTS:
    if wanted and name.split()[0] not in wanted:
        continue
    path = SRC / file
    text = path.read_text()
    if text.count(old) != 1:
        print(name, "| NOT PLANTED", text.count(old))
        continue
    path.write_text(text.replace(old, new))
    tests = sorted(Path("tests").glob("test_claim_*.py"))
    if file == CHANCES:
        tests = [Path("tests/test_monthly_claiming.py")]
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-rfE", "--tb=no", *tests],
        capture_output=True,
        text=True,
    )
    path.write_text(text)
    found = re.findall(r"^(?:FAILED|ERROR) (?:\S+?::)?(\S+)", run.stdout, re.M)
    found = [name.split("[")[0] for name in found]
    tail = run.stdout.strip().splitlines()[-1]
    print(name, "|", list(dict.fromkeys(found))[:4] or "SURVIVED", "|", tail)
