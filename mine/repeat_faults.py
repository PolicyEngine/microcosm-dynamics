"""Plant one fault in the rule for odd years at a time; its test has to fail."""
import hashlib
import re
import subprocess
import sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/earnings_recorder.py")
TESTS = "tests/test_earnings_recorder.py"
CLEAN = MODULE.read_text()
KNOWN = 'person_id: note if origin == "unknown" else None\n'
APPENDED = "_settled(merged, year, self._years[-1])"
FAULTS = [
    ("1 a repeated 0 counts as drawn",
     "test_a_zero_that_nobody_drew_stays_unknown_when_it_is_repeated",
     APPENDED, "_locked(merged)"),
    ("2 a drawn 0 is taken back when it's repeated",
     "test_a_drawn_zero_stays_known_when_it_is_repeated",
     KNOWN, 'person_id: note or "outside_earnings_law"\n'),
    ("3 only an undrawn 0 stays unknown, not what the caller lacks",
     "test_an_unknown_amount_stays_unknown_when_a_zero_repeats_it",
     KNOWN, 'person_id: note if note == "outside_earnings_law" else None\n'),
    ("4 the survey's 0 is taken back",
     "test_a_childs_zero_from_the_survey_stays_known_when_it_is_repeated",
     KNOWN, 'person_id: None if origin == "projected" else note or "source_missing"\n'),
    ("5 the rule also holds in even years",
     "test_a_newcomer_of_15_in_an_even_year_has_a_drawn_zero",
     "    if year % 2 == 0:\n", "    if False:\n"),
    ("6 a newcomer's 0 counts as drawn",
     "test_a_newcomer_of_15_in_an_odd_year_waits_for_the_first_draw",
     'reasons.get(person_id, "outside_earnings_law")', "reasons.get(person_id)"),
    ("7 whoever leaves loses last year's row",
     "test_who_leaves_in_the_odd_year_keeps_what_was_known",
     APPENDED,
     "_settled(merged, year, {n: v[~np.isin(self._years[-1]['person_id'], "
     "list(exits))] for n, v in self._years[-1].items()})"),
    ("8 the opening year is left as it comes",
     "test_a_record_that_opens_in_an_odd_year_has_no_drawn_zero",
     "(_settled(columns, year),)", "(columns,)"),
    ("9 any projected 0 is taken back, all pay or not",
     "test_only_a_projected_zero_of_all_pay_is_taken_as_repeated",
     '        & (columns["labor"] == 0)\n', ""),
    ("10 a stated 0 is taken back with the projected one",
     "test_only_a_projected_zero_of_all_pay_is_taken_as_repeated",
     'same = undrawn & np.array(columns[origin] == "projected", dtype=bool)',
     "same = undrawn"),
]


def run():
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "--tb=no", TESTS],
        capture_output=True, text=True,
    )
    failed = re.findall(r"^FAILED \S+::(\w+)", done.stdout, re.M)
    return list(dict.fromkeys(failed)), done.stdout.strip().splitlines()[-1]


if __name__ == "__main__":
    wrong = False
    try:
        MODULE.write_text(Path("mine/module_before.py").read_text())
        failed, last = run()
        print("the module before the rule:", last, "|", ", ".join(failed))
        MODULE.write_text(CLEAN)
        failed, last = run()
        print("clean:", last)
        wrong |= bool(failed)
        for title, name, old, new in FAULTS:
            assert CLEAN.count(old) == 1, (CLEAN.count(old), old)
            MODULE.write_text(CLEAN.replace(old, new))
            failed, last = run()
            hit = name in failed
            wrong |= not hit
            print(f"fault {title}:", "CAUGHT" if hit else "MISSED", "by", name)
            print("   ", last, "|", ", ".join(failed))
    finally:
        MODULE.write_text(CLEAN)
    failed, last = run()
    print("clean again:", last, hashlib.sha256(MODULE.read_bytes()).hexdigest())
    sys.exit(wrong or bool(failed))
