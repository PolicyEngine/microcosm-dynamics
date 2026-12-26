"""Run the new tests on the draft's modules, which lack three names."""

import re
import shutil
import subprocess
from collections import Counter
from pathlib import Path

S = "src/populace_dynamics/income_resources/ssi/"
T = "tests/income_resources/test_ssi_"
NAMES = ("account_values.py", "person_status.py")
for name in NAMES:
    shutil.copy(S + name, "/tmp/" + name)
    shutil.copy("old/" + S + name, S + name)
path = Path(S + "account_values.py")
text = path.read_text()
line = "    separated_from_employer: bool | None\n"
assert text.count(line) == 1
text = text.replace(line, line + "    withdrawals: float | None = 0\n")
rule = "withdrawal_from_counted_account_is_not_income"
path.write_text(text + f'\n\nWITHDRAWAL_RULE = "{rule}"\n')
path = Path(S + "person_status.py")
path.write_text(path.read_text() + "\n\ncount_rules = count_people\n")
for name in ("account_values", "person_status"):
    out = subprocess.run(
        f"python -m pytest -q -p no:cacheprovider --tb=no -rf {T}{name}.py",
        shell=True, capture_output=True, text=True,
    ).stdout
    failed = Counter(re.findall(r"^FAILED \S+::(\w+)", out, re.M))
    print(name, out.strip().splitlines()[-1])
    print("  " + ", ".join(f"{k} {v}" for k, v in failed.items()))
for name in NAMES:
    shutil.copy("/tmp/" + name, S + name)
