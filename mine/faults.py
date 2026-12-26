"""Plant one fault at a time and name the test that sees it."""
import re
import subprocess
import sys
from pathlib import Path

S = "src/populace_dynamics/"
B, P, D, G = S + "benefit_rules.py", S + "projected_deaths_check.py", S + "disabled_worker_deaths_check.py", "tests/test_old_benefit_rules.py"
T = {B: "tests/test_benefit_rules.py", P: "tests/test_projected_deaths_check.py", D: "tests/test_disabled_worker_deaths_check.py", G: G}
FAULTS = [
    ("death: credits from the insured month alone", B, "    months = min(death, _AGE_70) - max(fra, insured_from)", "    months = min(death, _AGE_70) - (insured_from if insured_from > 744 else fra)"),
    ("claim: credits from the insured month alone", B, "    months = min(claim, _AGE_70) - max(fra, insured_from)", "    months = min(claim, _AGE_70) - (insured_from if insured_from > 744 else fra)"),
    ("a cut for a claim after FRA too", B, "    if claim < fra:\n        return 1 - ", "    if claim < max(fra, insured_from):\n        return 1 - "),
    ("cut counted to the insured month", B, "_own_reduction(fra - claim, params)", "_own_reduction(fra - max(claim, insured_from + 1), params)"),
]
only = sys.argv[1:]
for name, path, old, new in FAULTS:
    if only and name not in only:
        continue
    kept = Path(path).read_text()
    if kept.count(old) != 1:
        print("NOT PLANTED", name, kept.count(old))
        continue
    Path(path).write_text(kept.replace(old, new))
    run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "--no-header", "-p", "no:cacheprovider", "-k", "not test_no_new_user and not test_the_helper_has_an_argument", T[path]], capture_output=True, text=True)
    seen = re.findall(r"^(?:FAILED|ERROR) \S+?::(\w+)", run.stdout, re.M)
    print("caught  " if run.returncode == 1 and seen else f"SURVIVED {run.returncode}", name, "|", *seen[:1], flush=True)
    Path(path).write_text(kept)
