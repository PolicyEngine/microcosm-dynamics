"""Cases beside the test file: other table types, repeated calls, credits, limits."""
import numpy as np
import pandas as pd

import tests.fra68_track.test_payable_under_either_law as t
from populace_dynamics.fra68_track.benefits import union_benefit_rows
from populace_dynamics.fra68_track.reform import survivor_parameters

W = t.Worker
for birth in (1958, 1959, 1960, 1961, 1962, 1963):
    print(birth, "spans", [survivor_parameters(p, birth).survivor_reduction_period_months for p in (t.PARAMS, t.REFORM)],
          "ages", [p.fra_months(birth) for p in (t.PARAMS, t.REFORM)])
cases = {
    "widow 870": ((W(870.0, award=2020), W(1000.0, award=2020)), {"widowed": 2024}),
    "widow 863.6": ((W(863.6, award=2020), W(1000.0, award=2020)), {"widowed": 2024}),
    "widow 863.5": ((W(863.5, award=2020), W(1000.0, award=2020)), {"widowed": 2024}),
    "widow at 62": ((W(1000.0, claim=2022), W(680.0, award=2020)), {"widowed": 2029}),
    "tie 650": ((W(1000.0, claim=2022), W(650.0, award=2020)), {"widowed": 2029}),
    "born 1963": ((W(500.0, award=2020, birth=1963), W(1080.0, claim=2022)), {}),
    "born 1962": ((W(500.0, award=2020, birth=1962), W(1080.0, claim=2022)), {}),
    "born 1964": ((W(500.0, award=2020, birth=1964), W(1080.0, claim=2022)), {}),
    "credits": ((W(900.0, claim=2028), W(1900.0, claim=2022)), {}),
    "credits, own 951": ((W(951.0, claim=2028), W(1900.0, claim=2022)), {}),
}
first = {n: t.both_laws(*a, **k) for n, (a, k) in cases.items()}
for n, found in first.items():
    print(n, found[0], found[1], t.yearly(found[2]))
print("same again:", first == {n: t.both_laws(*a, **k) for n, (a, k) in cases.items()})
plain = t.table
for label, change in {
    "nullable": lambda f: f.convert_dtypes(),
    "numpy keys": lambda f: f.set_axis(np.array(f.index, dtype=np.int32)),
    "nan for missing": lambda f: f.astype(object).where(f.notna(), np.nan),
    "None for missing": lambda f: f.astype(object).where(f.notna(), None),
    "rows reversed": lambda f: f[::-1],
}.items():
    t.table = lambda rows, change=change: change(plain(rows))
    try:
        print(label, first == {n: t.both_laws(*a, **k) for n, (a, k) in cases.items()})
    except Exception as error:
        print(label, type(error).__name__, str(error)[:150])
t.table = plain
