"""Plant one fault at a time in the module and run the test that names it."""

import subprocess
import sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/insured_awards.py")
TESTS = "tests/test_insured_awards.py"
CLEAN = MODULE.read_text()

FAULTS = [
    (
        "1 fully insured asked for disability insured",
        [
            ("test=InsuredTest.DISABILITY", "test=InsuredTest.FULLY"),
            ("result.disability.insured", "result.fully.insured"),
        ],
        "test_status_for_an_award_in_2022",
    ),
    (
        "2 a refusal read as a no",
        [
            (
                "return Answer(Status.UNSETTLED, reason, month, despite)",
                'return Answer(Status.NOT_INSURED, "", month, despite)',
            )
        ],
        "test_only_the_insured_are_awarded_in_2022",
    ),
    (
        "3 a yearly rate converted before the division",
        [
            (
                "    if shares is not None:\n        share = _by_age(",
                "    if yearly:\n"
                "        incidence = -np.expm1(-incidence)\n"
                "    if shares is not None:\n        share = _by_age(",
            ),
            (
                "    if yearly:\n"
                "        incidence = -np.expm1(-incidence)\n"
                "    elif (",
                "    if (",
            ),
        ],
        "test_a_yearly_rate_is_divided_by_the_share_before_it_is_converted",
    ),
    (
        "4 the first month only",
        [("for month in months]", "for month in months[:1]]")],
        "test_status_for_an_award_in_2022",
    ),
    (
        "5 a benefit ended for want of a record",
        [
            (
                "    rows = _at_risk(out, year, rates, fra_schedule)\n",
                "    ended = [\n"
                "        event == 'continuing' and record_of(key, year) is None\n"
                "        for key, event in zip(out['person_id'], out['di_event'])\n"
                "    ]\n"
                "    out.loc[ended, 'di_entitled'] = False\n"
                "    out.loc[ended, 'di_event'] = 'recovery'\n"
                "    rows = _at_risk(out, year, rates, fra_schedule)\n",
            )
        ],
        "test_only_the_insured_are_awarded_in_2022",
    ),
]

MORE = [
    ("a: the assumed month in place of birth_month", '"birth_month" in frame', '"no_month" in frame'),
    ("b: at risk in the year of retirement age", "& (year < fra_year)", "& (year <= fra_year)"),
    ("c: a year too young", ">= rates.spec.min_award_age)", ">= rates.spec.min_award_age - 1)"),
    ("d: rows after the month's year", "if y <= month.year}", "}"),
    ("e: the first month in the order given", "months = sorted(record.months)", "months = list(record.months)"),
    ("f: weights left out of the log", '"weight": weight[rows]', '"weight": np.ones(len(rows))'),
    ("g: the share multiplies", "incidence, share, out=", "incidence, 1 / np.maximum(share, 1e-9), out="),
    ("h: the unsettled are awarded too", "a.status is Status.INSURED for", "a.status is not Status.NOT_INSURED for"),
    ("i: a recovery beside no period passes", "        recovered\n        and not", "        False\n        and not"),
    ("j: only results without unknowns", "despite = any(", "despite = all("),
    ("k: the last age has no rate", "out[:, LAST_AGE + 1 :] = 0.0", "out[:, LAST_AGE:] = 0.0"),
    ("l: awards by draw logged, not by event", '(out["di_event"].iloc[rows] == "award")', '(out["di_event"].iloc[rows] == "none")'),
]


def run(target):
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
        + ["--tb=line", target],
        capture_output=True,
        text=True,
    )
    lines = done.stdout.splitlines()
    failed = [x.split(" ")[1].split("::")[-1] for x in lines if x.startswith("FAILED ")]
    return done.returncode, failed, lines[-1] if lines else ""


def planted(edits):
    text = CLEAN
    for old, new in edits:
        assert text.count(old) == 1, (text.count(old), old)
        text = text.replace(old, new)
    return text


code, failed, last = run(TESTS)
print("clean:", code, last)
assert code == 0
try:
    for name, edits, test in FAULTS:
        MODULE.write_text(planted(edits))
        code, failed, last = run(f"{TESTS}::{test}")
        print("CAUGHT" if code == 1 and failed else "MISSED", name, "|", failed, last)
    for name, old, new in MORE:
        MODULE.write_text(planted([(old, new)]))
        code, failed, last = run(TESTS)
        print("caught" if code == 1 and failed else "MISSED", name, "|", failed[:3], last)
finally:
    MODULE.write_text(CLEAN)
code, failed, last = run(TESTS)
print("clean again:", code, last)
