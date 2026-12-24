"""Show what the older birth step leaves in foreign_born."""
from types import SimpleNamespace

import numpy as np
import pandas as pd

from populace_dynamics.engine.loop import SyntheticPersonIdAllocator
from populace_dynamics.engine.steps import materialize_maternal_births

roster = pd.DataFrame({"person_id": [1], "year": [2019], "age": [30], "sex": ["female"], "weight": [9.0],
                       "foreign_born": [True], "stratum": ["household"]})
births = pd.DataFrame({"parent_person_id": [1], "birth_year": [2019]})
context = SimpleNamespace(year=2019, synthetic_id_allocator=SyntheticPersonIdAllocator(2))
print(materialize_maternal_births(roster, births, context, np.random.default_rng(0)).to_string())
