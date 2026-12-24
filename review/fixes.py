"""Trial repairs, laid over the program from outside. Each can be switched on by itself."""
from itertools import combinations
import numpy as np
from populace_dynamics.group_breakdowns import compared_run as cr
LEFT = "all left out"; OLD = dict(hidden=cr._hidden_rows, hide=cr.hide, withhold=cr._withhold)


def hidden_rows(blocks, sample):
    """As before, but a few people without a row count as one more hidden row where the table has a total."""
    keys = [c.key for c in blocks[0].cells]
    for b in blocks: cr._require([c.key for c in b.cells] == keys, "inconsistent groups")
    hidden = {c.key for b in blocks for c in b.cells if cr._small(c)}
    left = [b.lines.get(LEFT) if sample is not None and b.lines and b.table in cr.POVERTY_STATS and b.group in (cr.OWN, cr.COUPLE) else None for b in blocks]
    few = any(m is not None and cr._unsafe_difference(sample, m) for m in left)

    def safe(block, out):
        cells = [c for c in block.cells if c.key in hidden]
        if sample is None or out is None or not few: return not any(c.small() for c in cr._combined(cells, sample))
        return not any(c.small() for c in sample.counts(np.logical_or.reduce([out, *(c.mask for c in cells)])))

    order = sorted(keys, key=lambda key: min(c.n for b in blocks for c in b.cells if c.key == key))
    for key in [k for k in order if k not in hidden]:
        if not (hidden or few) or (len(hidden) + few >= 2 and all(map(safe, blocks, left))): break
        hidden.add(key)
        if len(hidden) * 2 > len(keys): break
    return set(keys) if len(hidden) * 2 > len(keys) else hidden


def sets_of_rows(before, after):
    """Leavers and joiners of two rows or more taken together, all rows included."""
    for table, block in after.items():
        pairs = list(zip(before[table].cells, block.cells, strict=True))
        for size in range(2, len(pairs) + 1):
            for some in combinations(pairs, size):
                old, new = (np.logical_or.reduce([p[i].mask for p in some]) for i in (0, 1))
                yield old & ~new; yield new & ~old


def hide(blocks, sample=None):
    options = {}
    for b in blocks: options.setdefault(b.option, {})[b.table] = b
    kept, dropped = [options[cr.MAIN]], {}
    for name in cr.ALTERNATIVES:
        if name not in options: continue
        new = options[name]
        unsafe = [m for old in kept for m in cr._changes(old, new) if cr._unsafe_difference(sample, m)]
        if unsafe or any(cr._unsafe_difference(sample, m) for old in kept for m in sets_of_rows(old, new)): dropped[name] = unsafe
        else: kept.append(new)
    return cr._hidden_rows([b for t in kept for b in t.values()], sample), dropped


def withhold(blocks, sample):
    """As before. Then, if every case of a group prints a number and 1 to 99 people meet several of them, the last share isn't printed."""
    gone = set(OLD["withhold"](blocks, sample))
    for b in blocks:
        cases = {n: m for n, m in (b.lines or {}).items() if n in cr.CASES}
        if not cases or any((b.group, b.option, n) in gone for n in cases): continue
        several = np.sum(list(cases.values()), axis=0) > 1
        shown = [n for n, m in cases.items() if (m & np.logical_or.reduce(sample.recipients)).any() and not any(0 < (m & r).sum() < 100 for r in sample.recipients)]
        few = any(0 < (m & r).sum() < 100 for m in cases.values() for r in sample.recipients)
        if shown and not few and any(0 < (several & r).sum() < 100 for r in sample.recipients): gone.add((b.group, b.option, shown[-1]))
    return frozenset(gone)


def use(*names):
    cr._hidden_rows = hidden_rows if "left" in names else OLD["hidden"]
    cr.hide = hide if "sets" in names else OLD["hide"]
    cr._withhold = withhold if "cases" in names else OLD["withhold"]
