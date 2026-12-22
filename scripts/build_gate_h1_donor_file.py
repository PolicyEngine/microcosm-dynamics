"""Write the donor file of the H1 gate from SSA's 2006 Earnings Public-Use File.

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

It writes three files into a new folder outside any git work tree:

- ``gate-h1-donor-file-through-1988.npz``: the people, and their earnings rows
  through 1988;
- ``gate-h1-donor-file-through-2006.npz``: the same people, and all their
  earnings rows;
- ``gate-h1-donor-file-record.json``: the SHA-256 and the counts of both, the
  SHA-256 of the two input files, and the commit the script ran at.

A run that stops on an error or an interrupt leaves none of them, and prints
one sentence that says which rule failed and whether any row had been read. A
run that the system kills can leave files behind. The record gets its name
last, so a folder without it holds an unfinished run.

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
import subprocess
import sys
import zipfile
from array import array
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import NamedTuple, NoReturn

import numpy as np

DEMOGRAPHIC_FILE = "EPUF2006_DEMOGRAPHIC.csv"
ANNUAL_FILE = "EPUF2006_ANNUAL.csv"
HEADERS: Mapping[str, bytes] = {
    DEMOGRAPHIC_FILE: b"ID,YOB,SEX,TOT_COV_EARN3750,QC3750,QC5152",
    ANNUAL_FILE: b"ID,YEAR_EARN,ANNUAL_EARNINGS,ANNUAL_QTRS",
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


class Refusal(ValueError):
    """A rule that failed, as one fixed sentence without any field's text."""


class Progress:
    """How far a run got, as the ending of the sentence a failure prints."""

    def __init__(self) -> None:
        self.ending = NOT_OPENED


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


def whole_number(text: bytes, what: str, name: str, line_number: int) -> int:
    """The number a field holds, if the field is decimal digits only."""
    try:
        if not text.isdigit():
            raise ValueError
        return int(text)
    except ValueError:
        refuse(f"{what} is not a plain decimal integer", name, line_number)


def check_pinned_file(
    path: Path, name: str, pinned_sha256: str, pinned_header: bytes
) -> None:
    """Check a file's bytes, then its header, before any row is read."""
    digest = hashlib.sha256()
    with file_errors_say(f"{name} could not be read."):
        with open(path, "rb") as handle:
            header = handle.readline()
            digest.update(header)
            while block := handle.read(1 << 22):
                digest.update(block)
    if digest.hexdigest() != pinned_sha256:
        raise Refusal(f"{name} is not the pinned file.")
    if header.rstrip(b"\r\n") != pinned_header:
        raise Refusal(f"{name} has a wrong header.")


def check_rows_read(
    name: str,
    read_sha256: str,
    pinned_sha256: str,
    row_count: int,
    pinned_rows: int,
) -> None:
    """Check the bytes the rows came from, and how many rows there were."""
    if read_sha256 != pinned_sha256:
        raise Refusal(f"{name} changed while the script read it.")
    if row_count != pinned_rows:
        raise Refusal(f"{name} does not have the pinned number of rows.")


def read_people(
    path: Path, pinned_sha256: str, pinned_rows: int, progress: Progress
) -> tuple[set[int], set[int], array, array, array]:
    """Make one pass over the rows of the demographic file.

    Returns the ids of the people who enter, the ids of everyone left out,
    and the id, birth year and sex of the people who enter, in file order.
    """
    name = DEMOGRAPHIC_FILE
    entering: set[int] = set()
    left_out: set[int] = set()
    person_ids, birth_years, sexes = array("i"), array("h"), array("b")
    digest = hashlib.sha256()
    line_number = 1
    with open(path, "rb") as lines:
        digest.update(lines.readline())  # the header
        progress.ending = ROWS_READ
        for line in lines:
            line_number += 1
            digest.update(line)
            fields = line.rstrip(b"\r\n").split(b",")
            if len(fields) != 6:
                refuse("A row has a wrong number of fields", name, line_number)
            person = whole_number(fields[0], "An id", name, line_number)
            if person in entering or person in left_out:
                refuse("A person appears twice", name, line_number)
            if not enters(person):
                left_out.add(person)
                continue
            # Only a person who enters gets this far.
            birth_year = whole_number(
                fields[1], "A birth year", name, line_number
            )
            sex = whole_number(fields[2], "A sex", name, line_number)
            if person > LARGEST_INT32:
                refuse("An id is too large", name, line_number)
            if birth_year > LARGEST_INT16:
                refuse("A birth year is too large", name, line_number)
            if not 1 <= sex <= 3:
                refuse("A sex is not 1, 2 or 3", name, line_number)
            entering.add(person)
            person_ids.append(person)
            birth_years.append(birth_year)
            sexes.append(sex)
    check_rows_read(
        name, digest.hexdigest(), pinned_sha256, line_number - 1, pinned_rows
    )
    return entering, left_out, person_ids, birth_years, sexes


