"""Good inputs give the same numbers before and after the repair."""
import importlib.util
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, "tests")
import test_survey_exposure as cases  # noqa: E402

from populace_dynamics import survey_exposure as new  # noqa: E402

path = Path("old/src/populace_dynamics/survey_exposure.py")
spec = importlib.util.spec_from_file_location("before", path)
old = importlib.util.module_from_spec(spec)
sys.modules["before"] = old
spec.loader.exec_module(old)
for schedule in ("january", "july", "october", "spread"):
    interviews, deaths = cases._lives(schedule, people=2_000, dropout=0.02)
    made = [
        module.exposure(interviews, deaths, years=range(1969, 2016), dates_source="invented")
        for module in (old, new)
    ]
    pd.testing.assert_frame_equal(made[0].cells, made[1].cells)
    pd.testing.assert_frame_equal(made[0].left_out, made[1].left_out)
    bands = ((0, 120),)
    assert old.chances(made[0], bands) == new.chances(made[1], bands)
    print(schedule, "equal,", len(made[1].cells), "cells")
one, two = (json.loads(Path(name).read_text()) for name in ("old.json", "new.json"))
print("reports equal:", one == two, {k: len(v) for k, v in two.items() if isinstance(v, list)})
