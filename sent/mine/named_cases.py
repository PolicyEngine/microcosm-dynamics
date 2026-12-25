"""Small prints and lists, one for each point where words can be read twice."""

from fractions import Fraction

import pandas as pd

import third as T
from tools import (
    C, E, G, M, OTHER, R, Kept, attempt, first_copy, first_tables, np, spread,
)

HEAD = "year,year_last,sex,age_lower,age_upper,group,share,ratio,rate,page"


def a_print(bands, covered=2022, born=1931, unit="", kind=""):
    """``bands``: year, last, low, high, sizes, ratios, rates; both sexes."""
    rows = []
    for year, last, low, high, sizes, ratios, rates, *sexes in bands:
        for sex in sexes or ("female", "male"):
            for g in range(len(sizes)):
                rows.append(
                    f"{year},{last},{sex},{low},{high},{g + 1},{sizes[g]},"
                    f"{ratios[g] if ratios else ''},"
                    f"{rates[g] if rates else ''},1"
                )
    return "\n".join(
        [f"T,{covered}", f"B,{born}", f"U,{unit}", f"K,{kind}", HEAD, *rows]
    ) + "\n"


S = ("0.5", "0.3", "0.2")
A, B2, D = ("1.40", "1.00", "0.60"), ("1.20", "1.00", "0.80"), (
    "1.10", "1.00", "0.90")


def numbers(work):
    got, why = attempt(work)
    return (None, why[:110]) if got is None else (got, "")


def show(name, text, ages, years=(2010,), run="main"):
    """Women's number for group 1 in each program and in my readings."""
    print(f"\n{name}")
    readers = {
        "first": lambda y: spread(first_tables(text)[run], n)[y - 2010, 0],
        "second": lambda y: np.log(
            E.build_target(E.read_copy(text))[run].ratio
        )[y - 2010, 0],
        "mine": lambda y: mine(Kept(text), y),
    }
    n = 1 + max(int(r.split(",")[5]) for r in text.splitlines()[5:]) - 1

    def mine(reading, y):
        got = reading.run(run, [y])
        if got is None:
            raise KeyError(run)
        got = got[y, "female"]
        out = np.zeros((121, reading.G))
        for age, row in got.items():
            out[age] = row
        return out

    for key, other in OTHER.items():
        readers[f"mine, {key} = {other}"] = (
            lambda y, key=key, other=other: mine(
                Kept(text, **{key: other}), y)
        )
    base, said = {}, {}
    for who, work in readers.items():
        line = []
        for y in years:
            got, why = numbers(lambda: work(y))
            line.append(why or " ".join(
                f"{age}:{got[age, 0]:+.4f}/{got[age, -1]:+.4f}"
                for age in ages))
        if who == "mine":
            base = line
        if who.startswith("mine, ") and line == base:
            continue
        said.setdefault(" | ".join(line), []).append(who)
    for line, who in said.items():
        print(f"  {'; '.join(who)}: {line}")
    said = {}
    for who, work in {
        "first": lambda: 1 - G._cuts(
            G._printed_sizes(R.sorting_sizes(first_copy(text)))["female"],
            years[0] - 62)[-1],
        "second": lambda: E.youngest_band_sizes(E.read_copy(text))(
            "female", years[0])[-1],
        "mine": lambda: float(Kept(text).cut_sizes("female", years[0])[-1]),
    }.items():
        got, why = attempt(work)
        line = why[:60] if got is None else round(float(got), 4)
        said.setdefault(line, []).append(who)
    print("  top group's size at the cut:", said)


