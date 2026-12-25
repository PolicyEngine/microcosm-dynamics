"""A fourth reading of the design, in exact fractions.

Written from the design's text alone, before its author opened either
program or the earlier readings. Every table it meets is invented.
"""

from __future__ import annotations

import csv
import io
import math
import re
from fractions import Fraction as F

NUMBER = re.compile(r"(\d+(\.\d*)?|\.\d+)", re.ASCII)
WHOLE = re.compile(r"\d+", re.ASCII)
BLANKS = {"", "-", "\u2013", "\u2014", "*"}
UNITS = {"1", "100", "1000", "100000"}
SEXES = ("male", "female")
RUNS = ("main", "growing", "shrinking", "before")


class Refused(Exception):
    """The design stops here."""


def number(text):
    text = text.strip()
    if text in BLANKS:
        return None
    if not NUMBER.fullmatch(text):
        raise Refused(f"not a printed number: {text!r}")
    return F(text if not text.endswith(".") else text + "0")


def whole(text):
    if not WHOLE.fullmatch(text.strip()):
        raise Refused(f"not a whole number: {text!r}")
    return int(text)


class Copy:
    """One printed copy: the lines at the top and the cells."""

    def __init__(self, text):
        rows = [r for r in csv.reader(io.StringIO(text)) if any(r)]
        top = {}
        while rows and rows[0][0] in ("T", "B", "U", "K"):
            row = rows.pop(0)
            top[row[0]] = row[1].strip() if len(row) > 1 else ""
        if set(top) != set("TBUK"):
            raise Refused("a line at the top is missing")
        self.last = whole(top["T"])
        self.first_birth = whole(top["B"])
        self.cells = {}
        self.groups = set()
        head = rows.pop(0)
        any_ratio = any_rate = False
        for row in rows:
            r = dict(zip(head, row))
            y0, y1 = whole(r["year"]), whole(r["year_last"])
            lo = whole(r["age_lower"])
            open_top = r["age_upper"].strip() == ""
            hi = None if open_top else whole(r["age_upper"])
            if hi is not None and hi > 120 or lo > 120:
                raise Refused("a band goes past 120")
            if hi is not None and hi < lo or y1 < y0:
                raise Refused("a band or print ends before it begins")
            group = whole(r["group"])
            self.groups.add(group)
            here = (r["sex"], y0, lo)
            cell = self.cells.setdefault(here, {"y1": y1, "hi": hi})
            if cell["y1"] != y1 or cell["hi"] != hi or group in cell:
                raise Refused("a cell stands there twice")
            share, ratio, rate = (
                number(r[k]) for k in ("share", "ratio", "rate")
            )
            any_ratio |= ratio is not None
            any_rate |= rate is not None
            cell[group] = [share, ratio, rate]
        self.groups = sorted(self.groups)
        if self.groups != list(range(1, len(self.groups) + 1)):
            raise Refused("groups don't count up from 1")
        if (top["U"] == "") != (top["K"] == ""):
            raise Refused("U and K: one filled, one empty")
        if any_rate != (top["U"] != ""):
            raise Refused("U and K filled without a rate, or empty with one")
        if any_rate:
            if top["U"] not in UNITS or top["K"] not in ("rate", "chance"):
                raise Refused("U or K")
            unit = int(top["U"])
            for cell in self.cells.values():
                for g in self.groups:
                    if g in cell and cell[g][2] is not None:
                        q = cell[g][2] / unit
                        if top["K"] == "rate":
                            q = q / (1 + q / 2)
                        if q > 1:
                            raise Refused("a chance above 1")
                        cell[g][2] = q
        self.column = 1 if any_ratio else 2
        if not any_ratio and not any_rate:
            raise Refused("neither ratios nor rates")

    def end(self, y1, lo, hi):
        """An open band ends at the oldest people counted."""
        if hi is not None:
            return hi
        return max(lo, y1 - 1 - self.first_birth)


