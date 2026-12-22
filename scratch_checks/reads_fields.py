"""Compare what two readers make of fields of up to 16 bytes.

Each field is invented, and drawn from the 16 bytes that a row may hold, with
most draws near a number. The script's arrays are compared with those of the
repository's reader and ``epuf_matrix``, for each of the six columns that the
script converts:

- ``--mode alone``: one drawn field among plain ones, in two small files;
- ``--mode mixed``: packs of up to 600 drawn fields in one column or in all,
  halved until each refused field stands apart;
- ``--mode long``: files of over 131,072 rows, which pandas reads in pieces.
"""

from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import reads_common as c  # noqa: E402

#: Each converted column: its file and its place there.
COLUMNS = {
    "demographic id": (c.DEMOGRAPHIC, 0),
    "birth year": (c.DEMOGRAPHIC, 1),
    "sex": (c.DEMOGRAPHIC, 2),
    "annual id": (c.ANNUAL, 0),
    "year": (c.ANNUAL, 1),
    "earnings": (c.ANNUAL, 2),
}
WEIGHTED = b"0123456789" * 3 + b"00.." + c.ROW_BYTES
PIECE = 131_072
#: A person who enters, in every small file, with a row after 1988.
ANCHOR = c.next_entering(700_000_000)
ANCHOR_UNIT = (b"%d,1950,1,39,8,4\n" % ANCHOR, b"%d,1990,5,4\n" % ANCHOR)
Unit = tuple[bytes, bytes]


def draw_number(rng: random.Random, column: str, large: bool) -> int:
    """A number for a column, sometimes one that is too large for it."""
    name, place = COLUMNS[column]
    top = c.LARGEST[name][place]
    if large and rng.random() < 0.01:
        return top + rng.choice([1, 2, top, 10**6])
    if column == "year":
        if rng.random() < 0.97 or not large:
            return rng.randint(1951, 2006)
        return rng.choice([0, 1950, 2007, rng.randint(0, top)])
    draw = rng.random()
    if draw < 0.1:
        number = rng.randint(0, 9)
    elif draw < 0.2:
        number = top - rng.randint(0, 9)
    else:
        number = rng.randint(0, 10 ** rng.randint(1, len(str(top)))) % top
    if column.endswith("id") and rng.random() < 0.9:
        entering = c.next_entering(number)
        number = entering if entering <= top else number
    return number


def spell(rng: random.Random, number: int, exact: bool) -> bytes:
    """One of the ways to write a number in at most 16 bytes."""
    before = after = b""
    if rng.random() < 0.35:
        inside = [
            bytes(rng.choices(b" \t", k=rng.choice([0, 0, 1, 2])))
            for _ in range(3)
        ]
        before, after = b'"' + inside[0], inside[1] + b'"' + inside[2]
        if not exact and rng.random() < 0.2:
            before = b" " + before
    elif rng.random() < 0.4:
        before, after = (
            bytes(rng.choices(b" \t", k=rng.randint(0, 3))) for _ in range(2)
        )
    text = b"%d" % number
    room = 16 - len(before) - len(after)
    draw = rng.random()
    if draw < 0.45:
        zeros = rng.choice([0, 0, 1, 2, 3, rng.randint(0, 14)])
        text += b"." + b"0" * zeros
        if number == 0 and zeros and rng.random() < 0.5:
            text = text[1:]
    elif draw < 0.52 and not exact:
        # A fraction, often one that is close to a whole number.
        digits = max(1, room - len(text) - 1)
        text += rng.choice(
            [
                b"." + b"9" * digits,
                b"." + b"0" * (digits - 1) + b"1",
                b".%d" % rng.randint(0, 10**digits),
            ]
        )
    text = text[: max(room, len(b"%d" % number))]
    if draw > 0.8 or 0.3 < draw < 0.4:
        text = text.zfill(rng.randint(0, max(room, 0)))
    field = before + text + after
    return field if len(field) <= 16 else b"%d" % number


def draw_field(rng: random.Random, column: str) -> bytes:
    """A field near a number, a spoiled one, or any bytes at all."""
    if rng.random() < 0.08:
        return bytes(rng.choices(WEIGHTED, k=rng.randint(0, 16)))
    field = spell(rng, draw_number(rng, column, True), False)
    while rng.random() < 0.12:
        at = rng.randint(0, len(field))
        new = bytes(rng.choices(c.ROW_BYTES, k=rng.randint(0, 2)))
        field = field[:at] + new + field[at + rng.randint(0, 1) :]
    return field[:16]


def good_field(rng: random.Random, column: str) -> bytes:
    """A field that both readers should take."""
    return spell(rng, draw_number(rng, column, False), True)


