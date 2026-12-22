"""What the reads_*.py checks share. Every value they use is invented.

``Bench.judge`` puts two small files on disk and reads them twice: with the
repository's reader, ``epuf.read_demographic``, ``epuf.read_annual`` and
``epuf_matrix``, and with ``scripts/build_gate_h1_donor_file.py``. It returns
what kind of agreement or difference it found.
"""

from __future__ import annotations

import collections
import contextlib
import hashlib
import heapq
import importlib.util
import io
import multiprocessing
import os
import re
import shutil
import sys
import tempfile
import time
import warnings
from fractions import Fraction
from functools import lru_cache
from pathlib import Path
from typing import NamedTuple

import numpy as np

HERE = Path(__file__).resolve().parent
NAME = Path("scripts") / "build_gate_h1_donor_file.py"
#: The repository: the folder above this one, or else the working folder.
ROOT = HERE.parent if (HERE.parent / NAME).is_file() else Path.cwd()
sys.dont_write_bytecode = True
sys.path.insert(0, str(ROOT / "src"))
os.environ["POPULACE_DYNAMICS_EPUF_DIR"] = str(HERE / "no-such-folder")

import pandas as pd  # noqa: E402

from populace_dynamics.data import epuf  # noqa: E402
from populace_dynamics.harness import epuf_fill_gate as gate  # noqa: E402

DEMOGRAPHIC, ANNUAL = "EPUF2006_DEMOGRAPHIC.csv", "EPUF2006_ANNUAL.csv"
HEADERS = {
    DEMOGRAPHIC: b"ID,YOB,SEX,TOT_COV_EARN3750,QC3750,QC5152",
    ANNUAL: b"ID,YEAR_EARN,ANNUAL_EARNINGS,ANNUAL_QTRS",
}
#: The largest number that fits each column the script converts.
LARGEST = {
    DEMOGRAPHIC: (2**31 - 1, 2**15 - 1, 2**7 - 1),
    ANNUAL: (2**31 - 1, 2**15 - 1, 2**31 - 1),
}
ROW_BYTES = b'0123456789,". \t\r\n'

NO_ROW = "No row was read."
ROWS_READ = "Rows had been read."

#: What a judged pair of files can be. A kind that holds one of FINDINGS is a
#: difference that no rule allows.
SAME = "both accept, same arrays"
DIFFER = "BOTH ACCEPT, DIFFERENT ARRAYS"
DIFFER_LARGE_ID = "both accept, different arrays, an id over 2**31 - 1"
EARLY = "the reader accepts, the first pass refuses"
LATE = "THE READER ACCEPTS, THE SCRIPT STOPS AFTER A ROW"
LATE_LARGE = "the reader accepts, a late stop on a number too large"
ALONE = "the script alone accepts"
NEITHER = "both refuse"
FAULT = "THE SCRIPT MET AN ERROR THAT NO RULE NAMES"
FINDINGS = (LATE, FAULT, "DIFFER")


def load_donor():
    """A fresh copy of the script, without its checks on git and the disk."""
    spec = importlib.util.spec_from_file_location("donor_copy", ROOT / NAME)
    module = importlib.util.module_from_spec(spec)
    sys.modules["donor_copy"] = module
    spec.loader.exec_module(module)
    module.clean_commit = lambda repository: "0" * 40
    module.folders_above = lambda folder: []
    module.free_bytes = lambda folder: 10**12
    return module


def print_versions() -> None:
    content = (ROOT / NAME).read_bytes()
    print("script SHA-256", hashlib.sha256(content).hexdigest())
    print(
        f"python {sys.version.split()[0]}, numpy {np.__version__}, "
        f"pandas {pd.__version__}"
    )


# --------------------------------------------------------------------------
# Who enters, and what a field holds, worked out without the script
# --------------------------------------------------------------------------
def place(salt: str, person: int) -> float:
    digest = hashlib.sha256(f"{salt}{person}".encode()).hexdigest()
    return int(digest[:16], 16) / 2.0**64


@lru_cache(maxsize=1 << 20)
def in_h1_train(person: int) -> bool:
    salt = "populace_dynamics.history_attachment.split.v1|"
    return place(salt, person) < 0.6