class Sex:
    """One sex in one run: prints, sizes and filled values."""

    def __init__(self, copy, sex, run, zero="one"):
        self.zero = zero
        G = self.groups = copy.groups
        prints = {}
        for (s, y0, lo), cell in copy.cells.items():
            if s != sex or run == "before" and cell["y1"] >= 2020:
                continue
            value = {}
            size = {}
            for g in G:
                row = cell.get(g, [None, None, None])
                size[g] = row[0]
                v = row[copy.column]
                value[g] = v if v else None
            end = copy.end(cell["y1"], lo, cell["hi"])
            prints.setdefault(y0, []).append([lo, end, value, size])
        kept = {}
        for y, bands in sorted(prints.items()):
            bands = sorted(
                (b for b in bands if any(b[2].values())), key=lambda b: b[0]
            )
            for a, b in zip(bands, bands[1:]):
                if a[1] >= b[0]:
                    raise Refused("two bands overlap")
            if bands and all(any(b[2][g] for b in bands) for g in G):
                kept[y] = bands
        self.years = sorted(kept)
        self.prints = kept
        if not kept:
            return
        self.sizes = self._sizes()
        self.parts = {
            y: [
                (b[0], b[1], self._fill(y, i), self.sizes[y][i])
                for i, b in enumerate(kept[y])
            ]
            for y in self.years
        }

    def _one_size(self, y, i, g):
        bands = self.prints[y]
        lo = bands[i][0]
        tries = [(y, i)]
        tries += [(y, j) for j in range(i - 1, -1, -1)]
        tries += [(y, j) for j in range(i + 1, len(bands))]
        others = [z for z in self.years if z != y]
        for z in sorted(others, key=lambda z: (abs(z - y), z)):
            there = range(len(self.prints[z]))
            low = [self.prints[z][j][0] for j in there]
            tries += [(z, j) for j in there if low[j] == lo]
            tries += [(z, j) for j in reversed(there) if low[j] < lo]
            tries += [(z, j) for j in there if low[j] > lo]
        for z, j in tries:
            size = self.prints[z][j][3][g]
            if size is not None:
                return size
        return None

    def _sizes(self):
        raw = {
            y: [
                {g: self._one_size(y, i, g) for g in self.groups}
                for i in range(len(self.prints[y]))
            ]
            for y in self.years
        }
        flat = [s for bands in raw.values() for d in bands for s in d.values()]
        if None in flat:
            each = F(1, len(self.groups))
            return {
                y: [{g: each for g in self.groups} for _ in bands]
                for y, bands in raw.items()
            }
        out = {}
        for y, bands in raw.items():
            out[y] = []
            for d in bands:
                total = sum(d.values())
                if not total:
                    raise Refused("a band's sizes add to zero")
                out[y].append({g: s / total for g, s in d.items()})
        return out

    def _fill(self, y, i):
        bands = self.prints[y]
        mine = bands[i][2]
        size = self.sizes[y][i]
        out = {}
        for g in self.groups:
            if mine[g]:
                out[g] = mine[g]
                continue
            order = list(range(i - 1, -1, -1)) + list(range(i + 1, len(bands)))
            j = next(j for j in order if bands[j][2][g])
            that = bands[j][2]
            both = [h for h in self.groups if mine[h] and that[h]]
            up = sum(size[h] * mine[h] for h in both)
            down = sum(size[h] * that[h] for h in both)
            if both and not down:
                if self.zero == "stop":
                    raise Refused("shared groups all of size 0")
                up = down = 1
            out[g] = that[g] * (F(up) / F(down) if both else 1)
        return out

    def seen(self, y):
        """The bands with ages from 62 on, or else the last band."""
        return [p for p in self.parts[y] if p[1] >= 62]

    def part(self, year, age):
        """Which band's values and sizes hold at this year and age."""
        up_to = [y for y in self.years if y <= year]
        k = self.years.index(up_to[-1]) if up_to else 0
        while True:
            y = self.years[k]
            last = k == len(self.years) - 1
            bands = self.seen(y)
            if last and not bands:
                return self.parts[y][-1]
            if bands and age < bands[0][0]:
                return bands[0]
            if last:
                return [b for b in bands if b[0] <= age][-1]
            for b in bands:
                if b[0] <= age <= b[1]:
                    return b
            k += 1

    def cut_sizes(self, birth, none_reaches="last"):
        """Sizes of the youngest band, printed nearest to turning 62."""
        y = min(self.years, key=lambda z: (abs(z - birth - 62), z))
        bands = self.seen(y)
        if bands:
            part = bands[0]
        else:
            part = self.parts[y][-1 if none_reaches == "last" else 0]
        return [part[3][g] for g in self.groups]


