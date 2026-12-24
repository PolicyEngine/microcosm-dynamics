"""Would small additions to the right print show the faults it misses?"""

import shutil
import sys
from dataclasses import replace
from pathlib import Path

from planted import FAULTS, GROUPS, HERE, MODEL, RATIOS, plant
from tools import C, E, attempt, np

FEW = (2010, 2012, 2014, 2018, 2022, 2060, 2100)


def prints():
    base = C.right_copy()

    def change(copy, what):
        return replace(copy, lines=tuple(what(line) for line in copy.lines))

    twice = {(2022, "female", 70, 2), (2022, "female", 75, 2)}
    chances = C.right_copy_of_chances()
    by_key = {line.key: line for line in base.lines}
    blank = (C.GAP, C.TOP, C.LAST_YEAR_GAP)
    return {
        "the right print": base,
        "one group blank in two bands in a row": change(
            base,
            lambda x: replace(x, ratio="", rate="") if x.key in twice else x,
        ),
        "chances per 1,000": replace(
            change(
                chances,
                lambda x: replace(
                    x, rate=f"{1000 * float(x.rate):.3f}" if x.rate else ""
                ),
            ),
            per_people=1000,
        ),
        "a print from 2018 to 2021": change(
            base,
            lambda x: replace(x, year_last=2021) if x.year == 2018 else x,
        ),
    }, change(
        base,
        lambda x: replace(
            x, ratio=by_key[x.year, x.sex, x.age_lower - 5, x.group].ratio
        )
        if x.key[:3] in blank
        else x,
    )


def main():
    from populace_dynamics.engine.di_entitlement_rates import (
        DIEntitlementSpec,
    )

    import crowds

    Path("kept").mkdir(exist_ok=True)
    for name in (RATIOS, GROUPS, MODEL):
        shutil.copyfile(HERE / name, Path("kept") / name)
    right, filled = prints()

    def judge(R, M, copy, target):
        made, why = attempt(lambda: dict(R.engine_tables(R.parse_printed_copy(
            C.write_copy(copy), source="invented")).coefficients))
        if made is None:
            return f"refused: {why[:60]}"
        bad = {}
        for run in target:
            model = M.earnings_mortality(
                made[run], weight_column="weight",
                di_configuration=DIEntitlementSpec())
            for v in E.check_engine(model, target[run], FEW):
                if not v.passed:
                    bad.setdefault(run, []).append(f"{v.size:.1e}")
        return f"fails {bad}" if bad else "passes"

    for number in (0, 3, 4, 7):
        R, _, M = plant(number)
        print(number, FAULTS[number - 1][0] if number else "no fault")
        for name, copy in right.items():
            print("  ", name, "->",
                  judge(R, M, copy, E.build_target(copy)))
    R, _, M = plant(0)
    print("a blank band filled from the younger one ->",
          judge(R, M, filled, {"main": E.build_target(
              C.right_copy())["main"]}))
    ratios_with_u_1 = C.write_copy(replace(C.right_copy(), per_people=1))
    for number in (0, 5):
        R, _, M = plant(number)
        _, why = attempt(lambda: R.parse_printed_copy(
            ratios_with_u_1, source="invented"))
        print(number, "the right print with its ratios and U,1:",
              why[:80] or "goes on")
    for number in (0, 10):
        R, G, M = plant(number)
        sizes = R.sorting_sizes(R.parse_printed_copy(
            C.right_text(), source="invented"))
        at = E.youngest_band_sizes(C.right_copy())
        for seed, each in ((7, 14), (7, 4), (8, 4), (9, 30)):
            people, there = C.invented_people(seed=seed, each=each)
            since = people["first_disability_year"]
            facts = people.rename(columns={"insured_at_62": "insured"})
            facts["disability"] = (since <= people["birth_year"] + 62).astype(
                object).where(since.notna(), None)
            given, _ = crowds.first_sorting(
                facts, there, sizes, M.average_wages(), G)
            verdicts = E.check_sorting(given, people, there, at)
            late = int(E.sort_people(people, there, at)["joined_later"].sum())
            print(number, "people drawn with", seed, each, "late", late,
                  "person-years apart", verdicts[0].failures)
    plant(0)


if __name__ == "__main__":
    if len(sys.argv) > 1:
        plant(int(sys.argv[1]))
    else:
        main()
