"""The right prints, the 27 wrong tables and the wrong sortings."""

import sys
import time
from functools import lru_cache

from populace_dynamics.engine.di_entitlement_rates import DIEntitlementSpec
from tools import (
    C, E, M, R, RUNS, YEARS, Kept, attempt, first_copy, first_tables, np,
    spread, trustees, verdict,
)

FEW = (2010, 2012, 2014, 2018, 2022, 2060, 2100)
clock = time.time()


@lru_cache(maxsize=2)
def baseline(late):
    return M.trustees_mortality() if late == 0 else C._baseline(late)


def model(table, *, post_conversion="di_origin", years_late=0):
    """The real engine as the first program sets it up."""
    return M.earnings_mortality(
        table,
        weight_column="weight",
        di_configuration=DIEntitlementSpec(
            post_conversion_mortality=post_conversion
        ),
        baseline=baseline(years_late),
    )


def without_stop(text):
    """The first program with the stop at a chance above 1 switched off."""
    was, R._HIGHEST_CHANCE = R._HIGHEST_CHANCE, float("inf")
    try:
        return first_tables(text)
    finally:
        R._HIGHEST_CHANCE = was


def short(verdicts):
    """One line for each rule over all runs, and whatever fails."""
    rules = {}
    for v in verdicts:
        n, size, bad = rules.get(v.rule, (0, 0.0, 0))
        rules[v.rule] = n + 1, max(size, v.size), bad + (not v.passed)
        if not v.passed:
            print("  ", verdict(v))
    for rule, (n, size, bad) in rules.items():
        print(f"   {rule}: {n - bad} of {n} pass, largest {size:.2g}")
    left = [v.note for v in verdicts if v.note]
    print("   notes:", left[:4])


def released(name):
    """Everything that is asked before a release, in all 91 years."""
    text = C.write_copy(C.right_copies()[name])
    verdicts = E.check_release(
        text, E.shuffled_copy(text), first_tables, model
    )
    print(name, "verdicts", len(verdicts), "all pass", E.all_pass(verdicts),
          "seconds", round(time.time() - clock))
    short(verdicts)
    # My reading of the same print, for the chosen years.
    reading, tables = Kept(text), first_tables(text)
    for run in RUNS:
        years = [2010, 2012, 2013, 2016, 2018, 2022, 2023, 2060, 2100]
        got = reading.run(run, years)
        ours = np.zeros((len(years), 2, 121, reading.G))
        for (year, sex), rows in got.items():
            for age, row in rows.items():
                ours[years.index(year), ("female", "male").index(sex), age] = (
                    row
                )
        theirs = spread(tables[run], reading.G)[[y - 2010 for y in years]]
        print("   first program against my reading", run,
              np.abs(theirs - ours).max())


def wrong():
    print("stops:", verdict(C.prove_stop("first", first_tables)))
    print("stops:", verdict(C.prove_stop("second", C.right_tables)))
    targets = {
        name: E.build_target(copy)["main"]
        for name, copy in C.right_copies().items()
    }
    seen = alone = 0
    for n, w in enumerate(C.wrong_tables(first_tables, without_stop), 1):
        verdicts = E.check_engine(
            model(
                w.table,
                post_conversion=w.post_conversion,
                years_late=w.years_late,
            ),
            targets[w.print_of],
            FEW,
        )
        by = {v.rule: v for v in verdicts}
        chance = by.get(C.CHANCES)
        failed = [v.rule for v in verdicts if not v.passed]
        seen += C.CHANCES in failed
        years = [r for r in failed if "years of life at" in r or "order" in r]
        alone += not years
        print(f"{n:2d} {w.name:44s} rule 20 "
              f"{'fails' if C.CHANCES in failed else 'PASSES'} "
              f"{chance.size if chance else float('nan'):.2e} also "
              f"{[r for r in failed if r != C.CHANCES]}")
    print(seen, "of", n, "fail the chances;", alone,
          "pass the years of life and their order; seconds",
          round(time.time() - clock))


