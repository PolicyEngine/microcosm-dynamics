"""Plant one fault at a time and name the tests that fail."""
import re, subprocess, sys
from pathlib import Path

S = "src/populace_dynamics/engine/"
DI, ED = S + "di_entitlement.py", S + "entrant_domains.py"
T = "tests/test_di_entitlement_domains.py"
FAULTS = [
 ("false is a value too", ED, "        not (booleans and isinstance(value, (bool, np.bool_)) and not value)\n", "        True\n"),
 ("zero passes for false", ED, "        not (booleans and isinstance(value, (bool, np.bool_)) and not value)\n", "        not (booleans and not value)\n"),
 ("booleans read by type alone", ED, "    for column in columns:\n        values = column.dropna()", "    for column in ():\n        values = column.dropna()"),
 ("births asked too", DI, "    if ENTRY_KIND_COLUMN in frame:\n        guessed", "    if False:\n        guessed"),
 ("an emptied column holds no booleans", ED, "                        advanced[column], incumbents[column]\n", "                        advanced[column]\n"),
 ("a missing value isn't filled with false", ED, "                    if boolean and entrants[column].isna().any():", "                    if False:"),
 ("lost kinds count as births", DI, "            ~frame[ENTRY_KIND_COLUMN]\n            .isin((ENTRY_KIND_BIRTH,))", "            ~frame[ENTRY_KIND_COLUMN]\n            .isin((ENTRY_KIND_BIRTH, None))"),
 ("a held-out claim is checked as a written column", ED, "elif column not in _SETTLED_BY_CONVERSION:", "else:"),
]
for name, path, old, new in FAULTS:
    text = Path(path).read_text()
    if text.count(old) != 1:
        print("NOT PLANTED", name, text.count(old)); continue
    Path(path).write_text(text.replace(old, new))
    try:
        done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", T], capture_output=True, text=True, timeout=120)
        failed = sorted(set(re.findall(r"^FAILED \S+?::(\w+)", done.stdout, re.M)))
        print(name, "->", ", ".join(failed[:2]) or "SURVIVES " + done.stdout.strip().splitlines()[-1], f"({len(failed)})")
    except subprocess.TimeoutExpired:
        print(name, "-> TIMEOUT")
    finally:
        Path(path).write_text(text)
