"""What the changed program does with two kinds of spouses. Invented people only."""
import sys
sys.path.insert(0, ".")
from dataclasses import replace

import pandas as pd

from tests.group_breakdowns import test_compared_run as t

inputs = t.projection.build_invented_inputs(t.INPUT_SEED)
data, raws = inputs
raw = raws[t.WAVE]
members = set(data.cohort.persons.person_id)
births = raw.marriage_history.drop_duplicates("person_id").set_index("person_id").birth_year

def show(title, history, pay, people):
    told = pd.DataFrame([(p, y, v, y - births[p]) for p, r in pay.items() for y, v in r.items()],
                        columns=["person_id", "period", "earnings", "age"])
    others = raw.observed_earnings[~raw.observed_earnings.person_id.isin(pay)]
    new = replace(raw, marriage_history=history, provenance={},
                  observed_earnings=pd.concat([others, told], ignore_index=True))
    careers = t.opening._careers(t.psid2010.build_psid2010_cohort(new))
    pop = t.read_opening(replace(data, cohort=replace(data.cohort, careers=careers)), {t.WAVE: new})
    print("-", title)
    for role, person in people.items():
        values = t.cr._averaged(pop, t.cr.MAIN, None).set_index("person_id").loc[person]
        cases = [n for n, c in enumerate(t.cr.CASES, start=1) if values[c]]
        print(f"    {role}: record {t.record_of(pop, person)}, own {values.own:.3f}, shared {values.shared:.3f}, cases {cases}")

# 1. A husband of 22 or more and a wife of 21 or less, who both report pay.
history = raw.marriage_history
pairs = history[history.how_ended.eq("intact") & history.spouse_person_id.isin(members) & history.birth_year.between(1946, 1965)]
pairs = pairs[pairs.spouse_person_id.map(births) >= pairs.birth_year + 3]
older = int(pairs.person_id.iloc[0])
younger = int(pairs.spouse_person_id.iloc[0])
b, c = int(births[older]), int(births[younger])
wed = history.copy()
wed.loc[wed.person_id.isin([older, younger]), "start_year"] = b + 22
both = {b + 22: 10.0, c + 22: 20.0}
people = {f"older, born {b}": older, f"younger, born {c}": younger}
show(f"both report pay for {b + 22} and {c + 22}; married in {b + 22}, when the younger is {b + 22 - c}", wed, {older: both, younger: both}, people)
show(f"the same couple, married in {c + 22}", history.assign(start_year=wed.start_year.where(~wed.person_id.isin([older, younger]), c + 22)),
     {older: both, younger: both}, people)

# 2. A widow whose husband reported pay before he died. He isn't in the 2011 wave.
rows = history[history.how_ended.eq("widowhood") & history.person_id.isin(members) & history.birth_year.between(1950, 1965)]
widow = int(rows.person_id.iloc[0])
late = int(rows.spouse_person_id.iloc[0])
year = int(rows.start_year.iloc[0]) + 1
show(f"both report pay for {year}, a year in which they're married; he's in the starting cohort: {late in members}", history,
     {widow: {year: 10.0}, late: {year: 30.0}}, {"widow": widow})

# 3. A skipped year at age 22, with an answer at 21.
single = history[history.how_ended.eq("never_married") & history.person_id.isin(members) & history.birth_year.isin([1975, 1977, 1979])]
if len(single):
    person = int(single.person_id.iloc[0]); first = int(births[person]) + 22
    show(f"pay at 21 ({first - 1}) is 10, at 23 ({first + 1}) is 30; {first} was skipped", history, {person: {first - 1: 10.0, first + 1: 30.0}}, {"single": person})
else:
    print("- nobody of that age")
