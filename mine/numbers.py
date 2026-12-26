"""The unrounded numbers of a few small tables, one line for each table."""
import sys
from tests.group_breakdowns import test_respondents as t

def floats(x):
    if isinstance(x, dict): return [f for v in x.values() for f in floats(v)]
    if isinstance(x, (list, tuple)): return [f for v in x for f in floats(v)]
    return [x] if isinstance(x, float) else []
frame = t.people(["female"] * 6 + ["male"] * 5, 7)
seeds = (0, 1, 2)
config = t.a7.ColaAgeProfileConfig(draw_indices=(0, 1), floor_seeds=seeds)
made = [t._static(frame, kind, floor_seeds=seeds).as_dict() for kind in t.KINDS]
made += [t._projection(frame, config).as_dict(), t._profile(frame, config)]
for table in made:
    f = floats(table)
    print(len(f), " ".join(repr(x) for x in f) if "all" in sys.argv else "")
