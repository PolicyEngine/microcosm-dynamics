"""Put each fault into ret_years.py, run the named tests, take it out."""

import re
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

CODE = Path("src/populace_dynamics/track_b/ret_years.py")
TESTS = "tests/test_track_b_ret_years.py"
WHOLE = CODE.read_text()

# name, old text, new text, tests to run ("" for all), what the failure shows
FIVE = [
    (
        "1 a blank grace state each year",
        "GraceYearState() if person.grace is None else person.grace,",
        "GraceYearState(),",
        "test_rosa_loses_nine_months",
        r"2023, 7\)",
    ),
    (
        "2 the year's own months left out",
        "        found = _lost_months(record, outcome.ledger)\n"
        "        plan = in_force(found, entitled)\n",
        "        found = _lost_months(record, outcome.ledger)\n"
        "        plan = in_force({}, entitled)\n",
        "test_rosa_loses_nine_months",
        r"8333, 5|1666\.6",
    ),
    (
        "3 partial months left out",
        "            partial_work_deduction_months=so_far.partial,\n",
        "",
        "test_a_couple_shares",
        r"3854, 5|770\.8",
    ),
    (
        "4 the months of 2025 credited before 2029",
        "            left = outcome.benefits.adjusted_reduction_months\n",
        "            left = reduction.months - len(\n"
        "                {m for m in credits if first <= m < max(january, due)}\n"
        "            )\n",
        "test_a_widow_s_months_count_at_62",
        r"5693, 5|1138\.6",
    ),
    (
        "5 a refused year read as having no lost months",
        "LostMonths(unknown=months))",
        "LostMonths())",
        "test_a_refused_year_leaves_its_mark",
        r"2024: None",
    ),
]
MORE = [
    ("the dead's unknown months refuse", "            if counts and any(\n", "            if any(\n"),
    ("a claim under another kind", "claim.kind is not kind or claim.birth_date", "claim.birth_date"),
    ("another order of reasons", "_LOST_MONTHS_UNKNOWN if unknown else refusal\n",
     "refusal or (_LOST_MONTHS_UNKNOWN if unknown else None)\n"),
    ("the state leaves out a kind without lost months", "        if kind not in person.lost:\n",
     "        if kind not in person.lost and _index(first) < january:\n"),
]


def run(tests):
    command = [sys.executable, "-m", "pytest", "-vv", "-x", "-p", "no:cacheprovider", TESTS]
    done = subprocess.run(command + (["-k", tests] if tests else []), capture_output=True, text=True)
    return done.returncode, done.stdout


def plant(name, old, new, tests="", shows=""):
    assert WHOLE.count(old) == 1, (name, WHOLE.count(old))
    CODE.write_text(WHOLE.replace(old, new))
    try:
        code, text = run(tests)
    finally:
        CODE.write_text(WHOLE)
    failed = re.findall(r"^FAILED \S+::(\S+)", text, re.M)
    caught = code == 1 and bool(failed) and (not shows or re.search(shows, text) is not None)
    print("caught" if caught else "MISSED", "|", name, "|", *failed)
    if shows:
        lines = [x.strip()[:170] for x in text.splitlines() if x.startswith("E ") and re.search(shows, x)]
        print("      ", *lines[:2], sep="\n       ")
    return caught


code, text = run("")
print("without a fault:", text.strip().splitlines()[-1])
assert code == 0, text[-6000:]
results = [plant(*fault) for fault in FIVE]
print("the five:", sum(results), "of", len(results))
results = [plant(*fault) for fault in MORE]
print("the others:", sum(results), "of", len(results))
print("taken out again:", sha256(CODE.read_bytes()).hexdigest() == sha256(WHOLE.encode()).hexdigest())
