"""Take the last repair out, and see its test fail."""
import subprocess
from pathlib import Path

A = Path("src/populace_dynamics/income_resources/ssi/account_values.py")
text = A.read_text()
new = "retirement_accounts=tuple(person.retirement_accounts)"
assert text.count(new) == 1
A.write_text(text.replace(new, "retirement_accounts=person.retirement_accounts"))
print(subprocess.run("python -m pytest -q -p no:cacheprovider --tb=line tests/income_resources/test_ssi_account_values.py | tail -3", shell=True, capture_output=True, text=True).stdout)
A.write_text(text)