@lru_cache(maxsize=1 << 20)
def enters(person: int) -> bool:
    salt = "populace_dynamics.epuf_fill.split.v1|"
    return in_h1_train(person) and place(salt, person) < 0.8


def next_entering(person: int, wanted: bool = True) -> int:
    while enters(person) != wanted:
        person += 1
    return person


def exact_number(field: bytes) -> Fraction | None:
    """The exact value of a field, or None if it isn't a decimal number."""
    text = field.strip(b" \t")
    if len(text) > 1 and text[:1] == b'"' == text[-1:]:
        text = text[1:-1].strip(b" \t")
    if not re.fullmatch(rb"[0-9]+\.?[0-9]*|\.[0-9]+", text):
        return None
    whole, _, fraction = text.partition(b".")
    return Fraction(int(whole + fraction or b"0"), 10 ** len(fraction))


def has_large_number(name: str, line: bytes) -> bool:
    """Whether a converted field holds more than its column's type can."""
    for field, largest in zip(line.split(b","), LARGEST[name]):
        number = exact_number(field.strip(b"\r\n"))
        if number is not None and number > largest:
            return True
    return False


def has_large_id(content: bytes) -> bool:
    return any(
        (exact_number(line.split(b",")[0].strip(b"\r\n")) or 0) > 2**31 - 1
        for line in content.split(b"\n")[1:]
    )


# --------------------------------------------------------------------------
# The two readers
# --------------------------------------------------------------------------
class AnyCount:
    """A pinned number of rows that every number matches."""

    def __ne__(self, other) -> bool:
        return False

    def __format__(self, how: str) -> str:
        return "any"


class Read(NamedTuple):
    """What one side made of two files."""

    accepts: bool
    said: str
    arrays: dict | None = None
    matrix: tuple | None = None
    rows: dict | None = None


FIELDS = (
    "person_id",
    "birth_year",
    "sex",
    "row_person_id",
    "row_year",
    "row_earnings",
)
MATRIX_FIELDS = ("person_id", "birth_year", "sex", "earnings")


def read_with_the_repository(folder: Path, sha256: dict) -> Read:
    """read_demographic, read_annual and epuf_matrix, cut to who enters."""
    epuf.EPUF_SHA256 = sha256
    epuf.EPUF_PERSONS = epuf.EPUF_ANNUAL_ROWS = AnyCount()
    # Two files with one size and one time stamp would share a cached hash.
    epuf._cached_sha256.cache_clear()
    readers = epuf.read_demographic, epuf.read_annual
    try:
        people = epuf.read_demographic(data_dir=folder)
        rows = epuf.read_annual(data_dir=folder)
        # epuf_matrix reads the files again for each part. Give it the frames.
        epuf.read_demographic = lambda data_dir: people
        epuf.read_annual = lambda data_dir: rows
        parts = [
            gate.epuf_matrix(part, data_dir=folder)
            for part in (gate.TRAIN, gate.DEV)
        ]
    except epuf.EPUFNotStagedError:
        raise
    except Exception as error:
        return Read(False, f"{type(error).__name__}: {error}"[:160])
    finally:
        epuf.read_demographic, epuf.read_annual = readers

    ids = people["person_id"].to_numpy()
    keep = np.array([enters(int(person)) for person in ids], dtype=bool)
    row_ids = rows["person_id"].to_numpy()
    entering = ids[keep]
    row_keep = np.isin(row_ids, entering)
    order = np.argsort(entering, kind="stable")
    years = rows["year"].to_numpy()[row_keep]
    row_order = np.lexsort((years, row_ids[row_keep]))
    arrays = {
        "person_id": entering[order],
        "birth_year": people["birth_year"].to_numpy()[keep][order],
        "sex": people["sex"].to_numpy()[keep][order],
        "row_person_id": row_ids[row_keep][row_order],
        "row_year": years[row_order],
        "row_earnings": rows["earnings"].to_numpy()[row_keep][row_order],
    }
    joined = [
        np.concatenate([getattr(part, name) for part in parts])
        for name in MATRIX_FIELDS
    ]
    order = np.argsort(joined[0], kind="stable")
    order = order[
        np.array([in_h1_train(int(joined[0][i])) for i in order], dtype=bool)
    ]
    matrix = tuple(values[order] for values in joined)
    counts = {DEMOGRAPHIC: len(people), ANNUAL: len(rows)}
    return Read(True, "read", arrays, matrix, counts)


