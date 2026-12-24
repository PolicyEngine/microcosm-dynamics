"""Families by hand: what price pays them, and whether not_covered names them."""

import sys

sys.path.insert(0, "scripts")
from books import book, month as m
from joined_run_invented.book import month_text
from joined_run_invented.cover import not_covered
from joined_run_invented.families import increases, todays_law
from joined_run_invented.price import price
from mine import mine

LAW, UP = todays_law(), increases(2036)
FULL = [(1980, 2024, 1.0)]


def show(name, people, marriages, first, last):
    lives = book(people, marriages)
    found = not_covered(lives, [LAW], UP, first, last)
    rows = [
        (r.family, r.reason, r.person_id, month_text(r.month))
        for r in found.itertuples()
    ]
    also = mine(lives, [LAW], UP, first, last, insured=False)
    assert {(a, b): c for a, b, _, c in rows} == {
        k: month_text(v[0]) for k, v in also.items()
    }, (rows, also)
    print(f"## {name}: named {rows}")
    paid = price(lives, LAW, UP, first, last).paid
    for t in (first, last):
        at = paid[paid["month"] == t]
        print(
            "  ",
            month_text(t),
            [(r.person_id, r.worker_id, r.role, r.dollars) for r in at.itertuples()],
        )


he = dict(born=m(1963, 3), sex="male", pay=FULL, plan=744)
wife = dict(born=m(1980, 1))
boy = dict(born=m(2015, 1), sex="male", par=(1,))
Y = m(2025, 3), m(2025, 12)
wed = (1, 2, m(2020, 1), None, "")
CASES = [
    ("second wife of 45, his own son of 10", {1: he, 2: wife, 3: boy}, [wed], *Y),
    ("the same, a son of both", {1: he, 2: wife, 3: boy | dict(par=(1, 2))}, [wed], *Y),
    (
        "second wife's husband has died, his own son of 10",
        {1: he | dict(died=m(2025, 3)), 2: wife, 3: boy},
        [(1, 2, m(2020, 1), m(2025, 3), "death")],
        *Y,
    ),
    (
        "the same, a son of both",
        {1: he | dict(died=m(2025, 3)), 2: wife, 3: boy | dict(par=(1, 2))},
        [(1, 2, m(2020, 1), m(2025, 3), "death")],
        *Y,
    ),
    (
        "disabled second wife without pay, his own son of 10",
        {1: he, 2: wife | dict(award=m(2023, 1)), 3: boy},
        [wed],
        *Y,
    ),
    (
        "disabled widow who converted in 2023-12",
        {
            1: dict(born=m(1955, 1), sex="male", pay=[(1977, 2013, 1.0)], died=m(2014, 1)),
            2: dict(born=m(1957, 6), pay=[(1979, 2011, 0.2)], award=m(2012, 1)),
        },
        [(1, 2, m(1980, 1), m(2014, 1), "death")],
        m(2025, 1),
        m(2025, 2),
    ),
    (
        "wedding and claim in 2023-06",
        {
            1: dict(born=m(1960, 1), sex="male", pay=[(1982, 2021, 1.0)], plan=744),
            2: dict(born=m(1961, 6), plan=744),
        },
        [(1, 2, m(2023, 6), None, "")],
        m(2025, 1),
        m(2025, 2),
    ),
    (
        "divorced, she claims in 2023-01 and he in 2025-01",
        {
            1: dict(born=m(1960, 1), sex="male", pay=[(1982, 2024, 1.0)], plan=780),
            2: dict(born=m(1961, 1), plan=744),
        },
        [(1, 2, m(1985, 1), m(2010, 1), "divorce")],
        m(2025, 1),
        m(2025, 2),
    ),
    (
        "stepson, divorce in the window's first month",
        {1: he | dict(born=m(1961, 3)), 2: wife, 3: boy | dict(par=(2,))},
        [(1, 2, m(2020, 1), m(2025, 3), "divorce")],
        *Y,
    ),
    (
        "disabled at 20, father paid",
        {1: he, 3: dict(born=m(2003, 1), award=m(2023, 2))},
        [],
        *Y,
    ),
    (
        "mother of 70 of a dead worker",
        {
            1: dict(born=m(1975, 1), sex="male", pay=[(1997, 2024, 1.0)], par=(5,), died=m(2025, 3)),
            5: dict(born=m(1955, 1), plan=804),
        },
        [],
        *Y,
    ),
]

if __name__ == "__main__":
    asked = [int(n) for n in sys.argv[1:]] or range(len(CASES))
    for n in asked:
        show(*CASES[n])
