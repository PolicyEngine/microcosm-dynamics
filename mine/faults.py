"""Plant one fault at a time and name the tests that fail."""

import re
import subprocess
import sys
from pathlib import Path

SRC = Path("src/populace_dynamics")
A, B = "claim_months.py", "claim_response.py"
C, D = "claim_table_tests.py", "monthly_claiming.py"
SAME = "chances.birth_date in (None, person.birth_date)"
FAULTS = [
    ("a1 claims at the new FRA lost", A, "shares[fra] = shares.get(fra, Fraction(0)) + pile", "shares[fra] = pile"),
    ("a2 word at the total", A, "if total > point:", "if total >= point:"),
    ("a3 at_fra means 66", A, "return month == months.fra", "return month == _QUIET_FRA"),
    ("a4 shares unsorted", A, "dict(sorted(self.shares.items()))", "dict(self.shares)"),
    ("a5 blank source", A, "or not source.strip()", "or not source"),
    ("a6 weights need no sum", A, "            or sum(weights) != 1\n", ""),
    ("a7 late ages need no sum", A, "        or sum(late_ages.values()) != 1\n", ""),
    ("b1 share not strict", B, "if point < share:", "if point <= share:"),
    ("b2 mean forgets the first age", B, "earliest = max(reform.first_age, not_before)", "earliest = not_before"),
    ("b3 after has 13 months", B, "if month < fra + 12:", "if month <= fra + 12:"),
    ("b4 int(before)", B, ": run.before,", ": int(run.before),"),
    ("b5 int(at_fra)", B, ": run.at_fra,", ": int(run.at_fra),"),
    ("b6 no cap at 70", B, "min(month + reform.fra - now.fra, _AGE_70)", "month + reform.fra - now.fra"),
    ("b7 mean of the rest in the past", B, "Fraction(max(month, earliest))", "Fraction(month)"),
    ("b8 after moves in the mean only", B, "    if point < share:", "    if point < share and group is not ClaimGroup.AFTER:"),
    ("c1 loader keeps one copy", C, "def load_2026_table()", "from functools import cache\n\n\n@cache\ndef load_2026_table()"),
    ("c2 place at the limit", C, "at_zero < _PLACE_LIMIT", "at_zero <= _PLACE_LIMIT"),
    ("c3 gap in one direction", C, "abs(kept_2021 - kept_2003)", "kept_2021 - kept_2003"),
    ("c4 hash not checked", C, "if digest != TABLE_2026_SHA256:", "if not digest:"),
    ("c5 2023 row for 2026", C, "return _load(TABLE_2026_PATH)", "return _load(_DEFAULT_REFERENCE)"),
    ("d1 months sorted, chances not", D, "dict(sorted(self.chances.items()))", "dict(zip(sorted(self.chances), self.chances.values()))"),
    ("d2 rows forget the birth date", D, "        last_row=last_row,\n        birth_date=birth_date,\n", ""),
    ("d3 day of birth ignored", D, SAME, "chances.birth_date is None or chances.birth_date.replace(day=1) == person.birth_date.replace(day=1)"),
    ("d4 only people without a claim", D, SAME, "person.already_claimed or " + SAME),
    ("d5 same month and day", D, SAME, "chances.birth_date is None or chances.birth_date.timetuple()[1:3] == person.birth_date.timetuple()[1:3]"),
    ("d6 weights count people", D, "+= person.weight", "+= Fraction(1)"),
    ("d7 weight of the last person", D, "weights[row.state] += person.weight", "weights[row.state] = person.weight"),
    ("d8 row of the month's own year", D, "_attainment_index(birth_date, month // 12 * 12) // 12", "_attainment_index(birth_date, month) // 12"),
    ("d9 last row can be True", D, "last_row is None or type(last_row) is int", "last_row is None or isinstance(last_row, int)"),
    ("d10 any first age", D, "chances.first_age == first_age,", "True,"),
    ("d11 run start ignored", D, "max(first_age, age_in_months(birth_date, run_start))", "first_age"),
    ("d12 schedule can change", D, "MappingProxyType(chances))", "chances)"),
    ("d13 years after the last row unchecked", D, "for year in rows),", "for year in list(rows)[:2]),"),
    ("d14 repeated person", D, "person.person_id not in seen", "True"),
    ("d15 not insured is at risk", D, "if not person.insured.result.fully.insured:", "if False:"),
    ("d16 last row goes unread", D, "year = min(begins, last_row)", "year = begins"),
    ("d17 past the last share is no refusal", D, "        return refused(ClaimRefusal.NO_SHARE_LEFT)\n", "        return told(ClaimState.ALREADY_CLAIMED)\n"),
]
for name, file, old, new in FAULTS:
    path = SRC / file
    text = path.read_text()
    if text.count(old) != 1:
        print(name, "| NOT PLANTED", text.count(old))
        continue
    path.write_text(text.replace(old, new))
    tests = sorted(Path("tests").glob("test_claim_*.py"))
    if file == D:
        tests = [Path("tests/test_monthly_claiming.py")]
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-rfE", "--tb=no", *tests],
        capture_output=True,
        text=True,
    )
    path.write_text(text)
    found = re.findall(r"^(?:FAILED|ERROR) (?:\S+?::)?(\S+)", run.stdout, re.M)
    found = [one.split("[")[0] for one in found]
    tail = run.stdout.strip().splitlines()[-1][:60]
    print(name, "|", list(dict.fromkeys(found))[:3] or "SURVIVED", "|", tail)
