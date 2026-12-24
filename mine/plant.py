"""Put each fault into the module, run its test file, and take it out again."""

import re
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

MODULE = Path("src/populace_dynamics/earnings_recorder.py")
TESTS = "tests/test_earnings_recorder.py"
CASE_1 = "test_three_amounts_stay_apart"
CASE_2 = "test_people_come_and_go_and_everybody_keeps_a_row"
CASE_3 = (
    "test_a_projected_year_becomes_rows_and_an_undrawn_zero_stays_unknown"
)
SAVED = "test_a_saved_and_continued_run_gives_the_same_text"
FAULTS = [
    (
        "1a an undrawn 0 becomes a known 0",
        CASE_3,
        "    known_zero = drawn & (pay == 0)\n",
        "    drawn = np.ones_like(drawn)\n    known_zero = drawn & (pay == 0)\n",
    ),
    (
        "1b an unknown amount is told as 0",
        CASE_3,
        'return Amount(None, None, None, "unknown", origin, note)',
        'return Amount(0.0, 0.0, 0.0, "known_zero", origin, note)',
    ),
    (
        "2 an unclear part of covered pay is left out",
        CASE_1,
        "    if least != most:\n",
        "    most = least\n    if least != most:\n",
    ),
    (
        "3 the earnings test is copied from covered pay",
        CASE_1,
        "for name in _ENDS[account])\n",
        'for name in _ENDS["covered" if account != "labor" else account])\n',
    ),
    (
        "4 no row in the year of an exit",
        CASE_2,
        "{who: people[who] for who in exits.keys() - given.keys()}, year",
        "{}, year",
    ),
    (
        "5 amounts are saved in whole cents",
        SAVED,
        "else value.hex()\n",
        'else (value if name == "weight" else round(value, 2)).hex()\n',
    ),
]


def run():
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--tb=line", TESTS],
        capture_output=True,
        text=True,
    )
    failed = re.findall(r"^FAILED \S+::(\S+)", done.stdout, re.M)
    return failed, done.stdout.strip().splitlines()[-1]


good = MODULE.read_text()
failed, last = run()
print("without a fault:", last)
wrong = bool(failed)
for name, test, old, new in FAULTS:
    if good.count(old) != 1:
        print(name, "- not planted:", good.count(old), "places")
        wrong = True
        continue
    MODULE.write_text(good.replace(old, new))
    failed, last = run()
    MODULE.write_text(good)
    caught = test in failed
    wrong |= not caught
    print(f"fault {name}: {'caught' if caught else 'MISSED'} by {test}")
    print("   ", last, "|", ", ".join(dict.fromkeys(f.split("[")[0] for f in failed)))
failed, last = run()
print("taken out again:", last)
print("module as before:", sha256(MODULE.read_bytes()).hexdigest())
sys.exit(wrong or bool(failed))
