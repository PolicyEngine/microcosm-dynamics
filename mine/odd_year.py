"""An invented person of 14 in 2016 and 15 in 2017, by the project's steps."""

from types import SimpleNamespace

import numpy as np
import pandas as pd

from populace_dynamics.earnings_recorder import EarningsHistory, labor_rows
from populace_dynamics.engine import forward_earnings, forward_earnings_p2_v1
from populace_dynamics.engine.loop import PeriodContext
from populace_dynamics.engine.steps import apply_earnings

for module in (forward_earnings, forward_earnings_p2_v1):
    for name in dir(module):
        law = getattr(module, name)
        if not (isinstance(law, type) and "generate" in vars(law)):
            continue

        class Model:
            asked = []

            def generate(self, frame, year, rng):
                self.asked.append((year, *frame["person_id"]))
                if year % 2 == 0:
                    return np.full(len(frame), 700.0)
                stand_in = SimpleNamespace(rank_refresh_rho=None)
                return law.generate(stand_in, frame, year, rng)

        frame = pd.DataFrame(
            {"person_id": [1, 2], "year": 2015, "age": [13, 40], "weight": 1.0,
             "earnings": [0.0, 500.0], "earnings_domain": [True, True]}
        )  # fmt: skip
        history = None
        for period, year in enumerate((2016, 2017, 2018), 1):
            frame = frame.assign(year=year, age=frame["age"] + 1)
            frame = apply_earnings(
                frame, PeriodContext(period, year, 0, {}), np.random.default_rng(0), model=Model()
            )
            rows = labor_rows(frame)
            history = history.append(rows, year=year) if history else EarningsHistory.start(rows, run_id="odd")
        print(module.__name__.rpartition(".")[2], name, "asked:", Model.asked)
        for year in (2016, 2017, 2018):
            told = history.amount(1, year, "labor")
            print("   person 1,", year, "age", year - 2002, told.state, told.value, told.note)
