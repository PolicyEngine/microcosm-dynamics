"""Ordinary populations: what the unchanged and the corrected program hide, drop and withhold, from the same tables."""
import importlib.util, json, sys, time
from collections import Counter
from pathlib import Path
from types import SimpleNamespace as NS
HERE = Path(__file__).resolve().parent; sys.path.insert(0, str(HERE)); sys.modules["reader"] = NS()
import quick, mine
from ordinary import cut, figure, short
from cutlib import *
spec = importlib.util.spec_from_file_location("before_run", HERE / "before/compared_run.py"); old = importlib.util.module_from_spec(spec); sys.modules["before_run"] = old; spec.loader.exec_module(old)
cr._averaged = mine.averaged
cell = NS(statistic=lambda s: NS(statistic=s, value=1.0, uncertainty=dict(sample_sd=1.0, floor=dict(mean=1.0))))
cr.gb.tabulate_projection_breakdown = lambda *a, **k: NS(cell=lambda g, key: cell)
total = Counter()
for want in sys.argv[1:]:
    kind, size, seeds = want.split(":")
    for seed in map(int, seeds.split(",")):
        pop = (cut if kind == "cut" else figure)(int(size), seed, NS()); test = "uniform_cut" if kind == "cut" else "cola"
        res = cr.tabulate(pop, settings(test), REGISTER); told = []
        for what in (old, cr):
            t = time.process_time(); m = what.suppress(res); took = time.process_time() - t
            told.append((m, took))
        a, b = told[0][0], told[1][0]; doc = cr.public_document(res, b, REGISTER)
        try: cr.check_public(doc, res, REGISTER); stop = "no stop"
        except Exception as e: stop = f"STOPS {e}"
        hid = {short(g): (len(a.hidden[g]), len(b.hidden[g])) for g in b.hidden if a.hidden[g] or b.hidden[g]}
        changed = {g: v for g, v in hid.items() if v[0] != v[1]}
        drop = sorted(short(" ".join(k)) for k in b.dropped.keys() - a.dropped.keys()); held = sorted(short(" ".join(k)) for k in b.withheld ^ a.withheld)
        kept = [short(" ".join((b2.option, b2.group))) for b2 in res.blocks if b2.option != cr.MAIN and b2.table != cr.T21 and (b2.group, b2.option) not in b.dropped]
        total[kind, size, "populations"] += 1; total[kind, size, "more options dropped"] += bool(drop); total[kind, size, "other shares withheld"] += bool(held); total[kind, size, stop[:5]] += 1
        for g, v in hid.items(): total[kind, size, f"{g} rows hidden {v[0]} then {v[1]}"] += 1
        for k in kept: total[kind, size, "prints " + k] += 1
        print(kind, size, seed, "| fifths and others hidden, now other than before:", changed, "| newly dropped", drop, "| shares changed", held, "|", stop, "|", [round(x[1], 2) for x in told], flush=True)
print("## SUM"); [print(*k, v) for k, v in sorted(total.items())]