def read_with_the_script(
    donor, folder: Path, out_dir: Path, sha256: dict, rows: dict
) -> Read:
    shutil.rmtree(out_dir, ignore_errors=True)
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = donor.run(folder, out_dir, input_sha256=sha256, input_rows=rows)
    if code:
        return Read(False, err.getvalue().strip())
    versions = {}
    for name in (donor.EARLY_VERSION, donor.FULL_VERSION):
        content = (out_dir / name).read_bytes()
        digest = hashlib.sha256(content).hexdigest()
        versions[name] = donor.read_version(out_dir / name, digest)
    shutil.rmtree(out_dir)
    full = versions[donor.FULL_VERSION]
    matrix = None
    if (full.row_year > 1988).any():
        matrix = tuple(donor.career_matrix(full))
    return Read(True, "read", versions, matrix)


def differences(donor, theirs: Read, ours: Read) -> list[str]:
    """Each array that isn't the same, with its first differing places."""
    found = []

    def compare(what: str, left: np.ndarray, right: np.ndarray) -> None:
        if left.dtype != right.dtype or left.shape != right.shape:
            found.append(
                f"{what}: reader {left.dtype} {left.shape}, script "
                f"{right.dtype} {right.shape}; reader {left[:8].tolist()}, "
                f"script {right[:8].tolist()}"
            )
        elif left.tobytes() != right.tobytes():
            places = np.argwhere(left != right)[:5]
            found.extend(
                f"{what}{list(map(int, at))}: reader {left[tuple(at)]}, "
                f"script {right[tuple(at)]}"
                for at in places
            )

    early = theirs.arrays["row_year"] <= 1988
    for name in FIELDS:
        wanted = theirs.arrays[name]
        compare(name, wanted, getattr(ours.arrays[donor.FULL_VERSION], name))
        if name.startswith("row_"):
            wanted = wanted[early]
        compare(
            f"{name} through 1988",
            wanted,
            getattr(ours.arrays[donor.EARLY_VERSION], name),
        )
    if ours.matrix is not None:
        for name, left, right in zip(
            MATRIX_FIELDS, theirs.matrix, ours.matrix, strict=True
        ):
            compare(f"matrix {name}", left, right)
    return found


class Bench:
    """A scratch folder, and one copy of the script to compare."""

    def __init__(self, donor=None) -> None:
        self.donor = donor or load_donor()
        fast = Path("/dev/shm")
        self.folder = Path(
            tempfile.mkdtemp(
                prefix="reads-", dir=fast if fast.is_dir() else None
            )
        )
        (self.folder / "in").mkdir()
        # The files live for a moment only, so nothing has to reach the disk.
        os.fsync = lambda descriptor: None
        warnings.simplefilter("ignore")

    def close(self) -> None:
        shutil.rmtree(self.folder, ignore_errors=True)

    def judge(self, contents: dict[str, bytes]) -> tuple[str, str]:
        """The kind of agreement on two files, and what each side said."""
        sha256 = {}
        for name, content in contents.items():
            (self.folder / "in" / name).write_bytes(content)
            sha256[name] = hashlib.sha256(content).hexdigest()
        theirs = read_with_the_repository(self.folder / "in", sha256)
        ours = read_with_the_script(
            self.donor,
            self.folder / "in",
            self.folder / "out",
            sha256,
            theirs.rows or dict.fromkeys(contents, AnyCount()),
        )
        said = f"reader: {theirs.said} | script: {ours.said}"
        if "no rule names" in ours.said or (
            not ours.accepts and not ours.said.endswith((NO_ROW, ROWS_READ))
        ):
            return FAULT, said
        if not theirs.accepts:
            return (ALONE if ours.accepts else NEITHER), said
        if ours.accepts:
            found = differences(self.donor, theirs, ours)
            if not found:
                return SAME, said
            large = has_large_id(contents[DEMOGRAPHIC])
            return (DIFFER_LARGE_ID if large else DIFFER), "; ".join(found)
        if ours.said.endswith(NO_ROW):
            return EARLY, said
        # The specification names one late stop that the reader doesn't make:
        # a number too large for its column, on the line the script names, or
        # as an id that an annual row then doesn't find.
        large = has_large_id(contents[DEMOGRAPHIC])
        if where := re.search(r"\((\S+), line (\d+)\)", ours.said):
            line = contents[where[1]].split(b"\n")[int(where[2]) - 1]
            large = large or has_large_number(where[1], line)
        return (LATE_LARGE if large else LATE), said


