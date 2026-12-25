"""Add the outside spouses to the census of stream readers."""

import sys
from pathlib import Path


def put(text, old, new):
    assert text.count(old) == 1, old
    return text.replace(old, new)


file = Path(sys.argv[1])
text = file.read_text(encoding="utf-8")
text = put(
    text,
    "from populace_dynamics.cola_track_a.adapters import di_aware_claiming\n",
    """from populace_dynamics.cola_track_a.adapters import (
    di_aware_claiming,
    widowhood_marital_step,
)
from populace_dynamics.cola_track_a.outside_spouses import (
    find_outside_spouses,
    outside_spouse_step,
)
""",
)
text = put(
    text,
    '    ("cola_track_a/adapters.py", "di_aware_claiming"): _RUN,\n',
    """    ("cola_track_a/adapters.py", "di_aware_claiming"): _RUN,
    ("cola_track_a/outside_spouses.py", "outside_spouse_step.step"): _RUN,
""",
)
text = put(
    text,
    "def _read_person_uniforms(context, frame, rng):\n",
    '''def _read_outside_spouses(context, frame, rng):
    """Everybody is married to somebody outside the roster. The step's log
    has to hold every year since the opening, so it runs every period of the
    registry from the first."""
    births = START - frame["age"]
    missing = pd.array([pd.NA] * len(frame), dtype="Int64")
    state = frame.assign(
        birth_year=births,
        marital_status="married",
        spouse_person_id=(frame["person_id"] + 1).astype("Int64"),
        linked_spouse_birth_year=births,
        widowhood_year=missing,
        late_spouse_person_id=missing.copy(),
        widowed_in_projection=False,
    )
    log = {}
    step = outside_spouse_step(
        partial(
            widowhood_marital_step, roster_ids=frozenset(frame["person_id"])
        ),
        find_outside_spouses(state, opening_year=START, known_dead=()),
        death_probabilities=lambda asked, year: np.full(len(asked), 0.5),
        log=log,
    )
    states = []
    for period in range(1, context.rng_registry.n_periods + 1):
        year = START + period
        state = step(
            state.assign(year=year),
            replace(context, period_index=period, year=year),
            rng,
        ).sim_years
        states.append(state)
    return [*states, *log.values()]


def _read_person_uniforms(context, frame, rng):
''',
)
text = put(
    text,
    """        di_aware_claiming
    ),
""",
    """        di_aware_claiming
    ),
    ("cola_track_a/outside_spouses.py", "outside_spouse_step.step"): (
        _read_outside_spouses
    ),
""",
)
file.write_text(text, encoding="utf-8")
