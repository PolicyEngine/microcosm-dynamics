"""Plant one fault after another in this copy, and name the tests that fail."""
import re, subprocess, sys
from pathlib import Path
FILE = Path("src/populace_dynamics/open_population/living_marriages.py")
TEXT = FILE.read_text()
FAULTS = {
 "whoever came in an earlier year is still new": ("            if when == year:\n                flows.came.add(person)", "            flows.came.add(person)"),
 "a wedding this year is refused": ("_known(since > year)", "_known(since >= year)"),
 "a wedding in the first roster's year is refused": ('rows["start_month"] // 12 > year', 'rows["start_month"] // 12 >= year'),
 "any ledger will do": ("if self.ledger is not None and not isinstance(", "if False and not isinstance("),
 "a departure hides a later death": ("((lost.died, flows.dead), (lost.left, flows.left))", "((lost.left, flows.left), (lost.died, flows.dead))"),
 "spouse_absent isn't asked": ("            & ~abroad\n        )", '            & ~abroad\n            & ~_known(state["no_link_reason"].isin(["spouse_absent"]))\n        )'),
 "NEW the first late spouse stays": ('= state["spouse_person_id"]\n    state.loc[rows, "widowhood_year"]', '= state["spouse_person_id"].fillna(state["late_spouse_person_id"])\n    state.loc[rows, "widowhood_year"]'),
 "NEW an unknown spouse abroad doesn't count": ("now = before | state", "now = state"),
 "NEW only open marriages need both rows": ('~both.isin(people.index).all(axis=1)', '~both.isin(people.index).all(axis=1) & marriages["end_month"].isna()'),
 "NEW a widow and a wife of one man pass": ('(alone & _known(link.isin(people["late_spouse_person_id"].dropna())))', "False"),
 "NEW weights added one by one": ('math.fsum(people.loc[these, "weight"])', 'float(sum(people.loc[these, "weight"]))'),
 "NEW too young by the age a year later": ("age < START_AGE", "age + 1 < START_AGE"),
 "NEW a departure ends the wedding year": ('        state.loc[rows, "spouse_person_id"] = pd.NA\n    before', '        state.loc[rows, "spouse_person_id"] = pd.NA\n        state.loc[rows, "marriage_year"] = pd.NA\n    before'),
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
