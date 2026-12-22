"""Write 299 made-up lists and the real one. Keep the folder sealed (rule.md, part 5).

usage: python3.14 build_lists.py FIGURES.json NEW_FOLDER --seed N
"""
import argparse
import collections
import csv
import hashlib
import io
import itertools
import json
import math
import os
import pathlib
import random
import re
import sys
import zipfile
from fractions import Fraction

MADE_UP = 299
REAL = 300  # the real list's number: it is scanned last
FIELDS = "id", "value_text", "report", "table", "row", "column", "unit", "row_number", "column_number"
INDEX = "file", "line", "report", "table", "row", "column", "digits", "long", "code"
PERCENT = re.compile(r"%|pct|per\s?cent(?!ile)", re.IGNORECASE)
PRINTED = re.compile(r"(?P<opening>\()?(?:[-+−]?[$£€]?|[$£€] ?[-+−]) ?"
                     r"(?P<whole>[0-9]{1,3}(?:,[0-9]{3})+|[0-9]*)(?:\.(?P<part>[0-9]+))?"
                     r" ?(?:%|percent)?(?(opening)\))")

# `number` is the figure without its point: 41.7 is number 417 with 1 decimal.
Figure = collections.namedtuple("Figure", "report table row column percent number decimals")


def value(figure):
    return Fraction(figure.number, 10 ** figure.decimals)


def read_figures(path):
    """The figures to scan for, in the printed tables' order, and how many were left out."""
    try:
        rows = json.loads(pathlib.Path(path).read_text(encoding="utf-8"))
    except ValueError:
        sys.exit("The figures file isn't JSON in UTF-8.")
    if not isinstance(rows, list) or not rows:
        sys.exit("The figures file must be a list of rows.")
    figures, out, ids, cells = [], collections.Counter(), set(), set()
    tables, labels = {}, {}
    for at, row in enumerate(rows, 1):
        for name in FIELDS:
            entry = row.get(name) if isinstance(row, dict) else None
            kinds = str if name == "value_text" else int if name.endswith("_number") else (str, int)
            if (not isinstance(entry, kinds) or isinstance(entry, bool) or not str(entry).strip()
                    or kinds is int and entry < 1):
                sys.exit(f"Row {at} of the figures file has no usable {name}.")
        printed = PRINTED.fullmatch(row["value_text"].strip())
        if not printed or not (printed["whole"] or printed["part"]):
            sys.exit(f"Row {at} of the figures file: value_text isn't one plain number.")
        key = str(row["report"]).strip(), str(row["table"]).strip()
        table = tables.setdefault(key, len(tables) + 1)
        spot = row["row_number"], row["column_number"]  # the only source of order
        for way, number in zip(("row", "column"), spot, strict=True):
            label = str(row[way]).strip()
            if labels.setdefault((table, way, number), label) != label:
                sys.exit(f"Row {at} of the figures file: its {way}_number has two labels.")
        if row["id"] in ids or (table, *spot) in cells:
            sys.exit(f"Row {at} of the figures file repeats an id or a cell.")
        ids.add(row["id"])
        cells.add((table, *spot))
        part = printed["part"] or ""
        percent = bool(PERCENT.search(str(row["unit"])) or PERCENT.search(row["value_text"]))
        digits = printed["whole"].replace(",", "") + part
        if len(digits) > 15:
            sys.exit(f"Row {at} of the figures file: value_text has more than 15 digits.")
        number = int(digits)
        figure = Figure(key[0], table, *spot, percent, number, len(part))
        if number == 0 or value(figure) == 100:
            out["0" if number == 0 else "100"] += 1
        elif number < 10:
            out["one digit"] += 1
        else:
            figures.append(figure)
    if not figures:
        sys.exit("No figure is left to scan for.")
    return sorted(figures, key=lambda f: f[1:4]), out


def average_step(figures, along, place):
    """The average gap between neighbors along each row (or down each column)."""
    order = sorted(figures, key=lambda f: (getattr(f, along), getattr(f, place)))
    steps = [abs(value(b) - value(a)) for a, b in itertools.pairwise(order)
             if getattr(a, along) == getattr(b, along)]
    return sum(steps) / len(steps) if steps else math.inf


