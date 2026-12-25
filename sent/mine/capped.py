"""Where a right table misses rule 21: only the ages with a chance of 1?"""

import sys
import time

import mine
import pandas as pd
from engine3 import model, usable
from populace_dynamics.engine.loop import PeriodContext
from tools import E, np, trustees


def chances(engine, ours, run, year):
    """What the engine gives each group: sex, age, group."""
    size = ours["sizes"][run][year - 2010]
    n = size.shape[-1]
    parts = [
        pd.DataFrame({
            "sex": sex, "age": range(121), "g": g,
            "weight": 0.8 * size[s][np.maximum(range(121), 62), g],
            "earnings_group": str(g + 1)})
        for s, sex in enumerate(mine.SEXES) for g in range(n)
    ]
    parts += [
        pd.DataFrame({"sex": sex, "age": range(121), "g": -1, "weight": 0.2,
                      "earnings_group": "none"}) for sex in mine.SEXES]
    people = pd.concat(parts, ignore_index=True)
    people["person_id"] = np.arange(len(people))
    people["birth_year"] = year - 1 - people["age"]
    people["year"] = year - 1
    people["di_entitled"] = False
    people["di_conversion_year"] = pd.array([None] * len(people), "Int64")
    people["education_mortality"] = people["race_mortality"] = "not_modeled"
    got = np.asarray(engine.evaluate(people, PeriodContext(
        period_index=0, year=year, draw_index=0, metadata={}))[0])
    out = np.zeros((2, 121, n))
    use = (people["g"] >= 0).to_numpy()
    out[(people["sex"] == "male").astype(int)[use], people["age"][use],
        people["g"][use]] = got[use]
    return out


def years(x):
    return E.years_of_life(np.moveaxis(x, 1, -1))


def main():
    limit, q, start = float(sys.argv[1]), trustees(), time.time()
    seed = done = over = 0
    rest, widest = 0.0, 0.0
    while time.time() - start < limit or seed <= 31:
        _, tables, ours, target = usable(f"in the engine {seed}")
        seed += 1
        if tables is None or ours is None or target is None:
            continue
        done += 1
        for run, table in tables.items():
            engine = model(table)
            for year in (2010, 2060, 2100):
                got = chances(engine, ours, run, year)
                ratio = np.exp(ours["numbers"][run][year - 2010])
                want = q[year - 2010][..., None] * ratio
                full = (want >= 1).any(axis=-1, keepdims=True)
                want = np.minimum(1, want)
                miss = np.abs(years(got) - years(want))
                mixed = np.where(full, got, want)
                rest = max(rest, np.abs(years(got) - years(mixed)).max())
                if miss.max() <= 0.1:
                    widest = max(widest, ratio[:, 100:].max())
                    continue
                s, g = np.unravel_index(miss.argmax(), miss.shape)
                over += 1
                ages = np.flatnonzero(full[s, 65:120, 0]) + 65
                print(f"   seed {seed - 1} {run} {year} {mine.SEXES[s]} group"
                      f" {g + 1}: {miss.max():.3f} years; a chance reaches 1"
                      f" from {ages.min()}; ratios to the average at 110:"
                      f" {ratio[s, 110].min():.2f} to {ratio[s, 110].max():.2f}")
    print("prints:", done, "tables that miss rule 21's 0.1:", over,
          "| largest miss once the ages with a chance of 1 are the engine's:",
          f"{rest:.1e}", "| widest ratio among those that pass:",
          f"{widest:.2f}")


if __name__ == "__main__":
    main()
