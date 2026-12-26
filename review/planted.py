"""Plant one mistake at a time in a copy of the program, and run the test made for it."""
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path.cwd()
PROGRAM = "src/populace_dynamics/group_breakdowns/compared_run.py"
TESTS = "tests/group_breakdowns/test_compared_run.py"
TEXT = (ROOT / PROGRAM).read_text()
HALF = "for counted in self.counted:\n            everybody"
PLANTED = [
    ("test_rule_01_ages_in_the_third_step", "ages, step 3: 50–64 holds only the first age row",
     '{"50–64": 2, "65+": 3}', '{"50–64": 1, "65+": 4}'),
    ("test_rule_01_race_in_the_second_step", "race, step 2: Black also holds Hispanic people",
     '{"White": 1, "Black": 1, "Hispanic or other": 2}', '{"White": 1, "Black": 2, "Hispanic or other": 1}'),
    ("test_rule_01_marital_status_in_the_second_step", "marital status, step 2: Widowed also holds divorced people",
     '{"Married": 1, "Widowed": 1, "Divorced or never married": 2}', '{"Married": 1, "Widowed": 2, "Divorced or never married": 1}'),
    ("test_rule_07_no_second_way_to_merge", "if no step passes beside an own row, once more with these people in the joined row",
     "list(breakdown.rows(apart))[first:]", "[*breakdown.rows(apart), *breakdown.rows(False)][first:]"),
    ("test_rule_11_half_over_all_draws", "the first draw alone decides on under half",
     HALF, HALF.replace("self.counted", "self.counted[:1]")),
    ("test_rule_10_no_percent_in_table_6", "as before the repair: a row without a percent counts as empty",
     'people = counted[row]["unweighted"]\n', "people = 0\n"),
]


def run(number, test, changes):
    text = TEXT
    for old, new in changes:
        if text.count(old) != 1:
            return f"NOT PLANTED: {text.count(old)} places"
        text = text.replace(old, new)
    place = Path("/tmp/planted") / str(number)
    shutil.copytree(ROOT, place)
    (place / PROGRAM).write_text(text)
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=line", TESTS, "-k", test],
        cwd=place, capture_output=True, text=True,
        env=dict(os.environ, PYTHONPATH=str(place / "src")),
    )
    shutil.rmtree(place)
    failed = re.findall(r"^FAILED \S+::(\S+)", done.stdout, re.M)
    why = re.findall(r"(?:AssertionError|E  +assert|Refusal).*", done.stdout)
    last = done.stdout.strip().splitlines()[-1]
    if not changes:
        return ("CLEAN " if done.returncode == 0 else "NOT CLEAN ") + last
    if done.returncode == 1 and failed and all(f.startswith(test) for f in failed):
        return f"CAUGHT by {test} | {last} | {why[0][:150] if why else ''}"
    return f"NOT CAUGHT (exit {done.returncode}) {last}"


print("no mistake |", run(0, " or ".join(p[0] for p in PLANTED), []), flush=True)
for number, (test, name, old, new) in enumerate(PLANTED, 1):
    print(number, "|", name, "|", run(number, test, [(old, new)]), flush=True)
