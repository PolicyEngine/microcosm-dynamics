"""Would a year without sizes halfway between two others show the fault?"""

import shutil
from dataclasses import replace
from pathlib import Path

import crowds
import mine
import planted as old
import planted2
from populace_dynamics.engine.di_entitlement_rates import DIEntitlementSpec
from tools import C, E, attempt, np

FEW = (2010, 2012, 2014, 2018, 2022, 2060, 2100)
planted2.FAULTS.append(
    ("of two equally near years, the later cuts the places", old.GROUPS,
     "nearest = min(printed, key=lambda year: (abs(year - turned), year))",
     "nearest = min(printed, key=lambda year: (abs(year - turned), -year))"))


def main():
    Path("kept").mkdir(exist_ok=True)
    for name in (old.RATIOS, old.GROUPS, old.MODEL):
        shutil.copyfile(old.HERE / name, Path("kept") / name)
    base = C.right_copy()
    moved = replace(base, lines=tuple(
        replace(x, year=2014) if x.year == 2013 else x for x in base.lines))
    prints = {"as it is": base, "2014 to 2015 in place of 2013": moved}
    people, there = C.invented_people()
    at = E.youngest_band_sizes(base)
    since = people["first_disability_year"]
    facts = people.rename(columns={"insured_at_62": "insured"})
    facts["disability"] = (since <= people["birth_year"] + 62).astype(
        object).where(since.notna(), None)
    for number in (0, 11, 13):
        R, G, M = planted2.plant(number)
        print(number, planted2.FAULTS[number - 1][0] if number else "none")
        for name, copy in prints.items():
            text, target = C.write_copy(copy), E.build_target(copy)
            made, why = attempt(lambda: dict(R.engine_tables(
                R.parse_printed_copy(text, source="invented")).coefficients))
            worst, failed = 0.0, set()
            for run in target if made else ():
                engine = M.earnings_mortality(
                    made[run], weight_column="weight",
                    di_configuration=DIEntitlementSpec())
                for v in E.check_engine(engine, target[run], FEW):
                    if not v.passed:
                        failed.add(run)
                        worst = max(worst, float(v.size))
            ours = mine.arrays(text)["numbers"]
            far = max(np.abs(np.log(target[r].ratio) - ours[r]).max()
                      for r in target)
            print(f"   {name}: {why or 'fails in ' + str(sorted(failed))}"
                  f" {worst:.1e} | check against the fourth reading"
                  f" {far:.1e}")
        sizes = R.sorting_sizes(R.parse_printed_copy(
            C.write_copy(base), source="invented"))
        given, _ = crowds.first_sorting(
            facts, there, sizes, M.average_wages(), G)
        print("   the check's people, person-years apart:",
              E.check_sorting(given, people, there, at)[0].failures)
    planted2.plant(0)


if __name__ == "__main__":
    main()
