"""The right prints in all years, one with wide ratios, the wrong tables."""

import sys
import time

from populace_dynamics.mortality_ses import earnings_check as e
from populace_dynamics.mortality_ses import earnings_check_cases as c

start = time.time()
part = sys.argv[1]
targets = {
    name: e.build_target(copy) for name, copy in c.right_copies().items()
}
if part == "wide":
    sys.path.insert(0, "tests/mortality_ses")
    import test_earnings_check as t

    text = t._print(t.WIDE)
    tables = c.right_tables(text)
    for run, target in e.build_target(e.read_copy(text)).items():
        model = c.right_model(tables[run])
        found = e.check_engine(model, target)
        apart = e.target_life_years(target) - e.target_life_years(
            target, engine=e.engine_chances(model, target)
        )
        print(
            f"wide ratios, {run}: {len(found)} parts, all pass "
            f"{e.all_pass(found)}, {[f'{v.size:.1e}' for v in found]}; with "
            f"a chance of 1 for that group alone {abs(apart).max():.2f} years"
        )
elif part == "later":
    sys.path.insert(0, "tests/mortality_ses")
    import test_earnings_check as t

    nearest, e._nearest = e._nearest, t._later_first
    tables = c.right_tables(c.right_text())
    e._nearest = nearest
    found = e.check_engine(
        c.right_model(tables["main"]), targets["ratios"]["main"], (2018, 2019)
    )
    print(f"the later year's sizes: off by {found[0].size:.2g}, {found[0]}")
elif part != "wrong":
    copy = c.right_copies()[part]
    tables = c.right_tables(e.write_copy(copy))
    for run, target in targets[part].items():
        found = e.check_engine(c.right_model(tables[run]), target)
        sizes = [f"{v.size:.1e}" for v in found]
        print(
            f"right from {part}, {run}: {len(found)} parts, all pass "
            f"{e.all_pass(found)}, {sizes}; {found[0].note}"
        )
else:
    years = (2010, 2012, 2014, 2018, 2022, 2060, 2100)
    through = []
    for w in c.wrong_tables():
        model = c.right_model(
            w.table, post_conversion=w.post_conversion, years_late=w.years_late
        )
        found = {
            v.rule: v
            for v in e.check_engine(model, targets[w.print_of]["main"], years)
        }
        life = all(
            found[r].passed
            for r in (
                "years of life at 65",
                "the groups' order by years of life",
            )
        )
        first = found[c.CHANCES]
        print(
            f"wrong: {w.name}: chances {'pass' if first.passed else 'fail'} (off by {first.size:.2g}), "
            f"years of life {'pass' if life else 'fail'}"
        )
        if life:
            through.append(w.name)
    print(
        len(through), "of the wrong ones pass the two rules on years of life"
    )
print(part, round(time.time() - start), "seconds")
