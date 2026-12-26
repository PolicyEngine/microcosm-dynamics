"""The cases that the description names under Open, one by one."""
from populace_dynamics.joined.run_calendar import JoinedRunError
from tests.joined import test_lives_book as T


def show(name, call):
    try:
        print(name, "->", call())
    except JoinedRunError as error:
        print(name, "->", str(error)[:150])


def gone():
    town, book = T.Town(T.village()), T.begun()
    town.happen("departure", 2, month=24_303)
    town.close(book)
    return town, book


town, book = gone()
T.gone_and_back(town, 2, 1, None)
for one in (1, 2):
    town.people[one] = town.people[one] | {"spouse_person_id": None, "no_link_reason": "link_missing"}
show("back without a link to the wife", lambda: town.close(book))
town, book = gone()
T.gone_and_back(town, 2, 1, None)
town.happen("death", 2)
show("back and dead in one year", lambda: town.close(book))
town, book = T.Town(T.village()), T.begun()
town.happen("divorce", 1, 2, T.at(2025, 11))
town.happen("departure", 2, None, T.at(2025, 3))
show("departure in March, divorce in November", lambda: town.close(book))
town, book = T.Town(T.changed(T.village(), 8, di_recovery_year=2015)), T.begun(T.changed(T.village(), 8, di_recovery_year=2015))
town.year = 2024
town.close(book); town.close(book)
town.happen("award", 8)
town.close(book)
found = book.book()
show("healed in 2015, award in 2027", lambda: (T.whom(found), T.periods(found, 8), found.events["kind"].tolist()))


for by_table in (True, False):
    town, book = T.Town(T.village()), T.begun()
    town.happen("arrival", 20)
    town.happen("wedding", 20, 8)
    town.happen("departure", 8)
    town.happen("partner_death", 20)
    if by_table:
        show("arrival, wedding, the spouse leaves and dies, in a table", lambda: town.close(book)[1])
        continue
    for _, _, kind, *people, _ in town.events:
        book.add(kind, 2025, *people)
    town.year += 1
    roster = town.frame(town.people.values())
    show("the same one by one", lambda: (book.close_year(roster), T.gives_back(book.book(), [roster])))