def moves(numbers):
    """The amounts these figures can all move by, each keeping its digit count: down, then up."""
    lowest = max(10 ** (len(str(n)) - 1) - n for n in numbers)
    highest = min(10 ** len(str(n)) - 1 - n for n in numbers)
    step = 10 ** (len(str(max(numbers))) - 1)  # one step in the longest figure's first digit
    return (range(max(lowest, -3 * step), min(highest, -step // 10) + 1),
            range(max(lowest, step // 10), min(highest, 3 * step) + 1))


def plan(figures):
    """The groups that move together: (their places in the list, their moves, the table's range)."""
    groups = []
    for _, spots in itertools.groupby(range(len(figures)), key=lambda i: figures[i].table):
        spots = list(spots)
        table = [figures[i] for i in spots]
        by_row = average_step(table, "row", "column") < average_step(table, "column", "row")
        together = collections.defaultdict(list)
        for i in spots:
            f = figures[i]
            together[f.row if by_row else f.column, f.decimals].append(i)
        ends = min(map(value, table)), max(map(value, table))
        groups += [(g, moves([figures[i].number for i in g]), ends) for g in together.values()]
    return groups


def redraw(figure, ends, rng):
    """Another figure with the same first digit and digit count, inside the table's range."""
    n, unit = figure.number, 10 ** (len(str(figure.number)) - 1)
    first = n // unit
    low = max(first * unit, math.ceil(ends[0] * 10 ** figure.decimals))
    high = min((first + 1) * unit - 1, math.floor(ends[1] * 10 ** figure.decimals))
    if low == high:
        return n  # the range leaves no other figure
    new = rng.randrange(low, high)
    return new + (new >= n)  # never the real one


def made_up(figures, groups, rng):
    new, redrawn = list(figures), {}
    # The last entry for each value has the fewest printed decimals.
    plain = {(f.table, value(f)): f for f in sorted(figures, key=lambda f: -f.decimals)}
    for spots, (down, up), ends in groups:
        few = len(down) + len(up) < 5
        if not few:
            pick = rng.randrange(len(down) + len(up))
            amount = down[pick] if pick < len(down) else up[pick - len(down)]
        for i in spots:
            f = figures[i]
            if few:
                key = f.table, value(f)
                if key not in redrawn:
                    base = plain[key]
                    redrawn[key] = Fraction(redraw(base, ends, rng), 10 ** base.decimals)
                new[i] = f._replace(number=int(redrawn[key] * 10 ** f.decimals))
            else:
                new[i] = f._replace(number=f.number + amount)
    return new


def write_list(path, figures):
    """One zip: a .txt file per table and index.csv. Returns the zip's SHA-256."""
    files, codes, index = {}, {}, io.StringIO()
    rows = csv.writer(index, lineterminator="\n")
    rows.writerow(INDEX)
    for f in figures:
        name = f"t{f.table:04}{'-percent' if f.percent else ''}.txt"
        lines = files.setdefault(name, ["percent"] if f.percent else [])
        digits = str(f.number).zfill(f.decimals + 1)
        cut = len(digits) - f.decimals
        lines.append(digits[:cut] + ("." + digits[cut:] if f.decimals else ""))
        long = len(str(f.number).rstrip("0")) >= 5
        code = codes.setdefault(value(f), len(codes) + 1)
        rows.writerow([name, len(lines), f.report, f.table, f.row, f.column,
                       len(str(f.number)), int(long), code])
    with zipfile.ZipFile(path, "x", zipfile.ZIP_DEFLATED) as out:
        for name, lines in sorted(files.items()):
            out.writestr(zipfile.ZipInfo(name), "\n".join(lines) + "\n", zipfile.ZIP_DEFLATED)
        out.writestr(zipfile.ZipInfo("index.csv"), index.getvalue(), zipfile.ZIP_DEFLATED)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main(argv=None):
    parser = argparse.ArgumentParser(description="Write the real list and 299 made-up ones.")
    parser.add_argument("figures")
    parser.add_argument("folder", type=pathlib.Path, help="a new folder")
    parser.add_argument("--seed", type=int, required=True, help="fixed and posted beforehand")
    args = parser.parse_args(argv)
    figures, out = read_figures(args.figures)
    os.umask(0o077)
    try:
        args.folder.mkdir()
    except OSError:
        sys.exit("The lists folder must be new, in a folder that exists.")
    groups, hashes = plan(figures), []
    for number in range(1, MADE_UP + 1):
        new = made_up(figures, groups, random.Random(f"{args.seed}/{number}"))
        hashes.append((number, "made up", write_list(args.folder / f"{number:03}.zip", new)))
    hashes.append((REAL, "real", write_list(args.folder / f"{REAL}.zip", figures)))
    few = [i for spots, ranges, _ in groups if sum(map(len, ranges)) < 5 for i in spots]
    same = sum(new[i] == figures[i] for i in few)
    counts = {"seed": args.seed, "figures": len(figures), "tables": len({f.table for f in figures}),
              "left out: 0": out["0"], "left out: 100": out["100"],
              "left out: one digit": out["one digit"], "redrawn one by one": len(few),
              "redrawn, but nothing else fits": same,
              "figures file": hashlib.sha256(pathlib.Path(args.figures).read_bytes()).hexdigest(),
              "build_lists.py": hashlib.sha256(pathlib.Path(__file__).read_bytes()).hexdigest()}
    (args.folder / "build.json").write_text(json.dumps(counts, indent=1) + "\n")
    # Written last: the runner refuses a folder without it.
    with open(args.folder / "manifest.csv", "w", newline="") as file:
        csv.writer(file, lineterminator="\n").writerows([("list", "kind", "sha256"), *hashes])
    for name, count in counts.items():
        print(f"{name}: {count}")


if __name__ == "__main__":
    main()
