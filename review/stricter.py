"""What it would cost to compare every set of rows of one option with every set of another. Fifths and options by the program."""
import sys
from ordinary import *

tally = Counter()
for seed in range(int(sys.argv[2]), int(sys.argv[3])):
    pop, _ = cut(int(sys.argv[1]), seed); s = cr.Sample.from_population(pop); build = cr.Assignments(REG, pop); f = s.frame; poor = f.poor_baseline.to_numpy(); w = f.weight.to_numpy()
    for g in (cr.OWN, cr.COUPLE):
        blocks = []
        for o in (cr.MAIN, cr.ALL, *([cr.OWN_ONLY] if g == cr.COUPLE else [])):
            a = build.assign(cr.T19, o); masks = [a.mask(g, k) for k in cr._rows(REG, g)]; blocks.append(cr.Block(cr.T19, g, o, [cr.Cell(k, s.counts(m), (), m) for k, m in zip(cr._rows(REG, g), masks)], {}))
        gone = cr.hide(blocks, s)[1]; kept = [b for b in blocks if b.option not in gone]; tally[f"{short(g)} option printed"] += len(kept) - 1
        for b in kept[1:]:
            A, B = ([c.mask for c in x.cells] for x in (blocks[0], b)); few = sure = 0
            for r, q in product(range(1, 6), range(1, 6)):
                for i in combinations(range(5), r):
                    for j in combinations(range(5), q):
                        for old, new in ((np.logical_or.reduce([A[k] for k in i]), np.logical_or.reduce([B[k] for k in j])), (np.logical_or.reduce([B[k] for k in i]), np.logical_or.reduce([A[k] for k in j]))):
                            if cr._unsafe_difference(s, old & ~new): few += 1; sure += w[old & poor].sum() > w[new & poor].sum()
            tally[f"{short(g)}: dropped if every set is compared with every set"] += bool(few); tally[f"{short(g)}: and more poor in the first set than in the second, so some surely moved"] += bool(sure); say(seed, short(g), b.option, "printed; pairs of sets with a small difference", few, "of which with more poor people", sure)
print("STRICTER", sys.argv[1], dict(sorted(tally.items())))
