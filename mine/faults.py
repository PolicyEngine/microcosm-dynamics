"""Plants one fault at a time, runs the hand tests, and takes it out again."""
import re
import subprocess
from pathlib import Path

CODE = Path("src/populace_dynamics/joined/living_homes.py")
F = {
 "a married person of 17 whose spouse has no row is a child": (
  'age < _GROWN and status != "married"\n            for age, status in zip(self.age, self.status, strict=True)',
  'age < _GROWN and status is None\n            for age, status in zip(self.age, self.spouse, strict=True)'),
 "a married person without a linked spouse is asked": (
  'and town.status[one] != "married"\n            and town.with', 'and town.spouse[one] is None\n            and town.with'),
 "both live with parents and the lower id goes": (
  "first = town.with_parent[two] and not town.with_parent[one]", "first = town.with_parent[two]"),
 "a parent of the same birth year is older": (
  "self.born[parent] >= self.born[one]", "self.born[parent] > self.born[one]"),
 "lives with the first parent alone": (
  "any(self.old[parent] == self.old[one] for parent in both)", "any(self.old[parent] == self.old[one] for parent in both[:1])"),
 "the second parent who takes in": ("town.now[town.parents[one][0]]", "town.now[town.parents[one][-1]]"),
 "foster homes from last December": (
  "            town.now[one]\n            for one, two in enumerate(town.spouse)", "            town.old[one]\n            for one, two in enumerate(town.spouse)"),
 "foster homes from the highest number": ("    foster = sorted(\n        {", "    foster = sorted(reverse=True, key=lambda h: h, iterable=\n        {"),
 "a child follows into a home by its new number": (
  "if town.old[parent] == town.old[one]:\n                town.move", "if town.now[parent] == town.old[one]:\n                town.move"),
 "somebody of 120 is refused": ("_OLDEST = 120", "_OLDEST = 119"),
 "somebody of 121 is taken": ("_OLDEST = 120", "_OLDEST = 121"),
 "the leaving draw ignores the draw index": (
  "            draw=draw,\n        )\n        # The product", "            draw=0,\n        )\n        # The product"),
 "the foster draw ignores the draw index": (
  "                draw=draw,\n            )\n            home = foster", "                draw=0,\n            )\n            home = foster"),
 "a refused town is logged": (
  "        _take_in(town, self.rules, self.seed, draw)\n", "        if self.log is not None:\n            self.log[town.year] = town.moves()\n        _take_in(town, self.rules, self.seed, draw)\n"),
 "divorced who live apart part again": (
  "if town.old[one] != town.old[two] or town.spouse[one] == two:", "if town.spouse[one] == two:"),
 "a grown child goes along": ("children = (one for one in town.everybody if town.child[one])", 'children = (one for one in town.everybody if town.age[one] <= 18 and town.status[one] != "married")'),
 "the first adult of 18 heads the home, by id": (
  "    for one in town.by_age(town.everybody):\n        head.setdefault", "    for one in sorted(town.everybody, key=lambda o: (town.age[o] < 18, town.ids[o])):\n        head.setdefault"),
 "a family with a couple of 17 stays apart": (
  "if town.age[one] >= _GROWN\n    }", "if not town.child[one]\n    }"),
 "a wedding counts for one's home": (
  'on=["other_person_id", "year", "household_id"],', 'on=["other_person_id", "year"], suffixes=("", "_b"),'),
 "a birth into an old home is a change": ("later & ~stayed & ~born, place", "later & ~stayed, place"),
}
F |= {
 "every grown child needs an older parent": ("self.child[one] and self.born[parent]", "self.born[parent]"),
 "the draws of a home by the highest id": ("draws[home] = min(person,", "draws[home] = max(person,"),
 "the oldest sibling of the first parent alone": ("for p in town.known[one] if p in eldest]", "for p in town.known[one][:1] if p in eldest]"),
 "a dead parent ties nobody": ("        for parent in town.known[one]:\n            above", "        for parent in town.known[one]:\n            if parent in town.place: above"),
 "a year away is no absence": (" & (year[1:] == year[:-1] + 1)", ""),
 "a seed of True counts as 1": ('plain_int(self.seed, "seed"))', 'int(self.seed))'),
}
whole = CODE.read_text()
for name, (good, wrong) in F.items():
    if whole.count(good) != 1:
        print("CANNOT PLANT", name, whole.count(good))
        continue
    text = whole.replace(good, wrong)
    text = text.replace("sorted(reverse=True, key=lambda h: h, iterable=", "(lambda h: sorted(h, reverse=True))(")
    CODE.write_text(text)
    out = subprocess.run(["python", "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "-p", "no:warnings", "--tb=no", "-rfE", "-k", "not drawn_towns", "tests/joined/test_living_homes.py"], capture_output=True, text=True).stdout
    hit = re.findall(r"^(?:FAILED|ERROR) \S+?::(\S+)", out, re.M)
    print("caught" if hit else "GOT THROUGH", "|", name, "|", *hit[:1])
CODE.write_text(whole)
