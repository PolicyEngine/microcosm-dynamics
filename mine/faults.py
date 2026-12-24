"""Put each planted fault into the module, run its test, take it out."""

import re
import subprocess
import sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/benefit_totals.py")
FAULTS = [
    (
        "the second benefit decides the type",
        "            second = claim.role_type\n",
        "            first, second = claim.role_type, None\n",
        "test_lines",
    ),
    (
        "a refused family is dropped",
        "        people.extend(\n            _refused_person(\n",
        "        [].extend(\n            _refused_person(\n",
        "test_everybody_counts",
    ),
    (
        "the second amount is left out",
        "(line.own_dollars + line.second_dollars for line in counted)",
        "(line.own_dollars for line in counted)",
        "test_published_rows",
    ),
    (
        "an unstated rule counts as stated",
        "        and table.two_benefits[line.beneficiary_type] is None\n",
        "        and False\n",
        "test_unstated_rule",
    ),
    (
        "averages are averaged unweighted",
        "AVERAGE: dollars / people if people else None,",
        "AVERAGE: (\n            sum(\n                (x.own_dollars + x.second_dollars) / x.people\n"
        "                for x in counted\n                if x.people\n            )\n"
        "            / len(counted)\n            if people\n            else None\n        ),",
        "test_table_20",
    ),
]
NAMED = [name for *_, name in FAULTS]


def failed(*names):
    chosen = [f"tests/test_benefit_totals.py::{name}" for name in names]
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
        + ["--tb=line", "-rf", *chosen],
        capture_output=True,
        text=True,
    )
    print("   ", done.stdout.strip().splitlines()[-1])
    return set(re.findall(r"FAILED \S+::(\w+)", done.stdout)), done.stdout


sound = MODULE.read_text()
clean, text = failed(*NAMED)
if clean:
    print(text[-3000:])
    sys.exit("the named tests fail without a fault")
bad = 0
for what, right, wrong, name in FAULTS:
    if sound.count(right) != 1:
        print("NOT PLANTED:", what, sound.count(right))
        bad += 1
        continue
    MODULE.write_text(sound.replace(right, wrong))
    try:
        found, _ = failed(*NAMED)
    finally:
        MODULE.write_text(sound)
    caught = name in found
    bad += not caught
    print("caught" if caught else "MISSED", "|", what, "|", name, "|", found)
assert MODULE.read_text() == sound
sys.exit(bad)
