"""A third, slow reading of the rules for the table and for the sorting.

Written from the design's text alone, in exact fractions, before either
program was opened for this comparison. Where the text allows two readings,
the reading is chosen by name in ``choices``, so that a difference can be
traced to the words. The defaults are what the text says most plainly.
"""

import csv
import io
import math
from fractions import Fraction as F

SEXES = ("female", "male")
RUNS = ("main", "growing", "shrinking", "before_pandemic")
BLANKS = {"", "-", "\u2013", "\u2014", "*"}
OLDEST = 120

DEFAULTS = {
    # A band that ends before 62: "lends" sizes and values only, or it is
    # the first band and what follows it up to the next band is a "gap".
    "young": "lends",
    # An open band whose oldest people are under 62: it ends at its first
    # age as "printed", or its first age is "cut" at 62 before that.
    "open_below": "printed",
    # "If the study prints no ratios": the whole "study" or each "sex".
    "no_ratios": "study",
    # A blank takes a "printed" value, or one that may itself be "filled".
    "blank_from": "printed",
    # The same for a size from another year.
    "size_from": "printed",
    # A printed size of 0 is a "size" or "missing".
    "size_zero": "size",
    # Groups that both bands print, but all of size 0.
    "shared_zero": "one",
    # Rule 7's "youngest band": reaching 62, or the "literal" youngest.
    "youngest": "reaching",
    # And if no band of that print reaches 62: its "first" or its "last".
    "none_reaches": "first",
}
OTHER = {
    "young": "gap",
    "open_below": "cut",
    "no_ratios": "sex",
    "blank_from": "filled",
    "size_from": "filled",
    "size_zero": "missing",
    "shared_zero": "plain",
    "youngest": "literal",
    "none_reaches": "last",
}


class Refused(Exception):
    """The design stops here, or nothing in it says what to do."""


def number(text):
    text = text.strip()
    if text in BLANKS:
        return None
    if any(c not in "0123456789." for c in text):
        raise Refused(f"not a plain number: {text!r}")
    return F(text)


def read(text):
    rows = [r for r in csv.reader(io.StringIO(text)) if any(c for c in r)]
    top = {}
    while rows and rows[0][0] in ("T", "B", "U", "K"):
        r = rows.pop(0)
        if r[0] in top:
            raise Refused("a line at the top stands twice")
        top[r[0]] = r[1].strip() if len(r) > 1 else ""
    if set(top) != set("TBUK"):
        raise Refused("a line at the top is missing")
    head = [c.strip() for c in rows.pop(0)]
    cells = []
    for r in rows:
        d = dict(zip(head, r, strict=True))
        cells.append(
            {
                "year": int(d["year"]),
                "last": int(d["year_last"]),
                "sex": d["sex"],
                "low": int(d["age_lower"]),
                "high": int(d["age_upper"]) if d["age_upper"] else None,
                "group": int(d["group"]) - 1,
                "share": number(d["share"]),
                "ratio": number(d["ratio"]),
                "rate": number(d["rate"]),
                "text": d,
            }
        )
    return top, cells


def chance(printed, unit, kind):
    """Rule 11: first per person, then a yearly rate into a chance."""
    x = printed / unit
    if kind == "rate":
        x = x / (1 + x / 2)
    if x > 1:
        raise Refused("a chance above 1")
    return x


