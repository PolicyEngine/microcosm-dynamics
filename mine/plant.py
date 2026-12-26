"""Plants one fault at a time, runs the tests, and takes it out again."""
import re, subprocess, sys
from pathlib import Path

CODE = Path("src/populace_dynamics/joined/living_homes.py")
FAULTS = {
    "o14 married people count as asked": [("            and town.status[one] != \"married\"\n            and town.with_parent", "            and town.with_parent")],
    "o15 an old sibling by the first parent only": [("            for parent in town.known[one]:\n                eldest", "            for parent in town.known[one][:1]:\n                eldest")],
    "m1 any grown sibling": [("home = town.now[town.by_age(grown)[0]]", "home = town.now[grown[0]]")],
    "m2 wed again to the same one": [(" or town.spouse[one] == two:", ":")],
    "m3 the lower id moves": [("            town.move(two, town.old[one], \"wedding\")", "            town.move(one, town.old[two], \"wedding\")")],
    "m4 the foster homes before the year": [("            town.now[one]\n            for one, two in enumerate", "            town.old[one]\n            for one, two in enumerate")],
    "m5 the highest id draws": [("draws[home] = min(person", "draws[home] = max(person")],
    "m6 a later home of arrivals": [("settled = lived_in[\"new\"] & (lived_in[\"year\"] == first)", "settled = lived_in[\"new\"]")],
    "m7 children by their ids": [("    for one in town.by_age(children):", "    for one in sorted(children, key=town.ids.__getitem__):")],
    "m8 a married sibling of 17 takes in": [("        if town.age[one] >= _GROWN:\n            for parent", "        if not town.child[one]:\n            for parent")],
    "m9 the second parent takes in": [("town.now[town.parents[one][0]]", "town.now[town.parents[one][-1]]")],
    "m10 a home without somebody married": [("adults = {town.now[o] for o in town.everybody if not town.child[o]}", "adults = {town.now[o] for o in town.everybody if town.age[o] >= _GROWN}")],
    "m11 divorced in two homes": [("        if town.old[one] != town.old[two] or", "        if")],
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
            if not found:
                found, last = tests("drawn_towns")
                name = "(only the drawn towns) " + name
        finally:
            CODE.write_text(good)
        print(name, "->", (", ".join(found) or "LIVES")[:330], "|", last[:60], flush=True)
print("last:", tests("not drawn_towns"))
