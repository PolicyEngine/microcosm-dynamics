"""Plant one fault at a time and name the tests that fail."""
import re, subprocess, sys
from pathlib import Path

CC = "src/populace_dynamics/career_coverage.py"
PS = "src/populace_dynamics/pay_state.py"
RP = "src/populace_dynamics/group_breakdowns/respondents.py"
A7 = "src/populace_dynamics/estimates/cola_age_profile.py"
GB = "src/populace_dynamics/estimates/group_breakdown.py"
C = ["tests/test_career_coverage.py"]
P = ["tests/test_pay_state.py"]
G = ["tests/group_breakdowns/test_respondents.py"]
FAULTS = [
 ("the most rows in a tie", GB, "            _, n_of_rows = min(\n                (c[key], c[\"rows\"][key]) for c in cells for key in n_keys\n            )", "            n_of_rows = -min(\n                (c[key], -c[\"rows\"][key]) for c in cells for key in n_keys\n            )[1]", G),
 ("no row in a draw is a weight of zero", A7, "        for each in totals.values()\n", "        for each in ([*t, 0.0] if len(t) < 2 else t for t in totals.values())\n", G),
 ("the first reason only", GB, "for reason, rows in sorted(self._reason_rows[dimension].items())", "for reason, rows in sorted(self._reason_rows[dimension].items())[:1]", G),
 ("an entry year of the unknown kind takes pay back", CC, "            object.__setattr__(self, \"entered\", entered)\n", "            object.__setattr__(self, \"entered\", entered)\n            entered += 1\n", C),
]
for name, path, old, new, tests in FAULTS:
    text = Path(path).read_text()
    if text.count(old) != 1:
        print("NOT PLANTED", name, text.count(old)); continue
    Path(path).write_text(text.replace(old, new))
    try:
        done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", *tests], capture_output=True, text=True, timeout=120)
        failed = sorted(set(re.findall(r"^FAILED \S+?::(\w+)", done.stdout, re.M)))
        print(name, "->", ", ".join(failed[:3]) or "NOTHING FAILED " + done.stdout[-200:], f"({len(failed)})")
    finally:
        Path(path).write_text(text)
