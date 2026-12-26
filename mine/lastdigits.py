"""Do the pinned rows stay the same if every wage index moves by up to four last digits?"""
import dataclasses
import math
import random

from tests.baselines import test_labelled_run as t

from populace_dynamics.cola_track_a import benefits as module

rng = random.Random(11)
baseline = t.get_baseline(t.LEGACY["name"])
params = baseline.ssa_parameters(t.invented_base_params())


def move(value):
    for _ in range(rng.randint(0, 4)):
        value = math.nextafter(value, rng.choice([0.0, 2 * value]))
    return value


same = 0
for _ in range(3):
    moved = dataclasses.replace(
        params, nawi={y: move(v) for y, v in params.nawi.items()}
    )
    for (row, draw), pin in t.OLDER_ROWS_EXACTLY.items():
        result, cohort = t.older_people(row, draw)
        context = module.BenefitContext(
            cohort=cohort,
            params=moved,
            baseline=baseline.cola_rates(2008, 2030),
            config=t.TrackAConfig(rows=(row,), draw_indices=(draw,)),
        )
        rows, counters = module.reference_benefit_rows(
            result, draw=draw, row=t.REGISTERED_ROWS[row], context=context
        )
        same += t.fingerprint(rows, counters) == pin[1]
print("with moved last digits the same:", same, "of 24")
