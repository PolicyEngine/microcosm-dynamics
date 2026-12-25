"""One small case for each correction and each open word, in all three."""

import mine
from named_cases import HEAD, S, a_print
from tools import C, E, attempt, first_tables, np
from two_kinds import P, first

RATES = ("9", "8", "7")
A = ("1.40", "1.00", "0.60")
FINE = a_print([(2010, 2010, 62, "", S, A, RATES)], unit="1000", kind="rate")
EVERY = "\u0661\u0662"  # one and two in Arabic script


def judge(name, text, ages=(62, 70), year=2010, group=(0, -1)):
    said, got = [], []
    for work in (first, P.second, mine.arrays):
        out, why = attempt(lambda: work(text))
        got.append(out)
        said.append("goes on" if out else "refuses: " + why.partition(": ")[
            2][:58].encode("ascii", "replace").decode())
    alive = [x for x in got if x]
    same = len(alive) < 2 or all(
        mine.gap(x, alive[0]) < 1e-9 for x in alive[1:])
    if len({s[:7] for s in said}) == 1:
        line = f"all three {said[0][:7].strip()}"
    else:
        line = " | ".join(said)
    numbers = ""
    if alive and ages:
        x = alive[-1]["numbers"]["main"][year - 2010, 0]
        numbers = " ".join(
            f"{a}: " + "/".join(f"{x[a, g]:+.4f}" for g in group)
            for a in ages)
    print(f"  {name}: {line}{'' if same else ' NUMBERS DIFFER'} {numbers}")


