"""Run slices of compare.py and compare_dates.py with four workers.

    .venv/bin/python -B compare_run.py [--seconds=N] PART YEARS [PART YEARS ...]

With SAMPLE=N, only every Nth slice of a year is run, a different set each year. SMALL=1 cuts
`singles` and `newsingles` into smaller slices and `clashes` to four employers. KEEP is the
share of the contradictory groups that `clashes` keeps. ONLY=17,18 runs those slices alone.
"""
import multiprocessing
import os
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import compare as C  # noqa: E402
import compare_dates as D  # noqa: E402

KEEP = float(os.environ.get("KEEP", "0.02"))
SAMPLE = int(os.environ.get("SAMPLE", "1"))
ONLY = tuple(filter(None, os.environ.get("ONLY", "").split(",")))
WORKERS = int(os.environ.get("WORKERS", "4"))
plain = multiprocessing.get_context
saved = C.is_saved


class Four:
    def __init__(self, context):
        self.context = context

    def Pool(self, _):  # noqa: N802
        return self.context.Pool(WORKERS)


def is_saved(task):
    part, year, piece = task
    if ONLY and piece not in ONLY:
        return True  # left out
    if SAMPLE > 1 and (sorted(C.PARTS[part]).index(piece) + year) % SAMPLE:
        return True  # left out
    return saved(task)


def clashes(year, tally, employer):
    """compare.part_clashes for one employer, drawn with the seed 9000 + year."""
    listed = C.M.fillings

    class One:
        def __getattr__(self, name):
            return getattr(kept, name)

        @staticmethod
        def fillings(y, given):
            return listed(y, {"employer": employer})

    kept = C.M
    C.M = One()
    try:
        C.part_clashes(year, tally, KEEP)
    finally:
        C.M = kept


def pieces(blocks, others, size):
    """One slice for each block of facts and each `size` other facts."""
    return {"%02d%s" % (i, chr(97 + j // size)):
            (lambda y, t, b=block, some=others[j:j + size]: C.part_singles(y, t, [b], some))
            for i, block in enumerate(blocks) for j in range(0, len(others), size)}


C.PARTS.update(D.PARTS)
C.PARTS["clashes"] = C.by_employer(clashes)
# The wrong cell of the control is domestic work, so it needs a private employer.
C.PARTS["control"]["private_person"] = C.listed_by_first(
    lambda y, t: C.part_control(y, t, given={"employer": "private_person"}))
if os.environ.get("SMALL"):
    C.PARTS["singles"] = C.first(pieces(C.OWN, C.V.ALL_NAMES, 12))
    C.PARTS["newsingles"] = pieces(C.OWN, C.NEW_NAMES, 12)
C.is_saved = is_saved
multiprocessing.get_context = lambda kind=None: Four(plain(kind))
if __name__ == "__main__":
    C.main()
