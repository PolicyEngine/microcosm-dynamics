"""Try the smallest fix: the wave's age counts for a linked spouse too."""

import sys
from pathlib import Path

path = Path(sys.argv[1]) / "src/populace_dynamics/group_breakdowns/compared_run.py"
text = path.read_text()
old = """    births, _ = psid2010._linked_birth_records(
        history,
        raw.observed_earnings,
        set(linked.dropna()) - set(pool.person_id),
    )
"""
new = """    linked = set(linked.dropna()) - set(pool.person_id)
    # The builder's rule for a birth year, the age in the wave included.
    seen = raw.anchor[
        psid2010._presence_mask(raw.anchor, psid2010.Presence.IN_FAMILY)
        & raw.anchor.person_id.isin(linked)
    ]
    births = derive_birth_years(
        history[history.person_id.isin(linked)],
        raw.observed_earnings[raw.observed_earnings.person_id.isin(linked)],
        seed_coordinates=seen[["person_id", "age"]].assign(
            year=cohort.start_year, anchor_wave=row.anchor_wave
        ),
        required_person_ids=(),
    )
"""
pairs = [
    (old, new),
    (
        """            (person, record.birth_year)
            for person, record in births.items()
            if record.birth_year + 22 <= cohort.start_year
""",
        """            (record.person_id, record.birth_year)
            for record in births
            if (record.birth_year or np.inf) + 22 <= cohort.start_year
""",
    ),
    (
        "from populace_dynamics.estimates.career import CareerProvenance\n",
        "from populace_dynamics.estimates.career import (\n    CareerProvenance,\n    derive_birth_years,\n)\n",
    ),
]
for a, b in pairs:
    assert text.count(a) == 1, a
    text = text.replace(a, b)
path.write_text(text)
print("fix written")
