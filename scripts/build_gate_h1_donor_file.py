"""Write the H1 gate's donor file from SSA's 2006 Earnings Public-Use File.

The script checks the SHA-256 of the two EPUF files, makes one pass over the
rows of each, and writes the records of the people who enter the donor file. A
person enters if and only if both hold:

1. H1's split puts them in TRAIN: their position is below 0.6.
2. gate_epuf_fill's split puts them in TRAIN or DEV: their position is below
   0.8.

A person's position in a split is the first eight bytes, big-endian, of the
SHA-256 of the split's salt followed by the decimal person id, over 2**64.

For a person it leaves out, the script converts the id and the year of each
annual row, and no other field. It keeps the id alone, to check the annual
file's people. For anyone, it converts neither TOT_COV_EARN3750, QC3750 and
QC5152 nor ANNUAL_QTRS.

A field that it converts must hold a whole number of zero or more: digits, with
leading zeros or a zero fraction (``12.0``) if need be. Spaces and tabs may
stand around it, and so may one pair of double quotes, with more blanks inside.
A file may start with a byte-order mark and hold blank lines.

Once the script has read a row, it must not stop on a spelling or a layout that
the repository's reader, ``populace_dynamics.data.epuf``, takes from the same
files through pandas. There are two exceptions. A file that holds either one is
wrong, though a version of pandas may read it:

- a number too large for its column's type, which one version of pandas may
  refuse and another turn into another number. In the demographic file, an id
  like that stops the script only if the person would enter by the id as it is
  written. In the annual file, it stops the script unless the demographic file
  holds the same id;
- a row with too many fields where pandas starts a new piece of a long file:
  one version may refuse it and another drop the extra field.

Before it reads any row, the script refuses a file with any byte after the
header but digits, commas, double quotes, spaces, tabs, line ends and full
stops, so with any sign or exponent. It also refuses a field there of more than
16 bytes, with its quotes and blanks. pandas can read a longer number, or one
with an exponent, differently from its exact value, and this script reads exact
values only.

Nor does it read a row after any of these, though pandas reads some of them: a
line of more than 1,000 bytes up to and including the header, a header name
with a blank beside it, a first row with a wrong number of fields, a carriage
return inside a line, a quoted field that holds a comma or a line end, and a
double quote that does anything but open or close a whole field.

An earnings amount of zero means no earnings that year. The donor file keeps
the row with its zero, so a row's being there doesn't show that the person
earned. Later code decides who earned by an amount above zero.

It writes three files into a new folder outside any git work tree:

- ``gate-h1-donor-file-through-1988.npz``: the people, and their earnings rows
  through 1988;
- ``gate-h1-donor-file-through-2006.npz``: the same people, and all their
  earnings rows;
- ``gate-h1-donor-file-record.json``: the SHA-256 and the counts of both, the
  SHA-256 of the two input files, and the commit the script ran at.

Before it opens an input, it writes, syncs, renames and removes a small file in
the new folder. So a disk that refuses one of these stops the run while it can
still be repeated.

The three files get their final names last, the record's after the others'. The
script marks renaming as begun immediately before its first attempt. From that
point failure handling leaves every file alone. A run that fails from then on,
if only to print its result, says that the files had begun to get their final
names, and that they count only if the record is there and every hash in it
matches.

A run that fails before that says what stopped it. It tries to remove each file
it made, then the folder. It counts one as gone only if the removal worked, or
if the system said that it wasn't there. It names any other file as one that
the folder may still hold. If there is none, but the folder isn't gone, it says
that the folder may still be there. It looks nothing up to find out.

A failure's text goes to both streams, standard error and standard output, so
two copies are normal. A stream that is missing, closed or broken can lack it.
The first line of the text ends in one of three sentences:
``No input file was opened.``, ``No row was read.`` or ``Rows had been read.``
If a run ends without one of these sentences on either stream, treat it as if
rows had been read.

The script can say that rows had been read when none had. It assumes a row
immediately before asking for the first line after the header. It takes that
back only if the file ends without a row and no file before it had one.

Unless the process ignores interrupts, the first one stops the run, and any
later one is ignored. The first-interrupt rule applies only when the script
replaces Python's default interrupt handler in the main thread. The script
marks the run over as it handles an interrupt or another error, or once it has
its result to print. It ignores any interrupt after that. An interrupt can
replace an earlier error until the script has marked the run over. One that
comes while Python is cleaning up an object can be lost. The run then goes on,
and ignores the later ones too. One that comes before the run starts ends in
Python's own message. A run that the system kills can leave files behind.

The script is made to be run from the command line, with Python's own output
streams.

    python scripts/build_gate_h1_donor_file.py --epuf-dir DIR --out-dir DIR

:func:`read_version` and :func:`career_matrix` read what the script wrote.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import zipfile
from array import array
from collections.abc import Callable, Iterator, Mapping
from pathlib import Path
from typing import BinaryIO, NamedTuple, NoReturn

import numpy as np

DEMOGRAPHIC_FILE = "EPUF2006_DEMOGRAPHIC.csv"
ANNUAL_FILE = "EPUF2006_ANNUAL.csv"
HEADERS: Mapping[str, bytes] = {
    DEMOGRAPHIC_FILE: b"ID,YOB,SEX,TOT_COV_EARN3750,QC3750,QC5152",
    ANNUAL_FILE: b"ID,YEAR_EARN,ANNUAL_EARNINGS,ANNUAL_QTRS",
}

#: How many fields a row may have. An annual row may lack its last.
ROW_FIELDS: Mapping[str, tuple[int, ...]] = {
    DEMOGRAPHIC_FILE: (6,),
    ANNUAL_FILE: (3, 4),
}

#: The SHA-256 and the number of rows, without the header, of each input file.
INPUT_SHA256: Mapping[str, str] = {
    DEMOGRAPHIC_FILE: (
        "195db459ca7b7c810162cb6e432371e8787eba8331787d2ba1eace1a0da2ccb0"
    ),
    ANNUAL_FILE: (
        "a47315b56214df66fb9f9abcb2caa60779c8b3d091ded199323672c27e3ea105"
    ),
}
INPUT_ROWS: Mapping[str, int] = {
    DEMOGRAPHIC_FILE: 4_384_254,
    ANNUAL_FILE: 60_326_474,
}

#: The two splits. TRAIN of the first and TRAIN or DEV of the second enter.
H1_SALT = b"populace_dynamics.history_attachment.split.v1|"
H1_TRAIN_BELOW = 0.6
FILL_SALT = b"populace_dynamics.epuf_fill.split.v1|"
FILL_DEV_BELOW = 0.8

FIRST_YEAR = 1951
LAST_YEAR = 2006
EARLY_LAST_YEAR = 1988

EARLY_VERSION = "gate-h1-donor-file-through-1988.npz"
FULL_VERSION = "gate-h1-donor-file-through-2006.npz"
RECORD = "gate-h1-donor-file-record.json"
#: What a file's name ends with until every check has passed.
PARTIAL = ".partial"

FREE_BYTES_NEEDED = 2_000_000_000
LARGEST_INT32 = 2**31 - 1
LARGEST_INT16 = 2**15 - 1
LARGEST_INT8 = 2**7 - 1

#: The bytes a UTF-8 file can start with to say that it is one.
BYTE_ORDER_MARK = b"\xef\xbb\xbf"
#: The most bytes a line can have, with its line end, up to the header.
LONGEST_HEADER = 1_000
#: The most bytes a field can have after the header, with quotes and blanks.
LONGEST_FIELD = 16
#: How many bytes of a file are hashed and checked at a time.
BLOCK_BYTES = 1 << 22
#: Every byte that the lines after the header may hold.
ROW_BYTES = b'0123456789,". \t\r\n'
#: Turns every byte but the three that end a field into an "x".
FIELD_BYTES = re.sub(rb"[^,\r\n]", b"x", bytes(range(256)))
#: Every byte but the three that show what a pair of quotes holds.
ALL_BUT_QUOTES_AND_ENDS = bytes(set(range(256)) - set(b'",\n'))
#: A carriage return inside a line.
INNER_RETURN = re.compile(rb"\r[^\r\n]")
#: A double quote at neither end of a field, once spaces and tabs are out.
INNER_QUOTE = re.compile(rb'[^,\r\n]"[^,\r\n]')
#: A whole number, once spaces and quotes are off. Its digits are the group.
WHOLE_NUMBER = re.compile(rb"([0-9]+)(?:\.0*)?|\.0+")
#: What a file is said to have if its quotes or line ends are out of place.
ODD_LAYOUT = "a quote or a line end in a place the script doesn't read"

#: The three endings of a failure's sentence.
NOT_OPENED = "No input file was opened."
NO_ROW_READ = "No row was read."
ROWS_READ = "Rows had been read."

#: The whole environment git runs in, so that no variable and no personal
#: setting changes its answer, and it never goes to the network.
GIT_ENVIRONMENT = {
    "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_NO_LAZY_FETCH": "1",
    "GIT_OPTIONAL_LOCKS": "0",
}


#: The line number and the fields of each row.
Rows = Iterator[tuple[int, list[bytes]]]


class Refusal(ValueError):
    """A rule that failed, as one fixed sentence without any field's text."""


