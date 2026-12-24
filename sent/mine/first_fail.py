"""The new tests on the old code, then the old tests on the new code."""
import re
import shutil
import subprocess
import sys
from pathlib import Path

CODE, TESTS = Path("src/populace_dynamics/from_2024"), Path("tests/from_2024")
OLD, SAVED = Path("mine/before"), Path("mine/saved")
WANTED = {
    "test_from_99_up_the_excess_stays_as_it_is_at_98",
    "test_a_maximum_nobody_announced_is_refused",
    "test_an_empty_or_misspelled_request_is_refused",
    "test_the_object_is_frozen",
    "test_copies_have_the_same_figures_and_are_frozen_too",
}


def run(place, names):
    SAVED.mkdir(exist_ok=True)
    for name in names:
        shutil.copyfile(place / name, SAVED / name)
        shutil.copyfile(OLD / name, place / name)
    try:
        done = subprocess.run([sys.executable, "-m", "pytest", str(TESTS), "-q", "-p", "no:cacheprovider", "--tb=line"], capture_output=True, text=True)
    finally:
        for name in names:
            shutil.copyfile(SAVED / name, place / name)
    failed = re.findall(r"^(?:FAILED|ERROR) \S+?::(.+)", done.stdout, re.M)
    print("  ", done.stdout.strip().splitlines()[-1])
    for line in failed:
        print("   ", line[:150])
    return {re.split(r"[\[ ]", f)[0] for f in failed}


print("new tests, old code:")
first = run(CODE, ["deaths.py", "yearly_tables.py"])
print("   exactly the ones wanted:", first == WANTED, first ^ WANTED)
print("old tests, new code:")
second = run(TESTS, ["test_deaths.py", "test_yearly_tables.py"])
sys.exit(first != WANTED or bool(second))
