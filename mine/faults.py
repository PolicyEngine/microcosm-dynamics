"""Plant one fault after another in this copy, and name the tests that fail."""
import re, subprocess, sys
from pathlib import Path
FILE = Path("src/populace_dynamics/open_population/living_marriages.py")
TEXT = FILE.read_text()
FAULTS = {
 "whoever came in an earlier year is still new": ("            if when == year:\n                flows.came.add(person)", "            flows.came.add(person)"),
 "another exit counts as a death": ("if event.kind is PopulationEventKind.DEATH:", "if event.kind in (PopulationEventKind.DEATH, PopulationEventKind.OTHER_EXIT):"),
 "a wedding this year is refused": ("_known(since > year)", "_known(since >= year)"),
 "a wedding in the first roster's year is refused": ('rows["start_month"] // 12 > year', 'rows["start_month"] // 12 >= year'),
 "any ledger will do": ("if self.ledger is not None and not isinstance(", "if False and not isinstance("),
 "a departure hides a later death": ("((lost.died, flows.dead), (lost.left, flows.left))", "((lost.left, flows.left), (lost.died, flows.dead))"),
 "ids of the ledger aren't checked": ('person = plain_int(event.person_id, "an event\'s person id")', "person = event.person_id"),
 "spouse_absent isn't asked": ("            & ~abroad\n        )", '            & ~abroad\n            & ~_known(state["no_link_reason"].isin(["spouse_absent"]))\n        )'),
}
only = sys.argv[1:]
for name, (old, new) in FAULTS.items():
    if only and not any(o in name for o in only): continue
    assert TEXT.count(old) == 1, (name, TEXT.count(old))
    FILE.write_text(TEXT.replace(old, new))
    try:
        out = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:warnings", "--tb=no", "-rf", "-k", "not drawn_histories", "tests/open_population/test_living_marriages.py"], capture_output=True, text=True).stdout
    finally: FILE.write_text(TEXT)
    found = sorted(set(re.findall(r"FAILED \S+::(\w+)", out)))
    print(f"{name}: {', '.join(found) or 'GOT THROUGH'} ({out.strip().splitlines()[-1][:60]})", flush=True)
