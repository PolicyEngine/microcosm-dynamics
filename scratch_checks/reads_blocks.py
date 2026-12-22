"""Check the script's first pass at the edges of its blocks.

Each case is an invented text that stands after a right header. The first pass
reads it in one block, then in blocks of one to 40 bytes, and must say the
same each time. What it says is also compared with the same rules written out
here line by line. ``LayoutCheck`` then takes the text in blocks of uneven
sizes. Every short text over eight characters is tried, then longer random
ones with fields of 15 to 18 bytes.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import itertools
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import reads_common as c  # noqa: E402

SIZES = (1, 2, 3, 5, 7, 11, 15, 16, 17, 18, 33, 40)
ONE_BLOCK = 1 << 22
SHORT = b'4", \t\r\nx'
CHARACTER = "holds a character the script doesn't read."
TOO_LONG = "has a field of more than 16 bytes."
ODD = "has a quote or a line end in a place the script doesn't read."
FIRST_ROW = "has a wrong number of fields in its first row."
SENTENCES = ("", CHARACTER, TOO_LONG, ODD, FIRST_ROW)
WIDTHS = {c.DEMOGRAPHIC: (6,), c.ANNUAL: (3, 4)}


def rules(name: str, text: bytes) -> str:
    """What the first pass should say, worked out line by line."""
    if set(text) - set(c.ROW_BYTES):
        return CHARACTER
    odd = False
    first = None
    for line in text.split(b"\n"):
        if any(len(field) > 16 for field in re.split(rb"[,\r]", line)):
            return TOO_LONG
        line = line.rstrip(b"\r")
        odd = odd or b"\r" in line
        for field in line.split(b","):
            field = field.strip(b" \t")
            if b'"' in field:
                whole = len(field) > 1 and field[:1] == b'"' == field[-1:]
                odd = odd or not whole or b'"' in field[1:-1]
        if first is None and line.strip(b" \t\r"):
            first = line.count(b",") + 1
    if odd:
        return ODD
    if first is not None and first not in WIDTHS[name]:
        return FIRST_ROW
    return ""


def first_pass(donor, name: str, text: bytes, size: int) -> str:
    """What the script says of a file, after its name, in blocks of a size."""
    content = c.HEADERS[name] + b"\n" + text
    donor.BLOCK_BYTES = size
    donor.open = lambda path, mode: io.BytesIO(content)
    try:
        donor.check_pinned_file(
            Path(name), hashlib.sha256(content).hexdigest()
        )
    except donor.Refusal as refused:
        return str(refused).removeprefix(f"{name} ")
    return ""


def uneven(donor, text: bytes, rng: random.Random) -> tuple:
    """What LayoutCheck holds of a text cut at random places."""
    check = donor.LayoutCheck()
    at = 0
    while at < len(text):
        size = rng.choice([1, 1, 2, 3, rng.randint(1, 40)])
        check.add(text[at : at + size])
        at += size
    return layout(check)


def layout(check) -> tuple:
    fits = tuple(n for n in range(1, 60) if check.first_row_fits((n,)))
    return check.too_long, check.is_odd(), fits


def judge(donor, tally: c.Tally, name: str, text: bytes, rng) -> None:
    """Compare every way to read one text, and note each difference."""
    whole = first_pass(donor, name, text, ONE_BLOCK)
    wanted = rules(name, text)
    said = whole or "accepted"
    if whole == wanted:
        tally.add(f"texts that one block and the rules agree on: {said}")
    else:
        tally.add(
            "ONE BLOCK AND THE RULES DIFFER",
            len(text),
            f"{name} {text!r}: one block {whole!r}, the rules {wanted!r}",
        )
    # An edge after the last byte is no edge, so longer blocks add nothing.
    for size in SIZES:
        if size < max(len(text), 2):
            other = first_pass(donor, name, text, size)
            tally.add("readings in small blocks")
            if other != whole:
                tally.add(
                    "SMALL BLOCKS AND ONE BLOCK DIFFER",
                    len(text),
                    f"{name} {text!r}: blocks of {size} {other!r}, "
                    f"one block {whole!r}",
                )
    check = donor.LayoutCheck()
    if text:
        check.add(text)
    cut = uneven(donor, text, rng)
    tally.add("readings in uneven blocks")
    if cut != layout(check):
        tally.add(
            "UNEVEN BLOCKS AND ONE BLOCK DIFFER",
            len(text),
            f"{text!r}: uneven {cut}, one block {layout(check)}",
        )


# --------------------------------------------------------------------------
# The texts
# --------------------------------------------------------------------------
def long_field(rng: random.Random) -> bytes:
    """A field of 15 to 18 bytes, in one of several fillings."""
    size = rng.randint(15, 18)
    filling = rng.randrange(5)
    if filling == 0:
        return b"0" * size
    if filling == 1:
        return b" " * size
    if filling == 2:
        return b'"' + b"7" * (size - 2) + b'"'
    if filling == 3:
        return b'"' * size
    return bytes(rng.choices(b'01.\t "', k=size))


def random_text(rng: random.Random) -> bytes:
    """Rows of right and wrong fields, blank lines and odd line ends."""
    parts = []
    width = rng.choice([3, 4, 6, 6, rng.randint(1, 8)])
    for _ in range(rng.randint(0, 6)):
        if rng.random() < 0.25:
            parts.append(rng.choice([b"", b" ", b"\t \t", b" " * 16]))
        else:
            row = []
            for _ in range(width):
                draw = rng.random()
                if draw < 0.55:
                    field = b"%d" % rng.randint(0, 99_999)
                elif draw < 0.75:
                    field = b'"%d"' % rng.randint(0, 99)
                    field = rng.choice([b"", b" "]) + field
                    field += rng.choice([b"", b"\t", b"  "])
                elif draw < 0.85:
                    field = b""
                elif draw < 0.97:
                    field = long_field(rng)[: rng.choice([16, 16, 18])]
                else:
                    field = bytes(rng.choices(SHORT, k=rng.randint(1, 5)))
                row.append(field)
            parts.append(b",".join(row))
        parts.append(
            rng.choice([b"\n"] * 12 + [b"\r\n"] * 6 + [b"\r\r\n", b"\r", b""])
        )
    if rng.random() < 0.3 and parts:
        parts.pop()
    text = b"".join(parts)
    if rng.random() < 0.3:
        at = rng.randint(0, len(text))
        new = bytes(rng.choices(c.ROW_BYTES, k=rng.randint(0, 2)))
        text = text[:at] + new + text[at + rng.randint(0, 2) :]
    return text


def random_texts(argument: tuple[int, int]) -> c.Tally:
    seed, count = argument
    rng = random.Random(f"blocks {seed}")
    donor, tally = c.load_donor(), c.Tally()
    for _ in range(count):
        name = rng.choice([c.DEMOGRAPHIC, c.ANNUAL])
        judge(donor, tally, name, random_text(rng), rng)
    return tally


def short_texts(argument: tuple[int, bytes]) -> c.Tally:
    """Every text of so many characters that starts with these."""
    length, start = argument
    rng = random.Random(f"short {length} {start!r}")
    donor, tally = c.load_donor(), c.Tally()
    for letters in itertools.product(SHORT, repeat=length - len(start)):
        judge(donor, tally, c.ANNUAL, start + bytes(letters), rng)
    return tally


def task(argument: tuple) -> c.Tally:
    kind, *rest = argument
    return (random_texts if kind == "random" else short_texts)(tuple(rest))


# --------------------------------------------------------------------------
# Planted faults
# --------------------------------------------------------------------------
def controls(seed: int) -> dict[str, bool]:
    """Copies that forget one thing at each edge, which must be caught."""
    forgotten = {
        "_last_field": b"",
        "_last": b"\n",
        "_last_two": b"\n",
        "_open_quote": b"",
        "_first_row_commas": None,
    }
    caught = {}
    for name, value in forgotten.items():
        donor = c.load_donor()
        right = donor.LayoutCheck

        class Forgetful(right):
            def add(self, block, name=name, value=value):
                setattr(self, name, value)
                super().add(block)

        donor.LayoutCheck = Forgetful
        rng, tally = random.Random(f"control {seed}"), c.Tally()
        for _ in range(1_500):
            text = random_text(rng)
            judge(donor, tally, c.DEMOGRAPHIC, text, rng)
        caught[f"a block that starts without {name}"] = any(
            "SMALL BLOCKS" in kind for kind in tally.counts
        )
    return caught


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--texts", type=int, default=400_000)
    parser.add_argument("--short", type=int, default=6)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--minutes", type=float, default=30)
    options = parser.parse_args()
    c.print_versions()
    print("options", vars(options))
    arguments = [
        ("short", length, bytes(start))
        for length in range(options.short + 1)
        for start in itertools.product(SHORT, repeat=min(length, 2))
    ]
    part = min(4_000, options.texts)
    arguments += [
        ("random", options.seed * 1_000_000_000 + start, part)
        for start in range(0, options.texts, part)
    ]
    # Mixed, so that both kinds are read if the time runs out.
    random.Random(options.seed).shuffle(arguments)
    tally = c.spread(
        task, arguments, options.workers, "texts", options.minutes
    )
    tally.show(f"blocks, seed {options.seed}: texts and readings")
    never = [
        said
        for said in SENTENCES
        if not any(kind.endswith(said or "accepted") for kind in tally.counts)
    ]
    print("sentences that no text brought up:", never or "none")
    return c.end(tally.findings(), controls(options.seed))


if __name__ == "__main__":
    sys.exit(main())
