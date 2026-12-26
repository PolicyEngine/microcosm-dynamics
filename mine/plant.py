"""Plants one fault at a time, runs the tests, and takes it out again."""
import re, subprocess, sys
from pathlib import Path

CODE = Path("src/populace_dynamics/joined/living_homes.py")
FAULTS = {
    "p1 highest number plus one": [("self.year * HOME_NUMBER_STEP + lowest, why", "max(self.old) + 1, why")],
    "p2 orphans stay put": [("alone = [o for o in town.everybody if town.now[o] not in adults]",
        "alone = [o for o in town.everybody if town.now[o] not in adults and (town.parents[o] or not town.known[o])]")],
    "p3 householder is the lowest id": [("    for one in town.by_age(town.everybody):\n        head.setdefault", "    for one in sorted(town.everybody, key=town.ids.__getitem__):\n        head.setdefault")],
    "p4 a move out unseen": [('left = rows.loc[~will_stay, place]', 'left = rows.loc[~will_stay & (year < 0), place]')],
    "p5 a home is one family": [("        for parent in town.known[one]:\n            above[top(person(one))]", "        above[top(person(one))] = top((home, -1))\n        for parent in town.known[one]:\n            above[top(person(one))]")],
    "p6 the second parent": [("        for parent in town.parents[one]:\n            if town.old", "        for parent in town.parents[one][::-1]:\n            if town.old")],
    "p7 children first": [("        in_a_couple |= _part_couples", "        _go_along(town)\n        in_a_couple |= _part_couples"), ("        town.check_new_numbers()\n        _go_along(town)\n", "        town.check_new_numbers()\n")],
    "p8 homes one by one": [("    for one in town.by_age(alone):", "    for one in sorted(town.by_age(alone), key=lambda o: town.old[o]):"),],
    "o1 one of the two in the ages": [("            and low <= town.age[one] <= high\n            and low <= town.age[two] <= high", "            and (low <= town.age[one] <= high or low <= town.age[two] <= high)")],
    "o2 a rounded draw at most the chance": [("if number < chance * 2.0**64:", "if number / 2**64 <= chance:")],
    "o3 only living parents make siblings": [("grown = [eldest[p] for p in town.known[one] if p in eldest]", "grown = [eldest[p] for p in town.known[one] if p in eldest and p in town.place]")],
    "o4 the remarried found another home": [("        if town.spouse[goes] is None:\n", "        if town.spouse[goes] is None or town.now[goes] != town.old[goes]:\n")],
    "o5 arrivals are a change": [('settled = lived_in["new"] & (lived_in["year"] == first)', 'settled = lived_in["new"] & (lived_in["year"] < first)')],
    "o6 a couple in two homes is one family": [("if spouse is not None and town.old[spouse] == home:", "if spouse is not None:")],
    "o7 the lot without the draw": [("                *(seed, \"foster home\", draws[town.now[one]]),\n                year=town.year,\n                draw=draw,", "                *(seed, \"foster home\", draws[town.now[one]]),\n                year=town.year,")],
    "o8 a married person of 17 is a child": [('age < _GROWN and status != "married"', "age < _GROWN")],
    "o9 the lot by the child": [("draws[town.now[one]]", "town.ids[one]")],
    "o10 whoever parted is asked too": [("            and one not in in_a_couple\n", "")],
    "o11 weddings unseen": [("changes = pd.concat(", "changes = pd.concat("), (", came, _of_couples(rows, couples)]", ", came]")],
    "o12 the higher id goes always": [("goes = one if first else two", "goes = two")],
    "o13 a taken number goes through": [("            {\n                \"HOME_NUMBER_TAKEN\": [\n                    founder >= HOME_NUMBER_STEP\n                    or ", "            {\n                \"HOME_NUMBER_TAKEN\": [\n                    founder >= HOME_NUMBER_STEP and ")],
    "o14 married people count as asked": [("            and town.status[one] != \"married\"\n            and town.with_parent", "            and town.with_parent")],
    "o15 an old sibling by the first parent only": [("            for parent in town.known[one]:\n                eldest", "            for parent in town.known[one][:1]:\n                eldest")],
    "o16 a birth is a change": [("later & ~stayed & ~born, place", "later & ~stayed, place")],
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
