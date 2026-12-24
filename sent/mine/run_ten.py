import sys, io, contextlib
if "--here" in sys.argv: import env
import law, ten, bridge
table, dropped = bridge.start(ten.PEOPLE, ten.LEVEL)
print("dropped", dropped, "(pairs); typed", ten.DROPPED, "people")
text = io.StringIO()
with contextlib.redirect_stdout(text):
    done = bridge.go(table, ten.RATES, ten.DEAD, {61}, set(), ten.UNLINKED, links_dropped=dropped)
bad = 0
for (y, i), cells in ten.WANT.items():
    row = done.tables[y].set_index("person_id").loc[i]
    for c, w in cells.items():
        if not bridge.same(row[c], w):
            bad += 1; print("typed answer differs", y, i, c, "got", row[c], "typed", w)
for y, gone in ten.GONE.items():
    assert not gone & set(done.tables[y].person_id), y
print("typed cells", sum(map(len, ten.WANT.values())), "wrong", bad)
now, _, _ = law.first(ten.PEOPLE, ten.LEVEL)
mine, changes = {2024: now}, {}
for y in bridge.YEARS:
    now, changes[y] = law.year(now, y, ten.DEAD[y], ten.RATES[y - 1], ten.RECOVERS, ten.UNLINKED)
    mine[y] = now
print("all cells:", *[(len(d), n) for d, n in (bridge.differences(done.tables, mine), bridge.change_differences(done.changes, changes))])
for d in bridge.differences(done.tables, mine)[0][:20] + bridge.change_differences(done.changes, changes)[0][:20]: print(d)
if "--print" in sys.argv: print(text.getvalue())
