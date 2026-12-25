"""The right prints and random ones in the real engine, once more."""

import sys
import time

import mine
import pandas as pd
import prints2
import two_kinds
from populace_dynamics.engine.di_entitlement_rates import DIEntitlementSpec
from populace_dynamics.engine.loop import PeriodContext
from tools import C, E, M, attempt, first_tables, np, trustees, verdict

clock = time.time()
BASE = M.trustees_mortality()


def model(table):
    return M.earnings_mortality(
        table, weight_column="weight", di_configuration=DIEntitlementSpec(),
        baseline=BASE)


def right():
    copies = C.right_copies()
    print("right prints:", list(copies))
    for name, copy in copies.items():
        text = C.write_copy(copy)
        verdicts = E.check_release(
            text, E.shuffled_copy(text), first_tables, model)
        largest = {}
        for v in verdicts:
            largest[v.rule] = max(largest.get(v.rule, 0.0), v.size)
        a, b, c = two_kinds.first(text), two_kinds.P.second(text), (
            mine.arrays(text))
        print(f"{name}: {sum(v.passed for v in verdicts)} of {len(verdicts)}"
              f" pass, runs {sorted({v.run for v in verdicts if v.run})},"
              f" fourth reading apart from first {mine.gap(a, c):.2g},"
              f" from second {mine.gap(b, c):.2g},"
              f" years listed alike {a['listed'] == c['listed']}",
              f"[{time.time() - clock:.0f} s]")
        for v in verdicts:
            if not v.passed:
                print("   ", verdict(v))
        print("   largest:", {k[:34]: f"{x:.2g}" for k, x in largest.items()})


def usable(seed):
    text, _ = prints2.draw(seed)
    tables, _ = attempt(lambda: first_tables(text))
    ours, _ = attempt(lambda: mine.arrays(text))
    target, _ = attempt(lambda: E.build_target(E.read_copy(text)))
    return text, tables, ours, target


def hand(limit):
    """People made up here, against the fourth reading and the file."""
    q = trustees()
    seed, done, cells, full = 0, 0, 0, 0
    worst = dict.fromkeys(("groups", "none", "disabled", "deaths", "young",
                           "shuffled"), 0.0)
    rng = np.random.default_rng(5)
    while time.time() - clock < limit:
        _, tables, ours, _ = usable(f"by hand {seed}")
        seed += 1
        if tables is None or ours is None:
            continue
        done += 1
        for run, table in tables.items():
            engine = model(table)
            for year in (2010, 2014, 2019, 2024, 2061, 2100):
                y = year - 2010
                n = ours["numbers"][run].shape[-1]
                parts = []
                for s, sex in enumerate(mine.SEXES):
                    size = ours["sizes"][run][y, s]
                    risk = np.exp(ours["numbers"][run][y, s])
                    for g in range(n):
                        parts.append(pd.DataFrame({
                            "sex": sex, "age": range(121),
                            "weight": 0.7 * size[np.maximum(
                                range(121), 62), g],
                            "earnings_group": str(g + 1), "di": 0,
                            "want": risk[:, g]}))
                    for who, w, di in (("none", 0.2, 0), ("1", 0.06, 1),
                                       (str(n), 0.04, 2)):
                        parts.append(pd.DataFrame({
                            "sex": sex, "age": range(121), "weight": w,
                            "earnings_group": who, "di": di, "want": 1.0}))
                people = pd.concat(parts, ignore_index=True)
                people["person_id"] = np.arange(len(people))
                people["birth_year"] = year - 1 - people["age"]
                people["year"] = year - 1
                people["di_entitled"] = people["di"] == 1
                people["di_conversion_year"] = pd.array(
                    [year - 1 if d == 2 else None for d in people["di"]],
                    dtype="Int64")
                people["education_mortality"] = "not_modeled"
                people["race_mortality"] = "not_modeled"
                when = PeriodContext(period_index=0, year=year, draw_index=0,
                                     metadata={})
                got = np.asarray(engine.evaluate(people, when)[0])
                turn = rng.permutation(len(people))
                again = np.asarray(engine.evaluate(
                    people.iloc[turn].reset_index(drop=True), when)[0])
                base = q[y, (people["sex"] == "male").astype(int),
                         people["age"]]
                want = people["want"].to_numpy()
                cell = people.assign(x=base * want >= 1).groupby(
                    ["sex", "age"])["x"]
                at_1 = cell.transform("any").to_numpy()
                cells += cell.ngroups
                full += int(cell.any().sum())
                miss = np.abs(got / base / want - 1)
                healthy = (people["di"] == 0).to_numpy()
                nobody = (people["earnings_group"] == "none").to_numpy()
                young = (people["age"] < 62).to_numpy()
                deaths = people.assign(
                    a=people["weight"] * got, b=people["weight"] * base
                ).groupby(["sex", "age"])[["a", "b"]].sum()
                for key, x in {
                    "groups": miss[healthy & ~nobody & ~at_1],
                    "none": miss[nobody & ~at_1],
                    "disabled": np.abs(got - base)[~healthy],
                    "deaths": np.abs(deaths["a"] / deaths["b"] - 1),
                    "young": np.abs(got - base)[young],
                    "shuffled": np.abs(got[turn] - again),
                }.items():
                    worst[key] = max(worst[key], float(np.max(x)))
    print("people made up here:", done, "prints of", seed, "drawn,", cells,
          "cells,", full, "left out for a chance of 1; largest miss:",
          {k: f"{x:.2g}" for k, x in worst.items()})


def drawn(limit):
    """Random prints of the second kind, judged by the check."""
    seed = passed = stopped = 0
    failed, worst = [], {}
    end = time.time() + limit
    while time.time() < end:
        _, tables, _, target = usable(f"in the engine {seed}")
        seed += 1
        if tables is None or target is None:
            stopped += 1
            continue
        bad = set(tables) != set(target)
        for run in target:
            for v in E.check_engine(model(tables[run]), target[run],
                                    (2010, 2017, 2100)):
                worst[v.rule] = max(worst.get(v.rule, 0.0), v.size)
                if not v.passed:
                    bad = True
                    failed.append((seed - 1, verdict(v)))
        passed += not bad
    print("random prints of the second kind in the engine:", seed, "pass",
          passed, "a program refuses", stopped, "largest",
          {k[:34]: f"{x:.2g}" for k, x in worst.items()})
    rules = {}
    for n, line in failed:
        rules.setdefault(line.split(" | ")[1], set()).add(n)
    print("   failing:", {k: len(v) for k, v in rules.items()})
    for line in failed[:6]:
        print("   ", line)


if __name__ == "__main__":
    if sys.argv[1] == "right":
        right()
    else:
        hand(float(sys.argv[2]))
        drawn(float(sys.argv[3]))
