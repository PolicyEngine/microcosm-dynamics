"""For each fault that no test catches: a family where it changes the answer."""

import sys
import types
from pathlib import Path

sys.path.insert(0, "scripts")
from books import book, month as m
from faults import FAULTS
from joined_run_invented import cover, price
from joined_run_invented.book import month_text
from joined_run_invented.families import increases, todays_law
from mine import mine

LAW, UP = todays_law(), increases(2036)


def changed(module, letter):
    """The module with one planted fault."""
    _, file, old, new = next(f for f in FAULTS if f[0].startswith(letter + " "))
    path = Path(module.__file__)
    assert path.name == file
    text = path.read_text()
    assert text.count(old) == 1
    found = types.ModuleType(module.__name__ + "_" + letter)
    sys.modules[found.__name__] = found
    exec(compile(text.replace(old, new), str(path), "exec"), found.__dict__)
    return found


he = dict(born=m(1963, 3), sex="male", pay=[(1985, 2024, 1.0)], plan=744)
ex = dict(born=m(1960, 1), sex="male")
young = dict(born=m(2001, 1), sex="male", award=m(2027, 3), died=m(2028, 1))
young["pay"] = [(2023, 2024, 1.0), (2026, 2026, 1.0)]
small = {1: young, 2: dict(born=m(2025, 1), par=(1,))}
CASES = {
    "G": (
        {1: he, 2: dict(born=m(1975, 1)), 3: dict(born=m(2015, 1), par=(4, 2)), 4: ex},
        [(1, 2, m(2020, 1), None, "")],
        m(2025, 3),
        m(2025, 6),
    ),
    "H": (
        {1: he, 2: dict(born=m(1963, 1), plan=746), 4: ex},
        [(4, 2, m(1985, 1), m(2000, 1), "divorce"), (1, 2, m(2025, 1), None, "")],
        m(2025, 3),
        m(2025, 6),
    ),
    "I": (
        {1: he | dict(plan=804), 2: dict(born=m(1963, 3), plan=744), 4: ex},
        [(4, 2, m(1985, 1), m(1988, 1), "divorce"), (1, 2, m(1995, 1), m(2010, 1), "divorce")],
        m(2025, 3),
        m(2025, 6),
    ),
    "L": (small, [], m(2027, 1), m(2028, 6)),
}


def rows(module, *given):
    found = module.not_covered(*given)
    return [(r.reason, r.person_id, month_text(r.month)) for r in found.itertuples()]


def stops(module, lives, first, last):
    try:
        module.price(lives, LAW, UP, first, last)
    except ValueError as error:
        return str(error)[:40]
    return "pays"


if __name__ == "__main__":
    for letter, (people, links, first, last) in CASES.items():
        lives = book(people, links)
        given = lives, [LAW], UP, first, last
        second = [(r, min(w), month_text(t)) for (_, r), (t, w) in sorted(mine(*given).items())]
        print(letter, "program", rows(cover, *given), "| second answer", second, "| with the fault", rows(changed(cover, letter), *given))
    lives = book(small, [])
    print("C program", stops(price, lives, m(2027, 1), m(2028, 6)), "| with the fault", stops(changed(price, "C"), lives, m(2027, 1), m(2028, 6)))
