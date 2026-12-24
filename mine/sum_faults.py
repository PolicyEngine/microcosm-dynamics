"""Plant one fault in the sum check at a time; its named test has to fail."""
import hashlib
import re
import subprocess
import sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/award_share_score.py")
TESTS = "tests/test_award_share_score.py"
CLEAN = MODULE.read_text()
CHECK = "    if abs(total - 1) > _FLOAT_ROUNDING:\n"
LIMIT = "_FLOAT_ROUNDING = Fraction(1, 10**9)"
PERCENT = "test_forecast_in_percent_is_refused_with_its_sum"
LESS = "test_forecast_with_a_share_left_out_is_refused"
FAULTS = [
    ("1 a sum above 1 passes", PERCENT, CHECK,
     "    if 1 - total > _FLOAT_ROUNDING:\n"),
    ("2 a sum below 1 passes", LESS + "[male-2023]", CHECK,
     "    if total - 1 > _FLOAT_ROUNDING:\n"),
    ("3 no room for rounding", "test_forecast_off_by_rounding_is_scored[1e-12]",
     LIMIT, "_FLOAT_ROUNDING = Fraction(0)"),
    ("4 ten times as much room",
     "test_forecast_may_be_off_by_a_billionth_and_no_more",
     LIMIT, "_FLOAT_ROUNDING = Fraction(1, 10**8)"),
    ("5 shares have to add up to 100",
     "test_forecast_that_adds_up_to_one_is_scored", CHECK,
     "    if abs(total - 100) > _FLOAT_ROUNDING:\n"),
    ("6 only men are checked", LESS + "[female-2024]", CHECK,
     '    if sex == "male" and abs(total - 1) > _FLOAT_ROUNDING:\n'),
    ("7 the sum isn't told", PERCENT, "adds up to {float(total)}, not 1",
     "doesn't add up to 1"),
]


def run():
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "--tb=no", TESTS],
        capture_output=True, text=True,
    )
    failed = re.findall(r"^FAILED \S+::(\S+)", done.stdout, re.M)
    return failed, done.stdout.strip().splitlines()[-1]


wrong = False
try:
    MODULE.write_text(Path("mine/module_before.py").read_text())
    failed, last = run()
    print("the module before the rule:", last, failed)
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
        print("   ", last, "|", ", ".join(dict.fromkeys(f.split("[")[0] for f in failed)))
finally:
    MODULE.write_text(CLEAN)
failed, last = run()
print("clean again:", last, hashlib.sha256(MODULE.read_bytes()).hexdigest())
sys.exit(wrong or bool(failed))