def by_hand():
    """My own made-up people in the real engine, without the check's code."""
    import pandas as pd

    from populace_dynamics.engine.loop import PeriodContext

    q = trustees()
    print("their chances against the file:",
          np.abs(q - E.trustees_chances()).max())
    b = M.trustees_mortality().qx_by_year
    print("baseline: age 120 minus age 119, all years and sexes:",
          max(abs(b[y][s][120] - b[y][s][119]) for y in YEARS for s in b[y]),
          "| ages 0 to 119 against the file:",
          max(np.abs(b[y][s][:120] - q[y - 2010, k, :120]).max()
              for y in YEARS for k, s in enumerate(("female", "male"))))
    from prints import draw

    texts = [C.write_copy(c) for c in C.right_copies().values()]
    seed = 700000
    while len(texts) < 12:
        text, _ = draw(seed)
        seed += 1
        reading, _ = attempt(lambda: Kept(text))
        good, _ = attempt(lambda: [reading.run(r, [2010]) for r in RUNS])
        if good and attempt(lambda: first_tables(text))[0]:
            texts.append(text)
    worst = [0.0] * 5
    cells = left = 0
    for text in texts:
        reading, tables = Kept(text), first_tables(text)
        for run in tables:
            engine = model(tables[run])
            for year in (2010, 2013, 2017, 2021, 2055, 2100):
                numbers = reading.run(run, [year])
                rows = []
                for s, sex in enumerate(("female", "male")):
                    sizes = reading.sizes_in_force(run, year, sex)
                    for age in range(121):
                        n = numbers[year, sex].get(age, [0.0] * reading.G)
                        z = sizes[max(age, 62)]
                        for g in range(reading.G):
                            rows.append((sex, age, 0.8 * float(z[g]),
                                         str(g + 1), False, None,
                                         float(np.exp(n[g]))))
                        rows.append((sex, age, 0.15, "none", False, None, 1.0))
                        rows.append((sex, age, 0.025, "1", True, None, 1.0))
                        rows.append((sex, age, 0.025, "1", False, year - 1,
                                     1.0))
                people = pd.DataFrame(rows, columns=[
                    "sex", "age", "weight", "earnings_group", "di_entitled",
                    "di_conversion_year", "want"])
                people["di_conversion_year"] = people[
                    "di_conversion_year"].astype("Int64")
                people["person_id"] = np.arange(len(people))
                people["birth_year"] = year - 1 - people["age"]
                people["year"] = year - 1
                people["education_mortality"] = "not_modeled"
                people["race_mortality"] = "not_modeled"
                got = engine.evaluate(people, PeriodContext(
                    period_index=0, year=year, draw_index=0, metadata={}))[0]
                base = q[year - 2010, (people["sex"] == "male").astype(int),
                         people["age"]]
                disabled = (people["di_entitled"]
                            | people["di_conversion_year"].notna()).to_numpy()
                people = people.assign(
                    got=got, base=base, reach=base * people["want"] >= 1)
                cell = people.groupby(["sex", "age"])
                full = cell["reach"].transform("any").to_numpy()
                cells += cell.ngroups
                left += int(cell["reach"].any().sum())
                miss = np.abs(got / base / people["want"] - 1).to_numpy()
                worst[0] = max(worst[0], miss[~disabled & ~full].max())
                worst[1] = max(worst[1], np.abs(got - base)[disabled].max())
                deaths = (people.assign(a=people["weight"] * got,
                                        b=people["weight"] * base)
                          .groupby(["sex", "age"])[["a", "b"]].sum())
                worst[2] = max(worst[2],
                               (deaths["a"] / deaths["b"] - 1).abs().max())
                young = (people["age"] < 62).to_numpy()
                worst[3] = max(worst[3], np.abs(got - base)[young].max())
                worst[4] = max(worst[4], np.abs(got - base)[
                    (people["earnings_group"] == "none").to_numpy()
                    & ~full].max())
    print("my own people in the engine:", len(texts), "prints,", cells,
          "cells,", left, "left out for a chance of 1")
    for name, x in zip(
        ("rule 20, largest miss", "disabled against the Trustees'",
         "deaths in a cell", "below 62", "none"), worst, strict=True):
        print(f"   {name}: {x:.3g}")
    print("seconds", round(time.time() - clock))


def drawn(first, limit):
    """Tables from random prints in the real engine, by the check."""
    from prints import draw

    passed, failed, seed, stop, worst = 0, [], first, 0, {}
    while time.time() - clock < limit:
        text, _ = draw(seed)
        seed += 1
        tables, _ = attempt(lambda: first_tables(text))
        target, _ = attempt(lambda: E.build_target(E.read_copy(text)))
        if tables is None or target is None:
            stop += 1
            continue
        bad = set(tables) != set(target)
        for run in target:
            for v in E.check_engine(
                model(tables[run]), target[run], (2010, 2016, 2100)
            ):
                worst[v.rule] = max(worst.get(v.rule, 0), v.size)
                bad = bad or not v.passed
                if not v.passed:
                    failed.append((seed - 1, verdict(v)))
        passed += not bad
    print("random prints in the engine:", seed - first, "pass", passed,
          "a program refuses", stop, "largest:",
          {k: f"{x:.2g}" for k, x in worst.items()})
    for line in failed[:12]:
        print("  ", line)


