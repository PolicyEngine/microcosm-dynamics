"""What the tables show for copies in their own and in another cluster."""
import hashlib
import json
import sys

sys.path.insert(0, "tests/group_breakdowns")
import test_respondents as t  # noqa: E402

for kind in t.KINDS:
    for moved in (None, "cluster", "stratum"):
        frame = t.with_copies(t.people(t.SIXTY_EACH))
        if moved:
            copies = frame["support_clone_index"] == 1
            frame.loc[copies, moved] = 3 - frame.loc[copies, moved]
        try:
            table = t._static(frame, kind, design=t.FOUR_CLUSTERS)
        except ValueError as error:
            print(kind, "| moved:", moved, "|", str(error)[:60])
            continue
        for s in table.cell("sex", "female").statistics:
            se = s.uncertainty.get("design_se")
            if se:
                print(kind, "| moved:", moved, "|", s.statistic, "|", se)
tables = list(t._all_tables(t.with_copies(t.people(t.SIXTY_EACH, 7))))
print("raw", hashlib.sha256(repr(tables).encode()).hexdigest())
text = json.dumps([t._rounded(each) for each in tables])
print("rounded", hashlib.sha256(text.encode()).hexdigest())
