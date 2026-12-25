"""How large the five faults look on the invented prints and people."""

import sys

import numpy as np

sys.path.insert(0, "tests/mortality_ses")
import test_earnings_check as t

e, c = t.check, t.cases
copies = c.right_copies()
right = {what: e.build_target(copy) for what, copy in copies.items()}
trustees = e.trustees_chances()


def look(name, where, attribute, fault):
    before = getattr(where, attribute)
    setattr(where, attribute, fault)
    for what, copy in copies.items():
        try:
            wrong = e.build_target(copy)
        except ValueError as error:
            print(f"{name}, {what}: refused, {error}")
            continue
        found = []
        for run, target in right[what].items():
            off = np.abs(wrong[run].ratio / target.ratio - 1).max()
            life = np.abs(
                e.target_life_years(wrong[run]) - e.target_life_years(target)
            ).max()
            found.append(f"{run} {100 * off:.3f} percent, {life:.3f} years")
        print(f"{name}, {what}: {'; '.join(found)}")
    setattr(where, attribute, before)


look("filled from a filled one", e, "_filled_values", t._fill_from_filled)
look("chances not divided", e.PrintedCopy, "chance", t._divide_only_rates)
look("early by the first year", e, "_prints", t._by_first_year)

sizes_at = e.youngest_band_sizes(c.right_copy())
for seed, each in ((7, 14), (9, 30)):
    people, presence = c.invented_people(seed, each=each)
    weight = presence.groupby("person_id")["weight"].first()
    below = e._Ranked.place_of_joiner
    straight = e.sort_people(people, presence, sizes_at)
    e._Ranked.place_of_joiner = lambda ranked, earnings, person: (
        below(ranked, earnings, person)
        + weight[person] / 2 / ranked.weight.sum()
    )
    wrong = e.sort_people(people, presence, sizes_at)
    e._Ranked.place_of_joiner = below
    verdict = e.check_sorting(
        e.groups_by_year(wrong, presence), people, presence, sizes_at
    )[0]
    joined = int(straight["joined_later"].sum())
    print(
        f"half of a joiner's own weight, {each} people a year, seed {seed}: "
        f"{joined} join late, {verdict.failures} person-years apart"
    )
