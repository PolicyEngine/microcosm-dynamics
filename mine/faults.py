"""Put each fault in, run the named test, and take the fault out again."""

import subprocess
import sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/earnings_record.py")
TESTS = "tests/test_earnings_record.py"
FAULTS = {
    "net loss cut by the factor": (
        "    if business > 0:\n        business *= factor\n",
        "    business *= factor\n",
        "test_case_2",
    ),
    "State job left out of the earnings test": (
        '        if part.earnings_test == "counts":\n',
        '        if part.earnings_test == "counts" and not (\n'
        '            part.kind == "wage" and part.coverage == "noncovered"\n'
        "        ):\n",
        "test_case_1",
    ),
    "400 dollar threshold used in the earnings test": (
        "        business *= factor\n",
        "        business *= factor\n"
        "        if business < parameters.se_threshold_cents:\n"
        "            business = Fraction()\n",
        "test_case_3",
    ),
    "yearly maximum used in the earnings test": (
        '    wages = sums["wage"]\n',
        '    wages = min(sums["wage"], parameters.taxable_maximum_cents)\n',
        "test_case_4",
    ),
    "missing amount read as 0": (
        "        if self.amount_cents is not None:\n",
        "        if self.amount_cents is None:\n"
        '            object.__setattr__(self, "amount_cents", 0)\n'
        "        if self.amount_cents is not None:\n",
        "test_case_6",
    ),
}


def run(name):
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "--tb=line", TESTS, "-k", name],
        capture_output=True, text=True,
    )
    return done.returncode, done.stdout


clean = MODULE.read_text()
bad = 0
for fault, (old, new, test) in FAULTS.items():
    assert clean.count(old) == 1, (fault, clean.count(old))
    before, _ = run(test)
    MODULE.write_text(clean.replace(old, new))
    try:
        named, output = run(test)
        _, everything = run("test_")
    finally:
        MODULE.write_text(clean)
    after, _ = run(test)
    caught = (before, named, after) == (0, 1, 0)
    bad += not caught
    print(f"\n## {fault}: {'CAUGHT' if caught else 'MISSED'} by {test}")
    print(f"clean {before}, with the fault {named}, clean again {after}")
    print("\n".join(
        line for line in output.splitlines()
        if line.startswith(("FAILED", "E ")) or "Error" in line
    ))
    print("whole file:", everything.strip().splitlines()[-1])
sys.exit(bad)
