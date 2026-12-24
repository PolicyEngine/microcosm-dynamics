"""How long the count takes beside the pricing, on 2,000 drawn families."""

import sys
import time

import numpy as np

sys.path.insert(0, ".")
from tests import test_benefit_totals as t  # noqa: E402

rng = np.random.default_rng(1)
start = time.perf_counter()
families = [t.drawn_family(rng, i, plain=False) for i in range(2000)]
priced = time.perf_counter()
people = t.december(families)
named = time.perf_counter()
lines = t.bt.december_totals(people)
print(
    f"price {priced - start:.2f} s, name {named - priced:.2f} s, "
    f"add up {time.perf_counter() - named:.2f} s, {len(people)} people, "
    f"{len(lines)} lines"
)
