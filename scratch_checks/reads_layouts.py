"""Compare two readers on many small pairs of files with odd layouts.

Each pair has invented people and rows. Between none and five changes are made
to it: quotes, blanks, line ends, points, empty and missing fields, blank
lines, a byte-order mark, trailing commas, and fields of 15 to 18 bytes. A
pair that the repository's reader and ``epuf_matrix`` take must not stop the
script once it has read a row, unless a number is too large for its column.
"""

from __future__ import annotations

import argparse
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import reads_common as c  # noqa: E402

FILES = c.DEMOGRAPHIC, c.ANNUAL
LINE_ENDS = [b"\n", b"\r\n", b"\r\r\n", b"\n\n", b"\n \t\n", b"\n\r\n"]
ODD_ENDS = [b"\r", b"\n\r", b" \n", b"\t\r\n", b",\n", b""]
QUARTERS = [b"", b".", b'"."', b'""', b"4 ", b" 4", b"04", b'"4"', b"7"]
ODD_QUARTERS = [b"4.0", b" .", b'" "', b'"4,1"', b'""4', b"4 1", b"300"]


class Pair:
    """Two files as parts that a change can reach."""

    def __init__(self, rng: random.Random) -> None:
        self.rng = rng
        people = {
            c.next_entering(rng.randint(1, 10**8), rng.random() < 0.8)
            for _ in range(rng.randint(1, 3))
        }
        demographic, annual = [], []
        for person in people:
            demographic.append(
                [
                    b"%d" % person,
                    b"%d" % rng.randint(1900, 1990),
                    b"%d" % rng.randint(1, 3),
                    b"39",
                    b"8",
                    b"4",
                ]
            )
            for year in rng.sample(range(1951, 2007), rng.randint(0, 3)):
                amount = b"%d" % rng.choice([0, 7, 500, 48_000, 2**31 - 1])
                annual.append([b"%d" % person, b"%d" % year, amount, b"4"])
        rng.shuffle(annual)
        self.rows = {c.DEMOGRAPHIC: demographic, c.ANNUAL: annual}
        self.ends = {
            name: [b"\n"] * len(rows) for name, rows in self.rows.items()
        }
        self.header = dict(c.HEADERS)
        self.before = dict.fromkeys(FILES, b"")
        self.header_end = dict.fromkeys(FILES, b"\n")
        self.after = dict.fromkeys(FILES, b"")
        self.changes: list[str] = []

    def content(self, name: str) -> bytes:
        lines = [
            b",".join(row) + end
            for row, end in zip(self.rows[name], self.ends[name])
        ]
        return b"".join(
            [
                self.before[name],
                self.header[name],
                self.header_end[name],
                *lines,
                self.after[name],
            ]
        )

    # Changes to one field ---------------------------------------------------
    def change_field(self, name: str, row: list[bytes], at: int) -> None:
        rng, field = self.rng, row[at]
        converted = at < 3
        draw = rng.randrange(12)
        blank = bytes(rng.choices(b" \t", k=rng.randint(1, 3)))
        if draw == 0:
            field = b'"' + field + b'"'
        elif draw == 1:
            field = rng.choice([blank + field, field + blank])
        elif draw == 2:
            field = b'"' + blank + field + b'"' + blank
        elif draw == 3 and converted:
            field += rng.choice([b".", b".0", b".000"])
        elif draw == 4:
            field = field.zfill(rng.randint(1, 16))
        elif draw == 5:
            field = rng.choice([b"", b"", b'""', blank, b'" "', b"."])
        elif draw == 6:
            # The length rule lies between 16 and 17 bytes.
            size = rng.randint(15, 18)
            fill = rng.choice(["zeros", "point", "blanks", "quotes"])
            if fill == "zeros":
                field = field.zfill(size)
            elif fill == "point":
                field = (field + b".").ljust(size, b"0")
            elif fill == "blanks":
                field = field.center(size)
            else:
                field = b'"' + field.zfill(size - 2) + b'"'
        elif draw == 7 and name == c.ANNUAL:
            row[3:] = [rng.choice(QUARTERS + ODD_QUARTERS)]
            return
        elif draw == 8:
            field = rng.choice([blank + b'"' + field + b'"', b'""' + field])
        elif draw == 9 and field.isdigit() and rng.random() < 0.3:
            # Too large for its column: pandas makes another number of it.
            field = b"%d" % (int(field) + 2 ** rng.choice([8, 16, 32]))
        elif draw == 10 and rng.random() < 0.3:
            field += rng.choice([b".5", b".0000001", b" 1", b".."])
        else:
            place = rng.randint(0, len(field))
            new = bytes(rng.choices(c.ROW_BYTES, k=1))
            field = field[:place] + new + field[place:]
        row[at] = field

    # Changes to one row, or to a whole file --------------------------------
    def change_row(self, name: str, at: int) -> None:
        rng, rows, ends = self.rng, self.rows[name], self.ends[name]
        row = rows[at]
        draw = rng.randrange(8)
        if draw < 3:
            ends[at] = rng.choice(LINE_ENDS)
        elif draw == 3:
            ends[at] = rng.choice(ODD_ENDS)
        elif draw == 4:
            del row[-1:]
        elif draw == 5:
            row.append(rng.choice([b"", b"4", b" "]))
        elif draw == 6 and name == c.ANNUAL:
            del row[3:]
        else:
            odd = rng.choice([[b'""'], [b" "], [b"", b""], [b"\t", b""]])
            rows.insert(at, list(odd))
            ends.insert(at, b"\n")

    def change_file(self, name: str) -> None:
        rng, rows, ends = self.rng, self.rows[name], self.ends[name]
        draw = rng.randrange(12)
        if draw < 2:
            end = rng.choice(LINE_ENDS)
            ends[:] = [end] * len(ends)
            self.header_end[name] = end
        elif draw == 2 and ends:
            ends[-1] = rng.choice([b"", b"\r", b"\n  ", b"\n\t", b"\r\n\r"])
        elif draw == 3:
            self.before[name] = b"\xef\xbb\xbf" + self.before[name]
        elif draw == 4:
            self.before[name] += rng.choice([b"\n", b" \t\n", b"\r\n", b"\r"])
        elif draw == 5:
            names = self.header[name].split(b",")
            quoted = [b'"' + text + b'"' for text in names]
            self.header[name] = b",".join(quoted)
        elif draw == 6:
            self.header_end[name] = rng.choice([*LINE_ENDS, b"\r", b" \n"])
        elif draw == 7:
            for row in rows:
                row.append(b"")
        elif draw == 8:
            for row in rows:
                row[:] = [b'"' + field + b'"' for field in row]
        elif draw == 9:
            for row in rows[1:]:
                del row[3 if name == c.ANNUAL else 6 :]
        elif draw == 10:
            self.after[name] = rng.choice([b"\n", b" ", b"\r\n\r\n", b'""'])
        else:
            place = rng.choice([0, len(self.header[name])])
            text = self.header[name]
            self.header[name] = text[:place] + b" " + text[place:]

    def change(self) -> None:
        rng = self.rng
        name = rng.choice(FILES)
        rows = self.rows[name]
        draw = rng.random()
        if draw < 0.55 and rows:
            row = rng.choice(rows)
            if len(row) > 2:
                self.change_field(name, row, rng.randrange(len(row)))
        elif draw < 0.8 and rows:
            self.change_row(name, rng.randrange(len(rows)))
        else:
            self.change_file(name)

    def spread(self) -> None:
        """Give each field of each row its own spelling, all of them right."""
        rng = self.rng
        for name, rows in self.rows.items():
            for row in rows:
                for at in range(3):
                    field = row[at]
                    field += rng.choice([b"", b"", b".", b".0"])
                    field = field.zfill(rng.choice([0, 0, 12]))
                    end = rng.choice([b"", b"", b" ", b"\t"])
                    if rng.random() < 0.4:
                        row[at] = b'"' + field + b'"' + end
                    else:
                        row[at] = end + field


