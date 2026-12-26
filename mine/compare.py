"""Hash what frames of made-up people give, to compare two states of the code."""
import hashlib
from functools import partial

import numpy as np
import pandas as pd

import tests.test_di_entitlement_domains as T

out = {}


def sha(frame):
    text = frame.to_csv(lineterminator="\n").encode()
    return hashlib.sha256(text).hexdigest()


mixed = T.mixed()
for keyed in (True, False):
    kept = T.step(mixed, 2026, incidence=0.3, recovery=0.4, log={}, keyed=keyed)
    out[f"PIN mixed keyed={keyed}"] = sha(kept)
    many = hashlib.sha256()
    for seed in range(25):
        some = mixed.sample(frac=0.7, random_state=seed)
        log = {}
        got = T.step(some, 2026, incidence=0.3, recovery=0.4, log=log, keyed=keyed, seed=seed)
        many.update(sha(got).encode() + sha(log[2026]).encode())
    out[f"many keyed={keyed}"] = many.hexdigest()[:16]
context = type(T.keyed_context([1], year=2026))(1, 2026, 0, {})
before = mixed.assign(year=2025, age=2025 - mixed["birth_year"])
for seed in range(5):
    got = T.di.apply_di_aware_mortality(
        before, context, np.random.default_rng(seed),
        population_model=T.flat_mortality(0.4),
        rates=T.invented_rates(death=0.6, spec=T.EXPLICIT),
    )
    out[f"deaths {seed}"] = sha(got)[:16]
draw = np.random.default_rng(11)
opening = T.people(range(200), draw.integers(1950, 1995, 200), year=2024)
entries = {
    y: T.people(range(1000 * (y - 2024), 1000 * (y - 2024) + 40), draw.integers(1950, y - 1, 40), year=y - 1, kind=k)
    for y, k in ((2025, T.ENTRY_KIND_IMMIGRANT), (2026, T.ENTRY_KIND_BIRTH), (2028, T.ENTRY_KIND_IMMIGRANT))
}
slices, log, deaths = T.run(
    opening, 2034, T.invented_rates(incidence=0.05, recovery=0.05, spec=T.EXPLICIT), entries, mortality=0.03, claim=True
)
whole = "".join([sha(s) for s in slices] + [sha(log[y]) for y in sorted(log)] + [sha(deaths[y]) for y in sorted(deaths)])
out["loop of ten years with claims"] = hashlib.sha256(whole.encode()).hexdigest()[:16]
for name, value in out.items():
    print(name, value)
