"""Run the tests on the old module, then plant one fault at a time."""

import re
import subprocess
import sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/open_population/own_children.py")
TESTS = "tests/open_population/test_own_children.py"
REASONS = '            "possible_child",\n            "children_may_have_left",\n'
FAULTS = {
    "a woman of exactly counts_to is left out": (
        "            age > rule.counts_to,\n",
        "            age >= rule.counts_to,\n",
    ),
    "the age is ignored": (
        "            age > rule.counts_to,\n",
        "            np.zeros(size, dtype=bool),\n",
    ),
    "the new reason hides a possible child": (
        "            possible,\n            age > rule.counts_to,\n",
        "            age > rule.counts_to,\n            possible,\n",
        REASONS,
        '            "children_may_have_left",\n            "possible_child",\n',
    ),
    "the older women get their count all the same": (
        '_WITH_COUNT = ("under_birth_ages", "counted")',
        '_WITH_COUNT = ("under_birth_ages", "counted", "children_may_have_left")',
    ),
    "the coverage table leaves the reason out": (
        '    "children_may_have_left",\n    "counted",\n)',
        '    "counted",\n)',
    ),
    "counts_to has a default": (
        "    counts_to: int\n",
        "    counts_to: int = 49\n",
    ),
    "counts_to can be 50": (
        "<= self.counts_to <= FERTILITY_AGE_HI",
        "<= self.counts_to <= FERTILITY_AGE_HI + 1",
    ),
    "counts_to can be 14": (
        "FERTILITY_AGE_LO <= self.counts_to",
        "FERTILITY_AGE_LO - 1 <= self.counts_to",
    ),
    "True passes as a whole number": (
        "type(self.counts_to) is not int",
        "not isinstance(self.counts_to, int)",
    ),
}


def run():
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", TESTS],
        capture_output=True,
        text=True,
    )
    lines = done.stdout.splitlines()
    failed = [
        line.split("::", 1)[-1][:170]
        for line in lines
        if line.startswith(("FAILED", "ERROR"))
    ]
    whys = [line[:150] for line in lines if re.match(r"E  +\w*(Error|Failed)", line)]
    return failed, whys, lines[-1] if lines else done.stderr[-300:]


def report(title, count=8):
    failed, whys, last = run()
    print(f"{title}: {last}")
    for one in failed[:count]:
        print("    ", one)
    return whys


good = MODULE.read_text()
old = Path("mine/old_module.py").read_text()
MODULE.write_text(old)
print("--- old module as it is")
print(report("no such field")[:3])
print("--- old module that takes counts_to and doesn't use it")
line = "    source: ConventionSource\n"
assert old.count(line) == 1
MODULE.write_text(old.replace(line, line + "    counts_to: int = 49\n"))
report("ignored", 30)
MODULE.write_text(good)
print("--- faults")
report("no fault")
for name, pairs in FAULTS.items():
    text = good
    for a, b in zip(pairs[::2], pairs[1::2], strict=True):
        if text.count(a) != 1:
            print("NOT PLANTED", name, text.count(a))
        text = text.replace(a, b)
    MODULE.write_text(text)
    report(name, 5)
MODULE.write_text(good)
