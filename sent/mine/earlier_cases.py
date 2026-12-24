"""The trial of a look before the window, on hand-made families and the eleven."""

import sys
import time

sys.path.insert(0, "scripts")
from cases import CASES, LAW, UP, book, m
from faults import EARLIER
from joined_run_invented import cover, families
from joined_run_invented.book import month_text

text = open(cover.__file__).read()
assert text.count(EARLIER[2]) == 1
text = text.replace(EARLIER[2], EARLIER[3]).replace("    first_amount,\n", "    first_amount,\n    follow,\n", 1)
exec(compile(text, "cover.py", "exec"), cover.__dict__)


def named(lives, laws, up, a, b):
    got = cover.not_covered(lives, laws, up, a, b)
    return [(r.family, r.reason, r.person_id, month_text(r.month)) for r in got.itertuples()]


for n in (5, 6, 7, 0):
    name, people, links, a, b = CASES[n]
    print(name, named(book(people, links), [LAW], UP, a, b))
man = dict(born=m(1955, 1), sex="male", died=m(2025, 5), plan=840, pay=[(1977, 2024, 1.0)])
people = {1: man, 3: dict(born=m(1965, 6), award=m(2025, 1)), 4: dict(born=m(1965, 6), sex="male")}
links = [(1, 3, m(1980, 1), m(1991, 1), "divorce"), (4, 3, m(2025, 6), None, "")]
print("remarried in the window's month", named(book(people, links), [LAW], UP, m(2025, 6), m(2025, 6)))
if "short" not in sys.argv:
    start = time.time()
    laws = [families.todays_law(), families.changed_law()]
    print("the eleven", named(families.invented_lives(), laws, families.increases(), m(2025, 1), m(2034, 12)), f"{time.time() - start:.0f} s")