def lists():
    """Places on the edge, and lists that weigh nothing."""
    base = {"sex": "female", "insured": True, "disabled_from": None,
            "pension": None, "totalization": None}
    wages = {y: 100.0 for y in range(1970, 2101)}
    half = lambda sex, year: [Fraction(1, 2), Fraction(1, 2)]
    sizes = pd.DataFrame(
        [(2010, sex, str(g), 0.5) for sex in T.SEXES for g in (1, 2)],
        columns=["year", "sex", "group", "size"])

    def three(name, people, presence, sizes=sizes, at=half):
        from crowds import first_sorting, frames

        one, two, there = frames(people, presence, False)
        a, ea = attempt(lambda: first_sorting(one, there, sizes, wages)[0]
                        .set_index(["year", "person_id"])["group"])
        b, eb = attempt(lambda: E.groups_by_year(E.sort_people(
            two, there,
            lambda s, y: np.array([float(x) for x in at(s, y)]),
            wages.__getitem__), there)
            .set_index(["year", "person_id"])["group"])
        c, ec = attempt(lambda: T.sort(people, presence, at, wages)[0])
        c2, _ = attempt(
            lambda: T.sort(people, presence, at, wages, small="both")[0])
        print(f"\n{name}")
        said = {}
        for who, got, why in (("first", a, ea), ("second", b, eb),
                              ("mine", c, ec), ("mine, both years", c2, "")):
            line = why[:100] or "stops" if got is None else " ".join(
                f"{y}/{i}:{g}" for (y, i), g in sorted(dict(got).items())
                if len(got) < 14 or i < 10 or i > 990)
            said.setdefault(line, []).append(who)
        for line, who in said.items():
            print(f"  {'; '.join(who)}: {line}")

    many = {i: {**base, "born": 1945, "aime": 100.0 + i} for i in range(60)}
    there = dict.fromkeys(range(60), 1.0)
    late = {**many, 991: {**base, "born": 1945, "aime": 9999.0},
            992: {**base, "born": 1945, "aime": 1.0}}
    three("the best paid and the worst paid join late", late,
          {2010: there, 2011: {**there, 991: 1.0, 992: 1.0}})
    three("a list that weighs nothing",
          {1: {**base, "born": 1945, "aime": 5.0},
           2: {**base, "born": 1945, "aime": 6.0}},
          {2010: {1: 0.0, 2: 0.0}})
    crowd = {i: {**base, "born": 1940, "aime": 100.0 + i}
             for i in range(100, 145)}
    crowd |= {i: {**base, "born": 1939, "aime": 1000.0 + i}
              for i in range(200, 205)}
    crowd |= {i: {**base, "born": 1941, "aime": 1.0 + i / 1000}
              for i in range(300, 305)}
    crowd |= {i + 890: crowd.pop(i) for i in range(118, 127)}
    three("45 born in 1940, 5 in 1939, 5 in 1941", crowd,
          {2010: dict.fromkeys(crowd, 1.0)})
    same = {i: {**base, "born": 1945, "aime": 7.0} for i in range(60)}
    fifth = pd.DataFrame(
        [(2010, sex, str(g), 0.2) for sex in T.SEXES for g in range(1, 6)],
        columns=["year", "sex", "group", "size"])
    three("sixty with the same earnings, five equal groups",
          {**{i: same[i] for i in range(9)},
           **{i + 100: same[i] for i in range(9, 60)}},
          {2010: dict.fromkeys([*range(9), *range(109, 160)], 1.0)},
          fifth, lambda s, y: [Fraction(1, 5)] * 5)


def only_lists():
    """The lists, unknown years of birth, and what the engine says to them."""
    from crowds import first_sorting, frames
    from populace_dynamics.engine.loop import PeriodContext

    lists()
    base = {"sex": "female", "insured": True, "disabled_from": None,
            "pension": None, "totalization": None, "aime": 100.0}
    people = {i: {**base, "born": 1940 if i else None} for i in range(3)}
    one, two, there = frames(people, {2012: dict.fromkeys(people, 1.0)},
                             False)
    sizes = pd.DataFrame(
        [(2010, sex, str(g), 0.5) for sex in T.SEXES for g in (1, 2)],
        columns=["year", "sex", "group", "size"])
    given, counts = first_sorting(one, there, sizes, M.average_wages())
    print("\nthree people, one without a known year of birth")
    print("  first counts:", counts[2012]["people"].to_dict())
    print("  its sentence:", G.statements(
        counts[2012], sexes_ranked_together=False, sizes_by_sex=True))
    done = E.sort_people(two, there, lambda s, y: np.array([0.5, 0.5]))
    table = E.people_in_none(done, there, 2012, psid=False)
    print("  second counts:", dict(zip(table["reason"], table["people"],
                                       strict=True)))
    model = M.earnings_mortality(
        first_tables(C.write_copy(C.right_copy()))["main"],
        weight_column="weight", baseline=M.trustees_mortality(2012, 2012))
    frame = pd.DataFrame({
        "person_id": [0, 1], "sex": "female", "age": [71, 71],
        "birth_year": [np.nan, 1940.0], "weight": 1.0,
        "earnings_group": "none", "education_mortality": "not_modeled",
        "race_mortality": "not_modeled"})
    print("  the engine:", attempt(lambda: model.evaluate(
        frame, PeriodContext(period_index=0, year=2012, draw_index=0,
                             metadata={})))[1])


