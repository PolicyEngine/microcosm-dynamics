"""Twelve faults in a copy of the first program, and what sees each one."""

import importlib
import shutil
import sys
import time
from pathlib import Path

import third as T
from prints import draw
from tools import C, E, Kept, attempt, first_tables, np, spread

HERE = Path("src/populace_dynamics/mortality_ses")
RATIOS, GROUPS, MODEL = (
    "earnings_ratios.py", "earnings_groups.py", "earnings_model.py"
)
FAULTS = [
    ("an open band ends a year later", RATIOS,
     "oldest = min(MAX_AGE, year_last - 1 - copy.first_birth_year)",
     "oldest = min(MAX_AGE, year_last - copy.first_birth_year)"),
    ("a gap between bands is closed from below in every year", RATIOS,
     "        if not later:\n"
     "            upper = MAX_AGE if is_last else item.lower[band + 1] - 1",
     "        if not is_last:\n"
     "            upper = item.lower[band + 1] - 1\n"
     "        elif not later:\n"
     "            upper = MAX_AGE"),
    ("a blank takes a value that was itself filled in", RATIOS,
     "            b for b in _outward(band, len(printed)) if known[b, group]\n"
     "        )\n        shared = known[band] & known[other]",
     "            b\n            for b in _outward(band, len(printed))\n"
     "            if known[b, group] or b < band\n        )\n"
     "        printed = np.where(known, printed, out)\n"
     "        shared = known[band] & (known[other] | (other < band))"),
    ("a chance per 1,000 isn't divided by the line U", RATIOS,
     "    chance = float(row.rate) / copy.people_per_rate\n"
     "    if copy.rate_kind == \"rate\":",
     "    chance = float(row.rate)\n    if copy.rate_kind == \"rate\":\n"
     "        chance /= copy.people_per_rate\n"
     "    if copy.rate_kind == \"rate\":"),
    ("no stop at a chance above 1 when ratios are printed", RATIOS,
     "    for row in copy.rows:\n        _chance(copy, row)\n", ""),
    ("a size from another year starts with its youngest band", RATIOS,
     "begin_by_then = sum(lower <= age for lower in item.lower)",
     "begin_by_then = 1"),
    ("before the pandemic goes by a print's first year", RATIOS,
     "(ends_before is None or item.year_last < ends_before)",
     "(ends_before is None or item.year < ends_before)"),
    ("a year that lacks a group still counts, filled from thin air", RATIOS,
     "            and not np.isnan(item.values).all(axis=0).any()\n",
     "            and _stand_in(item.values)\n"),
    ("a missing mark counts as unknown", GROUPS,
     "    known &= insured_known & disabled_known\n",
     "    known &= insured_known & disabled_known\n"
     "    for name in _MARKS:\n        if name in people:\n"
     "            known &= people[name].notna().to_numpy()\n"),
    ("whoever joins later gets half their own weight too", GROUPS,
     "return float(self.weight[below].sum() / self._total())",
     "return float(\n            (self.weight[below].sum() + 0.5)"
     " / (self._total() + 1)\n        )"),
    ("the sizes come from the last print up to the year of turning 62",
     GROUPS,
     "nearest = min(printed, key=lambda year: (abs(year - turned), year))",
     "nearest = max(\n        (y for y in printed if y <= turned),"
     " default=min(printed)\n    )"),
    ("the engine lets converted disabled workers go", MODEL,
     "        di_configuration=di_configuration,",
     "        di_configuration=DIEntitlementSpec(\n"
     "            post_conversion_mortality=\"population\"\n        ),"),
]
STAND_IN = '''

def _stand_in(values: np.ndarray) -> bool:
    lost = np.isnan(values).all(axis=0)
    if lost.all():
        return False
    values[:, lost] = 1.0
    return True
'''


def plant(number):
    """Put the program back and plant one fault; 0 plants none."""
    for name in (RATIOS, GROUPS, MODEL):
        shutil.copyfile(Path("kept") / name, HERE / name)
    if number:
        _, name, old, new = FAULTS[number - 1]
        text = (HERE / name).read_text()
        assert text.count(old) == 1, (number, text.count(old))
        text = text.replace(old, new)
        if "_stand_in" in new:
            text += STAND_IN
        (HERE / name).write_text(text)
    importlib.invalidate_caches()
    package = "populace_dynamics.mortality_ses."
    return [
        importlib.reload(importlib.import_module(package + name[:-3]))
        for name in (RATIOS, GROUPS, MODEL)
    ]