def make_pair(rng: random.Random) -> dict[str, bytes]:
    pair = Pair(rng)
    if rng.random() < 0.3:
        pair.spread()
    for _ in range(rng.choice([0, 1, 1, 1, 2, 2, 3, 5])):
        pair.change()
    contents = {name: pair.content(name) for name in FILES}
    if rng.random() < 0.1:
        # One byte put in, taken out or changed anywhere in a file.
        name = rng.choice(FILES)
        content = contents[name]
        at = rng.randint(0, len(content))
        new = bytes(rng.choices(c.ROW_BYTES, k=rng.randint(0, 1)))
        contents[name] = content[:at] + new + content[at + rng.randint(0, 1) :]
    return contents


def outcome(kind: str, said: str) -> str:
    """A kind, with the rule that the script named if it alone refused."""
    if kind != c.EARLY:
        return kind
    rule = said.split("| script: ")[1].removesuffix(f" {c.NO_ROW}")
    return f"{kind}: {rule.split(' ', 1)[1]}"


def some_pairs(argument: tuple[int, int], donor=None) -> c.Tally:
    seed, count = argument
    rng = random.Random(f"layouts {seed}")
    bench, tally = c.Bench(donor), c.Tally()
    for _ in range(count):
        contents = make_pair(rng)
        kind, said = bench.judge(contents)
        text = ""
        if kind not in (c.SAME, c.NEITHER):
            text = f"{c.shown(contents)}: {said}"
        tally.add(outcome(kind, said), len(text), text)
    bench.close()
    return tally


def controls(seed: int) -> dict[str, bool]:
    """Two faulty copies of the script, which small pairs must catch."""

    def four_fields_only(donor):
        donor.ROW_FIELDS = {c.DEMOGRAPHIC: (6,), c.ANNUAL: (4,)}
        # The first pass lets the short row by, as a reader of rows may not.
        donor.LayoutCheck.first_row_fits = lambda self, counts: True

    def blank_lines_are_rows(donor):
        is_blank = donor.is_blank
        donor.is_blank = lambda line: is_blank(line) and b"\t" not in line

    caught = {}
    for what, plant in (
        ("a late stop on a row of three fields", four_fields_only),
        ("a late stop on a line that holds a tab alone", blank_lines_are_rows),
    ):
        donor = c.load_donor()
        plant(donor)
        tally = some_pairs((seed, 1_500), donor)
        caught[what] = any(c.LATE in kind for kind in tally.counts)
    return caught


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--pairs", type=int, default=400_000)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--minutes", type=float, default=30)
    options = parser.parse_args()
    c.print_versions()
    print("options", vars(options))
    part = min(2_000, options.pairs)
    arguments = [
        (options.seed * 1_000_000_000 + start, part)
        for start in range(0, options.pairs, part)
    ]
    tally = c.spread(
        some_pairs, arguments, options.workers, "pairs", options.minutes
    )
    tally.show(f"layouts, seed {options.seed}: pairs, by outcome")
    return c.end(tally.findings(), controls(options.seed))


if __name__ == "__main__":
    sys.exit(main())
