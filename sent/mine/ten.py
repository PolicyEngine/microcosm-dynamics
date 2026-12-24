"""Cases with amounts typed from the law, worked out before the code was read."""
from fractions import Fraction as F
import sys
from harness import YEARS, project
from homes import person
from own_rules import start

RISES = {2024: "2.5", 2025: "2.8", 2026: "3.6"}


def alone(number, born, sex="male", status="divorced", **cells):
    return person(number, number, born, sex, status, **cells)


def couple(number, one, two, *kids):
    a = person(number, number, *one[:2], "married", **one[2])
    b = person(number + 1, number, *two[:2], "married", **two[2])
    a["spouse"], b["spouse"] = b["id"], a["id"]
    more = [person(number + 2 + i, number, born, "male", **cells) for i, (born, cells) in enumerate(kids)]
    return [a, b, *more]


def paid(kind, full, factor="1"):
    amount = F(full) * F(factor)
    return {kind: amount, "full": F(full), "factor": F(factor),
            "type": "retired_worker" if kind == "ret" else "disabled_worker"}


HOMES = [
    [alone(10, 1950, **paid("ret", 2000))],
    [alone(20, 1958, **paid("dis", 1300))],
    [alone(30, 1970, "female", **paid("dis", 1000))],
    couple(40, (1948, "male", paid("ret", 1000)), (1954, "female", dict(dep=F(500), role="adult"))),
    couple(50, (1950, "female", paid("ret", 1800, "0.7")), (1964, "male", {})),
    couple(60, (1949, "male", paid("ret", 2000, "1.24")), (1958, "female", paid("ret", 1000))),
    couple(70, (1970, "male", paid("dis", 1600)), (1980, "female", dict(dep=F(350), role="carer", care=72)),
           (2010, dict(dep=F(350), role="child"))),
    couple(80, (1974, "male", paid("dis", 1600)), (1980, "female", dict(dep=F(350), role="carer", care=82)),
           (2008, dict(dep=F(350), role="child"))),
    couple(90, (1950, "male", paid("ret", 1500)), (1964, "female", paid("dis", 800))),
    couple(100, (1950, "male", paid("ret", 1500)), (1959, "female", paid("dis", 800))),
    # Fifty percent for a wife with a child in care; the child turns 16 when she is 62.
    couple(110, (1955, "male", paid("ret", 2000)), (1964, "female", dict(dep=F(1000), role="carer", care=112)),
           (2010, dict(surv=F(1), role="child"))),
    # A disabled widow of 55 with a disability benefit of her own; she recovers in 2026.
    [alone(120, 1969, "female", "widowed", surv=F(300), role="adult", disabled=True, **paid("dis", 900))],
]
DEAD = {2025: {50, 60, 90, 100}, 2026: {40}}
WOMEN, MEN = {55, 56}, {50}
# number, kind: the payments of December 2025, 2026 and 2027, by the law.
WANT = {
    (10, "retirement"): (2050.00, 2107.40, 2183.27),
    (20, "retirement"): (1332.50, 1369.81, 1419.12),
    (20, "disability"): (0, 0, 0),
    (30, "disability"): (1025.00, 0, 0),
    (41, "dependents"): (512.50, 0, 0),
    (41, "survivors"): (0, 1053.70, 1091.63),
    (51, "survivors"): (1394.29, 1433.33, 1484.93),
    (61, "survivors"): (1517.00, 1559.48, 1615.62),
    (71, "dependents"): (358.75, 0, 0),
    (72, "dependents"): (358.75, 368.79, 382.07),
    (80, "disability"): (0, 0, 0),
    (81, "dependents"): (0, 0, 0),
    (82, "dependents"): (0, 0, 0),
    # 402(q)(3)(C): the cut is on what the widow's benefit has above her own.
    (91, "survivors"): (542.23, 557.41, 577.47),
    (101, "survivors"): (701.77, 721.42, 747.39),
    (111, "dependents"): (1025.00, 684.91, 709.57),
    (120, "survivors"): (0, 0, 0),
}


def main(steps=None):
    homes = [start(home) for home in HOMES]
    done = project(homes, DEAD, WOMEN, MEN, RISES, lambda *_: 0.0, **(steps or {}))
    off = 0
    for (number, kind), want in WANT.items():
        got = [
            round(float(done.tables[y].set_index("person_id").at[number, f"monthly_{kind}"]), 2)
            for y in YEARS
        ]
        good = all(abs(a - b) < 0.011 for a, b in zip(got, want))
        off += not good
        print("same  " if good else "OTHER ", number, kind, "run", got, "" if good else f"law {list(want)}")
    return off


if __name__ == "__main__":
    print(main(), "of", len(WANT), "differ")
