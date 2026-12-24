"""Are the wrong tables what their names say? Made again from my reading."""

from tools import C, Kept, R, first_tables, mine_as_array, np, spread

YEARS = [2010, 2012, 2014, 2018, 2022, 2060, 2100]
OLD = np.arange(121) >= 62


def edited(text, change):
    """``change`` gets a row's cells and every row by its place."""
    lines = text.splitlines()
    rows = [line.split(",") for line in lines[5:]]
    at = {(r[0], r[2], int(r[3]), r[5]): list(r) for r in rows}
    out = [",".join(change(list(r), at)) for r in rows]
    return "\n".join([*lines[:5], *out]) + "\n"


def main():
    text = C.write_copy(C.right_copy())

    def numbers(text, run="main"):
        return mine_as_array(Kept(text), run, YEARS)

    def swap_years(r, at):
        pair = {"2010": "2018", "2018": "2010"}
        r[0], r[1] = pair.get(r[0], r[0]), pair.get(r[1], r[1])
        return r

    def late(r, at):
        before = at.get((r[0], r[2], int(r[3]) - 5, r[5]))
        if before:
            r[6], r[7] = before[6], before[7]
        return r

    def off(year, sex, low, group, by):
        def change(r, at):
            if (r[0], r[2], r[3], r[5]) == (year, sex, low, group):
                r[7] = f"{float(r[7]) + by:.3f}"
            return r

        return change

    def no_size(r, at):
        r[6] = ""
        return r

    def one_size(r, at):
        r[6] = at[r[0], r[2], 60, r[5]][6]
        return r

    def last_year(r, at):
        r[0] = r[1]
        return r

    def to_120(r, at):
        r[4] = r[4] or "120"
        return r

    n = numbers(text)
    low = OLD[:, None]
    early = n.copy()
    early[:, :, 60:62] = n[:, :, [62]]
    ages = np.arange(121)[:, None]
    chances = C.write_copy(C.right_copy_of_chances())
    mine = {
        "sexes swapped": n[:, ::-1],
        "groups reversed": n[..., ::-1],
        "two printed years swapped": numbers(edited(text, swap_years)),
        "bands one too late": numbers(edited(text, late)),
        "all ratios 1": 0 * n,
        "a ratio 0.01 off, first band": numbers(
            edited(text, off("2022", "female", "60", "1", 0.01))),
        "a ratio 0.01 off, 75 to 79": numbers(
            edited(text, off("2022", "male", "75", "3", 0.01))),
        "a ratio 0.01 off, last band": numbers(
            edited(text, off("2022", "female", "90", "5", 0.01))),
        "a ratio 0.001 off": numbers(
            edited(text, off("2022", "male", "65", "2", 0.001))),
        "ratio not logged": np.where(low, np.exp(n), n),
        "logged to base 10": np.where(low, n / np.log(10), n),
        "sizes ignored": numbers(edited(text, no_size)),
        "groups 5 percent too high": np.where(low, n + np.log(1.05), n),
        "numbers from 60 on": early,
        "numbers from 65 on": np.where(ages >= 65, n, 0),
        "the youngest band's sizes everywhere": numbers(
            edited(text, one_size)),
        "several years counted from their last": numbers(
            edited(text, last_year)),
        "the last band stops at its end": np.where(ages <= 90, n, 0),
        "the oldest ages from the same year": numbers(edited(text, to_120)),
        "the growing table": numbers(text, "growing"),
        "converted disabled workers not held": n,
        "chances a year late": n,
        "chances turned into chances again": numbers(
            chances.replace("K,chance", "K,rate")),
    }

    def without_stop(text):
        was, R._HIGHEST_CHANCE = R._HIGHEST_CHANCE, float("inf")
        try:
            return first_tables(text)
        finally:
            R._HIGHEST_CHANCE = was

    at, same = [y - 2010 for y in YEARS], 0
    for w in C.wrong_tables(first_tables, without_stop):
        got = spread(w.table, 5)[at]
        if w.name not in mine:
            print("  not made again:", w.name, "| from the right table:",
                  f"{np.abs(got - n).max():.3g}")
            continue
        gap = np.abs(got - mine[w.name]).max()
        same += gap < 1e-9
        if gap >= 1e-9:
            print("  apart:", w.name, gap)
    print(same, "of", len(mine), "wrong tables are what I make of the name")


if __name__ == "__main__":
    main()
