"""Plant one fault after another in this copy, and name the tests that fail."""
import re, subprocess, sys
from pathlib import Path
FILE = Path("src/populace_dynamics/open_population/living_marriages.py")
TEXT = FILE.read_text()
FAULTS = {
 "weights added by pandas": ('math.fsum(people.loc[these, "weight"])', 'float(people.loc[these, "weight"].sum())'),
}
def tests(which):
    out = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:warnings", "--tb=no", "-rf", "-k", which, "tests/open_population/test_living_marriages.py"], capture_output=True, text=True).stdout
    return sorted(set(re.findall(r"FAILED \S+::(\w+)", out))), out.strip().splitlines()[-1][:60]
for name, (old, new) in FAULTS.items():
    assert TEXT.count(old) == 1, (name, TEXT.count(old))
    FILE.write_text(TEXT.replace(old, new))
    try:
        found, last = tests("not drawn_histories")
        if not found: found, last = tests("drawn_histories")
    finally: FILE.write_text(TEXT)
    print(f"{name}: {len(found)} {', '.join(found[:2]) or 'GOT THROUGH'} ({last})", flush=True)
