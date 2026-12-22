"""Name the ordinary layouts that the script's first pass refuses.

Each case is a usual way for a program to write a comma-separated file, on
invented rows. The script and the repository's reader both read it, and every
case that the reader takes and the script refuses is printed. ``EXPECTED``
says what was expected of each case from reading the two programs.

The second part puts a number that is too large for its column in each column,
for a person who enters and for one who doesn't. pandas makes another number
of it. The script is meant to stop, so output that differs is a finding.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import reads_common as c  # noqa: E402

IN = [c.next_entering(start) for start in (1_000, 50_000, 7_000_000)]
OUT = [c.next_entering(start, wanted=False) for start in (2_000, 60_000)]
PLAIN = {
    c.DEMOGRAPHIC: c.HEADERS[c.DEMOGRAPHIC]
    + b"\n"
    + b"".join(
        b"%d,%d,%d,39,8,4\n" % (person, 1920 + at, 1 + at % 3)
        for at, person in enumerate(sorted(IN + OUT))
    ),
    c.ANNUAL: c.HEADERS[c.ANNUAL]
    + b"\n"
    + b"".join(
        b"%d,%d,%d,%s\n" % (person, year, 100 * year, quarters)
        for person in IN + OUT
        for year, quarters in ((1951, b"."), (1988, b"4"), (2006, b"0"))
    ),
}


def rows(change):
    """A change to the bytes after the header line."""

    def changed(content: bytes) -> bytes:
        head, line_end, rest = content.partition(b"\n")
        return head + line_end + change(rest)

    return changed


def fields(change):
    """A change to each field after the header line."""
    return rows(lambda rest: re.sub(rb"[^,\n]+", lambda m: change(m[0]), rest))


def lines(change):
    """A change to each line after the header, without its line end."""
    return rows(lambda rest: re.sub(rb"[^\n]+", lambda m: change(m[0]), rest))


def swap(old: bytes, new: bytes):
    return lambda content: content.replace(old, new)


def first_field_only(change):
    return rows(
        lambda rest: re.sub(rb"(?m)^[^,\n]+", lambda m: change(m[0]), rest)
    )


BOTH, EARLY, NEITHER, ALONE = c.SAME, c.EARLY, c.NEITHER, c.ALONE
#: Each layout, what makes it, and what was expected of the two readers: one
#: outcome, or one for each file.
CASES = {
    "plain": (lambda content: content, BOTH),
    # Line ends
    "carriage return and line feed": (swap(b"\n", b"\r\n"), BOTH),
    "carriage returns alone": (swap(b"\n", b"\r"), EARLY),
    "carriage returns alone after the header": (
        rows(swap(b"\n", b"\r")),
        EARLY,
    ),
    "two carriage returns and a line feed": (swap(b"\n", b"\r\r\n"), BOTH),
    "line feed, then carriage return": (rows(swap(b"\n", b"\n\r")), EARLY),
    "no last line end": (lambda content: content[:-1], BOTH),
    "a carriage return as the last line end": (
        lambda content: content[:-1] + b"\r",
        BOTH,
    ),
    "blank lines at the end": (lambda content: content + b"\n\r\n\n", BOTH),
    "a blank line after every line": (swap(b"\n", b"\n\n"), BOTH),
    "blanks on the last line": (lambda content: content + b"  \t", BOTH),
    # The start of the file and the header
    "byte-order mark": (lambda content: b"\xef\xbb\xbf" + content, BOTH),
    "two byte-order marks": (
        lambda content: b"\xef\xbb\xbf" * 2 + content,
        NEITHER,
    ),
    "a blank line before the header": (lambda content: b"\n" + content, BOTH),
    "a blank before the first header name": (
        lambda content: b" " + content,
        EARLY,
    ),
    "blanks after the header's commas": (
        lambda content: content.replace(b",", b", ", 3),
        NEITHER,
    ),
    "a blank after the last header name": (
        lambda content: content.replace(b"\n", b" \n", 1),
        (EARLY, NEITHER),
    ),
    "header names in quotes": (
        lambda content: re.sub(rb"[A-Z][A-Z_0-9]*", rb'"\g<0>"', content),
        BOTH,
    ),
    "header names in lower case": (
        lambda content: content.partition(b"\n")[0].lower()
        + b"\n"
        + content.partition(b"\n")[2],
        NEITHER,
    ),
    "a title line before the header": (
        lambda content: b"An invented title\n" + content,
        NEITHER,
    ),
    # Quotes and blanks round fields
    "every field in quotes": (fields(lambda text: b'"%b"' % text), BOTH),
    "a blank before every field": (
        fields(lambda text: b" " + text),
        (BOTH, ALONE),
    ),
    "a blank before the first three fields": (
        lines(lambda line: b" " + line.replace(b",", b", ", 2)),
        BOTH,
    ),
    "a blank after the first three fields": (
        lines(lambda line: line.replace(b",", b" ,", 3)),
        BOTH,
    ),
    "tabs round the first three fields": (
        lines(lambda line: b"\t" + line.replace(b",", b"\t,\t", 2)),
        BOTH,
    ),
    "a blank before each opening quote": (
        fields(lambda text: b' "%b"' % text),
        ALONE,
    ),
    "a blank before the first opening quote of a row": (
        first_field_only(lambda text: b' "%b"' % text),
        BOTH,
    ),
    "a blank after each closing quote": (
        lines(
            lambda line: b",".join(
                b'"%b" ' % text for text in line.split(b",")[:3]
            )
            + b","
            + b",".join(line.split(b",")[3:])
        ),
        BOTH,
    ),
    "fields padded to 16 bytes": (
        lines(
            lambda line: b",".join(
                text.rjust(16) if at < 3 else text
                for at, text in enumerate(line.split(b","))
            )
        ),
        BOTH,
    ),
    "fields padded to 20 bytes": (
        lines(
            lambda line: b",".join(
                text.rjust(20) if at < 3 else text
                for at, text in enumerate(line.split(b","))
            )
        ),
        EARLY,
    ),
    "single quotes": (fields(lambda text: b"'%b'" % text), NEITHER),
    "doubled quotes round an id": (
        first_field_only(lambda text: b'""%b""' % text),
        NEITHER,
    ),
    # Numbers
    "a point and one zero": (
        lines(lambda line: line.replace(b",", b".0,", 3)),
        BOTH,
    ),
    "a point and twelve zeros": (
        lines(lambda line: line.replace(b",", b"." + b"0" * 12 + b",", 3)),
        EARLY,
    ),
    "leading zeros to nine digits": (
        first_field_only(lambda text: text.zfill(9)),
        BOTH,
    ),
    "leading zeros to twenty digits": (
        first_field_only(lambda text: text.zfill(20)),
        EARLY,
    ),
    "plus signs": (first_field_only(lambda text: b"+" + text), EARLY),
    "exponents": (first_field_only(lambda text: text + b"e0"), EARLY),
    "commas between thousands, in quotes": (
        lines(
            lambda line: b'"1,%b' % line.replace(b",", b'",', 1),
        ),
        NEITHER,
    ),
    "a decimal comma in quotes": (
        first_field_only(lambda text: b'"%b,0"' % text),
        NEITHER,
    ),
    # The number of fields
    "a comma at the end of every row": (
        lines(lambda line: line + b","),
        NEITHER,
    ),
    "a comma at the end of every line": (swap(b"\n", b",\n"), EARLY),
    "an extra column": (
        lambda content: content.replace(b"\n", b",MORE\n", 1).replace(
            b"4\n", b"4,1\n"
        ),
        EARLY,
    ),
    "a column of row labels without a name": (
        lines(lambda line: b"9," + line),
        EARLY,
    ),
    "semicolons between fields": (swap(b",", b";"), NEITHER),
    "tabs between fields": (swap(b",", b"\t"), NEITHER),
    # Other lines
    "a last line that counts the rows": (
        lambda content: content + b"15 rows\n",
        NEITHER,
    ),
    "a last line with a total": (
        lambda content: content + b"15\n",
        NEITHER,
    ),
    "an end-of-file byte on a line of its own": (
        lambda content: content + b"\x1a",
        NEITHER,
    ),
    "the header a second time": (
        lambda content: content + content.partition(b"\n")[0] + b"\n",
        NEITHER,
    ),
    "a line of commas": (lambda content: content + b",,,,,\n", NEITHER),
}
def without_quarters(content: bytes) -> bytes:
    """Every row but the first ends after its amount."""
    head, first, *rest = content.splitlines()
    rest = [line.rpartition(b",")[0] for line in rest]
    return b"".join(line + b"\n" for line in (head, first, *rest))


#: Layouts of one file alone, in its last field, which the script never reads.
ANNUAL_CASES = {
    "no quarters after the first row": (without_quarters, BOTH),
    "an empty field for missing quarters": (swap(b",.\n", b",\n"), BOTH),
    "NA for missing quarters": (swap(b",.\n", b",NA\n"), EARLY),
    "quarters with a zero fraction": (swap(b",4\n", b",4.0\n"), ALONE),
    "a blank after the quarters": (swap(b",4\n", b",4 \n"), BOTH),
    "a blank before the quarters": (swap(b",4\n", b", 4\n"), BOTH),
    "a minus sign for missing quarters": (swap(b",.\n", b",-1\n"), EARLY),
    "a line feed in quoted quarters": (swap(b",4\n", b',"4\n"\n'), EARLY),
    "amounts of nothing left empty": (
        lambda content: content + b"%d,1970,,\n" % IN[0],
        NEITHER,
    ),
    "amounts with cents": (swap(b"00,", b"00.50,"), NEITHER),
    "amounts with a dollar sign": (
        lines(lambda line: b"%b,%b,$%b,%b" % tuple(line.split(b","))),
        NEITHER,
    ),
}


def judge_cases(bench: c.Bench, print_all: bool) -> tuple[c.Tally, int]:
    tally, surprises = c.Tally(), 0
    # Every refused layout is printed, however many there are.
    tally.KEEP = 1_000
    cases = [
        (what, name, change, each)
        for what, (change, expected) in CASES.items()
        for name, each in zip(
            PLAIN, expected if type(expected) is tuple else (expected,) * 2
        )
    ] + [
        (what, c.ANNUAL, change, expected)
        for what, (change, expected) in ANNUAL_CASES.items()
    ]
    for what, name, change, expected in cases:
        contents = PLAIN | {name: change(PLAIN[name])}
        kind, said = bench.judge(contents)
        text = f"{what} ({name}): {said}"
        tally.add(kind, 0, "" if kind in (BOTH, NEITHER) else text)
        if kind != expected:
            surprises += 1
            if print_all:
                print(f"not as expected ({expected}): {kind}: {text}")
    return tally, surprises


# --------------------------------------------------------------------------
# Numbers that are too large for their columns
# --------------------------------------------------------------------------
def two_files(demographic: list[bytes], annual: list[bytes]):
    return {
        c.DEMOGRAPHIC: PLAIN[c.DEMOGRAPHIC] + b"".join(demographic),
        c.ANNUAL: PLAIN[c.ANNUAL] + b"".join(annual),
    }


def large_cases():
    """Files whose numbers come back in range once pandas has cut them."""
    for wanted in (True, False):
        who = "enters" if wanted else "is left out"
        person = c.next_entering(300_000, wanted)
        plain = b"%d,1950,1,39,8,4\n" % person
        yield (
            f"a birth year; the person {who}",
            two_files([b"%d,%d,1,39,8,4\n" % (person, 65_536 + 1950)], []),
        )
        yield (
            f"a sex; the person {who}",
            two_files([b"%d,1950,257,39,8,4\n" % person], []),
        )
        yield (
            f"an amount; the person {who}",
            two_files([plain], [b"%d,1970,%d,4\n" % (person, 2**32 + 7)]),
        )
        yield (
            f"a year; the person {who}",
            two_files([plain], [b"%d,%d,7,4\n" % (person, 65_536 + 1970)]),
        )
        yield (
            f"an annual id; the person {who}",
            two_files([plain], [b"%d,1970,7,4\n" % (2**32 + person)]),
        )
        for small in (True, False):
            # The id as pandas cuts it enters or not, and so does the whole.
            person = 400_000
            while (c.enters(person), c.enters(2**32 + person)) != (
                small,
                wanted,
            ):
                person += 1
            whole = b"%d" % (2**32 + person)
            what = (
                f"a demographic id; it {who} as it is written, and "
                f"{'enters' if small else 'is left out'} as pandas reads it"
            )
            row = whole + b",1950,1,39,8,4\n"
            yield f"{what}; no annual row", two_files([row], [])
            yield (
                f"{what}; an annual row spells it so too",
                two_files([row], [whole + b",1970,7,4\n"]),
            )
            yield (
                f"{what}; an annual row has the id as pandas reads it",
                two_files([row], [b"%d,1970,7,4\n" % person]),
            )


def judge_large(bench: c.Bench) -> int:
    print("\n== Numbers too large for their columns")
    wrong = 0
    for what, contents in large_cases():
        kind, said = bench.judge(contents)
        silent = kind in (c.DIFFER, c.DIFFER_LARGE_ID)
        wrong += silent or kind in (c.LATE, c.FAULT)
        print(f"{'FINDING' if silent else 'ok':<8} {what}\n         {kind}")
        print(f"         {said}")
    return wrong


def controls() -> dict[str, bool]:
    """A copy that refuses tabs must stand out among the cases."""
    donor = c.load_donor()
    donor.ROW_BYTES = donor.ROW_BYTES.replace(b"\t", b"")
    bench = c.Bench(donor)
    tally, _ = judge_cases(bench, False)
    bench.close()
    texts = [text for _, text in tally.examples.get(EARLY, [])]
    return {
        "a first pass that refuses tabs": any(
            text.startswith("tabs round") for text in texts
        )
    }


def main() -> int:
    argparse.ArgumentParser(description=__doc__).parse_args()
    c.print_versions()
    print("This check draws nothing at random, so it has no seed.")
    bench = c.Bench()
    tally, surprises = judge_cases(bench, True)
    tally.show("ordinary layouts, by outcome")
    print(f"\n{surprises} layouts were not as expected from reading")
    wrong = judge_large(bench)
    bench.close()
    return c.end(tally.findings() + wrong, controls())


if __name__ == "__main__":
    sys.exit(main())
