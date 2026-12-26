"""New tests on the old code: which of them pass there?"""
import re, subprocess, sys
from pathlib import Path

S = "src/populace_dynamics/"
PATHS = [S + p for p in ("career_coverage.py", "estimates/cola_age_profile.py", "estimates/group_breakdown.py", "group_breakdowns/respondents.py")]
TESTS = ["tests/test_career_coverage.py", "tests/test_pay_state.py", "tests/group_breakdowns/test_respondents.py"]
now = {p: Path(p).read_text() for p in PATHS}
names = lambda text: set(re.findall(r"^def (test_\w+)", text, re.M))
for p in PATHS:
    Path(p).write_text(Path("old", p).read_text())
try:
    for t in TESTS:
        new = names(Path(t).read_text()) - names(Path("old", t).read_text())
        gone = names(Path("old", t).read_text()) - names(Path(t).read_text())
        out = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", t], capture_output=True, text=True, timeout=300).stdout
        failed = set(re.findall(r"^FAILED \S+?::(\w+)", out, re.M))
        print(t, out.strip().splitlines()[-1], "gone:", gone)
        print("  new and pass on old code:", sorted(new - failed))
finally:
    for p, text in now.items():
        Path(p).write_text(text)