def make_unit(
    rng: random.Random,
    person: int,
    fields: dict[str, bytes],
    short: bool = True,
) -> Unit:
    """A person's row and one annual row, plain but for ``fields``.

    If ``short``, the annual row lacks its last field now and then.
    """
    held = {
        "demographic id": b"%d" % person,
        "birth year": b"%d" % rng.randint(1900, 1990),
        "sex": b"%d" % rng.randint(1, 3),
        "annual id": b"%d" % person,
        "year": b"%d" % rng.randint(1951, 2006),
        "earnings": b"%d" % rng.randint(0, 200_000),
    } | fields
    columns = list(held.values())
    endings = [b",4", b",.", b',"3"', b",4", b""]
    quarters = rng.choice(endings if short else endings[:4])
    return (
        b",".join(columns[:3]) + b",39,8,4\n",
        b",".join(columns[3:]) + quarters + b"\n",
    )


def together(units: list[Unit]) -> dict[str, bytes]:
    return {
        name: c.HEADERS[name] + b"\n" + b"".join(unit[at] for unit in units)
        for at, name in enumerate((c.DEMOGRAPHIC, c.ANNUAL))
    }


# --------------------------------------------------------------------------
# One drawn field at a time
# --------------------------------------------------------------------------
def alone(argument: tuple[int, str, int]) -> c.Tally:
    seed, column, count = argument
    rng = random.Random(f"alone {seed} {column}")
    bench, tally = c.Bench(), c.Tally()
    for _ in range(count):
        field = draw_field(rng, column)
        person = c.next_entering(rng.randint(1, 10**8))
        if column.endswith("id"):
            number = c.exact_number(field)
            if number is not None and number.denominator == 1:
                # The other file holds the same person in plain digits.
                person = int(number)
        unit = make_unit(rng, person, {column: field})
        if column == "demographic id" and rng.random() < 0.5:
            unit = unit[0], b""
        units = [unit, ANCHOR_UNIT]
        rng.shuffle(units)
        kind, said = bench.judge(together(units))
        text = "" if kind == c.SAME else f"{column} {field!r}: {said}"
        if kind == c.NEITHER:
            text = ""
        tally.add(f"{column:<15} {kind}", len(field), text)
    bench.close()
    return tally


# --------------------------------------------------------------------------
# Many drawn fields in one file
# --------------------------------------------------------------------------
def explore(
    bench: c.Bench, tally: c.Tally, label: str, units: list[Unit]
) -> bool:
    """Judge a pack, and halve it until each odd unit stands apart."""
    contents = together([ANCHOR_UNIT, *units])
    kind, said = bench.judge(contents)
    if kind == c.SAME:
        tally.add(f"{label}: {kind}", n=len(units))
        return True
    if len(units) == 1:
        text = "" if kind == c.NEITHER else f"{c.shown(contents)}: {said}"
        tally.add(f"{label}: {kind}", len(text), text)
        return False
    middle = len(units) // 2
    halves = [
        explore(bench, tally, label, half)
        for half in (units[:middle], units[middle:])
    ]
    if all(halves):
        small = len(units) <= 4
        text = f"{len(units)} units: {said}"
        if small:
            text = f"{c.shown(contents)}: {said}"
        tally.add(f"{label}: only together, {kind}", len(units), text)
    return all(halves)


def make_pack(
    rng: random.Random, columns: list[str], count: int, draw
) -> list[Unit]:
    """Units with a drawn field in each of ``columns``, no person twice."""
    units, seen = [], {ANCHOR}
    while len(units) < count:
        person = c.next_entering(
            rng.randint(1, 10**8), wanted=rng.random() < 0.95
        )
        fields = {
            column: draw(rng, column)
            for column in columns
            if not column.endswith("id")
        }
        ids = [column for column in columns if column.endswith("id")]
        if ids:
            field = fields[ids[0]] = draw(rng, ids[0])
            number = c.exact_number(field)
            if number is not None and number.denominator == 1:
                person = int(number)
        if len(ids) > 1:
            # Both rows name one person, each with a spelling of its own.
            fields[ids[1]] = spell(rng, person, True)
        if person not in seen:
            seen.add(person)
            units.append(make_unit(rng, person, fields))
    return units


def mixed(argument: tuple[int, str, int]) -> c.Tally:
    """``count`` drawn fields a column, in packs."""
    seed, column, count = argument
    rng = random.Random(f"mixed {seed} {column}")
    bench, tally = c.Bench(), c.Tally()
    columns = list(COLUMNS) if column == "all" else [column]
    left = count
    while left > 0:
        if rng.random() < 0.5:
            # A few fields of any kind, so that pandas often refuses the pack.
            size, draw = rng.randint(2, 6), draw_field
        else:
            size, draw = rng.randint(50, 600), good_field
        units = make_pack(rng, columns, size, draw)
        explore(bench, tally, f"{column:<15}", units)
        left -= size
    bench.close()
    return tally


