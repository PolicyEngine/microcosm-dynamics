"""What the module says of the three cases, with whichever module is there."""
import sys

import pandas as pd

sys.path.insert(0, "tests/harness")
import test_career_change_score as t


def show(name, call):
    try:
        women = call().cells.query("sex == 'female'")
        print(name)
        print(women[["measure", "reference", "people_reference",
                     "refusal_reference"]].to_string(index=False))
    except Exception as error:
        print(name, "|", type(error).__name__, error)


index = {2010: 1_300, 2011: 1_000, 2012: 1_300}
rows = [(p, y, 30 + y - 2010, "female", 23_712 / 7 * v, 1)
        for p in range(4) for y, v in index.items()]
show("four women", lambda: t.score(
    t.careers(rows), start_years=(2010, 2011), index=index))
wages = {2010: 100.0, 2011: 104.0, 2012: 108.0}
for horizon in (1, 2):
    show(f"pay repeated in odd years, horizon {horizon}", lambda: t.score(
        t.every_second_year((2011, 2013)), horizon=horizon, index=wages))
show("40 rows of 4 respondents", lambda: t.score(
    t.a_set(t.drawn_careers(respondents=4)), min_people=10))
marked = t.drawn_careers(4).drop(columns="source_person_id")
show("copies of nobody known", lambda: t.score(
    t.a_set(marked.assign(support_clone_index=0)), min_people=10))
