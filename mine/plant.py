"""Plants one fault at a time, runs the tests, and takes it out again."""
import re, subprocess, sys
from pathlib import Path

CODE = Path("src/populace_dynamics/joined/living_homes.py")
FAULTS = {
    "m5 the highest id draws": [("draws[home] = min(person", "draws[home] = max(person")],
    "m6 a later home of arrivals": [("settled = lived_in[\"new\"] & (lived_in[\"year\"] == first)", "settled = lived_in[\"new\"]")],
    "m8 a married sibling of 17 takes in": [("        if town.age[one] >= _GROWN:\n            for parent", "        if not town.child[one]:\n            for parent")],
    "m9 the second parent takes in": [("town.now[town.parents[one][0]]", "town.now[town.parents[one][-1]]")],
    "m12 a death unseen": [("(year[1:] == year[:-1] + 1)", "(year[1:] >= year[:-1])")],
    "m13 the oldest by id among equals": [("key=lambda one: (self.born[one], self.ids[one])", "key=lambda one: self.born[one]")],
    "m14 the log keeps a refused year": [("        town.check_new_numbers()\n", "        if self.log is not None:\n            self.log[town.year] = town.moves()\n        town.check_new_numbers()\n")],
    "m15 one parent makes the couple's home": [("        if town.with_parent[one] and town.with_parent[two]:", "        if town.with_parent[one] or town.with_parent[two]:")],
}


def tests(which):
    out = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider",
         "-p", "no:warnings", "--tb=no", "-rf", "-k", which,
         "tests/joined/test_living_homes.py"], capture_output=True, text=True)
    text = out.stdout + out.stderr
    found = sorted(set(re.findall(r"FAILED \S+::(\w+)", text)))
    return found, (text.strip().splitlines() or ["?"])[-1]


good = CODE.read_text()
for name, changes in FAULTS.items():
    bad = good
    for old, new in changes:
        if bad.count(old) != 1:
            print("CANNOT PLANT", name, bad.count(old)); break
        bad = bad.replace(old, new)
    else:
        try:
            CODE.write_text(bad)
            found, last = tests("not drawn_towns")
        finally:
            CODE.write_text(good)
        print(name, "->", (", ".join(found) or "LIVES")[:330], "|", last[:60], flush=True)
print("last:", tests("not drawn_towns"))