def main():
    print("U and K, and the column of rates")
    none = FINE
    for r in RATES:
        none = none.replace(f",{r},1\n", ",,1\n")
    judge("filled, no rate", none, ())
    dash, star = FINE, FINE
    for r in RATES:
        dash = dash.replace(f",{r},1\n", ",-,1\n")
        star = star.replace(f",{r},1\n", ",*,1\n")
    judge("filled, only dashes", dash, ())
    judge("filled, only stars", star, ())
    judge("filled, one rate", dash.replace("1.40,-", "1.40,9"), ())
    judge("filled, one zero", dash.replace("1.40,-", "1.40,0"), ())
    empty = FINE.replace("U,1000", "U,").replace("K,rate", "K,")
    judge("empty, with rates", empty, ())
    judge("empty, no rates", none.replace("U,1000", "U,").replace(
        "K,rate", "K,"), ())
    print("numbers, as ratio, rate and size")
    for x in ("1e1", "1_0", "+1.3", "1.2.3", "inf", "nan", "-1.3", "1,3",
              "1.30*", "0x1", "1.", ".9", " 1.3 ", "1 .3", ".", EVERY[0],
              "\uff11", "\u00b2", "1.3%", "01.3"):
        cell = f'"{x}"' if "," in x else x
        shown = x.encode("ascii", "backslashreplace").decode()
        judge(f"ratio {shown}", FINE.replace("1.40", cell), ())
        judge(f"rate {shown}", FINE.replace(",9,1\n", f",{cell},1\n"), ())
        judge(f"size {shown}", FINE.replace(",0.5,", f",{cell},"), ())
    print("whole numbers")
    for name, old, new in (
        ("year 2010.0", "2010,2010,", "2010.0,2010,"),
        ("year in another script", "2010,2010,", f"2{EVERY[0]}10,2010,"),
        ("age 62.0", ",62,", ",62.0,"),
        ("age in another script", ",62,", f",6{EVERY[1]},"),
        ("group 1.0", ",1,0.5", ",1.0,0.5"),
        ("T,2022.0", "T,2022", "T,2022.0"), ("B empty", "B,1931", "B,"),
        ("U,1e3", "U,1000", "U,1e3"), ("U,10000", "U,1000", "U,10000"),
        ("U,10", "U,1000", "U,10"), ("U,1000.0", "U,1000", "U,1000.0"),
        ("U,01000", "U,1000", "U,01000"),
        ("K,Rate", "K,rate", "K,Rate"),
    ):
        judge(name, FINE.replace(old, new), ())
    print("bands and lines")
    judge("62 to 125", FINE.replace(",62,,", ",62,125,"), ())
    judge("62 to 121", FINE.replace(",62,,", ",62,121,"), ())
    judge("62 to 120", FINE.replace(",62,,", ",62,120,"), ())
    judge("121 and over", FINE.replace(",62,,", ",121,,"), ())
    judge("121 to 130", FINE.replace(",62,,", ",121,130,"), ())
    judge("B before T", FINE.replace("T,2022\nB,1931", "B,1931\nT,2022"), ())
    judge("U before T", FINE.replace("T,2022\nB,1931\nU,1000",
                                     "U,1000\nT,2022\nB,1931"), ())
    for sign in ("-", "--", "\u2010", "\u2012", "\u2013", "\u2014", "\u2015",
                 "\u2212", "*", "**", "-*", "n/a", "\u2020"):
        shown = sign.encode("ascii", "backslashreplace").decode()
        judge(f"blank sign {shown}", FINE.replace("1.40", sign).replace(
            "62,,", "62,64,") + "".join(
            f"2010,2010,{sex},65,,{g},0.3,1.1,7,1\n"
            for sex in ("female", "male") for g in (1, 2, 3)), ())
    print("words that the design leaves open")
    judge("shared groups of size 0", a_print([
        (2010, 2010, 62, 64, S, ("1.40", "1.00", ""), None),
        (2010, 2010, 65, "", ("0", "0.5", "0.5"), ("1.20", "", "0.80"),
         None)]))
    judge("a band's sizes add to 0", a_print([
        (2010, 2010, 62, "", ("0", "0", "0"), A, None)]))
    judge("no band reaches 62", a_print([
        (2010, 2010, 50, 54, ("0.2", "0.3", "0.5"), A, None),
        (2010, 2010, 55, 61, S, ("1.20", "1.00", "0.80"), None)]))
    judge("50 to 59, 65 to 74, 75 and over", a_print([
        (2010, 2010, 50, 59, ("0.2", "0.3", "0.5"), A, None),
        (2010, 2010, 65, 74, S, ("1.20", "1.00", "0.80"), None),
        (2010, 2010, 75, "", S, ("1.10", "1.00", "0.90"), None)]),
        (62, 64, 65, 80))
    judge("60 and over in 2005, oldest 54", a_print([
        (2005, 2005, 60, "", S, A, None),
        (2012, 2012, 62, "", S, ("1.10", "1.00", "0.90"), None)], born=1950))
    judge("ratios for women only", a_print([
        (2010, 2010, 62, "", S, A, RATES, "female"),
        (2010, 2010, 62, "", S, None, RATES, "male")], unit="1000",
        kind="rate"))
    judge("one group blank in two bands in a row", a_print([
        (2010, 2010, 62, 64, S, A, None),
        (2010, 2010, 65, 69, ("0.3", "0.3", "0.4"), ("", "1.05", "0.80"),
         None),
        (2010, 2010, 70, "", ("0.4", "0.3", "0.3"), ("", "1.02", "0.90"),
         None)]), (62, 66, 75))
    print("the design's sample numbers, women, group 1")
    five = ("1.30", "1.15", "1.00", "0.85", "0.70")
    even = a_print([(2010, 2010, 62, "", ("0.2",) * 5, five, None)])
    for who, work in (("first", first), ("second", P.second),
                      ("fourth", mine.arrays)):
        x = work(even)["numbers"]
        out = [x["main"][0, 0, 70, 0], x["growing"][90, 0, 70, 0]]
        for kind in ("chance", "rate"):
            per = a_print([(2010, 2010, 62, "", ("0.2",) * 5, None,
                            ("130", "115", "100", "85", "70"))],
                          unit="1000", kind=kind)
            out.append(work(per)["numbers"]["main"][0, 0, 70, 0])
        out.append(work(a_print([(2010, 2010, 62, "", (
            "0.3", "0.2", "0.2", "0.2", "0.1"), five, None)]))[
                "numbers"]["main"][0, 0, 70, 0])
        print(f"  {who}:", " ".join(f"{v:.4f}" for v in out))
    print("dash against empty cell in two copies:", E.compare_copies(
        FINE.replace("1.40", "-"), FINE.replace("1.40", "")).passed)
    print("prints to refuse:", {k: [attempt(lambda: w(C.write_copy(c)))[0]
          is None for w in (first_tables, C.right_tables, mine.arrays)]
          for k, c in C.prints_to_refuse().items()})
    assert HEAD and np


if __name__ == "__main__":
    main()