def main():
    from populace_dynamics.engine.di_entitlement_rates import (
        DIEntitlementSpec,
    )

    import crowds

    clock = time.time()
    folder = Path("kept")
    folder.mkdir(exist_ok=True)
    for name in (RATIOS, GROUPS, MODEL):
        shutil.copyfile(HERE / name, folder / name)
    few = (2010, 2012, 2014, 2018, 2022, 2060, 2100)
    rights = {
        name: (C.write_copy(copy), E.build_target(copy))
        for name, copy in C.right_copies().items()
    }
    drawn, seed = [], 900000
    while len(drawn) < 120:
        text, _ = draw(seed)
        seed += 1
        target, _ = attempt(lambda: E.build_target(E.read_copy(text)))
        mine, _ = attempt(lambda: Kept(text).run("main", [2010]))
        clean, _ = attempt(lambda: first_tables(text))
        if target is None and mine is None and clean is None:
            drawn.append((text, None))
        elif None not in (target, mine) and clean is not None:
            drawn.append((text, target))
    print("random prints", len(drawn), "of them to be refused",
          sum(t is None for _, t in drawn))
    people, presence = C.invented_people()
    at = E.youngest_band_sizes(C.right_copy())
    mine = [crowds.crowd(s) for s in (3, 5, 8, 13, 21, 34)]
    which = [int(x) for x in sys.argv[1:]] or range(len(FAULTS) + 1)
    for number in which:
        R, G, M = plant(number)
        name = FAULTS[number - 1][0] if number else "NO FAULT"

        def tables(text, R=R):
            copy = R.parse_printed_copy(text, source="invented")
            return dict(R.engine_tables(copy).coefficients)

        seen = {}
        for source, (text, target) in rights.items():
            made, why = attempt(lambda: tables(text))
            if made is None:
                seen.setdefault(why[:50], []).append(source)
                continue
            for run in target:
                if source != "ratios" and run != "main":
                    continue
                if run not in made:
                    seen.setdefault("a run is gone", []).append(source)
                    continue
                engine = M.earnings_mortality(
                    made[run], weight_column="weight",
                    di_configuration=DIEntitlementSpec(),
                )
                for v in E.check_engine(engine, target[run], few):
                    if not v.passed:
                        seen.setdefault(v.rule, []).append(f"{source} {run}")
        stop = C.prove_stop("it", tables)
        other = 0
        for text, target in drawn:
            made, _ = attempt(lambda: tables(text))
            if made is None or target is None:
                other += (made is None) != (target is None)
                continue
            other += set(made) != set(target) or any(
                np.abs(np.exp(spread(made[r], target[r].groups)
                              - np.log(target[r].ratio)) - 1).max()
                > E.CHANCE_LIMIT
                for r in target
            )
        facts = people.rename(columns={"insured_at_62": "insured"})
        since = people["first_disability_year"]
        facts["disability"] = (since <= people["birth_year"] + 62).astype(
            object).where(since.notna(), None)
        sizes = R.sorting_sizes(R.parse_printed_copy(
            rights["ratios"][0], source="invented"))
        given, _ = crowds.first_sorting(
            facts, presence, sizes, M.average_wages(), G)
        verdicts = E.check_sorting(given, people, presence, at)
        apart = 0
        for who, there, marks, wages in mine:
            one, _, table = crowds.frames(who, there, marks)
            got, _ = crowds.first_sorting(one, table, sizes, wages, G)
            slow, _ = T.sort(
                who, there,
                lambda sex, year: [T.F(float(x)) for x in at(sex, year)],
                wages,
            )
            apart += sum(
                g != slow[y, i] for i, y, g in got.itertuples(index=False)
            )
        print(f"{number:2d} {name}\n"
              f"     the right prints in the engine: {seen or 'pass'}\n"
              f"     refuses rates with U,1: {stop.passed}\n"
              f"     random prints that differ: {other} of {len(drawn)}\n"
              f"     the check's own people, person-years apart: "
              f"{verdicts[0].failures}; my crowds: {apart}"
              f"   [{round(time.time() - clock)} s]", flush=True)
    plant(0)


if __name__ == "__main__":
    main()