def main():
    show("1a. a band that ends before 62, then 62 to 64 in a later year",
         a_print([(2010, 2010, 55, 61, ("0.2", "0.3", "0.5"), A, None),
                  (2010, 2010, 65, "", S, B2, None),
                  (2015, 2015, 62, "", S, D, None)]), (62, 64, 65, 79))
    show("1b. the same in the last printed year",
         a_print([(2010, 2010, 55, 61, ("0.2", "0.3", "0.5"), A, None),
                  (2010, 2010, 65, "", S, B2, None)]), (62, 64, 65, 79))
    show("1c. an open band whose oldest people are under 62",
         a_print([(2005, 2005, 60, "", S, A, None),
                  (2012, 2012, 62, "", S, D, None)], born=1950),
         (62, 64, 80))
    show("1d. nothing from 62 on in the last printed year",
         a_print([(2010, 2010, 55, 59, S, A, None)]), (62, 80))
    show("2. ratios for women only, rates for both",
         a_print([(2010, 2010, 62, "", S, A, ("9", "8", "7"), "female"),
                  (2010, 2010, 62, "", S, None, ("9", "8", "7"), "male")],
                 unit="1000", kind="rate"), (62, 80))
    show("3. ratios from 2015 on, only rates in 2010",
         a_print([(2010, 2010, 62, "", S, None, ("9", "8", "4")),
                  (2015, 2015, 62, "", S, D, ("9", "8", "7"))],
                 unit="1000", kind="rate"), (62, 80), (2010, 2015))
    show("4. a printed size of 0.000",
         a_print([(2010, 2010, 62, 64, ("0.4", "0.4", "0.2"), A, None),
                  (2010, 2010, 65, "", ("0.6", "0.4", "0.000"), B2, None)]),
         (62, 70))
    show("5. U and K filled, no rate in the copy",
         a_print([(2010, 2010, 62, "", S, A, None)], unit="1000",
                 kind="rate"), (62,))
    show("6. the shared groups all have size 0",
         a_print([(2010, 2010, 62, 64, S, ("1.40", "1.00", ""), None),
                  (2010, 2010, 65, "", ("0", "0.5", "0.5"),
                   ("1.20", "", "0.80"), None)]), (62, 70))
    show("7. one group blank in two bands in a row",
         a_print([(2010, 2010, 62, 64, S, A, None),
                  (2010, 2010, 65, 69, ("0.3", "0.3", "0.4"),
                   ("", "1.05", "0.80"), None),
                  (2010, 2010, 70, "", ("0.4", "0.3", "0.3"),
                   ("", "1.02", "0.90"), None)]), (62, 66, 75))
    show("8. the early prints have no sizes, 2021 has",
         a_print([(2010, 2010, 62, "", ("", "", ""), A, None),
                  (2021, 2021, 62, "", S, D, None)]), (62, 80), (2010,),
         "before_pandemic")
    show("9. before the pandemic, men's only early print lacks a group",
         a_print([(2010, 2010, 62, "", S, A, None, "female"),
                  (2010, 2010, 62, "", S, ("1.40", "", "0.60"), None,
                   "male"),
                  (2021, 2021, 62, "", S, D, None)]), (62, 80), (2010,),
         "before_pandemic")
    show("10. rates only, and two bands share no printed group",
         a_print([(2010, 2010, 62, 64, ("0.5", "0.5"), None, ("0.010", "")),
                  (2010, 2010, 65, "", ("0.5", "0.5"), None, ("", "0.020"))],
                 unit="1", kind="rate"), (62, 70))
    show("11. the worked numbers: ratios, five equal groups, 2010 and 2100",
         a_print([(2010, 2010, 62, "", ("0.2",) * 5,
                   ("1.30", "1.15", "1.00", "0.85", "0.70"), None)]),
         (62, 120), (2010, 2100), "growing")
    for kind in ("chance", "rate"):
        show(f"11. the worked numbers: 130 to 70 per 1,000 as a {kind}",
             a_print([(2010, 2010, 62, "", ("0.2",) * 5, None,
                       ("130", "115", "100", "85", "70"))], unit="1000",
                     kind=kind), (62, 120))
    show("11. the worked numbers: sizes 0.3, 0.2, 0.2, 0.2 and 0.1",
         a_print([(2010, 2010, 62, "", ("0.3", "0.2", "0.2", "0.2", "0.1"),
                   ("1.30", "1.15", "1.00", "0.85", "0.70"), None)]),
         (62, 120))
    fine = a_print([(2010, 2010, 62, "", S, A, ("9", "8", "7"))],
                   unit="1000", kind="rate")
    print("\nwhat each program says to a wrong copy (empty: it goes on)")
    for name, text in {
        "as it should be": fine,
        "1.40* in a ratio": fine.replace("1.40", "1.40*"),
        "1,400 in quotes": fine.replace(",1.40,", ',"1,400",'),
        "a double dash": fine.replace("1.40", "--"),
        "a star for a rate": fine.replace(",9,", ",*,"),
        "U,1,000": fine.replace("U,1000", "U,1,000"),
        "U,10": fine.replace("U,1000", "U,10"),
        "K,rates": fine.replace("K,rate", "K,rates"),
        "U missing": fine.replace("U,1000", "U,"),
        "no line K": fine.replace("K,rate\n", ""),
        "B before T": fine.replace("T,2022\nB,1931", "B,1931\nT,2022"),
        "1e3 as a rate": fine.replace(",9,", ",1e1,"),
        "a rate of 2,100 per 1,000": fine.replace(",9,", ",2100,"),
        "a rate of 1,900 per 1,000": fine.replace(",9,", ",1900,"),
        "a chance of exactly 1": fine.replace("K,rate", "K,chance").replace(
            ",9,", ",1000,"),
        "a band up to 125": fine.replace("62,,", "62,125,"),
        "T,2100": fine.replace("T,2022", "T,2100"),
        "a sex called women": fine.replace("female", "women"),
        "two bands overlap": fine + "2010,2010,female,60,62,1,,1.1,,1\n",
        "a cell twice": fine + fine.splitlines()[-1] + "\n",
        "a year after T": fine.replace("2010,2010", "2010,2023"),
        "group 4 without 3": fine.replace(",3,0.2", ",4,0.2"),
    }.items():
        one = attempt(lambda: first_tables(text))[1]
        two = attempt(lambda: E.build_target(E.read_copy(text)))[1]
        mine = attempt(lambda: Kept(text).run("main", [2010]))[1]
        three = [bool(x) for x in (one, two, mine)]
        if len(set(three)) == 1:
            print(f"  {name}: all three {'refuse' if one else 'go on'}")
        else:
            print(f"  {name}: first {one[:60]!r}, second {two[:60]!r}, "
                  f"mine {mine[:60]!r}")
    dash = fine.replace("1.40", "-")
    more = fine.replace("62,,", "62,64,") + "".join(
        f"2010,2010,{sex},65,,{g},0.3,1.1,7,1\n"
        for sex in ("female", "male") for g in (1, 2, 3))
    bare = more.replace("0.5,1.40,9", ",,")
    gone = "\n".join(
        line for line in bare.splitlines() if ",,,,1" not in line
        and ",,," not in line) + "\n"
    print("\ntwo copies: a dash against an empty cell",
          E.compare_copies(dash, fine.replace("1.40", "")).passed,
          "| U differs",
          E.compare_copies(fine, fine.replace("U,1000", "U,100")).cell,
          "| K differs",
          E.compare_copies(fine, fine.replace("K,rate", "K,chance")).cell,
          "| B differs",
          E.compare_copies(fine, fine.replace("B,1931", "B,1932")).cell,
          "| 1.4 for 1.40",
          E.compare_copies(fine, fine.replace("1.40", "1.4")).cell,
          "| a blank row against no row",
          E.compare_copies(bare, gone).passed, len(bare) - len(gone),
          "| a printed row against no row",
          E.compare_copies(more, gone).cell)
    lists()
    print("\nno stop, then the first program on rates with U,1:")
    text = C.write_copy(C.rates_as_if_per_person())
    print("  with the stop:", attempt(lambda: first_tables(text))[1][:120])
    R._HIGHEST_CHANCE = float("inf")
    wrong = spread(first_tables(text)["main"], 5)
    R._HIGHEST_CHANCE = 1.0
    right = np.log(E.build_target(C.right_copy_of_rates())["main"].ratio)
    print("  without it, group 1, women, 2010, age 62:",
          wrong[0, 0, 62, 0], "right:", right[0, 0, 62, 0])
    print("  wages: mine and the check's agree:",
          all(M.average_wages()[y] == E.average_wage(y)
              for y in range(1970, 2101)))


if __name__ == "__main__":
    import sys

    only_lists() if len(sys.argv) > 1 else main()