class Table:
    """The four runs' targets: P over its average, by cell."""

    def __init__(self, text, zero="one"):
        self.copy = Copy(text)
        self.sexes = {}
        for run in ("main", "before"):
            pair = {s: Sex(self.copy, s, run, zero) for s in SEXES}
            if all(p.years for p in pair.values()):
                self.sexes[run] = pair
            elif run == "main":
                raise Refused("one sex has no print")

    def runs(self):
        return [r for r in RUNS if r != "before" or "before" in self.sexes]

    def power(self, run, year):
        T = self.copy.last
        if run in ("main", "before") or year <= T:
            return F(1)
        step = F(year - T, 2 * (2100 - T))
        return 1 + step if run == "growing" else 1 - step

    def part(self, run, sex, year, age):
        pair = self.sexes["before" if run == "before" else "main"]
        return pair[sex].part(year, age)

    def target(self, run, sex, year, age):
        """Each group's chance over the Trustees'."""
        if age < 62:
            return [1.0] * len(self.copy.groups)
        _, _, value, size = self.part(run, sex, year, age)
        k = self.power(run, year)
        G = self.copy.groups
        if k == 1:
            mean = sum(size[g] * value[g] for g in G)
            return [float(value[g] / mean) for g in G]
        p = [float(value[g]) ** float(k) for g in G]
        mean = math.fsum(float(size[g]) * q for g, q in zip(G, p))
        return [q / mean for q in p]


# --- Sorting people --------------------------------------------------

EDGE = F(1, 10**9)


def ranked_kind(p):
    """None if this person is ranked, or else why not."""
    for key in ("birth", "sex", "aime", "insured", "disabled"):
        if p[key] is None:
            return "unknown"
    if p.get("mark", False) is None:
        return "unknown"
    if p["birth"] < 1917:
        return "born before 1917"
    if p["disabled"]:
        return "disability"
    if not p["insured"]:
        return "not insured"
    if p.get("mark"):
        return "mark"
    return None


def group_of(place, sizes):
    """A place on a cut belongs to the higher group."""
    total = sum(sizes)
    cut = F(0)
    group = 1
    for s in sizes[:-1]:
        cut += s / total
        if place >= cut - EDGE:
            group += 1
        else:
            break
    return group


def sort_people(years, crowd, sizes_for, wage):
    """Groups by year: {year: {person: group or None}}.

    ``crowd[year]`` lists everybody present that year with ``id``,
    ``birth``, ``sex``, ``aime``, ``insured``, ``disabled`` (by the end
    of the year of turning 62), ``mark``, ``weight`` and ``alive``.
    """
    group = {}
    lists = {}
    out = {}
    for year in years:
        here = [p for p in crowd[year] if p["alive"]]
        old = [
            p
            for p in here
            if p["birth"] is not None and year - 1 - p["birth"] >= 62
        ]
        able = {}
        for p in old:
            if ranked_kind(p) is None:
                able.setdefault((p["sex"], p["birth"]), []).append(p)
        fresh = {}
        for key, people in able.items():
            new = [p for p in people if p["id"] not in group]
            if not new:
                continue
            if key in lists:
                fresh[key] = ("join", new)
            else:
                fresh[key] = ("rank", people)
        for key, (how, people) in fresh.items():
            sex, birth = key
            if how == "rank":
                members = list(people)
                count = len(members)
                scaled = count < 50
                if scaled:
                    near = sorted(
                        (b for s, b in able if s == sex and b != birth),
                        key=lambda b: (abs(b - birth), b),
                    )
                    for b in near:
                        if len(members) >= 50:
                            break
                        members += able[(sex, b)]
                lists[key] = (
                    scaled,
                    sorted(
                        (_score(p, scaled, wage), p["id"], F(p["weight"]))
                        for p in members
                    ),
                )
            scaled, ranks = lists[key]
            total = sum(w for _, _, w in ranks)
            if not total:
                raise Refused("a list weighs nothing")
            sizes = sizes_for(sex, birth)
            for p in people:
                if p["id"] in group:
                    continue
                spot = (_score(p, scaled, wage), p["id"])
                below = sum(w for a, i, w in ranks if (a, i) < spot)
                if how == "rank":
                    below += F(p["weight"]) / 2
                group[p["id"]] = group_of(below / total, sizes)
        out[year] = {
            p["id"]: group.get(p["id"]) if p in old else None
            for p in crowd[year]
        }
    return out


def _score(p, scaled, wage):
    aime = F(p["aime"])
    return aime / F(wage[p["birth"] + 60]) if scaled else aime
