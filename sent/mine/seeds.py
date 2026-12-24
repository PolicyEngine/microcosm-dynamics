"""INVENTED DATA. A second way from the loop's rosters to the book, on many seeds.

Usage: seeds.py KIND FIRST LAST PROCESSES. KIND is plain (the program's rates) or busy (raised rates).
"""
import collections, os, sys, time
from concurrent.futures import ProcessPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import audit  # noqa: E402
import mine  # noqa: E402
from joined_run_invented import history as theirs, opening, steps  # noqa: E402

BUSY = dict(death=0.001, divorce=0.25, pairing=0.6, birth=0.5, other_birth=0.05, award=0.08)
HOMES = int(os.environ.get("HOMES", "60"))


def one(job):
    kind, seed = job
    t, said, note = time.time(), [], collections.Counter()
    try:
        script = opening.ten_families()
        tables, start = opening.drawn_opening(seed, script, HOMES)
        run = steps.run_loop(start, seed, script, steps.Rates(**BUSY) if kind == "busy" else None)
        args = start.book, run.slices, run.death_log, seed, script
        book = theirs.history(*args)
        d = mine.differences(mine.my_history(*args), mine.as_plain(book))
        k = dict(tables=tables, open_book=start.book, slices=run.slices, log=run.death_log, book=book,
                 panels=[x.authoritative_marital_state.panel for x in run.result.projection.traces],
                 events=[(e.kind.value, int(e.year), int(e.person_id)) for e in run.result.events])
        note = audit.audit(k, script, said.append)
        steps.balances(run), steps.lives_together(run), theirs.gives_back(book, run.slices), theirs.same_families(book, script)
        # The same rows in another order, everywhere.
        mix = lambda t: t.sample(frac=1, random_state=seed).reset_index(drop=True)
        def shuffled(b):
            return opening.Lives(*(mix(getattr(b, n)) for n in ("people", "marriages", "careers", "homes")), known_through=b.known_through)
        again = theirs.history(shuffled(start.book), [mix(s) for s in run.slices][::-1], {y: mix(f) for y, f in run.death_log.items()}, seed, shuffled(script))
        if again.digest() != book.digest():
            said.append("another order of rows gives another book")
        hand = set(script.people["person_id"])
        for r in mine.rows_of(book.people):
            if r["person_id"] not in hand:
                for what, cell in (("birth", "birth_month"), ("death", "death_month"), ("award", "award_month")):
                    m = mine.number(r[cell])
                    if m is not None and m // 12 > 2024:
                        note[f"month {what} {m % 12 + 1:02d}"] += 1
        for r in mine.rows_of(book.marriages):
            if r["person_id"] < r["spouse_person_id"] and r["person_id"] not in hand:
                if r["start_month"] // 12 > 2024:
                    note[f"month wedding {r['start_month'] % 12 + 1:02d}"] += 1
                e = mine.number(r["end_month"])
                if r["ended"] == "divorce" and e // 12 > 2024:
                    note[f"month divorce {e % 12 + 1:02d}"] += 1
    except Exception as error:  # noqa: BLE001
        import traceback
        d = [f"STOPS {type(error).__name__}: {str(error)[:200]} | {traceback.format_exc().splitlines()[-3].strip()[:120]}"]
    return seed, d, said, note, time.time() - t


if __name__ == "__main__":
    kind, first, last, procs = sys.argv[1], *map(int, sys.argv[2:5])
    total, bad, slow = collections.Counter(), 0, 0
    with ProcessPoolExecutor(procs) as pool:
        for seed, d, said, note, took in pool.map(one, [(kind, s) for s in range(first, last + 1)]):
            total.update({k: v for k, v in note.items() if not k.startswith("  ")})
            slow = max(slow, took)
            if d or said:
                bad += 1
                said15 = [s for s in said if "marries in 2022" not in s and "years older" not in s]
                total["complaints about a wedding of 2022, sides"] += sum("marries in 2022" in s for s in said)
                total["a parent under 16 years older, by months"] += sum("years older" in s for s in said)
                if d or said15:
                    print(kind, seed, "differences", len(d), d[:2], "wrong", len(said15), said15[:3])
            shown = [k.strip() for k in note if k.startswith("  ")]
            if shown and total["shown"] < 6:
                total["shown"] += 1
                print(kind, seed, "siblings close together:", shown[:3])
    print(kind, f"seeds {first} to {last}: slowest {slow:.1f} s")
    plain = {k: v for k, v in sorted(total.items()) if not k.startswith("month ")}
    print(plain)
    for what in ("birth", "death", "award", "wedding", "divorce"):
        print("months of", what, [total[f"month {what} {n:02d}"] for n in range(1, 13)])
