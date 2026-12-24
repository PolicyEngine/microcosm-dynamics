"""Put one fault at a time into the new modules and see what notices it.

python mine/faults.py TESTS [NUMBER ...]    TESTS is the folder of the two
test files: tests/income_resources, or a folder with an earlier version.
"""

import re
import shutil
import subprocess
import sys
from pathlib import Path

SSI = Path("src/populace_dynamics/income_resources/ssi")
VALUES, PEOPLE = SSI / "account_values.py", SSI / "person_status.py"
HOME = Path("tests/income_resources")
FILES = ("test_ssi_account_values.py", "test_ssi_person_status.py")
FAULTS = [
    (
        "only the first account's value reaches the bank",
        VALUES,
        "        (value.countable_value for value in values), _bank",
        "        (value.countable_value for value in values[:1]), _bank",
    ),
    (
        "all accounts listed under the first person",
        PEOPLE,
        "            (person.person_id, position)\n",
        "            (members[0].person_id, position)\n",
    ),
    (
        "the bank checked only beside a value above 0",
        VALUES,
        "    if _bank_assets(person) is None:",
        "    if assessed.countable_value > 0 and _bank_assets(person) is None:",
    ),
    (
        "a wrong number of facts named before an unknown one",
        VALUES,
        "    if unknown:\n",
        "    if unknown and facts is not None:\n",
    ),
    (
        "values cut to whole dollars",
        VALUES,
        "    return AccountValue(assessed.countable_value, assessed.reason",
        "    return AccountValue(\n"
        "        float(int(assessed.countable_value)), assessed.reason",
    ),
    (
        "a refusal of another case accepted",
        PEOPLE,
        "        if outcome.case_id != case.case_id:\n",
        "        if outcome.case_id != case.case_id and isinstance(\n"
        "            outcome, SSIResult\n"
        "        ):\n",
    ),
]


def run(*tests):
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
        + ["--tb=line", *tests],
        capture_output=True,
        text=True,
        check=False,
    )


source = Path(sys.argv[1])
chosen = {int(n) for n in sys.argv[2:]} or set(range(1, len(FAULTS) + 1))
kept = {name: (HOME / name).read_text() for name in FILES}
names = [str(HOME / name) for name in FILES]
caught = 0
try:
    if source.resolve() != HOME.resolve():
        for name in FILES:
            shutil.copyfile(source / name, HOME / name)
    clean = run(*names)
    print("without a fault:", clean.stdout.strip().splitlines()[-1])
    if clean.returncode:
        sys.exit(clean.stdout[-3000:])
    for number, (what, path, old, new) in enumerate(FAULTS, 1):
        if number not in chosen:
            continue
        text = path.read_text()
        if text.count(old) != 1:
            sys.exit(f"fault {number}: its place occurs {text.count(old)}x")
        path.write_text(text.replace(old, new))
        try:
            done = run(*names)
        finally:
            path.write_text(text)
        failed = re.findall(r"^FAILED \S+?::(\S+)", done.stdout, re.M)
        if done.returncode not in (0, 1) or bool(failed) != done.returncode:
            sys.exit(f"fault {number}: {done.stdout[-2000:]}")
        caught += bool(failed)
        print(f"{number} {'caught' if failed else 'MISSED'}: {what}")
        print(f"     {len(failed)} failed: {', '.join(failed[:4])}")
finally:
    for name, text in kept.items():
        (HOME / name).write_text(text)
print(caught, "of", len(chosen), "faults caught by the tests in", source)
sys.exit(caught != len(chosen))
