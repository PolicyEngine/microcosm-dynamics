"""Fit and draw from the forest twice, in two processes, on invented people.

    python forest_check.py one OUT.json      fit, draw, and write the hashes
    python forest_check.py compare A B       exit 1 unless both files agree

Every number is invented. The check also fits with one row moved and with some
amounts changed: the first tells whether row order matters, and the second must
change the draws, or the comparison couldn't see a difference.
"""

import hashlib
import json
import platform
import sys
from importlib.metadata import version

PACKAGES = (
    "numpy",
    "pandas",
    "scipy",
    "scikit-learn",
    "quantile-forest",
    "joblib",
    "threadpoolctl",
    "populace-fit",
    "populace-frame",
)


def invented_pairs(count, seed):
    import numpy as np
    import pandas as pd

    rng = np.random.default_rng(seed)
    later = np.where(
        rng.random(count) < 0.15, 0.0, rng.lognormal(-0.5, 0.8, count)
    )
    earlier = np.where(
        rng.random(count) < np.where(later == 0, 0.6, 0.08),
        0.0,
        np.exp(0.8 * np.log(later + 0.1) + rng.normal(0, 0.4, count)),
    )
    columns = {
        "age": rng.integers(22, 65, count),
        "sex": rng.integers(0, 2, count),
        "later": later,
        "earlier": earlier,
    }
    table = pd.DataFrame(columns).astype(np.float64)
    return table, rng.uniform(0.5, 2.0, count)


def draws(table, weight, new):
    from populace.fit.qrf import RegimeGatedQRF

    model = RegimeGatedQRF(seed=0).fit(
        table, ["age", "sex", "later"], ["earlier"], weights=weight
    )
    return model.predict(new)["earlier"].to_numpy()


def one(out):
    import numpy as np

    result = {
        "python": platform.python_version(),
        "versions": {name: version(name) for name in PACKAGES},
        "sizes": {},
    }
    for count in (400, 2000, 6000):
        table, weight = invented_pairs(count, count)
        new = invented_pairs(1500, count + 1)[0].drop(columns="earlier")
        base = draws(table, weight, new)
        order = np.roll(np.arange(count), 1)
        moved = draws(
            table.iloc[order].reset_index(drop=True), weight[order], new
        )
        changed = table.copy()
        changed.loc[changed.index[:20], "earlier"] += 1.0
        assert np.isfinite(base).all() and (base >= 0).all()
        assert 0 < (base == 0).mean() < 1
        result["sizes"][str(count)] = {
            "draws": hashlib.sha256(base.astype("<f8").tobytes()).hexdigest(),
            "again": np.array_equal(base, draws(table, weight, new)),
            "row_order_matters": not np.array_equal(base, moved),
            "change_is_seen": not np.array_equal(
                base, draws(changed, weight, new)
            ),
        }
    text = json.dumps(result, indent=1, sort_keys=True)
    with open(out, "w") as handle:
        handle.write(text)
    print(text)


def compare(first, second):
    with open(first) as a, open(second) as b:
        a, b = json.load(a), json.load(b)
    same = a == b
    seen = all(s["again"] and s["change_is_seen"] for s in a["sizes"].values())
    print("two processes agree:", same)
    print("each repeat agrees, and a changed amount is seen:", seen)
    return 0 if same and seen else 1


if __name__ == "__main__":
    if sys.argv[1] == "one":
        one(sys.argv[2])
    else:
        sys.exit(compare(sys.argv[2], sys.argv[3]))
