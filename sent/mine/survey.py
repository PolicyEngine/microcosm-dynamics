"""The loop on other seeds, its counts by year, its time and memory, and the files that it opens."""
import os, resource, sys, time
from collections import Counter

opened = set()
sys.addaudithook(lambda event, args: opened.add(os.path.abspath(os.fsdecode(args[0]))) if event == "open" and isinstance(args[0], (str, bytes, os.PathLike)) else None)
from joined_run_invented import history as back, opening, steps  # noqa: E402
from test_joined_run_loop import each_december_follows  # noqa: E402

SEEDS = range(1, int(sys.argv[1]) + 1) if len(sys.argv) > 1 else range(1, 31)
script, total, compared, passed, times = opening.ten_families(), Counter(), Counter(), [], []
for seed in SEEDS:
    t0 = time.perf_counter()
    tables, start = opening.drawn_opening(seed, script)
    t1 = time.perf_counter()
    run = steps.run_loop(start, seed, script)
    t2 = time.perf_counter()
    book = back.history(start.book, run.slices, run.death_log, seed, script)
    t3 = time.perf_counter()
    times.append((t1 - t0, t2 - t1, t3 - t2))
    opening.same_people(tables, start, script)
    steps.balances(run)
    steps.lives_together(run)
    back.gives_back(book, run.slices)
    back.same_families(book, script)
    compared.update(each_december_follows(run.slices, script, seed))
    counts = steps.by_year(run, leave_out=steps.Script(script)).sum()
    total.update(counts.to_dict())
    now = run.slices[1]
    total["pay in the year of the claim"] += int(((now["claim_year"] == 2025) & (now["earnings"] > 0)).sum())
    try:
        steps.every_step_acts(run, script)
        passed.append(seed)
    except AssertionError as error:
        print("seed", seed, "check 7:", error)
    if seed == 10:
        print("seed 10,", len(tables["household"]), "households;", len(start.first), "people in the first roster,", len(book.people), "in the book")
        print("everybody\n", steps.by_year(run).to_string())
        print("drawn people\n", steps.by_year(run, leave_out=steps.Script(script)).to_string())
        print({what: len(who) for what, who in start.left_out.items()})
        print("book", book.digest())
        now = run.slices[1]
        print("pay of 2025 in the year of the claim:", int(((now["claim_year"] == 2025) & (now["earnings"] > 0)).sum()), "people")
print("seeds", list(SEEDS)[0], "to", list(SEEDS)[-1], "pass checks 1 to 5; check 7 passes for", passed)
print("drawn people in all", dict(total))
print("each December follows from the one before for all seeds; compared", dict(compared))
print("slowest seconds: opening %.2f, loop %.2f, history %.2f" % tuple(max(t[k] for t in times) for k in range(3)))
unit = 1 if sys.platform == "darwin" else 1024
print("peak memory %.0f MB" % (resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * unit / 1e6))
text = {name for name in opened if not name.endswith((".py", ".pyc"))}
roots = tuple({sys.prefix, sys.base_prefix, os.path.dirname(os.__file__), *(p for p in sys.path if p.endswith("site-packages"))})
print("files opened that are no program text and no library:", sorted(name for name in text if not os.path.realpath(name).startswith(tuple(map(os.path.realpath, roots)))))