# --------------------------------------------------------------------------
# Counting, and what is printed
# --------------------------------------------------------------------------
class Tally:
    """How often each kind came up, and the smallest examples of each."""

    KEEP = 40

    def __init__(self) -> None:
        self.counts: collections.Counter = collections.Counter()
        self.examples: dict[str, list] = {}

    def add(self, kind: str, size: int = 0, text: str = "", n: int = 1):
        self.counts[kind] += n
        if text:
            self._keep(kind, [(size, text)])

    def _keep(self, kind: str, some: list) -> None:
        known = set(self.examples.get(kind, []))
        self.examples[kind] = heapq.nsmallest(self.KEEP, known | set(some))

    def join(self, other: Tally) -> None:
        self.counts.update(other.counts)
        for kind, some in other.examples.items():
            self._keep(kind, some)

    def show(self, title: str) -> None:
        print(f"\n== {title}")
        for kind, count in sorted(self.counts.items()):
            print(f"{count:>12,}  {kind}")
        for kind, some in sorted(self.examples.items()):
            print(f"\n-- {kind}: the {len(some)} smallest")
            for _, text in some:
                print("  ", text)
        sys.stdout.flush()

    def findings(self) -> int:
        """How many differences no rule allows."""
        return sum(
            count
            for kind, count in self.counts.items()
            if any(finding in kind for finding in FINDINGS)
        )


def shown(contents: dict[str, bytes]) -> str:
    """Two small files as one line, with the usual header left out."""
    parts = []
    for name, content in contents.items():
        head = HEADERS[name] + b"\n"
        label = "D" if name == DEMOGRAPHIC else "A"
        if content.startswith(head):
            parts.append(f"{label} {content[len(head) :]!r}")
        else:
            parts.append(f"{label} with its header {content!r}")
    return " ".join(parts)


class Timed:
    """A task that does nothing once its time is over, but says so."""

    def __init__(self, task) -> None:
        self.task = task

    def __call__(self, argument: tuple) -> Tally:
        what, last = argument
        if time.time() < last:
            return self.task(what)
        tally = Tally()
        tally.add("(parts left out for lack of time)")
        return tally


def spread(
    task, arguments: list, workers: int, title: str, minutes: float
) -> Tally:
    """Run ``task`` on each argument in several processes, join the tallies.

    No part starts after ``minutes``.
    """
    started = time.time()
    total = Tally()
    arguments = [(argument, started + 60 * minutes) for argument in arguments]
    task = Timed(task)
    if workers < 2:
        for argument in arguments:
            total.join(task(argument))
    else:
        context = multiprocessing.get_context("spawn")
        with context.Pool(workers) as pool:
            for done, tally in enumerate(
                pool.imap_unordered(task, arguments), 1
            ):
                total.join(tally)
                if done % max(1, len(arguments) // 10) == 0:
                    seconds = time.time() - started
                    print(
                        f"{title}: {done} of {len(arguments)} parts, "
                        f"{seconds:,.0f} s, {total.findings()} findings"
                    )
                    sys.stdout.flush()
    print(f"{title}: {time.time() - started:,.1f} s")
    return total


def end(findings: int, controls: dict[str, bool]) -> int:
    """Print the verdict, and return the exit code."""
    print("\n== Controls: planted faults that must be caught")
    for what, caught in controls.items():
        print(f"{'caught' if caught else 'MISSED'}: {what}")
    print(f"\nfindings: {findings}")
    bad = findings > 0 or not all(controls.values())
    print("RESULT:", "LOOK AT THIS" if bad else "nothing to report")
    return int(bad)
