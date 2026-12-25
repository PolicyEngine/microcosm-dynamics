"""The three right prints in all years, and the wrong tables in seven."""

import sys
import time

from populace_dynamics.mortality_ses import earnings_check as e
from populace_dynamics.mortality_ses import earnings_check_cases as c

start = time.time()
part = sys.argv[1]
targets = {
    name: e.build_target(copy) for name, copy in c.right_copies().items()
}
if part != "wrong":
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