def sortings():
    """The four wrong sortings: the check's own, and the first program's."""
    from crowds import first_sorting

    people, presence = C.invented_people()
    copy = first_copy(C.write_copy(C.right_copy()))
    sizes = R.sorting_sizes(copy)
    at = E.youngest_band_sizes(C.right_copy())
    since = people["first_disability_year"]
    facts = people.rename(columns={"insured_at_62": "insured"})
    facts["disability"] = (since <= people["birth_year"] + 62).astype(
        object).where(since.notna(), None)
    wages = M.average_wages()
    flat = dict.fromkeys(wages, 1.0)
    last = sizes[sizes["year"] == sizes["year"].max()]
    ways = {
        "right": (facts, sizes, wages),
        "the sexes ranked together": (facts.assign(sex="female"), sizes,
                                      wages),
        "earnings not divided by the wage": (facts, sizes, flat),
        "unknown earnings as zero": (
            facts.assign(aime=facts["aime"].fillna(0.0)), sizes, wages),
        "the last print's sizes for everybody": (facts, last, wages),
    }
    for name, (who, z, w) in ways.items():
        given, _ = first_sorting(who, presence, z, w)
        verdicts = E.check_sorting(given, people, presence, at)
        print(f"by the first program, {name}: pass {E.all_pass(verdicts)},"
              f" person-years apart {verdicts[0].failures} of {len(given)}")
    for name, given in C.wrong_sortings(people, presence, at).items():
        verdicts = E.check_sorting(given, people, presence, at)
        print(f"by the check, {name}: pass {E.all_pass(verdicts)},"
              f" person-years apart {verdicts[0].failures}")


def sources():
    """Rule 25: two sources side by side, and the mark."""
    from prints import draw
    from third import years_at_65

    q, pairs, seed = trustees(), 0, 500000
    marks = rows = apart = 0
    worst = 0.0
    while pairs < 12:
        texts = []
        while len(texts) < 2:
            text, _ = draw(seed)
            seed += 1
            reading, _ = attempt(lambda: Kept(text))
            if reading is None or reading.G != 5:
                continue
            if attempt(lambda: reading.run("main", [2010]))[0] and attempt(
                lambda: E.build_target(E.read_copy(text)))[0]:
                texts.append(text)
        pairs += 1
        one, two = (Kept(t) for t in texts)
        table = E.compare_sources(*(
            E.build_target(E.read_copy(t))["main"] for t in texts))
        table = table[table["year"].isin([2010, 2014, 2017, 2020, 2060])]
        life = {}
        for n, reading in enumerate((one, two)):
            got = reading.run("main", [2010, 2014, 2017, 2020, 2060])
            for (year, sex), ages in got.items():
                for g in range(5):
                    life[n, year, sex, g] = years_at_65([
                        q[year - 2010, int(sex == "male"), age]
                        * np.exp(ages[age][g]) for age in range(65, 120)])
        both = {(p["year"], s) for s in ("female", "male")
                for p in one.prints(s, "main")} & {
                    (p["year"], s) for s in ("female", "male")
                    for p in two.prints(s, "main")}
        for r in table.itertuples(index=False):
            a, b = (life[n, r.year, r.sex, int(r.group) - 1] for n in (0, 1))
            worst = max(worst, abs(a - r.first), abs(b - r.second))
            mark = (r.year, r.sex) in both and abs(a - b) > 0.1
            marks += mark
            rows += 1
            apart += mark != bool(r.mark)
    print("two sources:", pairs, "pairs of prints,", rows, "rows,", marks,
          "marks,", apart, "marks differ, years of life differ by at most",
          worst)


part = sys.argv[1]
if part == "sortings":
    sortings()
    sources()
elif part == "wrong":
    wrong()
elif part == "hand":
    by_hand()
elif part == "drawn":
    drawn(int(sys.argv[2]), float(sys.argv[3]))
else:
    released(part)
