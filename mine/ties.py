"""Ties of the new module against a plain loop and over many amounts."""
import numpy as np

from populace_dynamics.harness.career_change_score import _tied

rng = np.random.default_rng(1)
for _ in range(3000):
    n = rng.integers(0, 12)
    values = rng.integers(0, 6, n) * 0.7e-10 + rng.integers(0, 3, n)
    want, last = {}, None
    for value in sorted(values):
        if last is None or value - last > 1e-10:
            head = value
        want[value] = head
        last = value
    assert [want[value] for value in values] == list(_tied(values))
amounts = np.arange(1, 200_001) / 7
levels = np.array([1_300.0, 1_000.0, 1_137.21])
logs = np.log(amounts[:, None] * levels / levels)
tied = _tied(logs.ravel()).reshape(logs.shape)
rounded = np.round(logs, 12)
print("amounts whose three logs don't tie: new",
      int((tied != tied[:, :1]).any(axis=1).sum()), "| rounded to 12",
      int((rounded != rounded[:, :1]).any(axis=1).sum()),
      "| different values", len(np.unique(tied)))