class Reading:
    def __init__(self, text, **choices):
        assert set(choices) <= set(DEFAULTS)
        self.how = {**DEFAULTS, **choices}
        top, self.cells = read(text)
        self.T, self.B = int(top["T"]), int(top["B"])
        self.U, self.K = top["U"], top["K"]
        self.G = 1 + max(c["group"] for c in self.cells)
        seen = set()
        for c in self.cells:
            key = (c["year"], c["sex"], c["low"], c["high"], c["group"])
            if key in seen:
                raise Refused("a cell stands twice")
            seen.add(key)
        any_rate = any(c["rate"] is not None for c in self.cells)
        if any_rate:
            if self.K not in ("rate", "chance") or not self.U:
                raise Refused("U and K must say what the rates are")
        for c in self.cells:
            c["chance"] = None
            if c["rate"] is not None:
                c["chance"] = chance(c["rate"], F(self.U), self.K)

    # -- which value counts --------------------------------------------------
    def column(self, sex):
        """Rule 10, last sentence."""
        of = [
            c
            for c in self.cells
            if self.how["no_ratios"] == "study" or c["sex"] == sex
        ]
        return "ratio" if any(c["ratio"] for c in of) else "chance"

    def prints(self, sex, run):
        """Rules 15, 11 and 13: the years and bands that count as printed."""
        column = self.column(sex)
        years = {}
        for c in self.cells:
            if c["sex"] == sex:
                years.setdefault(c["year"], []).append(c)
        out = []
        for year in sorted(years):
            cells = years[year]
            (last,) = {c["last"] for c in cells}
            if run == "before_pandemic" and not last < 2020:
                continue
            bands = {}
            for c in cells:
                band = bands.setdefault(
                    c["low"],
                    {
                        "low": c["low"],
                        "high": c["high"],
                        "value": [None] * self.G,
                        "size": [None] * self.G,
                    },
                )
                if band["high"] != c["high"]:
                    raise Refused("two bands begin at the same age")
                # A zero is a blank.
                band["value"][c["group"]] = c[column] or None
                size = c["share"]
                if self.how["size_zero"] == "missing":
                    size = size or None
                band["size"][c["group"]] = size
            kept = [bands[low] for low in sorted(bands)]
            for a, b in zip(kept, kept[1:]):
                if a["high"] is None or a["high"] >= b["low"]:
                    raise Refused("bands overlap")
            # First bands without a value go, then years that lack a group.
            kept = [b for b in kept if any(v is not None for v in b["value"])]
            if any(
                all(b["value"][g] is None for b in kept)
                for g in range(self.G)
            ):
                continue
            out.append({"year": year, "last": last, "bands": kept})
        return out

    # -- rule 10's sizes -----------------------------------------------------
    @staticmethod
    def _order(lows, start):
        """The band that begins at ``start``, then younger, then older."""
        same = [i for i, low in enumerate(lows) if low == start]
        younger = [i for i, low in enumerate(lows) if low < start][::-1]
        older = [i for i, low in enumerate(lows) if low > start]
        return same + younger + older

    def _lent(self, bands, start, g):
        for i in self._order([b["low"] for b in bands], start):
            if bands[i]["size"][g] is not None:
                return bands[i]["size"][g]
        return None

    def sizes(self, prints):
        """For each print and band: every group's size as a share."""
        nowhere = any(
            all(b["size"][g] is None for p in prints for b in p["bands"])
            for g in range(self.G)
        )
        out = []
        for p in prints:
            table = []
            for band in p["bands"]:
                if nowhere:
                    row = [F(1)] * self.G
                else:
                    row = []
                    for g in range(self.G):
                        s = self._lent(p["bands"], band["low"], g)
                        if s is None:
                            s = self._other_year(prints, p, band, g)
                        row.append(s)
                total = sum(row)
                if total == 0:
                    raise Refused("a band's sizes add to 0")
                table.append([s / total for s in row])
            out.append(table)
            if self.how["size_from"] == "filled" and not nowhere:
                # What was just filled in may lend to a later year.
                for band, row in zip(p["bands"], table):
                    for g in range(self.G):
                        if band["size"][g] is None:
                            band["size"][g] = self._raw(prints, p, band, g)
        return out

    def _raw(self, prints, p, band, g):
        s = self._lent(p["bands"], band["low"], g)
        return self._other_year(prints, p, band, g) if s is None else s

    def _other_year(self, prints, here, band, g):
        near = sorted(
            (p for p in prints if p is not here),
            key=lambda p: (abs(p["year"] - here["year"]), p["year"]),
        )
        for p in near:
            s = self._lent(p["bands"], band["low"], g)
            if s is not None:
                return s
        raise AssertionError("some year has a size")

    # -- rule 13's blanks ----------------------------------------------------
    def values(self, p, sizes):
        bands = p["bands"]
        printed = [list(b["value"]) for b in bands]
        full = [list(row) for row in printed]
        for i in range(len(bands)):
            source = full if self.how["blank_from"] == "filled" else printed
            shown = [list(row) for row in source]
            for g in range(self.G):
                if printed[i][g] is not None:
                    continue
                j = next(
                    j
                    for j in [
                        *range(i - 1, -1, -1),
                        *range(i + 1, len(bands)),
                    ]
                    if shown[j][g] is not None
                )
                both = [
                    h
                    for h in range(self.G)
                    if printed[i][h] is not None and shown[j][h] is not None
                ]
                quotient = F(1)
                if both:
                    s = [sizes[i][h] for h in both]
                    if sum(s) == 0:
                        if self.how["shared_zero"] == "one":
                            s = None
                        else:
                            s = [F(1)] * len(both)
                    if s:
                        here = sum(
                            w * printed[i][h]
                            for w, h in zip(s, both, strict=True)
                        )
                        there = sum(
                            w * shown[j][h]
                            for w, h in zip(s, both, strict=True)
                        )
                        quotient = here / there
                full[i][g] = shown[j][g] * quotient
        return full

    # -- rule 12 -------------------------------------------------------------
    def stretches(self, p, final):
        """First and last age from 62 on for each band of this print."""
        bands = p["bands"]
        rows = []
        for i, b in enumerate(bands):
            end = b["high"]
            if end is None:
                first = b["low"]
                if self.how["open_below"] == "cut":
                    first = max(first, 62)
                end = max(p["last"] - 1 - self.B, first)
            rows.append([i, b["low"], min(end, OLDEST)])
        if self.how["young"] == "lends":
            reach = [r for r in rows if r[2] >= 62]
            if not reach and final:
                reach = rows[-1:]
            rows = reach
        if final:
            for a, b in zip(rows, rows[1:]):
                a[2] = b[1] - 1
            rows[-1][2] = OLDEST
        if rows and rows[0][1] > 62:
            rows[0][1] = 62
        return [
            (i, max(low, 62), end) for i, low, end in rows if end >= 62
        ]

    def places(self, prints):
        """For each print: age from 62 on -> (print, band) that it takes."""
        out = [None] * len(prints)
        for at in reversed(range(len(prints))):
            final = at == len(prints) - 1
            table = {} if final else dict(out[at + 1])
            for i, low, end in self.stretches(prints[at], final):
                for age in range(low, end + 1):
                    table[age] = (at, i)
            out[at] = table
        assert all(set(t) == set(range(62, OLDEST + 1)) for t in out)
        return out

    # -- rules 14, 15 and 10: the numbers ------------------------------------
    def in_force(self, prints, year):
        up_to = [i for i, p in enumerate(prints) if p["year"] <= year]
        return up_to[-1] if up_to else 0

    def power(self, run, year):
        if run not in ("growing", "shrinking") or year <= self.T:
            return F(1)
        step = F(1, 2) * F(year - self.T, 2100 - self.T)
        return 1 + step if run == "growing" else 1 - step

    def run(self, run, years):
        """{(year, sex): {age from 62 on: [number of each group]}}, or None."""
        by_sex = {sex: self.prints(sex, run) for sex in SEXES}
        if not all(by_sex.values()):
            if run == "before_pandemic":
                return None
            raise Refused("a sex without a print")
        out = {}
        for sex, prints in by_sex.items():
            sizes = self.sizes(prints)
            values = [
                self.values(p, s) for p, s in zip(prints, sizes, strict=True)
            ]
            places = self.places(prints)
            for year in years:
                k = self.power(run, year)
                table, done = {}, {}
                for age, where in places[self.in_force(prints, year)].items():
                    if where not in done:
                        i, b = where
                        done[where] = numbers(values[i][b], sizes[i][b], k)
                    table[age] = done[where]
                out[year, sex] = table
        return out

    # -- rule 7's cuts -------------------------------------------------------
    def cut_sizes(self, sex, turned_62):
        prints = self.prints(sex, "main")
        if not prints:
            raise Refused("a sex without a print")
        at = min(
            range(len(prints)),
            key=lambda i: (
                abs(prints[i]["year"] - turned_62),
                prints[i]["year"],
            ),
        )
        sizes = self.sizes(prints)[at]
        if self.how["youngest"] == "literal":
            return sizes[0]
        reach = self.stretches(prints[at], at == len(prints) - 1)
        if not reach:  # no band of this print has ages from 62 on
            return sizes[-1 if self.how["none_reaches"] == "last" else 0]
        return sizes[reach[0][0]]

    def sizes_in_force(self, run, year, sex):
        """Rule 20: each age's sizes, from the print that it takes."""
        prints = self.prints(sex, run)
        sizes = self.sizes(prints)
        table = self.places(prints)[self.in_force(prints, year)]
        return {age: sizes[i][b] for age, (i, b) in table.items()}


