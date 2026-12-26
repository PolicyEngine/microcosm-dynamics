"""Plant one fault at a time and name the tests that fail."""
import re, subprocess, sys
from pathlib import Path

S = "src/populace_dynamics/"
CC, PS, WP = S + "career_coverage.py", S + "pay_state.py", S + "wage_path.py"
RP, A7, GB = S + "group_breakdowns/respondents.py", S + "estimates/cola_age_profile.py", S + "estimates/group_breakdown.py"
T = {CC: "tests/test_career_coverage.py", PS: "tests/test_pay_state.py", WP: "tests/test_wage_path.py"}
G = "tests/group_breakdowns/test_respondents.py"
FAULTS = [
 ("first and last draw only", A7, "math.isclose(min(each), max(each), rel_tol=1e-12)", "math.isclose(each[0], each[-1], rel_tol=1e-12)"),
 ("weights within a tenth are the same", A7, "max(each), rel_tol=1e-12)", "max(each), rel_tol=0.1)"),
 ("first two draws' people only", A7, "            s == person_sets[0] for s in person_sets\n", "            s == person_sets[0] for s in person_sets[:2]\n"),
 ("line separators aren't blanks", RP, "_BLANKS = (\"Cc\", \"Cf\", \"Zl\", \"Zp\", \"Zs\")", "_BLANKS = (\"Cc\", \"Cf\", \"Zs\")"),
 ("links don't chain", RP, "sorted((root(first.setdefault(code, unit)), root(unit)))", "sorted((first.setdefault(code, unit), unit))"),
]
for name, path, old, new in FAULTS:
    text = Path(path).read_text()
    if text.count(old) != 1:
        print("NOT PLANTED", name, text.count(old)); continue
    Path(path).write_text(text.replace(old, new))
    try:
        done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", T.get(path, G)], capture_output=True, text=True, timeout=120)
        failed = sorted(set(re.findall(r"^FAILED \S+?::(\w+)", done.stdout, re.M)))
        print(name, "->", ", ".join(failed[:2]) or "SURVIVES " + done.stdout.strip().splitlines()[-1], f"({len(failed)})")
    except subprocess.TimeoutExpired:
        print(name, "-> TIMEOUT")
    finally:
        Path(path).write_text(text)
