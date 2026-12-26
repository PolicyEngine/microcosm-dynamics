"""Plant one fault at a time and name the tests that fail, in the new test file and in the old one."""
import re
import subprocess
import sys
from pathlib import Path

FRA = Path("src/populace_dynamics/fra68_track/benefits.py")
COLA = Path("src/populace_dynamics/cola_track_a/benefits.py")
NAMES = "[*base.components, *new.components]"
WIDOW = '        elif status == "widowed":'
FAULTS = {
    "names from the reform alone": (FRA, NAMES, "[*new.components]"),
    "converted workers left out": (COLA, 'own.kind != "disabled"', 'own.kind == "retired"'),
    "names from the present law alone": (FRA, NAMES, "[*base.components]"),
    "absent part under reform copied": (FRA, "new.components.get(name, 0.0)", "new.components.get(name, base.components.get(name, 0.0))"),
    "both totals have to be positive": (FRA, "if base_total <= 0 and reform_total <= 0:", "if base_total <= 0 or reform_total <= 0:"),
    "converted under both laws at once": (FRA, "        return self.conversion_year(birth_year) <= int(state[\"year\"])", "        return True"),
    "disabled widows left out": (COLA, WIDOW, WIDOW[:-1] + ' and (own is None or own.kind != "disabled"):'),
    "widows without an own benefit left out": (COLA, WIDOW, WIDOW[:-1] + " and own is not None:"),
    "converted widows left out": (COLA, WIDOW, WIDOW[:-1] + ' and (own is None or own.kind != "converted"):'),
    "widows keep the present span": (FRA, "STATUTORY_MAPPING:\n            return self.params", "STATUTORY_MAPPING:\n            return self.baseline_params"),
    "excess under a dollar dropped": (FRA, "if amounts[0] <= 0:", "if amounts[0] < 1:"),
    "own benefit at the present age": (COLA, "_MONTHS * min(claim_year - birth, 70), birth, self.ctx.params", "_MONTHS * min(claim_year - birth, 70), birth, self.scenario.baseline_params"),
    "still-disabled labeled retired": (FRA, 'record, kind="disabled", component="disabled_worker"', 'record, kind="disabled", component="retired_worker"'),
    "increase reform left on": (FRA, "        self.reform = None\n", ""),
    "yearly parts left monthly": (FRA, '"base": _MONTHS * base.components', '"base": base.components'),
}


def failing(path):
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "standin", "-p", "no:cacheprovider", path], capture_output=True, text=True)
    names = re.findall(r"^(?:FAILED|ERROR) \S+?::(\S+)", done.stdout, re.M)
    return names if done.returncode in (0, 1) else [f"exit {done.returncode}", done.stdout[-600:]]


FILES = (("new", "tests/fra68_track/test_payable_under_either_law.py"), ("old", "tests/fra68_track/test_before.py"))
clean = {tests: failing(tests) for _, tests in FILES}
print("without a fault:", clean)
assert not any(clean.values())
for name, (path, old, new) in FAULTS.items():
    text = path.read_text()
    assert text.count(old) == 1, (name, text.count(old))
    path.write_text(text.replace(old, new))
    for label, tests in FILES:
        found = failing(tests)
        print(f"{name} | {label}:", "CAUGHT by " + ", ".join(found) if found else "SURVIVES")
    path.write_text(text)
