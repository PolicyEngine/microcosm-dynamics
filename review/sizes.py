"""Shares alone, at the sizes of the registered tests: how often a small group can be pinned. Cases come from my invented lives, thinned at random."""
import sys, time
from collections import Counter
sys.argv = [sys.argv[0], "0", *sys.argv[1:]]
import hostile as h
from ordinary import lives
from readers import *
import fix

n, seconds, start = int(sys.argv[2]), float(sys.argv[3]), int(sys.argv[4]); rng = np.random.default_rng([24, 12, 6, n, start]); big = 40000
born = rng.integers(1936, 1946, big) if n < 1000 else rng.integers(1936, 1968, big); t0 = time.time(); tally = Counter(); shown = 0
many = np.array(lives(big, born, born + 67 if n < 1000 else np.full(big, 2010), rng)[4])
while time.time() - t0 < seconds:
    # How common each case is: never, a quarter as often, as often as in my lives, or twice as often.
    keep = rng.choice([0, .25, 1, 2], 8, p=[.25, .25, .35, .15]); chance = np.where(many, keep[:, None], 1.0).prod(0); chance = chance / chance.max()
    who = np.flatnonzero(rng.random(big) < chance); who = rng.choice(who, n, replace=len(who) < n); c = many[:, who]; tally["populations"] += 1
    for on in (False, True):
        fix.use(on); blocks, every, held = h.printed(n, c); word = "repaired" if on else "as it stands"; b = blocks[cr.MAIN]
        # OWN_ONLY isn't printed at these sizes.
        found = pinned({cr.MAIN: b}, c, [every], n); tally[f"{word}: pinned within 50 people"] += bool(found); tally[f"{word}: within 25"] += any(hi - lo < 25 for _, lo, hi, _ in found)
        tally[f"{word}: all left out not printed"] += b[LEFT] == cr.WITHHELD; tally[f"{word}: some case not printed"] += any(b[x] == cr.WITHHELD for x in C)
        if found and not on and shown < 5: shown += 1; say(n, "people", [x if not isinstance(x, str) else "few" if x == cr.FEW else "-" for x in b.values()], found[:3])
print("SIZES", n, dict(sorted(tally.items())))
