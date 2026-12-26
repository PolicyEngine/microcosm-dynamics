import sys

sys.path.insert(0, "mine")
from support import ssa_params

from populace_dynamics import benefit_rules as rules
from populace_dynamics.track_b import gross_benefits as g

PARAMS = ssa_params()


def show(label, function, *args, **kwargs):
    try:
        print(label, function(*args, **kwargs))
    except Exception as error:
        print(label, type(error).__name__, str(error)[:90])


for insured in (780, 783):
    show(f"claim 780, insured from {insured}:", rules.retired_factor, 780, at_fra=False,
         fully_insured_from=insured, birth_year=1960, params=PARAMS)
show("claim 783:", rules.retired_factor, 783, at_fra=False, fully_insured_from=783, birth_year=1960, params=PARAMS)
for birth in (1914, 1915, 1916):
    show(f"born {birth}, at 62:", rules.retired_factor, 744, at_fra=False, fully_insured_from=744, birth_year=birth, params=PARAMS)
    show("  the family code:", g.worker_age_adjusted, 1000, 36, 0, birth, PARAMS)
