"""An invented run with the repository's real disability part behind it.

Everybody is sorted by the first program, its engine sets the chances, the
disability part follows, and people die. Then the numbers that stand beside
the pass (the rates against the ratios, the level, the printed years of
life) are worked out again here, from the design's words.
"""

import sys
import time
import warnings
from fractions import Fraction

import pandas as pd

from crowds import first_sorting
from populace_dynamics.engine.di_entitlement import apply_di_aware_mortality
from populace_dynamics.engine.di_entitlement_rates import (
    load_di_entitlement_rates,
)
from populace_dynamics.engine.loop import PeriodContext
from prints import draw
from third import quotient_fits, years_at_65
from tools import (
    C, E, G, Kept, M, R, SEXES, attempt, first_copy, first_tables, np,
    trustees, verdict,
)

clock = time.time()
FIRST = 2010
LAST, EACH = int(sys.argv[1]), int(sys.argv[2])
q_all = trustees()


class Zero:
    """Everybody whose chance is above 0 dies, so the log has every chance."""

    def random(self, size=None):
        return np.zeros(size)


def invented(rng):
    births = np.repeat(np.arange(1900, LAST - 24), 2 * EACH)
    n = len(births)
    return pd.DataFrame(
        {
            "person_id": np.arange(n),
            "birth_year": births,
            "sex": np.tile(np.array(SEXES, dtype=object), n // 2),
            "aime": np.where(
                rng.random(n) < 0.03,
                np.nan,
                np.round(rng.lognormal(7.6, 0.8, n)),
            ),
            "insured_at_62": (rng.random(n) < 0.9).astype(object),
            "first_disability_year": np.where(
                rng.random(n) < 0.14, births + rng.integers(40, 63, n), 9999
            ).astype(float),
        }
    ), rng.choice([0.5, 1.0, 1.0, 2.0], n)


def frame_of(people, weight, here, year):
    born = people["birth_year"].to_numpy()
    since = people["first_disability_year"].to_numpy()
    turned = born + 66
    ever = since < year
    out = pd.DataFrame(
        {
            "person_id": people["person_id"],
            "sex": people["sex"],
            "birth_year": born,
            "age": year - 1 - born,
            "year": year - 1,
            "weight": weight,
            "di_entitled": ever & (turned >= year),
            "di_conversion_year": pd.array(
                [int(t) if e and t < year else pd.NA
                 for e, t in zip(ever, turned, strict=True)],
                dtype="Int64",
            ),
        }
    )
    for column in ("di_award_year", "di_award_age", "di_recovery_year"):
        out[column] = pd.array([pd.NA] * len(out), dtype="Int64")
    out["di_converted"] = out["di_conversion_year"].notna().to_numpy()
    out["di_event"] = "none"
    return out[here].reset_index(drop=True)


def run(rates, text):
    rng = np.random.default_rng(11)
    people, weight = invented(rng)
    copy = first_copy(text)
    sizes, wages = R.sorting_sizes(copy), M.average_wages()
    engine_log, di_log, chances, parts, there = {}, {}, [], [], []
    model = M.earnings_mortality(
        first_tables(text)["main"],
        weight_column="weight",
        di_configuration=rates,
        baseline=M.trustees_mortality(FIRST, LAST),
        cell_log=engine_log,
    )
    facts = people.rename(columns={"insured_at_62": "insured"}).assign(
        disability=(
            people["first_disability_year"] <= people["birth_year"] + 62
        ).astype(object)
    )
    alive, before = np.ones(len(people), dtype=bool), None
    with warnings.catch_warnings(record=True) as heard:
        warnings.simplefilter("always")
        for year in range(FIRST, LAST + 1):
            here = alive & (people["birth_year"].to_numpy() < year)
            before = G.rank_people(
                facts.assign(weight=weight, alive=here),
                year,
                sizes=sizes,
                wages=wages,
                before=before,
            )
            frame = M.add_mortality_categories(
                frame_of(people, weight, here, year), before
            )
            context = PeriodContext(
                period_index=year - FIRST, year=year, draw_index=0,
                metadata={},
            )
            deaths = {}
            apply_di_aware_mortality(
                frame, context, Zero(), population_model=model, rates=rates,
                weight_column="weight", death_log=deaths, cell_log=di_log,
            )
            chances.append(
                deaths[year]
                .merge(frame[["person_id", "earnings_group", "weight"]],
                       on="person_id")
                .assign(year=year)
            )
            parts.append(
                frame[["person_id", "earnings_group"]]
                .rename(columns={"earnings_group": "group"})
                .assign(year=year)
            )
            there.append(frame[["person_id", "weight"]].assign(year=year))
            living = apply_di_aware_mortality(
                frame, context, rng, population_model=model, rates=rates,
                weight_column="weight",
            )
            alive[here] = np.isin(
                people["person_id"][here], living["person_id"]
            )
    said = sorted({str(w.message)[6:70] for w in heard})
    print("people", len(people), "alive at the end", int(alive.sum()),
          "warnings", len(said), said[:2])
    return (people, pd.concat(parts), pd.concat(there), pd.concat(chances),
            engine_log, di_log)


def by_age(log, column, ages):
    """A logged factor by year, sex and age; none where nobody was."""
    out = np.full((LAST - FIRST + 1, 2, 121), np.nan)
    for year, rows in log.items():
        for r in rows.to_dict("records"):
            low, high = ages(r)
            out[year - FIRST, SEXES.index(r["sex"]), low : high + 1] = r[
                column
            ]
    return out


def younger(values, there):
    """An age without people takes the next younger one's."""
    out = values.copy()
    for y in range(out.shape[0]):
        for s in range(2):
            for age in range(121):
                if not there[y, s, age]:
                    out[y, s, age] = out[y, s, age - 1] if age else 1.0
    return out


def beside(text, engine, di, both, name):
    """Rules 26, 27 and 28 worked out a second time."""
    copy, reading = E.read_copy(text), Kept(text)
    factors = E.Factors(tuple(range(FIRST, LAST + 1)), engine, di)
    # The level.
    table = E.level(copy, factors)
    as_rates = "\n".join(
        ",".join("" if k == 7 and i > 4 else c
                 for k, c in enumerate(line.split(",")))
        for i, line in enumerate(text.splitlines())
    )
    rates = Kept(as_rates)
    mine = {}
    for s, sex in enumerate(SEXES):
        prints = rates.prints(sex, "main")
        sizes = rates.sizes(prints)
        for p, z in zip(prints, sizes, strict=True):
            years = range(p["year"], p["last"] + 1)
            if p["year"] < FIRST or p["last"] > LAST:
                continue
            full = rates.values(p, z)
            for b, band in enumerate(p["bands"]):
                end = band["high"]
                if end is None:
                    end = max(p["last"] - 1 - rates.B, band["low"])
                ages = range(max(62, band["low"]), min(end, 120) + 1)
                if not len(ages):
                    continue
                study = float(sum(
                    w * v for w, v in zip(z[b], full[b], strict=True)))
                means = []
                for year in years:
                    q = q_all[year - 2010, s]
                    alive, above, below = 1.0, 0.0, 0.0
                    for age in range(121):
                        if age in ages:
                            real = min(1.0, q[age] * both[year - FIRST, s, age])
                            above += alive * real
                            below += alive
                        alive *= 1 - q[age]
                    means.append(above / below)
                mine[sex, p["year"], band["low"]] = study / (
                    sum(means) / len(means))
    theirs = {
        (r.sex, r.year, r.age_lower): r.level
        for r in table.itertuples(index=False)
    }
    gap = max((abs(theirs[k] / mine[k] - 1) for k in mine if k in theirs),
              default=0)
    print(f"{name}: level rows {len(theirs)} mine {len(mine)} same keys "
          f"{set(theirs) == set(mine)} largest relative gap {gap:.2g}")
    # The printed years of life.
    target = E.build_target(copy)["main"]
    shown = E.printed_life_years(target, factors)
    worst = 0.0
    for year in range(FIRST, LAST + 1, 4):
        numbers = reading.run("main", [year])
        for s, sex in enumerate(SEXES):
            for g in range(reading.G):
                chances = [
                    min(1.0, q_all[year - 2010, s, age]
                        * float(np.exp(numbers[year, sex][age][g]))
                        * both[year - FIRST, s, age])
                    for age in range(65, 120)
                ]
                row = shown[(shown.year == year) & (shown.sex == sex)
                            & (shown.group == str(g + 1))]
                worst = max(worst, abs(float(row.years_of_life.iloc[0])
                                       - years_at_65(chances)))
    away = (shown["years_of_life"] - shown["target"]).abs().max()
    print(f"{name}: printed years of life against mine {worst:.2g}; "
          f"farthest from the target {away:.3f}")


def with_slips(text, rng):
    """The last two digits turned around in a tenth of the numbers."""
    lines = text.splitlines()
    out = lines[:5]
    for line in lines[5:]:
        cells = line.split(",")
        for k in (7, 8):
            c = cells[k]
            if rng.random() < 0.1 and len(c) > 3 and c[-2:].isdigit():
                cells[k] = c[:-2] + c[-1] + c[-2]
        out.append(",".join(cells))
    return "\n".join(out) + "\n"


def rates_check(slips):
    """Which pairs does each reading send back to the page?"""
    pairs = apart = wrong = prints = 0
    rng = np.random.default_rng(5)
    for seed in range(810000, 810160):
        text, _ = draw(seed)
        if slips:
            text = with_slips(text, rng)
        copy, _ = attempt(lambda: E.read_copy(text))
        reading, _ = attempt(lambda: Kept(text))
        if copy is None or reading is None or not copy.rate_is:
            continue
        table = E.check_rates(copy)
        cells = {
            (c["year"], c["sex"], c["low"], c["group"]): c["text"]
            for c in reading.cells
        }
        mine = {}
        for (year, sex, low, g), one in cells.items():
            two = cells.get((year, sex, low, g + 1))
            if two is None:
                continue
            four = one["ratio"], two["ratio"], one["rate"], two["rate"]
            if any(x in ("", "-", "*") or Fraction(x) == 0 for x in four):
                continue
            mine[year, sex, low, str(g + 1)] = any(
                quotient_fits(four[:2], four[2:], int(reading.U), reading.K)
            )
        theirs = {
            (r.year, r.sex, r.age_lower, r.group): bool(r.agrees)
            for r in table.itertuples(index=False)
        }
        prints += bool(mine)
        pairs += len(mine)
        wrong += sum(not x for x in mine.values())
        apart += len(set(mine.items()) ^ set(theirs.items()))
    print("rates against ratios, slips planted:", slips, "|", prints,
          "prints", pairs, "pairs,",
          apart, "judged differently,", wrong, "sent back to the page")


def main():
    rates = load_di_entitlement_rates()
    print("disability settings:", rates.spec.post_conversion_mortality,
          rates.spec.non_di_mortality, rates.spec.death_mode)
    text = C.write_copy(C.right_copy())
    people, given, there, applied, engine_log, di_log = run(rates, text)
    at = E.youngest_band_sizes(E.read_copy(text))
    for v in E.check_sorting(given, people, there, at):
        print("  ", verdict(v))
    log = di_log[LAST]
    print("the disability part's log:", list(log.columns))
    print("its bands are single ages:",
          bool((log["band_lower"] == log["band_upper"]).all()),
          "| cells it calls infeasible:",
          sum(int(x["infeasible"].sum()) for x in di_log.values()))
    di = by_age(di_log, "non_di_factor",
                lambda r: (r["band_lower"], r["band_upper"]))
    engine = by_age(engine_log, "factor", lambda r: (r["age"], r["age"]))
    print("factor from 62 to 100, smallest and largest: engine",
          np.nanmin(engine[:, :, 62:101]), np.nanmax(engine[:, :, 62:101]),
          "disability", np.nanmin(di[:, :, 62:101]),
          np.nanmax(di[:, :, 62:101]))
    have = ~np.isnan(engine)
    engine, di = younger(engine, have), younger(di, have)
    read = E.read_factors(engine_log, di_log)
    print("factors as the check reads them against mine:",
          np.abs(read.engine - engine).max(),
          np.abs(read.disability - di).max())
    # The product of rule 28 against the chance that each person had.
    reading = Kept(text)
    y = applied["year"].to_numpy() - FIRST
    s = (applied["sex"] == "male").to_numpy().astype(int)
    a = np.minimum(applied["start_age"].to_numpy(), 120)
    fixed = (applied["di_entitled"] | applied["di_origin_converted"])
    ratio = np.ones(len(applied))
    numbers = reading.run("main", range(FIRST, LAST + 1))
    for k, (year, sex, age, group) in enumerate(zip(
        applied["year"], applied["sex"], a, applied["earnings_group"],
        strict=True)):
        if group != "none" and age >= 62:
            ratio[k] = np.exp(numbers[year, sex][age][int(group) - 1])
    base = q_all[y, s, a]
    real = applied["q_applied"].to_numpy()
    product = np.minimum(1, base * ratio * engine[y, s, a] * di[y, s, a])
    steps = np.minimum(
        1, np.minimum(1, base * ratio * engine[y, s, a]) * di[y, s, a])
    free = ~fixed.to_numpy()
    print("person-years", len(applied), "not disabled", int(free.sum()),
          "| product against the real chance: above 1e-9 in",
          int((np.abs(product - real)[free] > 1e-9).sum()), "largest",
          np.abs(product - real)[free].max(),
          "| cut at 1 before the disability part:",
          np.abs(steps - real)[free].max())
    odd = free & (np.abs(product - real) > 1e-9)
    if odd.any():
        print("   youngest age where they differ:", int(a[odd].min()))
    beside(text, engine, di, engine * di, "right print")
    # How far the printed years stand from the target, and through what.
    target = E.build_target(E.read_copy(text))["main"]
    span = tuple(range(FIRST, LAST + 1))
    alone = np.ones_like(di)
    # Where disabled workers use up all deaths, everybody else gets 0.
    kept = np.where(di == 0, 1.0, di)
    for name, factors in {
        "both parts": E.Factors(span, engine, di),
        "the engine's factor alone": E.Factors(span, engine, alone),
        "the disability part's alone": E.Factors(span, alone, di),
        "the same, but 1 where it is 0": E.Factors(span, alone, kept),
    }.items():
        t = E.printed_life_years(target, factors)
        gap = (t["years_of_life"] - t["target"]).abs()
        print(f"   from the target, {name}: middle {gap.median():.2f}, "
              f"nine in ten under {gap.quantile(0.9):.2f}, "
              f"at most {gap.max():.2f}")
    old = di[:, :, 65:101]
    print("   ages 65 to 100: cells", old.size, "factor 0 in",
          int((old == 0).sum()), "| people in the sorting of the last year",
          int((there["year"] == LAST).sum()))
    if len(sys.argv) > 3:
        return
    done = 0
    for seed in range(820000, 820400):
        other, _ = draw(seed)
        ok, _ = attempt(lambda: E.build_target(E.read_copy(other)))
        good, _ = attempt(lambda: Kept(other).run("main", [2010]))
        if ok and good and E.read_copy(other).rate_is and any(
            r[8] not in ("", "-", "*", "0", "0.00")
            for r in (x.split(",") for x in other.splitlines()[5:])
        ):
            result, why = attempt(lambda: beside(
                other, engine, di, engine * di, f"random print {seed}"))
            if why:
                print(f"random print {seed}: {why[:150]}")
            done += 1
        if done == 12:
            break
    rates_check(False)
    rates_check(True)
    print("seconds", round(time.time() - clock))


if __name__ == "__main__":
    main()
