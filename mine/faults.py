"""Plants a fault in place, runs the piece's quick tests, names what caught it, takes it out."""
import re, subprocess, sys
from pathlib import Path
LIVE = Path("src/populace_dynamics/open_population/coming_of_age.py")
TESTS = "tests/open_population/test_coming_of_age.py"
CLEAN = LIVE.read_text()
F = [
 ("ages over 99 counted as 99", "            age[came].tolist(),", "            np.minimum(age[came], 99).tolist(),"),
 ("answers kept by id between calls", "        lost[process] = _flags", "        for row in np.flatnonzero(came):\n            let_in[row] |= _KEPT.setdefault((process, int(table['person_id'].array[row])), bool(let_in[row]))\n        lost[process] = _flags"),
 ("rows come back sorted by person", "        out[column] = cells[column]\n    return out\n", "        out[column] = cells[column]\n    return out.sort_values('person_id')\n"),
 ("weights read in single precision", '        weight = _real_array(table["weight"].array[came], "weight")', '        weight = _real_array(table["weight"].array[came], "weight").astype("float32")'),
 ("an arrival's true marker stays", "_flags(table, marker) & ~let_in", "_flags(table, marker) & ~(let_in & birth)"),
 ("a true in a nullable column isn't seen", "        return _true_flags(table, column)\n", "        if column in table and table[column].dtype != bool:\n            return np.zeros(len(table), dtype=bool)\n        return _true_flags(table, column)\n"),
 ("a contradiction about weddings passes", "    if both.any():", "    if both.any() and process != 'marital':"),
]
def run():
    done = subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", "-rfE", TESTS, "-k", "not four_closed"], capture_output=True, text=True)
    names = [re.sub(r"\[.*", "", l.split("::")[1].split(" ")[0]) for l in done.stdout.splitlines() if l.startswith(("FAILED", "ERROR")) and "::" in l]
    return done.returncode, names, done.stdout.strip().splitlines()[-1]
print("clean:", run()[2])
for name, old, new in F:
    if CLEAN.count(old) != 1:
        print(name, "NOT PLANTED", CLEAN.count(old)); continue
    text = CLEAN.replace(old, new)
    if "_KEPT" in new: text = text.replace("CLOSED = _Door.CLOSED\n", "CLOSED = _Door.CLOSED\n_KEPT = {}\n", 1)
    LIVE.write_text(text)
    try: code, names, last = run()
    finally: LIVE.write_text(CLEAN)
    print(f"{name}: {'CAUGHT' if code == 1 and names else 'SURVIVED'} by {sorted(set(names))} ({last})")
print("clean again:", LIVE.read_text() == CLEAN)
