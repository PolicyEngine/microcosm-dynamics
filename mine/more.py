"""Put further faults in, one at a time; the test file must catch each."""

import re
import subprocess
import sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/earnings_record.py")
FAULTS = {
    "church factor left out": ('sums["church_wage"] * factor', 'sums["church_wage"]'),
    "church pay offsets a business loss": (
        "    if business > 0:\n",
        '    if business + sums["church_wage"] > 0:\n',
    ),
    "excluded part counted": ('if part.earnings_test == "counts":', 'if part.earnings_test != "unresolved":'),
    "unresolved list in the caller's order": (
        "in sorted(parts, key=lambda part: part.part_id)", "in parts"),
    "thresholds kept for pay of unknown type": (
        "se_threshold_cents=0, church_threshold_cents=0", "se_threshold_cents=parameters.se_threshold_cents"),
    "church threshold kept": ("se_threshold_cents=0, church_threshold_cents=0", "se_threshold_cents=0"),
    "business threshold kept": ("se_threshold_cents=0, church_threshold_cents=0", "church_threshold_cents=0"),
    "thresholds dropped for an unknown zero": (
        "        and part.amount_cents > 0\n", "        and part.amount_cents >= 0\n"),
    "thresholds dropped for an unknown loss": ("        and part.amount_cents > 0\n", ""),
    "least and most exchanged": ("if gain != gains_covered:", "if gain == gains_covered:"),
    "unknown loss as a wage": ('"covered_wage" if gain else "covered_self_employment"', '"covered_wage"'),
    "unknown gain as a business": ('"covered_wage" if gain else "covered_self_employment"', '"covered_self_employment"'),
    "church unit left out": ('"church_employee" if part.kind == "church_wage" else "ordinary"', '"ordinary"'),
    "coverage left out of unresolved": ('        open_questions.add("coverage_unresolved")\n', "        pass\n"),
    "part ID twice": ("if len({part.part_id for part in self.parts}) != len(self.parts):", "if False:"),
    "known zero with parts": ("if self.known_zero and self.parts:", "if False:"),
    "weight unchecked": ("if weight <= 0:", "if False:"),
    "person-year twice": ("if key in by_key:", "if False:"),
    "monthly wages unchecked": ("if sum(wages_by_month) != test.wages:", "if False:"),
    "covered wage unresolved in the test": (
        'self.coverage == "covered_wage"\n            and', 'self.coverage == ""\n            and'),
    "refusal order: no record reads as zero": ("if not pay.parts and not pay.known_zero:", "if False:"),
    "parameters unchecked in a refused year": ("    _require_type(parameters, PayrollParameters)\n", ""),
    "dollars left as cents": ("test.net_self_employment / 100", "test.net_self_employment"),
    "carry flag lost": ("        pay.odd_year_carry_affected,\n", "        False,\n"),
}


def run():
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no",
         "tests/test_earnings_record.py"], capture_output=True, text=True)
    failed = sorted(set(re.findall(r"^(?:FAILED|ERROR) \S+?::(\w+)", done.stdout, re.M)))
    return done.returncode, failed


clean = MODULE.read_text()
assert run()[0] == 0
missed = 0
for fault, (old, new) in FAULTS.items():
    if clean.count(old) != 1:
        print(f"NOT PLANTED ({clean.count(old)}): {fault}")
        missed += 1
        continue
    MODULE.write_text(clean.replace(old, new))
    try:
        code, failed = run()
    finally:
        MODULE.write_text(clean)
    missed += code != 1
    print("CAUGHT" if code == 1 else "MISSED", f"{fault}: {len(failed)}", *failed[:3])
assert run()[0] == 0
sys.exit(missed)
