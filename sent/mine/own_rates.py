"""Chances of death worked out from the CSV files with exact fractions."""

import gzip
from decimal import Decimal
from fractions import Fraction as F
from pathlib import Path

S = Path("data/external/tr2026/sources")


def chances(sex, year):
    code = {"female": "F", "male": "M"}[sex]
    kind = "Hist" if year <= 2023 else "Alt2"
    with open(S / f"DeathProbsE_{code}_{kind}_TR2026.csv") as f:
        rows = [r.strip().split(",") for r in f]
    q = [F(Decimal(v)) for r in rows if r[0] == str(year) for v in r[1:121]]
    name = f"PerLifeTables_{code}_{kind}_TR2026.csv.gz"
    with gzip.open(S / name, "rt") as f:
        r = next(r for r in (x.split(",") for x in f) if r[:2] == [str(year), "0"])
    f0 = F(int(r[3]) - int(r[5])) / (int(r[3]) * q[0])
    reach = [F(1)]
    for x in q[:-1]:
        reach.append(reach[-1] * (1 - x))
    lived = [a * (1 - x / 2) for a, x in zip(reach, q, strict=True)]
    lived[0] = 1 - f0 * q[0]
    out = [1 - b / a for a, b in zip(lived[:-1], lived[1:], strict=True)]
    return [float(x) for x in (*out, q[119])], [float(x) for x in lived]