def read_earnings(
    path: Path,
    pinned_sha256: str,
    pinned_rows: int,
    entering: set[int],
    left_out: set[int],
) -> tuple[array, array, array]:
    """Make one pass over the rows of the annual file.

    Returns the person id, year and earnings of each row of the people who
    enter, in file order.
    """
    name = ANNUAL_FILE
    person_ids, years, earnings = array("i"), array("h"), array("i")
    digest = hashlib.sha256()
    line_number = 1
    with open(path, "rb") as lines:
        digest.update(lines.readline())  # the header
        for line in lines:
            line_number += 1
            digest.update(line)
            fields = line.rstrip(b"\r\n").split(b",")
            if len(fields) != 4:
                refuse("A row has a wrong number of fields", name, line_number)
            person = whole_number(fields[0], "An id", name, line_number)
            year = whole_number(fields[1], "A year", name, line_number)
            if not FIRST_YEAR <= year <= LAST_YEAR:
                refuse("A year is outside 1951 to 2006", name, line_number)
            if person not in entering:
                if person not in left_out:
                    refuse(
                        "A person is not in the demographic file",
                        name,
                        line_number,
                    )
                continue
            # Only a person who enters gets this far.
            amount = whole_number(
                fields[2], "An earnings amount", name, line_number
            )
            if amount == 0:
                refuse("An earnings amount is not positive", name, line_number)
            if amount > LARGEST_INT32:
                refuse("An earnings amount is too large", name, line_number)
            person_ids.append(person)
            years.append(year)
            earnings.append(amount)
    check_rows_read(
        name, digest.hexdigest(), pinned_sha256, line_number - 1, pinned_rows
    )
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


def publish(
    out_dir: Path,
    versions: Mapping[str, DonorVersion],
    input_sha256: Mapping[str, str],
    commit: str,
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
    for name in (*versions, RECORD):
        os.replace(out_dir / (name + PARTIAL), out_dir / name)
    return [
        f"{name}: {counts['people']} people, {counts['earnings_rows']} "
        f"earnings rows, SHA-256 {counts['sha256']}"
        for name, counts in written.items()
    ]


def remove_output(out_dir: Path) -> None:
    """Remove the files a failed run made, and its folder."""
    for name in (EARLY_VERSION, FULL_VERSION, RECORD):
        for path in (out_dir / (name + PARTIAL), out_dir / name):
            with contextlib.suppress(OSError):
                path.unlink()
    with contextlib.suppress(OSError):
        out_dir.rmdir()


# --------------------------------------------------------------------------
# The run
# --------------------------------------------------------------------------
def build(
    epuf_dir: Path,
    out_dir: Path,
    input_sha256: Mapping[str, str],
    input_rows: Mapping[str, int],
    repository: Path,
    progress: Progress,
) -> list[str]:
    """Check, read, check again and publish. Any failure leaves no output."""
    commit = clean_commit(repository)
    check_output_folder(out_dir)
    paths = {name: epuf_dir / name for name in (DEMOGRAPHIC_FILE, ANNUAL_FILE)}
    for name, path in paths.items():
        if not path.is_file():
            raise Refusal(f"{name} is not in the input folder.")
    with file_errors_say("The output folder could not be made."):
        out_dir.mkdir()
    try:
        progress.ending = NO_ROW_READ
        for name, path in paths.items():
            check_pinned_file(path, name, input_sha256[name], HEADERS[name])
        with file_errors_say(f"{DEMOGRAPHIC_FILE} could not be read."):
            entering, left_out, *people = read_people(
                paths[DEMOGRAPHIC_FILE],
                input_sha256[DEMOGRAPHIC_FILE],
                input_rows[DEMOGRAPHIC_FILE],
                progress,
            )
        with file_errors_say(f"{ANNUAL_FILE} could not be read."):
            rows = read_earnings(
                paths[ANNUAL_FILE],
                input_sha256[ANNUAL_FILE],
                input_rows[ANNUAL_FILE],
                entering,
                left_out,
            )
        del entering, left_out
        full = in_order(tuple(people), rows)
        del people, rows
        versions = {
            EARLY_VERSION: through(full, EARLY_LAST_YEAR),
            FULL_VERSION: full,
        }
        with file_errors_say("The output could not be written."):
            return publish(out_dir, versions, input_sha256, commit)
    except BaseException:
        remove_output(out_dir)
        raise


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
    try:
        lines = build(
            epuf_dir,
            out_dir,
            input_sha256,
            input_rows,
            repository or Path(__file__).resolve().parent,
            progress,
        )
    except Refusal as refusal:
        sentence = str(refusal)
    except KeyboardInterrupt:
        sentence = "The run was interrupted."
    except MemoryError:
        sentence = "The run ran out of memory."
    except OSError:
        sentence = "The system refused a file operation."
    except Exception:
        sentence = "The run met an error that no rule names."
    else:
        print("\n".join(lines))
        return 0
    print(sentence, progress.ending, file=sys.stderr)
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
        print(refusal, NOT_OPENED, file=sys.stderr)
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

    A person and year without a row is zero. The 1988 version has no row after
    1988, and here each of its later years would look like a year without
    earnings, so a version with no row after 1988 is refused.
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