def numbers(values, sizes, k):
    if k == 1:
        average = sum(s * v for s, v in zip(sizes, values, strict=True))
        return [math.log(v / average) for v in values]
    powers = [float(v) ** float(k) for v in values]
    average = math.fsum(
        float(s) * v for s, v in zip(sizes, powers, strict=True)
    )
    return [math.log(v / average) for v in powers]


# -- rules 4 to 8 ------------------------------------------------------------
def reasons(p):
    """Every reason why rule 5 puts this person of 62 or more in none."""
    out = set()
    if p["born"] is None or p["aime"] is None or p["insured"] is None:
        out.add("unknown")
    if p["disabled_from"] == "unknown":
        out.add("unknown")
    if p["insured"] is False:
        out.add("not insured")
    if p["born"] is not None:
        if p["born"] < 1917:
            out.add("born before 1917")
        d = p["disabled_from"]
        if d not in (None, "unknown") and d <= p["born"] + 62:
            out.add("disability")
    if p["pension"]:
        out.add("pension")
    if p["totalization"]:
        out.add("totalization")
    return out


def sort(people, presence, sizes_at, wages, small="one"):
    """Everybody's group in each year, one person at a time.

    ``people`` maps a person's number to their facts, ``presence`` a year to
    {number: weight} of those alive and in the run, ``sizes_at`` gives rule
    7's sizes for a sex and the year of turning 62.
    """
    group, lists, joined = {}, {}, set()
    out = {}
    worth = {}
    for i, p in people.items():
        if p["born"] is not None and not reasons(p):
            worth[i] = F(p["aime"]) / F(wages[p["born"] + 60])
    for year in sorted(presence):
        weight = {i: F(w) for i, w in presence[year].items()}
        old = [
            i
            for i in weight
            if people[i]["born"] is not None
            and year - 1 - people[i]["born"] >= 62
        ]
        can = [i for i in old if i in worth]
        new = {}
        for i in can:
            if i not in group:
                key = (people[i]["born"], people[i]["sex"])
                new.setdefault(key, []).append(i)
        fresh = {}
        for (born, sex), mine in new.items():
            late = (born, sex) in lists
            if not late:
                same = [i for i in can if people[i]["sex"] == sex]
                near = sorted(
                    {people[i]["born"] for i in same},
                    key=lambda b: (abs(b - born), b),
                )
                members = []
                while near and len(members) < 50:
                    take = [near.pop(0)]
                    if (
                        small == "both"
                        and near
                        and abs(near[0] - born) == abs(take[0] - born)
                    ):
                        take.append(near.pop(0))
                    members += [i for i in same if people[i]["born"] in take]
                lists[born, sex] = sorted(
                    (worth[i], i, weight[i]) for i in members
                )
            listed = lists[born, sex]
            total = sum(w for _, _, w in listed)
            if total == 0:
                raise Refused("a list that weighs nothing")
            sizes = sizes_at(sex, born + 62)
            cuts = [sum(sizes[: g + 1]) for g in range(len(sizes) - 1)]
            for i in mine:
                below = sum(
                    w for v, j, w in listed if (v, j) < (worth[i], i)
                )
                if late:
                    joined.add(i)
                else:
                    below += weight[i] / 2
                place = below / total
                g = sum(place >= c - F(1, 10**9) for c in cuts)
                fresh[i] = str(g + 1)
        group.update(fresh)
        for i in weight:
            out[year, i] = group.get(i, "none")
    return out, joined


