"""Give INVENTED cohorts the record that a schedule's builder writes.

A run compares the first-year exits that it applies with those that the
schedule names.  A test that lets people leave in their first year has to
name them too.
"""

from __future__ import annotations

import pandas as pd

from populace_dynamics.engine.entrant_schedule import EntrantSchedule


def recorded(frames, chance):
    """Build ``frames``; ``chance`` is one number, or one for each person.

    The projection's allocator has to give the cohorts' own IDs, so reserve
    the number before the first.
    """

    def build(allocator):
        cohorts, named = {}, {}
        for year, frame in sorted(frames.items()):
            people = [int(person) for person in frame["person_id"]]
            assert sorted(people) == list(allocator.allocate(len(frame)))
            cohorts[year] = frame.assign(
                donor_person_id=pd.array(people, dtype="Int64")
            )
            named[year] = {
                person: chance[person] if isinstance(chance, dict) else chance
                for person in people
            }
        return EntrantSchedule(
            cohorts,
            {},
            {"timing_bridge": {"entry_year_exit_by_donor": named}},
        )

    return build
