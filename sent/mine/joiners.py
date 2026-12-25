"""Four forms of a wrong place for late joiners, each from one sorting."""

import numpy as np

from populace_dynamics.mortality_ses import earnings_check as e
from populace_dynamics.mortality_ses import earnings_check_cases as c

FORMS = {
    "half their own, over the old total": lambda b, t, w: (b + w / 2) / t,
    "half their own, over a total with it": lambda b, t, w: (
        (b + w / 2) / (t + w)
    ),
    "none of their own, over a total with it": lambda b, t, w: b / (t + w),
    "all their own, over the old total": lambda b, t, w: (b + w) / t,
}
sizes_at = e.youngest_band_sizes(c.right_copy())
right = e._Ranked.place_of_joiner
for seed, each in ((7, 14), (9, 30), (9, 40), (10, 30), (11, 30)):
    people, presence = c.invented_people(seed, each=each)
    weight = presence.groupby("person_id")["weight"].first()
    seen = {}

    def record(ranked, earnings, person):
        place, total = right(ranked, earnings, person), ranked.weight.sum()
        seen[person] = place * total, total, weight[person]
        return place

    e._Ranked.place_of_joiner = record
    sorting = e.sort_people(people, presence, sizes_at)
    e._Ranked.place_of_joiner = right
    sorting = sorting.set_index("person_id")
    here = presence.merge(
        sorting["year_ranked"].reset_index(), on="person_id"
    )
    after = here[(here["year"] >= here["year_ranked"]).fillna(False)]
    years = after.groupby("person_id")["year"].count()
    for name, form in FORMS.items():
        wrong = [
            person
            for person, numbers in seen.items()
            if str(
                int(
                    e._group_at(
                        form(*numbers), sorting.at[person, "study_sizes"]
                    )
                )
            )
            != sorting.at[person, "group"]
        ]
        print(
            f"{each} people a year, seed {seed}, {len(seen)} join late, "
            f"{name}: {len(wrong)} people in another group, "
            f"{int(np.sum([years[p] for p in wrong]))} person-years"
        )