# -- rule 26 -----------------------------------------------------------------
def span(printed):
    """The numbers that round to what is printed."""
    digits = len(printed.partition(".")[2])
    half = F(1, 2 * 10**digits)
    x = F(printed)
    return x - half, x + half


def to_chance(r):
    return r / (1 + r / 2)


def to_rate(q):
    return q / (1 - q / 2)


def quotient_fits(ratios, rates, unit, kind):
    """Do two groups' rates divide like their ratios, within rounding?"""
    a, b = (span(x) for x in ratios)
    want = (a[0] / b[1], a[1] / b[0])
    c, d = ([x / F(unit) for x in span(x)] for x in rates)
    turn = to_chance if kind == "rate" else to_rate
    fits = []
    for change in (lambda x: x, turn):
        low = change(c[0]) / change(d[1])
        high = change(c[1]) / change(d[0]) if d[0] > 0 else None
        fits.append(low <= want[1] and (high is None or high >= want[0]))
    return fits


# -- rules 21 and 28 ---------------------------------------------------------
def years_at_65(chances):
    """``chances`` for ages 65 to 119."""
    assert len(chances) == 55
    alive, total = 1.0, 0.0
    for q in chances:
        after = alive * (1 - min(1.0, q))
        total += (alive + after) / 2
        alive = after
    return total