class Progress:
    """How a failure's sentence ends, and the folder the run began to make."""

    ending = NOT_OPENED
    out_dir: Path | None = None
    #: Whether a file may have its final name, so that a failure removes none.
    names_begun = False
    #: Whether the run has failed or is done, so that no interrupt counts.
    over = False


class DonorVersion(NamedTuple):
    """One version of the donor file: its people, then their earnings rows."""

    person_id: np.ndarray
    birth_year: np.ndarray
    sex: np.ndarray
    row_person_id: np.ndarray
    row_year: np.ndarray
    row_earnings: np.ndarray


class CareerMatrix(NamedTuple):
    """People by the years 1951 to 2006 of capped earnings (float64)."""

    person_id: np.ndarray
    birth_year: np.ndarray
    sex: np.ndarray
    earnings: np.ndarray


# --------------------------------------------------------------------------
# Who enters
# --------------------------------------------------------------------------
def position(salt: bytes, person: int) -> float:
    """A person's place in a split, from 0 up to 1."""
    digest = hashlib.sha256(salt + str(person).encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2.0**64


def enters(person: int) -> bool:
    """Whether both splits let this person into the donor file."""
    return (
        position(H1_SALT, person) < H1_TRAIN_BELOW
        and position(FILL_SALT, person) < FILL_DEV_BELOW
    )


# --------------------------------------------------------------------------
# Checks that need no input
# --------------------------------------------------------------------------
@contextlib.contextmanager
def file_errors_say(sentence: str) -> Iterator[None]:
    """Turn a file error into ``sentence``, without the error's own text."""
    try:
        yield
    except OSError:
        raise Refusal(sentence) from None


def git(repository: Path, *arguments: str) -> bytes:
    """What one git command prints about the script's repository."""
    unreadable = "Git could not read the script's repository."
    with file_errors_say(unreadable):
        done = subprocess.run(
            ["git", "-C", str(repository), *arguments],
            env=GIT_ENVIRONMENT,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=False,
        )
    if done.returncode != 0:
        raise Refusal(unreadable)
    return done.stdout


def clean_commit(repository: Path) -> str:
    """The full SHA of HEAD, if the repository has no change of any kind."""
    if git(repository, "status", "--porcelain", "--untracked-files=normal"):
        raise Refusal("The script's repository is not clean.")
    commit = git(repository, "rev-parse", "HEAD").strip()
    if not re.fullmatch(rb"[0-9a-f]{40}", commit):
        raise Refusal("Git could not read the script's repository.")
    return commit.decode("ascii")


def folders_above(folder: Path) -> list[Path]:
    """Every folder that holds ``folder``, up to the root."""
    return list(folder.resolve().parents)


def free_bytes(folder: Path) -> int:
    """The free space on the disk that holds ``folder``."""
    return shutil.disk_usage(folder).free


def check_output_folder(out_dir: Path) -> None:
    """Check that the output folder is new, outside git and has room."""
    if os.path.lexists(out_dir):
        raise Refusal("The output folder already exists.")
    if not out_dir.parent.is_dir():
        raise Refusal("The folder that would hold the output doesn't exist.")
    if any(
        os.path.lexists(above / ".git") for above in folders_above(out_dir)
    ):
        raise Refusal("The output folder lies inside a git work tree.")
    with file_errors_say("The output disk's free space could not be read."):
        if free_bytes(out_dir.parent) < FREE_BYTES_NEEDED:
            raise Refusal("The output disk has less than 2 GB free.")


# --------------------------------------------------------------------------
# Reading the input
# --------------------------------------------------------------------------
def refuse(rule: str, name: str, line_number: int) -> NoReturn:
    """Stop the run at one line of one input file."""
    raise Refusal(f"{rule} ({name}, line {line_number}).") from None


def without_quotes(field: bytes) -> bytes:
    """A field without the pair of double quotes at its two ends."""
    if len(field) > 1 and field[:1] == b'"' == field[-1:]:
        return field[1:-1]
    return field


def whole_number(field: bytes, what: str, name: str, line_number: int) -> int:
    """The whole number of zero or more that a field holds."""
    if len(field) <= LONGEST_FIELD:
        if field.isdigit():
            return int(field)
        text = without_quotes(field.strip(b" \t")).strip(b" \t")
        if number := WHOLE_NUMBER.fullmatch(text):
            return int(number[1] or b"0")
    refuse(f"{what} is not a plain decimal integer", name, line_number)


def is_blank(line: bytes) -> bool:
    """Whether a line holds nothing but spaces, tabs and its line end."""
    return not line.strip(b" \t\r\n")


def read_header(
    handle: BinaryIO, digest: hashlib._Hash, name: str
) -> tuple[str, int]:
    """Read and hash the lines up to the header, the first that isn't blank.

    Returns what is wrong with them, if anything, and the last one's number.
    The rest of a line that is too long stays unread.
    """
    line_number = 0
    while True:
        line = handle.readline(LONGEST_HEADER + 1)
        digest.update(line)
        line_number += 1
        if len(line) > LONGEST_HEADER:
            return "a line of over 1,000 bytes before its rows", line_number
        if line_number == 1:
            line = line.removeprefix(BYTE_ORDER_MARK)
        if not line or not is_blank(line):
            names = map(without_quotes, line.rstrip(b"\r\n").split(b","))
            right = b",".join(names) == HEADERS[name]
            return "" if right else "a wrong header", line_number
        if INNER_RETURN.search(line):
            return ODD_LAYOUT, line_number


class LayoutCheck:
    """Whether the lines after the header hold a field that no row may have.

    It takes the bytes one block at a time, and carries from each block to the
    next only what a pattern across the edge needs. It also counts the commas
    of the first line that isn't blank.
    """

    def __init__(self) -> None:
        self.odd = self.too_long = False
        self._last_field = b""
        self._last = b"\n"
        self._last_two = b"\n"
        self._open_quote = b""
        self._first_row_commas: int | None = None
        self._first_row_ended = False

    def add(self, block: bytes) -> None:
        """Take the next block."""
        fields = self._last_field + block.translate(FIELD_BYTES)
        if b"x" * (LONGEST_FIELD + 1) in fields:
            self.too_long = True
        self._last_field = fields[-LONGEST_FIELD:]

        if INNER_RETURN.search(self._last + block):
            self.odd = True
        self._last = block[-1:]

        without_blanks = self._last_two + block.translate(None, b" \t")
        if INNER_QUOTE.search(without_blanks):
            self.odd = True
        self._last_two = without_blanks[-2:]

        # Two quotes with no comma or line end between them go out together.
        # Any quote that stays holds one, unless its pair is in the next block.
        quotes = self._open_quote + block.translate(
            None, ALL_BUT_QUOTES_AND_ENDS
        )
        quotes = quotes.replace(b'""', b"")
        self._open_quote = b'"' if quotes.endswith(b'"') else b""
        if b'"' in quotes.removesuffix(self._open_quote):
            self.odd = True

        if not self._first_row_ended:
            if self._first_row_commas is None:
                block = block.lstrip(b" \t\r\n")
            if block:
                row, line_end, _ = block.partition(b"\n")
                commas = self._first_row_commas or 0
                self._first_row_commas = commas + row.count(b",")
                self._first_row_ended = bool(line_end)

    def is_odd(self) -> bool:
        """Whether a layout was odd, once every block has been taken."""
        return self.odd or bool(self._open_quote)

    def first_row_fits(self, field_counts: tuple[int, ...]) -> bool:
        """Whether the first row, if any, has one of these field counts."""
        commas = self._first_row_commas
        return commas is None or commas + 1 in field_counts


def check_pinned_file(path: Path, pinned_sha256: str) -> None:
    """Check a file's hash, its header, then the bytes after the header.

    One pass over the bytes serves every check, before any row is read.
    """
    name = path.name
    digest = hashlib.sha256()
    unexpected = False
    layout = LayoutCheck()
    with file_errors_say(f"{name} could not be read."):
        with open(path, "rb") as handle:
            fault, _ = read_header(handle, digest, name)
            while block := handle.read(BLOCK_BYTES):
                digest.update(block)
                # What is left of the block without the bytes a row may hold.
                if block.translate(None, ROW_BYTES):
                    unexpected = True
                layout.add(block)
    if digest.hexdigest() != pinned_sha256:
        raise Refusal(f"{name} is not the pinned file.")
    if fault:
        raise Refusal(f"{name} has {fault}.")
    if unexpected:
        raise Refusal(f"{name} holds a character the script doesn't read.")
    if layout.too_long:
        raise Refusal(f"{name} has a field of more than 16 bytes.")
    if layout.is_odd():
        raise Refusal(f"{name} has {ODD_LAYOUT}.")
    if not layout.first_row_fits(ROW_FIELDS[name]):
        raise Refusal(f"{name} has a wrong number of fields in its first row.")


def read_rows(
    path: Path, pinned_sha256: str, pinned_rows: int, progress: Progress
) -> Rows:
    """Make one pass over a file, and yield each row's line number and fields.

    After the last, it checks the bytes they came from and their number.
    """
    name = path.name
    digest = hashlib.sha256()
    row_count = 0
    unreadable = f"{name} could not be read."
    with file_errors_say(unreadable), open(path, "rb") as lines:
        _, line_number = read_header(lines, digest, name)
        # From here on a failure can come with a row in hand.
        before, progress.ending = progress.ending, ROWS_READ
        for line in lines:
            line_number += 1
            digest.update(line)
            if is_blank(line):
                continue
            row_count += 1
            fields = line.rstrip(b"\r\n").split(b",")
            if len(fields) not in ROW_FIELDS[name]:
                refuse("A row has a wrong number of fields", name, line_number)
            yield line_number, fields
        if not row_count:
            progress.ending = before
    if digest.hexdigest() != pinned_sha256:
        raise Refusal(f"{name} changed while the script read it.")
    if row_count != pinned_rows:
        raise Refusal(f"{name} does not have the pinned number of rows.")


def read_people(rows: Rows) -> tuple[set[int], set[int], array, array, array]:
    """Take the people from the rows of the demographic file.

    Returns the ids of the people who enter, the ids of everyone left out,
    and the id, birth year and sex of the people who enter, in file order.
    """
    name = DEMOGRAPHIC_FILE
    entering: set[int] = set()
    left_out: set[int] = set()
    person_ids, birth_years, sexes = array("i"), array("h"), array("b")
    for line_number, fields in rows:
        person = whole_number(fields[0], "An id", name, line_number)
        if person in entering or person in left_out:
            refuse("A person appears twice", name, line_number)
        if not enters(person):
            left_out.add(person)
            continue
        # Only a person who enters gets this far.
        birth_year = whole_number(fields[1], "A birth year", name, line_number)
        sex = whole_number(fields[2], "A sex", name, line_number)
        if person > LARGEST_INT32:
            refuse("An id is too large", name, line_number)
        if birth_year > LARGEST_INT16:
            refuse("A birth year is too large", name, line_number)
        if sex > LARGEST_INT8:
            refuse("A sex is too large", name, line_number)
        entering.add(person)
        person_ids.append(person)
        birth_years.append(birth_year)
        sexes.append(sex)
    return entering, left_out, person_ids, birth_years, sexes


def read_earnings(
    rows: Rows, entering: set[int], left_out: set[int]
) -> tuple[array, array, array]:
    """Take the earnings from the rows of the annual file.

    Returns the person id, year and earnings of each row of the people who
    enter, in file order. A row may lack its last field, ANNUAL_QTRS.
    """
    name = ANNUAL_FILE
    person_ids, years, earnings = array("i"), array("h"), array("i")
    for line_number, fields in rows:
        person = whole_number(fields[0], "An id", name, line_number)
        year = whole_number(fields[1], "A year", name, line_number)
        if not FIRST_YEAR <= year <= LAST_YEAR:
            refuse("A year is outside 1951 to 2006", name, line_number)
        if person in left_out:
            continue
        if person not in entering:
            refuse(
                "A person is not in the demographic file", name, line_number
            )
        # Only a person who enters gets this far.
        amount = whole_number(
            fields[2], "An earnings amount", name, line_number
        )
        if amount > LARGEST_INT32:
            refuse("An earnings amount is too large", name, line_number)
        person_ids.append(person)
        years.append(year)
        earnings.append(amount)
    return person_ids, years, earnings


# --------------------------------------------------------------------------
# The two versions
# --------------------------------------------------------------------------
def in_order(
    people: tuple[array, array, array], rows: tuple[array, array, array]
) -> DonorVersion:
    """Every row, with people by id and earnings rows by id, then year."""
    person_id = np.array(people[0], dtype="<i4")
    row_person_id = np.array(rows[0], dtype="<i4")
    row_year = np.array(rows[1], dtype="<i2")
    people_order = np.argsort(person_id, kind="stable")
    row_order = np.lexsort((row_year, row_person_id))
    row_person_id = row_person_id[row_order]
    row_year = row_year[row_order]
    if (
        (row_person_id[1:] == row_person_id[:-1])
        & (row_year[1:] == row_year[:-1])
    ).any():
        raise Refusal(f"{ANNUAL_FILE} has two rows for one person and year.")
    return DonorVersion(
        person_id=person_id[people_order],
        birth_year=np.array(people[1], dtype="<i2")[people_order],
        sex=np.array(people[2], dtype="<i1")[people_order],
        row_person_id=row_person_id,
        row_year=row_year,
        row_earnings=np.array(rows[2], dtype="<i4")[row_order],
    )


def through(version: DonorVersion, last_year: int) -> DonorVersion:
    """The same people, with the earnings rows up to ``last_year``."""
    keep = version.row_year <= last_year
    return version._replace(
        row_person_id=version.row_person_id[keep],
        row_year=version.row_year[keep],
        row_earnings=version.row_earnings[keep],
    )


def archive(version: DonorVersion) -> memoryview:
    """The version as the bytes of an ``.npz`` file.

    The bytes depend on the arrays alone: each member has the same fixed date
    and attributes, and nothing is compressed.
    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_STORED) as members:
        for name, values in version._asdict().items():
            member = zipfile.ZipInfo(f"{name}.npy", (1980, 1, 1, 0, 0, 0))
            member.compress_type = zipfile.ZIP_STORED
            member.create_system = 3
            member.external_attr = 0o644 << 16
            with members.open(member, "w", force_zip64=True) as handle:
                np.lib.format.write_array(
                    handle, values, version=(1, 0), allow_pickle=False
                )
    return buffer.getbuffer()


def write_partial(
    out_dir: Path, name: str, content: bytes | memoryview
) -> None:
    """Write one output file under its temporary name."""
    with open(out_dir / (name + PARTIAL), "xb") as handle:
        handle.write(content)
        handle.flush()
        os.fsync(handle.fileno())


def try_output(out_dir: Path) -> None:
    """Write, sync, rename and remove a small file, before any row is read.

    Its two names are ones that :func:`remove_output` knows, and neither is a
    final name.
    """
    write_partial(out_dir, EARLY_VERSION, b"a trial")
    renamed = out_dir / (FULL_VERSION + PARTIAL)
    os.replace(out_dir / (EARLY_VERSION + PARTIAL), renamed)
    renamed.unlink()


def publish(
    out_dir: Path,
    versions: Mapping[str, DonorVersion],
    input_sha256: Mapping[str, str],
    commit: str,
    progress: Progress,
) -> list[str]:
    """Write all three files, then give them their names, the record last.

    Returns the line to print for each version.
    """
    written = {}
    for name, version in versions.items():
        content = archive(version)
        write_partial(out_dir, name, content)
        written[name] = {
            "sha256": hashlib.sha256(content).hexdigest(),
            "people": len(version.person_id),
            "earnings_rows": len(version.row_year),
        }
    record = {
        "versions": written,
        "input_sha256": dict(input_sha256),
        "commit": commit,
    }
    text = json.dumps(record, indent=2, sort_keys=True) + "\n"
    write_partial(out_dir, RECORD, text.encode("ascii"))
    progress.names_begun = True
    for name in (*versions, RECORD):
        os.replace(out_dir / (name + PARTIAL), out_dir / name)
    return [
        f"{name}: {counts['people']} people, {counts['earnings_rows']} "
        f"earnings rows, SHA-256 {counts['sha256']}"
        for name, counts in written.items()
    ]


def is_gone(remove: Callable[[], None]) -> bool:
    """Try a removal. Whether it worked, or the system found nothing there."""
    try:
        remove()
    except FileNotFoundError:
        pass
    except OSError:
        return False
    return True


def remove_output(out_dir: Path) -> str:
    """Remove a failed run's files and folder, and say what may be left.

    It tries every one, and goes by what each removal did. It looks nothing
    up. After an interrupt it can be run again.
    """
    paths = [
        out_dir / (name + ending)
        for name in (EARLY_VERSION, FULL_VERSION, RECORD)
        for ending in (PARTIAL, "")
    ]
    left = [path.name for path in paths if not is_gone(path.unlink)]
    folder_gone = is_gone(out_dir.rmdir)
    if left:
        return f"The output folder may still hold {', '.join(left)}."
    return "" if folder_gone else "The output folder may still be there."


# --------------------------------------------------------------------------
# The run
# --------------------------------------------------------------------------
@contextlib.contextmanager
def one_interrupt(progress: Progress) -> Iterator[None]:
    """Let one interrupt at most stop the run, and none once it is over.

    This takes the place of Python's own handler alone. A program that ignores
    interrupts, or has a handler of its own, goes on as before.
    """

    def handler(*_: object) -> None:
        if not progress.over:
            progress.over = True
            raise KeyboardInterrupt

    try:
        if signal.getsignal(signal.SIGINT) is signal.default_int_handler:
            # Only the main thread can set a handler, or gets an interrupt.
            with contextlib.suppress(ValueError):
                signal.signal(signal.SIGINT, handler)
        yield
    finally:
        if signal.getsignal(signal.SIGINT) is handler:
            # All that follows a command's run is the end of the process.
            command = __name__ == "__main__"
            after = signal.SIG_IGN if command else signal.default_int_handler
            signal.signal(signal.SIGINT, after)


def build(
    epuf_dir: Path,
    out_dir: Path,
    input_sha256: Mapping[str, str],
    input_rows: Mapping[str, int],
    repository: Path,
    progress: Progress,
) -> list[str]:
    """Check, read, check again and publish. Return the lines to print.

    A failure leaves what the run made to :func:`end_failed_run`.
    """
    commit = clean_commit(repository)
    check_output_folder(out_dir)
    paths = {name: epuf_dir / name for name in (DEMOGRAPHIC_FILE, ANNUAL_FILE)}
    for name, path in paths.items():
        if not path.is_file():
            raise Refusal(f"{name} is not in the input folder.")
    progress.out_dir = out_dir
    try:
        out_dir.mkdir()
    except OSError:
        progress.out_dir = None
        raise Refusal("The output folder could not be made.") from None
    with file_errors_say("The output could not be written."):
        try_output(out_dir)
    progress.ending = NO_ROW_READ
    for name, path in paths.items():
        check_pinned_file(path, input_sha256[name])
    demographic, annual = (
        read_rows(path, input_sha256[name], input_rows[name], progress)
        for name, path in paths.items()
    )
    entering, left_out, *people = read_people(demographic)
    rows = read_earnings(annual, entering, left_out)
    del entering, left_out
    full = in_order(tuple(people), rows)
    del people, rows
    versions = {
        EARLY_VERSION: through(full, EARLY_LAST_YEAR),
        FULL_VERSION: full,
    }
    with file_errors_say("The output could not be written."):
        return publish(out_dir, versions, input_sha256, commit, progress)


def what_failed(error: BaseException) -> str:
    """The sentence for the error that stopped the run.

    ``zipfile`` can meet an interrupt, or a lack of memory, with an error of
    its own. That error's context is then the first one.
    """
    if isinstance(error, Refusal):
        return str(error)
    for cause in (error, error.__context__):
        if isinstance(cause, KeyboardInterrupt):
            return "The run was interrupted."
        if isinstance(cause, MemoryError):
            return "The run ran out of memory."
        if isinstance(cause, OSError):
            return "The system refused a file operation."
    return "The run met an error that no rule names."


def end_failed_run(sentence: str, progress: Progress) -> str:
    """Clean up after a failed run, and return what to print.

    That is the sentence with its ending, and a second line if a file or the
    folder may be left. Once the renames are marked as begun, nothing is
    removed or looked up, and another sentence takes the place of the first.
    """
    left = ""
    if progress.names_begun:
        sentence = (
            "The files had begun to get their final names, and they count "
            "only if the record is there and every hash in it matches."
        )
    elif progress.out_dir is not None:
        left = remove_output(progress.out_dir)
    return f"{sentence} {progress.ending}\n{left}".rstrip()


def print_failure(text: str) -> None:
    """Print a text on standard error and on standard output, always.

    Each is tried once, whatever became of the other. One that is missing,
    None or closed can't be written to, so it is passed over like any other
    that fails.
    """
    for name in ("stderr", "stdout"):
        stream = getattr(sys, name, None)
        try:
            stream.write(text + "\n")
            stream.flush()
        except BaseException:
            # Python would flush it again as it exits, unless it is closed.
            with contextlib.suppress(BaseException):
                stream.close()


def run(
    epuf_dir: Path,
    out_dir: Path,
    *,
    input_sha256: Mapping[str, str] = INPUT_SHA256,
    input_rows: Mapping[str, int] = INPUT_ROWS,
    repository: Path | None = None,
) -> int:
    """Build the donor file, print what happened, and return the exit code."""
    progress = Progress()
    with one_interrupt(progress):
        try:
            try:
                lines = build(
                    epuf_dir,
                    out_dir,
                    input_sha256,
                    input_rows,
                    repository or Path(__file__).resolve().parent,
                    progress,
                )
                progress.over = True
                sys.stdout.write("\n".join(lines) + "\n")
                sys.stdout.flush()
                return 0
            except BaseException as error:
                # This comes first, because Python takes a while to free what
                # the run held, millions of ids among it, as the block ends.
                progress.over = True
                sentence = what_failed(error)
        except KeyboardInterrupt as error:
            # It came after another error and before the line that ends them.
            sentence = what_failed(error)
        try:
            print_failure(end_failed_run(sentence, progress))
        except KeyboardInterrupt:
            # A caller's own handler raised it. Each step can be repeated.
            print_failure(end_failed_run(sentence, progress))
        return 1


class Parser(argparse.ArgumentParser):
    """A parser that refuses a wrong command in one fixed sentence."""

    def error(self, message: str) -> NoReturn:
        raise Refusal("The command takes --epuf-dir DIR and --out-dir DIR.")


def main(arguments: list[str] | None = None) -> int:
    """Run the command line. No option changes a pin."""
    parser = Parser(
        description="Write the donor file of the H1 gate.", allow_abbrev=False
    )
    parser.add_argument("--epuf-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    try:
        options = parser.parse_args(arguments)
    except Refusal as refusal:
        print_failure(f"{refusal} {NOT_OPENED}")
        return 1
    return run(options.epuf_dir, options.out_dir)


# --------------------------------------------------------------------------
# For the code that uses the donor file
# --------------------------------------------------------------------------
def read_version(path: str | Path, sha256: str) -> DonorVersion:
    """The six arrays of one version, if its bytes have this SHA-256."""
    content = Path(path).read_bytes()
    if hashlib.sha256(content).hexdigest() != sha256:
        raise Refusal("The donor file does not have the SHA-256 given.")
    with np.load(io.BytesIO(content), allow_pickle=False) as members:
        return DonorVersion(**{name: members[name] for name in members.files})


def career_matrix(version: DonorVersion) -> CareerMatrix:
    """The 2006 version as people by the years 1951 to 2006.

    A person and year without a row is zero, so the 1988 version would show no
    earnings in any later year. This refuses it. It knows the 2006 version by a
    row after 1988, so it also refuses a 2006 version that has none.
    """
    if not (version.row_year > EARLY_LAST_YEAR).any():
        raise Refusal("A career matrix needs the version through 2006.")
    earnings = np.zeros(
        (len(version.person_id), LAST_YEAR - FIRST_YEAR + 1), dtype=np.float64
    )
    earnings[
        np.searchsorted(version.person_id, version.row_person_id),
        version.row_year - FIRST_YEAR,
    ] = version.row_earnings
    return CareerMatrix(
        person_id=version.person_id,
        birth_year=version.birth_year.astype(np.int64),
        sex=version.sex.astype(np.int64),
        earnings=earnings,
    )


if __name__ == "__main__":
    sys.exit(main())