# --------------------------------------------------------------------------
# Files that pandas reads in pieces
# --------------------------------------------------------------------------
def long_files(argument: tuple[int, int]) -> c.Tally:
    """Two files of up to three pieces, with odd fields near each edge."""
    seed, number = argument
    rng = random.Random(f"long {seed} {number}")
    bench, tally = c.Bench(), c.Tally()
    count = PIECE * rng.choice([1, 2]) + rng.choice([1, 2, 200, 9_000])
    # Which pieces hold odd fields away from the edges, and how many.
    scattered = rng.choice([(), (0,), (1,), (0, 1, 2)])
    share = rng.choice([0.0001, 0.02])
    short = number % 2 == 1
    ids = rng.sample(range(1, 10**8), count)
    units, odd_fields = [], 0
    for at, person in enumerate(ids):
        near = min(at % PIECE, -at % PIECE) <= 150 and rng.random() < 0.6
        if near or (at // PIECE in scattered and rng.random() < share):
            fields = {
                column: spell(
                    rng,
                    person
                    if column.endswith("id")
                    else draw_number(rng, column, False),
                    True,
                )
                for column in COLUMNS
                if rng.random() < 0.5
            }
            odd_fields += len(fields)
            unit = make_unit(rng, person, fields, short)
            blank = rng.choice([b"", b"", b"\n", b" \t\r\n"])
            unit = unit[0] + blank, blank + unit[1]
        else:
            unit = (
                b"%d,%d,%d,39,8,4\n" % (person, 1900 + at % 90, 1 + at % 2),
                b"%d,%d,%d,4\n" % (person, 1951 + at % 56, at),
            )
        units.append(unit)
    kind, said = bench.judge(together(units))
    text = "" if kind == c.SAME else f"seed {seed}, file {number}: {said}"
    tally.add(f"long files: {kind}", 0, text)
    where = "read alike" if kind == c.SAME else "with another outcome"
    tally.add(f"long files {where}: fields spelled in odd ways", n=odd_fields)
    tally.add(f"long files {where}: rows in each file", n=count)
    bench.close()
    return tally


# --------------------------------------------------------------------------
# Planted faults
# --------------------------------------------------------------------------
def controls(seed: int) -> dict[str, bool]:
    """Two faulty copies of the script, which the packs must catch."""

    def misread(donor):
        read = donor.whole_number

        def whole_number(field, *where):
            number = read(field, *where)
            return number - (b"." in field and number > 1960)

        donor.whole_number = whole_number

    def too_strict(donor):
        read = donor.whole_number

        def whole_number(field, what, name, line):
            if field.strip(b' \t"').endswith(b"."):
                donor.refuse(f"{what} ends in a point", name, line)
            return read(field, what, name, line)

        donor.whole_number = whole_number

    caught = {}
    for what, plant, kind in (
        ("numbers with a point read one too low", misread, c.DIFFER),
        ("a late stop on a number that ends in a point", too_strict, c.LATE),
    ):
        donor = c.load_donor()
        plant(donor)
        bench, tally = c.Bench(donor), c.Tally()
        rng = random.Random(f"control {seed}")
        for column in ("birth year", "earnings"):
            pack = make_pack(rng, [column], 40, good_field)
            explore(bench, tally, column, pack)
            found = any(kind in k and column in k for k in tally.counts)
            caught[f"{what}, {column}"] = found
        bench.close()
    return caught


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    modes = ["alone", "mixed", "long"]
    parser.add_argument("--mode", nargs="+", choices=modes, required=True)
    parser.add_argument("--file", choices=["demographic", "annual"])
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--fields", type=int, default=200_000)
    parser.add_argument("--files", type=int, default=60)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--minutes", type=float, default=30)
    options = parser.parse_args()
    c.print_versions()
    print("options", vars(options))
    seed, workers = options.seed, options.workers
    names = list(COLUMNS)
    if options.file:
        names = names[:3] if options.file == "demographic" else names[3:]
    part = min(2_500, options.fields)
    findings = 0
    for mode in options.mode:
        if mode == "long":
            task = long_files
            arguments = [(seed, number) for number in range(options.files)]
        else:
            task = alone if mode == "alone" else mixed
            every = names if mode == "alone" else [*names, "all"]
            arguments = [
                (seed * 1_000_000_000 + start, column, part)
                for start in range(0, options.fields, part)
                for column in every
            ]
        minutes = options.minutes / len(options.mode)
        tally = c.spread(task, arguments, workers, mode, minutes)
        tally.show(f"{mode}, seed {seed}: fields, by column and outcome")
        findings += tally.findings()
    return c.end(findings, controls(seed))


if __name__ == "__main__":
    sys.exit(main())
