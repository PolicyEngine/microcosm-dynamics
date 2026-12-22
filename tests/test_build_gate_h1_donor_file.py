"""Tests of ``scripts/build_gate_h1_donor_file.py``, on invented files only.

Every person, year of birth, amount, cap and file here is made up by the test
that uses it, and lives in that test's temporary folder.
"""

from __future__ import annotations

import ast
import atexit
import builtins
import contextlib
import errno
import hashlib
import importlib.util
import io
import json
import math
import os
import random
import re
import runpy
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from collections.abc import Callable, Iterable, Iterator
from fractions import Fraction
from itertools import islice, product
from pathlib import Path
from types import ModuleType
from typing import NamedTuple
from unittest.mock import Mock

import numpy as np
import pandas as pd
import pytest
from hypothesis import Phase, given, settings
from hypothesis import strategies as st

from populace_dynamics.data import epuf
from populace_dynamics.harness import epuf_fill_gate as gate

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "build_gate_h1_donor_file.py"


def load_script(path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location("gate_h1_donor_file", path)
    module = importlib.util.module_from_spec(spec)
    with pytest.MonkeyPatch.context() as patch:
        # A cache file beside a copy in the invented repository would be a
        # change there, and every later run would refuse it.
        patch.setattr(sys, "dont_write_bytecode", True)
        spec.loader.exec_module(module)
    return module


donor = load_script(SCRIPT)

DEMOGRAPHIC = "EPUF2006_DEMOGRAPHIC.csv"
ANNUAL = "EPUF2006_ANNUAL.csv"
EARLY = "gate-h1-donor-file-through-1988.npz"
FULL = "gate-h1-donor-file-through-2006.npz"
RECORD = "gate-h1-donor-file-record.json"
HEADERS = (
    "ID,YOB,SEX,TOT_COV_EARN3750,QC3750,QC5152",
    "ID,YEAR_EARN,ANNUAL_EARNINGS,ANNUAL_QTRS",
)

NOT_OPENED = "No input file was opened."
NO_ROW = "No row was read."
ROWS_READ = "Rows had been read."
#: What the script says of a file that it refuses before it reads a row.
UNREADABLE = "holds a character the script doesn't read."
TOO_LONG = "has a field of more than 16 bytes."
LONG_LINE = "has a line of over 1,000 bytes before its rows."
ODD_LAYOUT = "has a quote or a line end in a place the script doesn't read."
#: What it says of three failures that can come at any time.
INTERRUPTED = "The run was interrupted."
NO_MEMORY = "The run ran out of memory."
NOT_WRITTEN = "The output could not be written."
#: What it says of any failure once the files begin to get their final names.
NAMES_BEGUN = (
    "The files had begun to get their final names, and they count only if the "
    "record is there and every hash in it matches."
)
KEPT = f"{NAMES_BEGUN} {ROWS_READ}\n"


# --------------------------------------------------------------------------
# The two splits and the arrays, worked out without the script
# --------------------------------------------------------------------------
H1_SALT = "populace_dynamics.history_attachment.split.v1|"
FILL_SALT = "populace_dynamics.epuf_fill.split.v1|"


def split(salt: str, person: int) -> int:
    """0, 1 or 2: a place below 0.6, from 0.6 to 0.8, and above."""
    digest = hashlib.sha256(f"{salt}{person}".encode()).hexdigest()
    place = Fraction(int(digest[:16], 16), 16**16)
    return (place >= Fraction(6, 10)) + (place >= Fraction(8, 10))


def should_enter(person: int) -> bool:
    return split(H1_SALT, person) == 0 and split(FILL_SALT, person) != 2


def assert_arrays(path: Path, expected: dict[str, np.ndarray]) -> None:
    with np.load(path, allow_pickle=False) as members:
        assert members.files == list(expected)
        for name, values in expected.items():
            assert members[name].dtype == values.dtype, name
            np.testing.assert_array_equal(members[name], values, name)


# --------------------------------------------------------------------------
# Invented files
# --------------------------------------------------------------------------
class Town(NamedTuple):
    """Invented rows, as text, and who should enter."""

    demographic: list[list[str]]
    annual: list[list[str]]
    entering: list[int]
    left_out: list[int]


class Inputs(NamedTuple):
    """A folder with the two files, and the pins that fit them."""

    folder: Path
    sha256: dict[str, str]
    rows: dict[str, int]


#: No invented person has a row for this year, until a test adds one.
SPARE_YEAR = 1970


def make_town(seed: int = 1) -> Town:
    """Three people in each of the nine pairs of H1 part and fill part.

    Ids have eight digits and amounts nine, and each is used once. In each
    pair the first person has sex 3, and the second has no annual row.
    """
    rng = random.Random(seed)
    pairs = {pair: [] for pair in product(range(3), range(3))}
    while any(len(people) < 3 for people in pairs.values()):
        person = rng.randrange(10_000_000, 100_000_000)
        people = pairs[split(H1_SALT, person), split(FILL_SALT, person)]
        if len(people) < 3 and person not in people:
            people.append(person)
    amounts = iter(rng.sample(range(100_000_000, 1_000_000_000), 400))
    others = [year for year in range(1951, 2007) if year != SPARE_YEAR]
    demographic, annual = [], []
    for people in pairs.values():
        for place, person in enumerate(people):
            birth_year = str(rng.randrange(1900, 1980))
            sex = str((3, 1, 2)[place])
            demographic.append([str(person), birth_year, sex, "39", "8", "4"])
            years = ([1951, 1988, 1989, 2006], [], rng.sample(others, 6))[
                place
            ]
            annual += [
                [str(person), str(year), str(next(amounts)), "4"]
                for year in years
            ]
    rng.shuffle(demographic)
    rng.shuffle(annual)
    everyone = [person for people in pairs.values() for person in people]
    return Town(
        demographic,
        annual,
        [person for person in everyone if should_enter(person)],
        [person for person in everyone if not should_enter(person)],
    )


def write_inputs(
    folder: Path,
    demographic: list[list[str]],
    annual: list[list[str]],
    *,
    headers: tuple[str, str] = HEADERS,
    line_end: str = "\n",
    spell: Callable[[str], str] = str,
) -> Inputs:
    """Write rows of text, with each name and each field put by ``spell``."""
    contents = {}
    for name, header, rows in zip(
        (DEMOGRAPHIC, ANNUAL), headers, (demographic, annual), strict=True
    ):
        lines = [header.split(","), *rows]
        contents[name] = "".join(
            ",".join(map(spell, line)) + line_end for line in lines
        ).encode()
    return write_contents(folder, contents, (len(demographic), len(annual)))


def write_contents(
    folder: Path, contents: dict[str, bytes], rows: tuple[int, int]
) -> Inputs:
    """Write the two files' bytes, and pin them."""
    folder.mkdir()
    for name, content in contents.items():
        (folder / name).write_bytes(content)
    return Inputs(
        folder,
        {
            name: hashlib.sha256(content).hexdigest()
            for name, content in contents.items()
        },
        dict(zip((DEMOGRAPHIC, ANNUAL), rows, strict=True)),
    )


def find_person(enters: bool, start: int) -> int:
    return next(
        person
        for person in range(start, start + 10_000)
        if should_enter(person) == enters
    )


#: Two people who are in no invented town, because a town's ids have eight
#: digits.
NEWCOMER = find_person(True, 700_000_000)
OUTSIDER = find_person(False, 800_000_000)


# --------------------------------------------------------------------------
# Spellings of one number, and what the repository's reader makes of them
# --------------------------------------------------------------------------
def quoted(text: str) -> str:
    return f'"{text}"'


#: Ways to spell a number that is given as plain digits, in so many bytes.
NUMBER_SPELLINGS: dict[str, Callable[[str, int], str]] = {
    "plain": lambda digits, width: digits,
    "leading zeros": lambda digits, width: digits.zfill(width),
    "point": lambda digits, width: f"{digits}.",
    "zero fraction": lambda digits, width: f"{digits}.".ljust(width, "0"),
    "zeros on both sides": lambda digits, width: f"{digits}.0".zfill(width),
    "zero as a fraction": lambda digits, width: (
        ".0" if digits == "0" else digits
    ),
}

#: What to put before a number in a field, and after it.
FIELD_SPELLINGS: dict[str, tuple[str, str]] = {
    "bare": ("", ""),
    "spaces": ("  ", " "),
    "tabs": ("\t", "\t"),
    "quotes": ('"', '"'),
    "blanks in quotes": ('" \t', '\t "'),
    "blanks after quotes": ('"', '" \t'),
}

Spelling = tuple[str, str]
SPELLINGS: list[Spelling] = list(product(NUMBER_SPELLINGS, FIELD_SPELLINGS))


def spelled(digits: str, spelling: Spelling) -> str:
    """The number in a field of at most 16 bytes. It has up to ten digits."""
    before, after = FIELD_SPELLINGS[spelling[1]]
    width = 16 - len(before + after)
    # What doesn't fit is a point or zeros after it.
    number = NUMBER_SPELLINGS[spelling[0]](digits, width)[:width]
    return before + number + after


def is_plain(field: str) -> bool:
    """What a reader of plain decimal digits would accept."""
    return field.isascii() and field.isdigit()


#: The spellings that such a reader refuses: all but three.
ODD_SPELLINGS = [
    spelling for spelling in SPELLINGS if not is_plain(spelled("7", spelling))
]


@contextlib.contextmanager
def repository_pins(inputs: Inputs) -> Iterator[None]:
    """The repository's reader takes these files for the pinned ones."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(epuf, "EPUF_SHA256", inputs.sha256)
        patch.setattr(epuf, "EPUF_PERSONS", inputs.rows[DEMOGRAPHIC])
        patch.setattr(epuf, "EPUF_ANNUAL_ROWS", inputs.rows[ANNUAL])
        yield


def repository_arrays(inputs: Inputs) -> dict[str, np.ndarray]:
    """What the repository's reader returns, cut to the people who enter."""
    with repository_pins(inputs):
        people = epuf.read_demographic(data_dir=inputs.folder)
        rows = epuf.read_annual(data_dir=inputs.folder)
    entering = list(filter(should_enter, people["person_id"]))
    people = people[people["person_id"].isin(entering)]
    people = people.sort_values("person_id")
    rows = rows[rows["person_id"].isin(entering)]
    rows = rows.sort_values(["person_id", "year"])
    return {
        "person_id": people["person_id"].to_numpy(),
        "birth_year": people["birth_year"].to_numpy(),
        "sex": people["sex"].to_numpy(),
        "row_person_id": rows["person_id"].to_numpy(),
        "row_year": rows["year"].to_numpy(),
        "row_earnings": rows["earnings"].to_numpy(),
    }


def assert_equals_the_repositorys(out_dir: Path, inputs: Inputs) -> None:
    arrays = repository_arrays(inputs)
    assert_arrays(out_dir / FULL, arrays)
    early = arrays["row_year"] <= 1988
    for name in ("row_person_id", "row_year", "row_earnings"):
        arrays[name] = arrays[name][early]
    assert_arrays(out_dir / EARLY, arrays)


# --------------------------------------------------------------------------
# Repositories, and running the script
# --------------------------------------------------------------------------
def make_repository(folder: Path) -> Path:
    """A clean repository that holds a copy of the script and one note.

    Every command names the new repository, so none can reach another one. Git
    does no upkeep there, which could change a file while a test runs.
    """
    copy = folder / "scripts" / SCRIPT.name
    copy.parent.mkdir(parents=True)
    shutil.copyfile(SCRIPT, copy)
    (folder / "note.txt").write_text("first\n")

    def git(*arguments: str) -> None:
        subprocess.run(
            ["git", *arguments],
            env=donor.GIT_ENVIRONMENT,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=True,
        )

    git("init", "--quiet", str(folder))
    here = (f"--git-dir={folder / '.git'}", f"--work-tree={folder}")
    git(*here, "add", "--all")
    git(
        *here,
        *("-c", "user.name=Test", "-c", "user.email=test@example.org"),
        *("-c", "gc.auto=0", "-c", "maintenance.auto=false"),
        *("-c", "commit.gpgsign=false", "commit", "--quiet", "-m", "first"),
    )
    return folder


@pytest.fixture(scope="module")
def repository(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return make_repository(tmp_path_factory.mktemp("repository") / "clean")


@pytest.fixture(scope="module", autouse=True)
def _same_on_every_machine(
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[None]:
    """Hide where the test folders lie, and how full the disk is.

    The temporary folders can lie inside a git work tree. The search for one
    stops at the folder that holds them all.
    """
    top = tmp_path_factory.getbasetemp().resolve()
    search = donor.folders_above
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            donor,
            "folders_above",
            lambda folder: [
                above for above in search(folder) if above.is_relative_to(top)
            ],
        )
        patch.setattr(donor, "free_bytes", lambda folder: 10**12)
        yield


class Outcome(NamedTuple):
    code: int
    out: str
    err: str


def failed(text: str) -> Outcome:
    """A failure, whose whole text is on each of the two streams, once."""
    return Outcome(1, text, text)


class Bench:
    """One test's folder: its inputs, its output folder and its runs."""

    def __init__(self, folder: Path, repository: Path, capfd) -> None:
        self.folder = folder
        self.repository = repository
        self.capfd = capfd
        self.out_dir = folder / "out"

    def write(self, town: Town, name: str = "inputs", **options) -> Inputs:
        return write_inputs(
            self.folder / name, town.demographic, town.annual, **options
        )

    def run(self, inputs: Inputs, out_dir: Path | None = None) -> Outcome:
        self.capfd.readouterr()
        code = donor.run(
            inputs.folder,
            out_dir or self.out_dir,
            input_sha256=inputs.sha256,
            input_rows=inputs.rows,
            repository=self.repository,
        )
        return Outcome(code, *self.capfd.readouterr())

    def files(self) -> dict[str, bytes]:
        """Each file in the test's folder, apart from the inputs."""
        return {
            str(path.relative_to(self.folder)): path.read_bytes()
            for path in self.folder.rglob("*")
            if path.is_file() and path.name not in (DEMOGRAPHIC, ANNUAL)
        }

    def assert_refused(self, outcome: Outcome, sentence: str) -> None:
        """A failure: its one sentence, no file, and nothing let slip."""
        assert outcome == failed(f"{sentence}\n")
        assert not os.path.lexists(self.out_dir)
        assert self.files() == {}
        printed = [outcome.out.encode(), outcome.err.encode()]
        assert traces(left_out_numbers(make_town()), printed) == set()


@pytest.fixture
def bench(tmp_path: Path, repository: Path, capfd) -> Bench:
    return Bench(tmp_path, repository, capfd)


# --------------------------------------------------------------------------
# Looking for a number in bytes
# --------------------------------------------------------------------------
def traces(numbers: Iterable[int], contents: Iterable[bytes]) -> set[int]:
    """The numbers that appear in any content, as text or as an int32."""
    everything = b"\0\0\0\0".join(contents)
    return {
        number
        for number in numbers
        if str(number).encode() in everything
        or number.to_bytes(4, "little") in everything
    }


def left_out_numbers(town: Town) -> set[int]:
    """The ids and the amounts of the people who don't enter."""
    left_out = set(town.left_out)
    amounts = {
        int(row[2])
        for row in town.annual
        if int(row[0]) in left_out and row[2].isdigit()
    }
    assert len(left_out) == 27 - 6 and len(amounts) == 7 * 10
    return left_out | amounts


def entering_amounts(town: Town, first_year: int, last_year: int) -> set[int]:
    return {
        int(row[2])
        for row in town.annual
        if int(row[0]) in set(town.entering)
        and first_year <= int(row[1]) <= last_year
    }


# --------------------------------------------------------------------------
# Constants
# --------------------------------------------------------------------------
def test_constants_equal_the_repositorys() -> None:
    assert (donor.DEMOGRAPHIC_FILE, donor.ANNUAL_FILE) == (
        epuf.DEMOGRAPHIC_FILE,
        epuf.ANNUAL_FILE,
    )
    assert dict(donor.INPUT_SHA256) == epuf.EPUF_SHA256
    assert dict(donor.INPUT_ROWS) == {
        epuf.DEMOGRAPHIC_FILE: epuf.EPUF_PERSONS,
        epuf.ANNUAL_FILE: epuf.EPUF_ANNUAL_ROWS,
    }
    assert {
        name: header.decode().split(",")
        for name, header in donor.HEADERS.items()
    } == {
        epuf.DEMOGRAPHIC_FILE: list(epuf._DEMOGRAPHIC_COLUMNS),
        epuf.ANNUAL_FILE: list(epuf._ANNUAL_COLUMNS),
    }
    assert (donor.FIRST_YEAR, donor.LAST_YEAR) == (
        epuf.EPUF_FIRST_YEAR,
        epuf.EPUF_LAST_YEAR,
    )
    assert (donor.FIRST_YEAR, donor.LAST_YEAR) == (
        gate.FIRST_YEAR,
        gate.LAST_YEAR,
    )
    assert donor.FILL_SALT == gate.SPLIT_SALT
    assert donor.FILL_DEV_BELOW == gate._DEV_BELOW


def test_h1_split_and_names() -> None:
    assert donor.H1_SALT == H1_SALT.encode()
    assert donor.H1_TRAIN_BELOW == 0.6
    assert donor.EARLY_LAST_YEAR == 1988
    assert (donor.EARLY_VERSION, donor.FULL_VERSION, donor.RECORD) == (
        EARLY,
        FULL,
        RECORD,
    )


@pytest.mark.parametrize(
    "h1_place, fill_place, enters",
    [
        (math.nextafter(0.6, 0), math.nextafter(0.8, 0), True),
        (0.6, 0.0, False),
        (0.0, 0.6, True),
        (0.0, 0.8, False),
    ],
)
def test_places_at_the_edges_of_the_splits(
    monkeypatch: pytest.MonkeyPatch,
    h1_place: float,
    fill_place: float,
    enters: bool,
) -> None:
    places = {H1_SALT.encode(): h1_place, FILL_SALT.encode(): fill_place}
    monkeypatch.setattr(donor, "position", lambda salt, _: places[salt])
    assert donor.enters(7) is enters


def test_script_uses_the_standard_library_and_numpy_only() -> None:
    imported = set()
    for node in ast.walk(ast.parse(SCRIPT.read_text(encoding="utf-8"))):
        # It reads no environment variable.
        assert getattr(node, "attr", None) not in ("environ", "getenv")
        if isinstance(node, ast.Import):
            imported |= {name.name.split(".")[0] for name in node.names}
        elif isinstance(node, ast.ImportFrom):
            assert node.level == 0
            imported.add(node.module.split(".")[0])
    assert imported - set(sys.stdlib_module_names) == {"numpy"}


# --------------------------------------------------------------------------
# Who enters, and what is written
# --------------------------------------------------------------------------
def test_only_the_two_right_pairs_enter(bench: Bench) -> None:
    town = make_town()
    pairs = {
        person: (split(H1_SALT, person), split(FILL_SALT, person))
        for person in town.entering + town.left_out
    }
    assert set(pairs.values()) == set(product(range(3), range(3)))
    assert [part for _, part in pairs.values()] == list(gate.split_part(pairs))
    inputs = bench.write(town)
    assert bench.run(inputs).code == 0
    assert_equals_the_repositorys(bench.out_dir, inputs)
    version = donor.read_version(bench.out_dir / FULL, sha256_of(bench, FULL))
    assert set(version.person_id.tolist()) == {
        person for person, pair in pairs.items() if pair in ((0, 0), (0, 1))
    }
    # People with sex 3 are kept, and so are people with no annual row.
    assert (version.sex == 3).sum() == 2
    assert len(set(version.person_id) - set(version.row_person_id)) == 2


def sha256_of(bench: Bench, name: str) -> str:
    return hashlib.sha256((bench.out_dir / name).read_bytes()).hexdigest()


def test_the_two_versions_the_record_and_what_is_printed(bench: Bench) -> None:
    inputs = bench.write(make_town())
    outcome = bench.run(inputs)
    assert sorted(path.name for path in bench.out_dir.iterdir()) == sorted(
        [EARLY, FULL, RECORD]
    )
    early = donor.read_version(bench.out_dir / EARLY, sha256_of(bench, EARLY))
    full = donor.read_version(bench.out_dir / FULL, sha256_of(bench, FULL))
    for name in ("person_id", "birth_year", "sex"):
        np.testing.assert_array_equal(
            getattr(early, name), getattr(full, name)
        )
    assert {1988, 1989} <= set(full.row_year.tolist())
    keep = full.row_year <= 1988
    for name in ("row_person_id", "row_year", "row_earnings"):
        np.testing.assert_array_equal(
            getattr(early, name), getattr(full, name)[keep]
        )
    for name in (EARLY, FULL):
        with zipfile.ZipFile(bench.out_dir / name) as members:
            dates = {member.date_time for member in members.infolist()}
        assert dates == {(1980, 1, 1, 0, 0, 0)}
    counts = {EARLY: (6, int(keep.sum())), FULL: (6, len(keep))}
    assert outcome == Outcome(
        0,
        "".join(
            f"{name}: {people} people, {rows} earnings rows, "
            f"SHA-256 {sha256_of(bench, name)}\n"
            for name, (people, rows) in counts.items()
        ),
        "",
    )
    head = (bench.repository / ".git" / "HEAD").read_text().split()[1]
    commit = (bench.repository / ".git" / head).read_text().strip()
    assert len(commit) == 40
    assert json.loads((bench.out_dir / RECORD).read_text()) == {
        "versions": {
            name: {
                "sha256": sha256_of(bench, name),
                "people": people,
                "earnings_rows": rows,
            }
            for name, (people, rows) in counts.items()
        },
        "input_sha256": inputs.sha256,
        "commit": commit,
    }


@pytest.mark.parametrize("spell", [str, quoted])
def test_nothing_left_out_is_converted(
    bench: Bench, spell: Callable[[str], str]
) -> None:
    town = make_town()
    plain = bench.write(town, "plain", spell=spell)
    left_out = {str(person) for person in town.left_out}
    demographic = [
        [
            row[0],
            *(
                (JUNK[place % len(JUNK)], JUNK[(place + 1) % len(JUNK)])
                if row[0] in left_out
                else row[1:3]
            ),
            *(JUNK[(place + step) % len(JUNK)] for step in range(3)),
        ]
        for place, row in enumerate(town.demographic)
    ]
    annual = [
        [
            *row[:2],
            JUNK[place % len(JUNK)] if row[0] in left_out else row[2],
            JUNK[(place + 1) % len(JUNK)],
        ]
        for place, row in enumerate(town.annual)
    ]
    spoiled = write_inputs(
        bench.folder / "spoiled", demographic, annual, spell=spell
    )
    assert bench.run(plain, bench.folder / "plain out").code == 0
    assert_equals_the_repositorys(bench.folder / "plain out", plain)
    assert bench.run(spoiled, bench.folder / "spoiled out").code == 0
    for name in (EARLY, FULL):
        assert (bench.folder / "plain out" / name).read_bytes() == (
            bench.folder / "spoiled out" / name
        ).read_bytes()


# --------------------------------------------------------------------------
# Nothing left out escapes
# --------------------------------------------------------------------------
class Spy:
    """A file handle that notes what is written through it."""

    def __init__(self, handle, notes: list[bytes]) -> None:
        self.handle = handle
        self.notes = notes

    def __enter__(self) -> Spy:
        return self

    def __exit__(self, *error) -> None:
        self.handle.close()

    def write(self, content) -> int:
        self.notes.append(bytes(content))
        return self.handle.write(content)

    def __getattr__(self, name: str):
        return getattr(self.handle, name)


@pytest.mark.parametrize("spell", [str, quoted])
def test_nothing_left_out_escapes_a_good_run(
    bench: Bench, monkeypatch: pytest.MonkeyPatch, spell: Callable[[str], str]
) -> None:
    town = make_town()
    inputs = bench.write(town, spell=spell)
    written: dict[str, list[bytes]] = {}

    def spy(path, mode, times):
        if mode != "rb":
            notes = written.setdefault(Path(path).name, [])
            return lambda handle: Spy(handle, notes)

    patch_open(monkeypatch, spy)
    outcome = bench.run(inputs)
    assert outcome.code == 0
    printed = [outcome.out.encode(), outcome.err.encode()]
    files = bench.files()
    assert len(files) == 3 and len(written) == 3
    everything = [
        *printed,
        *files.values(),
        *(content for notes in written.values() for content in notes),
    ]
    assert traces(left_out_numbers(town), everything) == set()

    # The first version holds no row after 1988, under either of its names.
    late = entering_amounts(town, 1989, 2006)
    early_bytes = [
        files[f"out/{EARLY}"],
        *(
            content
            for name, notes in written.items()
            if name.startswith(EARLY)
            for content in notes
        ),
    ]
    assert len(late) >= 4 and len(early_bytes) >= 2
    assert traces(late, early_bytes) == set()

    # The same search finds what is there.
    full_bytes = [files[f"out/{FULL}"]]
    assert traces(late, full_bytes) == late
    assert traces(town.entering, full_bytes) == set(town.entering)
    early = entering_amounts(town, 1951, 1988)
    assert traces(early, early_bytes[:1]) == early
    some = town.left_out[0]
    assert traces([some], [b"id %d" % some]) == {some}


# --------------------------------------------------------------------------
# Refused rows
# --------------------------------------------------------------------------
def newcomer(**changed: str) -> list[str]:
    """A demographic row of a person who enters, with some fields changed."""
    row = {
        "person": str(NEWCOMER),
        "birth_year": "1950",
        "sex": "1",
        "earnings": "39",
        "qc_early": "8",
        "qc_late": "4",
    }
    return list((row | changed).values())


#: Texts that no field the script converts may hold, by what it says of them.
#: It has read rows by the time it finds one of the first kind.
BAD_TEXTS = {
    "is not a plain decimal integer": {
        "an empty field": "",
        "spaces only": " \t ",
        "empty quotes": '""',
        "spaces in quotes": '"  "',
        "a fraction": "1951.5",
        "a fraction in quotes": '"0.5"',
        "a small fraction": ".000000000000001",
        "a fraction close to one": ".999999999999999",
        "a space inside": "19 51",
        "a space after the point": "1951. 0",
        "two points": "19.5.1",
        "a point alone": ".",
    },
    ODD_LAYOUT: {
        "a quote on the left": '"1951',
        "a quote on the right": '1951"',
        "a quote alone": '"',
        "two pairs of quotes": '""1951""',
        "three pairs of quotes": '"""1951"""',
        "text after a closing quote": '"19"51',
        "a quote inside": '19"51',
    },
    UNREADABLE: {
        "a plus sign": "+17",
        "an exponent": "1e3",
        "a capital exponent": "1.9E3",
        "a tiny exponent": "1e-400",
        "a minus sign": "-1951",
        "minus zero": "-0",
        "single quotes": "'1951'",
        "an underscore": "1_951",
        "a hexadecimal number": "0x10",
        "a letter alone": "M",
        "infinity": "inf",
        "not a number": "nan",
        "full-width digits": "\uff11\uff19\uff15\uff11",
        "a no-break space": "\u00a01951",
        "a vertical tab": "\v1951",
        "a form feed": "1951\f",
        "a zero byte": "1951\0",
        "an end-of-file byte": "\x1a1951",
    },
    TOO_LONG: {
        "a year that pandas misreads": "000000000000001989.0",
        "an amount that pandas misreads": "000000000000000017.0",
        "a longer fraction close to one": "00.99999999999999999",
        "a fraction that pandas takes for zero": "0.00000000000000005",
        "17 bytes with blanks": "1951".center(17),
        "17 bytes with quotes": '"000000000001951"',
        "5,000 nines": "9" * 5000,
    },
}
BAD_TEXT_CASES = [
    pytest.param(rule, text, id=case)
    for rule, texts in BAD_TEXTS.items()
    for case, text in texts.items()
]
#: What left-out people's fields hold: nothing that converts.
JUNK = ("", "1.5", ".", "1 5", ".0000000000001")
TOO_LARGE_ID = find_person(True, 2**31)


def annual_row(
    person: object, year: str = "1970", amount: str = "500000000"
) -> list[str]:
    return [str(person), year, amount, "4"]


#: Each field the script converts: its file, its place there and its name in a
#: sentence.
CONVERTED_FIELDS = {
    "demographic id": (DEMOGRAPHIC, 0, "An id"),
    "birth year": (DEMOGRAPHIC, 1, "A birth year"),
    "sex": (DEMOGRAPHIC, 2, "A sex"),
    "annual id": (ANNUAL, 0, "An id"),
    "year": (ANNUAL, 1, "A year"),
    "left-out person's year": (ANNUAL, 1, "A year"),
    "earnings": (ANNUAL, 2, "An earnings amount"),
}


def patch_open(
    patch: pytest.MonkeyPatch, change: Callable[[str, str, int], object]
) -> list[str]:
    """Let ``change`` see each file that the script opens, before it does.

    It gets the file's path, the mode and how often the file was opened, this
    time included. It can fail, or return what wraps the file's handle.
    Returns the names of the opened files, a list that grows.
    """
    opened = []

    def changed_open(path, mode):
        opened.append(Path(path).name)
        wrap = change(path, mode, opened.count(opened[-1]))
        handle = open(path, mode)
        return wrap(handle) if wrap else handle

    patch.setattr(donor, "open", changed_open, raising=False)
    return opened


def run_and_count_openings(
    bench: Bench, monkeypatch: pytest.MonkeyPatch, inputs: Inputs
) -> tuple[Outcome, list[str]]:
    """Run the script, and list the input files that it opened, in order."""
    with monkeypatch.context() as patch:
        opened = patch_open(patch, lambda path, mode, times: None)
        outcome = bench.run(inputs)
    return outcome, [name for name in opened if name in inputs.rows]


def with_row(town: Town, name: str, row: list[str]) -> tuple[Town, int]:
    """Put a row among a file's others, and say on which line it stands."""
    member = "demographic" if name == DEMOGRAPHIC else "annual"
    rows = list(getattr(town, member))
    place = len(rows) if name == DEMOGRAPHIC else 50
    rows.insert(place, row)
    return town._replace(**{member: rows}), place + 2


@pytest.mark.parametrize("field", CONVERTED_FIELDS)
@pytest.mark.parametrize("rule, text", BAD_TEXT_CASES)
def test_field_that_holds_no_whole_number(
    bench: Bench,
    monkeypatch: pytest.MonkeyPatch,
    field: str,
    rule: str,
    text: str,
) -> None:
    town = make_town()
    name, place, what = CONVERTED_FIELDS[field]
    people = town.left_out if field.startswith("left-out") else town.entering
    row = newcomer() if name == DEMOGRAPHIC else annual_row(people[0])
    row[place] = text
    changed, line = with_row(town, name, row)
    inputs = bench.write(changed)
    outcome, opened = run_and_count_openings(bench, monkeypatch, inputs)
    late = rule not in (ODD_LAYOUT, UNREADABLE, TOO_LONG)
    if late:
        # The repository's reader stops on the same file.
        with pytest.raises(ValueError):
            repository_arrays(inputs)
        sentence = f"{what} {rule} ({name}, line {line}). {ROWS_READ}"
    else:
        sentence = f"{name} {rule} {NO_ROW}"
    bench.assert_refused(outcome, sentence)
    openings = [DEMOGRAPHIC, ANNUAL] * (1 + late)
    assert opened == openings[: len(openings) - (name == DEMOGRAPHIC)]


@pytest.mark.parametrize("rule, text", BAD_TEXT_CASES)
def test_the_field_reader_refuses_by_itself(rule: str, text: str) -> None:
    with pytest.raises(donor.Refusal) as refused:
        donor.whole_number(text.encode(), "A field", "a file", 7)
    assert str(refused.value) == (
        "A field is not a plain decimal integer (a file, line 7)."
    )
    assert refused.value.__cause__ is None
    assert refused.value.__context__ is None


#: Rows of a whole number too much, or of a wrong person or year.
BAD_ROWS: list[tuple[str, Callable[[Town], list[str]], str]] = [
    *(
        (DEMOGRAPHIC, lambda town, row=row: row, rule)
        for row, rule in (
            (newcomer()[:5], "A row has a wrong number of fields"),
            ([*newcomer(), "4"], "A row has a wrong number of fields"),
            (['""'], "A row has a wrong number of fields"),
            ([""] * 6, "An id is not a plain decimal integer"),
            (newcomer(person=str(TOO_LARGE_ID)), "An id is too large"),
            (newcomer(birth_year="32768"), "A birth year is too large"),
            (newcomer(birth_year="9" * 16), "A birth year is too large"),
            (newcomer(sex="128"), "A sex is too large"),
            (newcomer(sex="256"), "A sex is too large"),
            (newcomer(sex='"128.0"'), "A sex is too large"),
            (newcomer(sex="9" * 16), "A sex is too large"),
        )
    ),
    *(
        (
            DEMOGRAPHIC,
            lambda town, who=who, spelling=spelling: newcomer(
                person=spelling % getattr(town, who)[0]
            ),
            "A person appears twice",
        )
        for who in ("entering", "left_out")
        for spelling in ("%d", '" 0%d.0"')
    ),
    *(
        (ANNUAL, lambda town, row=row: row, rule)
        for row, rule in (
            (annual_row(NEWCOMER)[:2], "A row has a wrong number of fields"),
            ([*annual_row(1), ""], "A row has a wrong number of fields"),
            (['""'], "A row has a wrong number of fields"),
            ([""] * 4, "An id is not a plain decimal integer"),
            (annual_row(NEWCOMER), "A person is not in the demographic file"),
            (annual_row(OUTSIDER), "A person is not in the demographic file"),
        )
    ),
    *(
        (
            ANNUAL,
            # Some versions of pandas read the id of a person who is there.
            lambda town, who=who: annual_row(2**32 + getattr(town, who)[0]),
            "A person is not in the demographic file",
        )
        for who in ("entering", "left_out")
    ),
    *(
        (
            ANNUAL,
            lambda town, year=year, who=who: annual_row(
                getattr(town, who)[0], year
            ),
            "A year is outside 1951 to 2006",
        )
        for year in ("1950", "2007", "0", "9" * 16)
        for who in ("entering", "left_out")
    ),
    *(
        (
            ANNUAL,
            lambda town, amount=amount: annual_row(
                town.entering[0], amount=amount
            ),
            "An earnings amount is too large",
        )
        for amount in ("2147483648", '"2147483648.0"', "9" * 16)
    ),
]


@pytest.mark.parametrize("name, bad_row, rule", BAD_ROWS)
def test_bad_row(
    bench: Bench, name: str, bad_row: Callable[[Town], list[str]], rule: str
) -> None:
    town = make_town()
    changed, line = with_row(town, name, bad_row(town))
    bench.assert_refused(
        bench.run(bench.write(changed)),
        f"{rule} ({name}, line {line}). {ROWS_READ}",
    )


def test_bad_first_row(bench: Bench) -> None:
    """The run had it in hand, so it says that rows had been read."""
    town = make_town()
    town.demographic[0][0] = "1.5"
    bench.assert_refused(
        bench.run(bench.write(town)),
        f"An id is not a plain decimal integer ({DEMOGRAPHIC}, line 2). "
        f"{ROWS_READ}",
    )


def test_too_large_an_id_of_a_person_who_is_left_out(bench: Bench) -> None:
    """It stops nothing, and changes neither archive."""
    town = make_town()
    person = str(find_person(False, 2**31))
    changed = town._replace(
        demographic=[newcomer(person=person), *town.demographic],
        annual=[annual_row(person), *town.annual],
    )
    archives = []
    for case, name in ((town, "plain"), (changed, "changed")):
        out_dir = bench.folder / f"{name} out"
        assert bench.run(bench.write(case, name), out_dir).code == 0
        archives.append(
            [(out_dir / version).read_bytes() for version in (EARLY, FULL)]
        )
    assert archives[0] == archives[1]


@pytest.mark.parametrize(
    "person, row",
    [
        ({"birth_year": "32767"}, ["1970", "2147483647", "."]),
        ({"birth_year": "0"}, ["1970", "1", "4"]),
        ({}, ["1970", "0", "4"]),
        ({}, ["1970", "500000000"]),
        *(({"sex": sex}, ["1970", "1", "4"]) for sex in ("0", "9", "127")),
    ],
)
def test_limits_themselves_are_accepted(
    bench: Bench, person: dict[str, str], row: list[str]
) -> None:
    """The largest and the smallest numbers, and a row of three fields."""
    town = make_town()
    changed = town._replace(
        demographic=[*town.demographic, newcomer(**person)],
        annual=[*town.annual, [str(NEWCOMER), *row]],
    )
    inputs = bench.write(changed)
    assert bench.run(inputs).code == 0
    version = donor.read_version(bench.out_dir / FULL, sha256_of(bench, FULL))
    assert NEWCOMER in version.person_id
    assert NEWCOMER in version.row_person_id
    assert_equals_the_repositorys(bench.out_dir, inputs)


def test_two_rows_for_one_year(bench: Bench) -> None:
    town = make_town()
    row = next(row for row in town.annual if int(row[0]) == town.entering[0])
    again = [*row[:2], "500000000", "4"]
    inputs = bench.write(town._replace(annual=[*town.annual, again]))
    bench.assert_refused(
        bench.run(inputs),
        f"{ANNUAL} has two rows for one person and year. {ROWS_READ}",
    )


@pytest.mark.parametrize(
    "place, header",
    [
        (0, "ID,YOB,SEX,TOT_COV_EARN3750,QC3750"),
        (0, "ID,SEX,YOB,TOT_COV_EARN3750,QC3750,QC5152"),
        (0, HEADERS[0] + ","),
        (0, "\ufeff\ufeff" + HEADERS[0]),
        (0, "\n\ufeff" + HEADERS[0]),
        (0, HEADERS[0].replace("ID", "'ID'")),
        (0, HEADERS[0].replace("ID", '""ID""')),
        (0, HEADERS[0].replace("ID", '"ID')),
        (0, HEADERS[0].lower()),
        (1, "ID,YEAR,ANNUAL_EARNINGS,ANNUAL_QTRS"),
        (1, ""),
        (1, '""'),
        # pandas takes a blank for a part of the name.
        (0, HEADERS[0] + "\t"),
        (0, HEADERS[0].replace(",TOT", ", TOT")),
        (0, HEADERS[0].replace("SEX", '" SEX"')),
        (1, " " + HEADERS[1]),
        (1, HEADERS[1].replace("ANNUAL_QTRS", '"ANNUAL_QTRS" ')),
        (1, HEADERS[1] + "\r1,1970,5,4"),
    ],
)
def test_wrong_header(bench: Bench, place: int, header: str) -> None:
    """Either file's header is refused before a row of either is read."""
    town = make_town()
    headers = list(HEADERS)
    headers[place] = header
    inputs = bench.write(town, headers=tuple(headers))
    name = (DEMOGRAPHIC, ANNUAL)[place]
    bench.assert_refused(
        bench.run(inputs), f"{name} has a wrong header. {NO_ROW}"
    )


@pytest.mark.parametrize("name", [DEMOGRAPHIC, ANNUAL])
@pytest.mark.parametrize(
    "before, rule",
    [
        (b"\r \n", ODD_LAYOUT),
        (b"\n \r\t\r\n", ODD_LAYOUT),
        (b"\xef\xbb\xbf\r\r \n", ODD_LAYOUT),
        # With its line end, the first of these lines has 1,001 bytes.
        (b" " * 1_000 + b"\n", LONG_LINE),
        (b"\n" + b"x" * 1_000 + b"\n", LONG_LINE),
    ],
)
def test_lines_before_the_header_that_are_refused(
    bench: Bench, name: str, before: bytes, rule: str
) -> None:
    inputs = write_one_changed(bench, name, lambda content: before + content)
    bench.assert_refused(bench.run(inputs), f"{name} {rule} {NO_ROW}")


# --------------------------------------------------------------------------
# Headers, blank lines and byte-order marks that are accepted
# --------------------------------------------------------------------------
def town_contents(town: Town) -> dict[str, bytes]:
    """The two files of a town as bytes, with plain fields."""
    return {
        name: "".join(
            f"{line}\n" for line in (header, *(",".join(row) for row in rows))
        ).encode()
        for name, header, rows in zip(
            (DEMOGRAPHIC, ANNUAL),
            HEADERS,
            (town.demographic, town.annual),
            strict=True,
        )
    }


def write_one_changed(
    bench: Bench, name: str, change: Callable[[bytes], bytes]
) -> Inputs:
    """Write a town's files, the bytes of one of them changed."""
    contents = town_contents(make_town())
    contents[name] = change(contents[name])
    return write_contents(bench.folder / "inputs", contents, (27, 90))


LAYOUTS: dict[str, Callable[[bytes], bytes]] = {
    "byte-order mark": lambda content: b"\xef\xbb\xbf" + content,
    "byte-order mark, then a blank line": lambda content: (
        b"\xef\xbb\xbf\n" + content
    ),
    "byte-order mark, then a quote": lambda content: (
        b"\xef\xbb\xbf" + content.replace(b"ID", b'"ID"', 1)
    ),
    "header names in quotes": lambda content: re.sub(
        rb"\w*[A-Z]\w*", rb'"\g<0>"', content
    ),
    "a line of 1,000 bytes before the header": lambda content: (
        b" " * 999 + b"\n" + content
    ),
    "two-byte line ends": lambda content: content.replace(b"\n", b"\r\n"),
    "line ends of three bytes": lambda content: content.replace(
        b"\n", b"\r\r\n"
    ),
    "no last line end": lambda content: content[:-1],
    "blank lines before the header": lambda content: (
        b"\n\r\n \t\n\t\r\n" + content
    ),
    "blank lines after the header": lambda content: content.replace(
        b"\n", b"\n\n", 1
    ),
    "blank lines everywhere": lambda content: content.replace(
        b"\n", b"\n\n \t \n\r\n\t\r\n"
    ),
    "a last line of spaces": lambda content: content + b"   ",
}


@pytest.mark.parametrize("layout", LAYOUTS)
def test_layout_that_the_repositorys_reader_accepts(
    bench: Bench, layout: str
) -> None:
    contents = town_contents(make_town())
    contents = {name: LAYOUTS[layout](contents[name]) for name in contents}
    inputs = write_contents(bench.folder / "inputs", contents, (27, 90))
    assert bench.run(inputs).code == 0
    assert_equals_the_repositorys(bench.out_dir, inputs)


@pytest.mark.parametrize("name", [DEMOGRAPHIC, ANNUAL])
def test_line_numbers_count_blank_lines(bench: Bench, name: str) -> None:
    """The bad row is the last, after three blank lines for each line end."""
    inputs = write_one_changed(
        bench,
        name,
        lambda content: b"\xef\xbb\xbf \n%b15,1970\n"
        % content.replace(b"\n", b"\n\n\t\r\n \n"),
    )
    line = 1 + 4 * (inputs.rows[name] + 1) + 1
    bench.assert_refused(
        bench.run(inputs),
        f"A row has a wrong number of fields ({name}, line {line}). "
        f"{ROWS_READ}",
    )


@pytest.mark.parametrize("name", [DEMOGRAPHIC, ANNUAL])
def test_file_without_a_line_end(
    bench: Bench, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """No read of it takes more than a block."""
    inputs = write_one_changed(
        bench, name, lambda content: content.split(b"\n")[0] + b"," * 2 * BLOCK
    )
    sizes = []

    class Measured(Spy):
        """A file handle that notes how much each read returns."""

        def read(self, size: int) -> bytes:
            sizes.append(len(content := self.handle.read(size)))
            return content

        def readline(self, *limit: int) -> bytes:
            sizes.append(len(content := self.handle.readline(*limit)))
            return content

    patch_open(monkeypatch, lambda *how: lambda handle: Measured(handle, []))
    bench.assert_refused(bench.run(inputs), f"{name} {LONG_LINE} {NO_ROW}")
    assert max(sizes) == BLOCK


# --------------------------------------------------------------------------
# Characters that no row may hold
# --------------------------------------------------------------------------
#: How many bytes the first pass takes at a time, after the header line.
BLOCK = donor.BLOCK_BYTES


def refusal(path: Path, content: bytes) -> str:
    """What the first pass says of a file, after its name, if it refuses it."""
    path.write_bytes(content)
    try:
        donor.check_pinned_file(path, hashlib.sha256(content).hexdigest())
    except donor.Refusal as refused:
        return str(refused).removeprefix(f"{path.name} ")
    return ""


@pytest.mark.parametrize("name", [DEMOGRAPHIC, ANNUAL])
def test_forbidden_character_anywhere(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """At every place after the header line, in blocks of any size."""
    content = town_contents(make_town())[name][:200]
    path = tmp_path / name
    for block, place in product((1, 7, 64), range(content.index(b"\n"), 200)):
        monkeypatch.setattr(donor, "BLOCK_BYTES", block)
        changed = content[: place + 1] + b"x" + content[place + 1 :]
        assert refusal(path, changed) == UNREADABLE


def test_every_byte_is_either_read_or_refused(tmp_path: Path) -> None:
    # Twice, because one quote alone has its own refusal.
    said = {
        value: refusal(
            tmp_path / ANNUAL,
            HEADERS[1].encode()
            + b"\n1,1970,5,4\n1,1970,"
            + bytes([value] * 2),
        )
        for value in range(256)
    }
    assert set(said.values()) == {"", UNREADABLE}
    read = {value for value, sentence in said.items() if not sentence}
    assert read == set(b'0123456789,". \t\r\n')


# --------------------------------------------------------------------------
# Fields of more bytes than a row may hold
# --------------------------------------------------------------------------
#: Ways to make a field longer, up to a given number of bytes.
FILLINGS: dict[str, Callable[[str, int], str]] = {
    "zeros": str.zfill,
    "quotes": lambda field, size: quoted(field.zfill(size - 2)),
    "blanks": str.center,
}


@pytest.mark.parametrize("last", [False, True])
@pytest.mark.parametrize("filling", FILLINGS)
@pytest.mark.parametrize(
    "name, column",
    [
        *((DEMOGRAPHIC, column) for column in range(6)),
        *((ANNUAL, column) for column in range(4)),
    ],
)
def test_the_longest_field_and_one_byte_more(
    bench: Bench,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    column: int,
    filling: str,
    last: bool,
) -> None:
    """In the first row, or in the last of a file without a last line end."""
    for size in (16, 17):
        town = make_town()
        row = (town.demographic, town.annual)[name == ANNUAL][-last]
        row[column] = FILLINGS[filling](row[column], size)
        assert len(row[column]) == size
        contents = town_contents(town)
        if last:
            contents[name] = contents[name].removesuffix(b"\n")
        inputs = write_contents(bench.folder / str(size), contents, (27, 90))
        if size == 16:
            assert bench.run(inputs).code == 0
            assert_equals_the_repositorys(bench.out_dir, inputs)
            shutil.rmtree(bench.out_dir)
            shutil.rmtree(inputs.folder)
    outcome, opened = run_and_count_openings(bench, monkeypatch, inputs)
    bench.assert_refused(outcome, f"{name} {TOO_LONG} {NO_ROW}")
    assert opened == [DEMOGRAPHIC, ANNUAL][: 1 + (name == ANNUAL)]


@pytest.mark.parametrize("block", [1, 2, 5, 16, 17, 18, 40])
def test_a_long_field_across_the_edge_of_a_block(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, block: int
) -> None:
    """At every offset, in a row and at the end, and on a line of blanks."""
    monkeypatch.setattr(donor, "BLOCK_BYTES", block)
    start = HEADERS[1].encode() + b"\n"
    for offset, (before, filling, after) in product(
        range(block),
        [
            (b"1,1970,", b"0", b",4\n1,1971,5,4\n"),
            (b"1,1970,", b"0", b"\r\n"),
            (b"1,1970,5,", b"0", b""),
            (b"", b" ", b"\n1,1970,5,4\n"),
            (b"1,1970,5,4\n", b"\t", b""),
        ],
    ):
        for size, sentence in ((16, ""), (17, TOO_LONG)):
            content = b"\n" * offset + before + filling * size + after
            assert refusal(tmp_path / ANNUAL, start + content) == sentence


def test_a_long_field_across_the_edge_of_two_whole_blocks(
    tmp_path: Path,
) -> None:
    """The first block ends eight bytes into the field. The second is full."""
    before = b"1,1970,".rjust(BLOCK - 8, b"\n")
    for size, sentence in ((16, ""), (17, TOO_LONG)):
        rows = before + b"0" * size + b",4\n" + b"\n" * BLOCK
        content = HEADERS[1].encode() + b"\n" + rows
        assert refusal(tmp_path / ANNUAL, content) == sentence


@pytest.mark.parametrize(
    "fault, sentence",
    [
        (b"", ""),
        (b"x", UNREADABLE),
        (b"0" * 17, TOO_LONG),
        (b'"', ODD_LAYOUT),
    ],
)
def test_a_fault_near_the_end_of_a_whole_block(
    tmp_path: Path, fault: bytes, sentence: str
) -> None:
    row = b"1,1970,5,4\n"
    many = row * (BLOCK // len(row) - 10)
    rows = many + b"1,1970,5," + fault + b"\n" + row * 20
    assert BLOCK - 200 < len(many) < BLOCK < len(rows)
    content = HEADERS[1].encode() + b"\n" + rows
    assert refusal(tmp_path / ANNUAL, content) == sentence


# --------------------------------------------------------------------------
# Quotes and line ends in places that no row may have them
# --------------------------------------------------------------------------
#: Changes to a file's rows that the repository's reader accepts and the
#: script refuses. Each takes the bytes after the header line.
ODD_LAYOUTS: dict[str, Callable[[bytes], bytes]] = {
    "a carriage return ends one row": lambda rows: rows.replace(
        b"\n", b"\r", 1
    ),
    "a carriage return ends every row": lambda rows: rows.replace(
        b"\n", b"\r"
    ),
    "a line feed, then a carriage return": lambda rows: rows.replace(
        b"\n", b"\n\r"
    ),
    "a blank line ends in a carriage return": lambda rows: b"\r" + rows,
    "blanks end in a carriage return": lambda rows: rows.replace(
        b"\n", b"\n \r", 1
    ),
    "a carriage return, then blanks": lambda rows: rows.replace(
        b"\n", b"\r \n", 1
    ),
    "a line feed in quotes": lambda rows: in_quotes(rows, b"%b\n"),
    "a carriage return in quotes": lambda rows: in_quotes(rows, b"%b\r"),
    "both in quotes": lambda rows: in_quotes(rows, b"\r\n%b"),
    "text after a closing quote": lambda rows: in_quotes(rows, b'%b"0'),
}


def in_quotes(rows: bytes, inside: bytes) -> bytes:
    """The rows with their second field quoted, in a row and in the last."""
    lines = rows.splitlines(keepends=True)
    for place in (3, -1):
        first, second, rest = lines[place].split(b",", 2)
        if inside.startswith(b'%b"'):
            # The text after the quote is the number's own last digit.
            field = b'"%b"%b' % (second[:-1], second[-1:])
        else:
            field = b'"' + inside % second + b'"'
        lines[place] = b",".join([first, field, rest])
    return b"".join(lines)


def with_rows(content: bytes, change: Callable[[bytes], bytes]) -> bytes:
    header, line_end, rows = content.partition(b"\n")
    return header + line_end + change(rows)


def with_labels(rows: bytes) -> bytes:
    """pandas takes the first field of each of these rows for its label."""
    return b"".join(b"9," + row for row in rows.splitlines(keepends=True))


@pytest.mark.parametrize("name", [DEMOGRAPHIC, ANNUAL])
@pytest.mark.parametrize(
    "change, rule",
    [
        *((change, ODD_LAYOUT) for change in ODD_LAYOUTS.values()),
        (with_labels, "has a wrong number of fields in its first row."),
    ],
    ids=[*ODD_LAYOUTS, "labels"],
)
def test_layout_that_only_the_repositorys_reader_accepts(
    bench: Bench,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    change: Callable[[bytes], bytes],
    rule: str,
) -> None:
    """It is refused before either file is opened again to read its rows."""
    inputs = write_one_changed(
        bench, name, lambda content: with_rows(content, change)
    )
    plain = repository_arrays(bench.write(make_town(), "plain"))
    for member, values in repository_arrays(inputs).items():
        np.testing.assert_array_equal(values, plain[member], member)
    outcome, opened = run_and_count_openings(bench, monkeypatch, inputs)
    bench.assert_refused(outcome, f"{name} {rule} {NO_ROW}")
    assert opened == [DEMOGRAPHIC, ANNUAL][: 1 + (name == ANNUAL)]


@pytest.mark.parametrize(
    "quarters", ['"4\n"', '"\r4"', '"4"4', '"4,1"', '4"', '4""']
)
def test_odd_layout_of_a_field_that_is_never_converted(
    bench: Bench, quarters: str
) -> None:
    town = make_town()
    town.annual[7][3] = quarters
    outcome = bench.run(bench.write(town))
    bench.assert_refused(outcome, f"{ANNUAL} {ODD_LAYOUT} {NO_ROW}")


@pytest.mark.parametrize("people", [0, 1])
def test_a_town_where_nobody_enters(bench: Bench, people: int) -> None:
    town = Town(
        [newcomer(person=str(OUTSIDER))], [annual_row(OUTSIDER)], [], []
    )
    inputs = bench.write(Town(*(rows[:people] for rows in town)))
    assert bench.run(inputs).code == 0
    assert_equals_the_repositorys(bench.out_dir, inputs)


def test_first_annual_row_without_its_quarters(bench: Bench) -> None:
    town = make_town()
    del town.annual[0][3]
    inputs = bench.write(town)
    assert bench.run(inputs).code == 0
    assert_equals_the_repositorys(bench.out_dir, inputs)


def test_the_first_rows_fields_in_blocks_of_any_size() -> None:
    for rows, fields in (
        (b"", None),
        (b" \n\t\r\n", None),
        (b"1", 1),
        (b"1,2,3\n4\n", 3),
        (b"\n \r\n1,2,3,4\r\n5,6\n", 4),
        (b" ,,\n,,,,,\n", 3),
    ):
        for size in range(1, len(rows) + 2):
            check = donor.LayoutCheck()
            for start in range(0, len(rows), size):
                check.add(rows[start : start + size])
            fitting = [n for n in range(1, 9) if check.first_row_fits((n,))]
            assert fitting == (
                list(range(1, 9)) if fields is None else [fields]
            )


def has_odd_layout(rows: str) -> bool:
    """The same rule as the script's, worked out line by line."""
    for line in rows.split("\n"):
        line = line.rstrip("\r")
        if "\r" in line:
            return True
        for field in line.replace(" ", "").split(","):
            if '"' in field and not re.fullmatch('"[^"]*"', field):
                return True
    return False


def test_every_short_text_has_the_layout_that_its_lines_have() -> None:
    """In one block, and in blocks of a single byte."""
    odd = 0
    for length in range(7):
        for letters in product('4", \r\n', repeat=length):
            text = "".join(letters)
            whole, by_byte = donor.LayoutCheck(), donor.LayoutCheck()
            whole.add(text.encode())
            for letter in letters:
                by_byte.add(letter.encode())
            expected = has_odd_layout(text)
            assert whole.is_odd() == expected, repr(text)
            assert by_byte.is_odd() == expected, repr(text)
            odd += expected
    assert 0 < odd < sum(6**length for length in range(7))


@pytest.mark.parametrize("name", [DEMOGRAPHIC, ANNUAL])
def test_layouts_are_told_apart_in_blocks_of_any_size(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    good = town_contents(make_town())[name]
    quoted_rows = with_rows(
        good, lambda rows: re.sub(rb"[^,\n]+", rb' "\g<0> " ', rows)
    )
    for size in (1, 2, 3, 5, 7, 11, 64):
        monkeypatch.setattr(donor, "BLOCK_BYTES", size)
        for content in (quoted_rows, *(put(good) for put in LAYOUTS.values())):
            assert refusal(tmp_path / name, content) == ""
        for change in ODD_LAYOUTS.values():
            content = with_rows(good, change)
            assert refusal(tmp_path / name, content) == ODD_LAYOUT


@pytest.mark.parametrize(
    "added, rule",
    [
        (b"9,'" + b'"' * 16, UNREADABLE),
        (b"9," + b'"' * 17, TOO_LONG),
        (b'9,"', ODD_LAYOUT),
        (b"9,", "has a wrong number of fields in its first row."),
    ],
)
def test_the_order_of_the_checks_after_the_header(
    bench: Bench, added: bytes, rule: str
) -> None:
    inputs = write_one_changed(
        bench,
        DEMOGRAPHIC,
        lambda content: with_rows(content, lambda rows: added + rows),
    )
    bench.assert_refused(bench.run(inputs), f"{DEMOGRAPHIC} {rule} {NO_ROW}")


def test_the_hash_then_the_header_then_the_characters(bench: Bench) -> None:
    inputs = write_one_changed(
        bench, DEMOGRAPHIC, lambda content: b"IDS" + content[2:] + b"x"
    )
    pins = inputs.sha256 | {DEMOGRAPHIC: "0" * 64}
    for case, rule in (
        (inputs._replace(sha256=pins), "is not the pinned file."),
        (inputs, "has a wrong header."),
    ):
        bench.assert_refused(bench.run(case), f"{DEMOGRAPHIC} {rule} {NO_ROW}")


# --------------------------------------------------------------------------
# Refused files, disks and interrupts
# --------------------------------------------------------------------------
@pytest.mark.parametrize("name", [DEMOGRAPHIC, ANNUAL])
def test_files_that_do_not_match_their_pins(bench: Bench, name: str) -> None:
    inputs = bench.write(make_town())
    count, few = inputs.rows[name], "does not have the pinned number of rows."
    for case, rule, ending in (
        ({"sha256": "0" * 64}, "is not the pinned file.", NO_ROW),
        ({"rows": count - 1}, few, ROWS_READ),
        ({"rows": count + 1}, few, ROWS_READ),
    ):
        pins = {
            field: getattr(inputs, field) | {name: pin}
            for field, pin in case.items()
        }
        outcome = bench.run(inputs._replace(**pins))
        bench.assert_refused(outcome, f"{name} {rule} {ending}")


@pytest.mark.parametrize("name", [DEMOGRAPHIC, ANNUAL])
def test_bytes_that_change_before_the_rows_are_read(
    bench: Bench, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """The changed byte is in a field the script never converts."""
    inputs = bench.write(make_town())

    def change(path, mode, times):
        if Path(path).name == name and times == 2:
            content = Path(path).read_bytes()
            assert content.endswith(b",4\n")
            Path(path).write_bytes(content[:-2] + b"3\n")

    opened = patch_open(monkeypatch, change)
    outcome = bench.run(inputs)
    assert opened.count(name) == 2
    bench.assert_refused(
        outcome, f"{name} changed while the script read it. {ROWS_READ}"
    )


@pytest.mark.parametrize(
    "name, ending", [(DEMOGRAPHIC, NO_ROW), (ANNUAL, ROWS_READ)]
)
def test_rows_that_are_gone_before_they_are_read(
    bench: Bench, monkeypatch: pytest.MonkeyPatch, name: str, ending: str
) -> None:
    """The file ends after its header by then, so none of its rows was read.

    Its other hash doesn't change that. The file before it can have had rows.
    """
    inputs = bench.write(make_town())

    def cut(path, mode, times):
        if Path(path).name == name and times == 2:
            header, _, rows = Path(path).read_bytes().partition(b"\n")
            assert rows
            Path(path).write_bytes(header + b"\n")

    opened = patch_open(monkeypatch, cut)
    outcome = bench.run(inputs)
    assert opened.count(name) == 2
    bench.assert_refused(
        outcome, f"{name} changed while the script read it. {ending}"
    )


@pytest.mark.parametrize("name", [DEMOGRAPHIC, ANNUAL])
def test_missing_input_file(bench: Bench, name: str) -> None:
    inputs = bench.write(make_town())
    (inputs.folder / name).unlink()
    bench.assert_refused(
        bench.run(inputs), f"{name} is not in the input folder. {NOT_OPENED}"
    )


@pytest.mark.parametrize(
    "name, time_opened, ending",
    [
        (DEMOGRAPHIC, 1, NO_ROW),
        (ANNUAL, 1, NO_ROW),
        (DEMOGRAPHIC, 2, NO_ROW),
        (ANNUAL, 2, ROWS_READ),
    ],
)
def test_input_that_cannot_be_read(
    bench: Bench,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    time_opened: int,
    ending: str,
) -> None:
    inputs = bench.write(make_town())

    def fail(path, mode, times):
        if Path(path).name == name and times == time_opened:
            raise OSError(errno.EIO, "an invented disk error", str(path))

    patch_open(monkeypatch, fail)
    bench.assert_refused(
        bench.run(inputs), f"{name} could not be read. {ending}"
    )


class NoHeader(Spy):
    """A file handle whose first line can't be read."""

    def readline(self, *limit: int) -> bytes:
        raise OSError(errno.EIO, "an invented disk error")


@pytest.mark.parametrize(
    "name, ending", [(DEMOGRAPHIC, NO_ROW), (ANNUAL, ROWS_READ)]
)
def test_header_that_cannot_be_read_again(
    bench: Bench, monkeypatch: pytest.MonkeyPatch, name: str, ending: str
) -> None:
    """The script hasn't asked this file for a row yet."""
    inputs = bench.write(make_town())
    patch_open(
        monkeypatch,
        lambda path, mode, times: (
            (lambda handle: NoHeader(handle, []))
            if Path(path).name == name and times == 2
            else None
        ),
    )
    bench.assert_refused(
        bench.run(inputs), f"{name} could not be read. {ending}"
    )


class FullDisk(Spy):
    """A file handle that writes half of what it gets, then fails."""

    def write(self, content) -> None:
        self.handle.write(content[: len(content) // 2])
        self.handle.flush()
        raise OSError(errno.ENOSPC, "an invented full disk")


@pytest.mark.parametrize("name", [EARLY, FULL, RECORD])
def test_full_disk(
    bench: Bench, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """It is full once the rows have been read."""
    inputs = bench.write(make_town())

    def fill(path, mode, times):
        if Path(path).name == f"{name}.partial" and ANNUAL in opened:
            return lambda handle: FullDisk(handle, [])

    opened = patch_open(monkeypatch, fill)
    outcome = bench.run(inputs)
    assert opened[-1] == f"{name}.partial"
    bench.assert_refused(outcome, f"{NOT_WRITTEN} {ROWS_READ}")


@pytest.mark.parametrize("step", ["open", "write", "sync", "rename", "remove"])
def test_folder_that_refuses_its_first_file(
    bench: Bench, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    """The run finds out before it opens an input."""
    inputs = bench.write(make_town())
    error = OSError(errno.EIO, "an invented disk error")

    def change(path, mode, times):
        if mode != "rb" and times == 1 and step == "open":
            raise error
        if mode != "rb" and times == 1 and step == "write":
            return lambda handle: FullDisk(handle, [])

    def fails_once(function: Callable) -> Callable:
        calls = []

        def failing(*arguments):
            calls.append(arguments)
            if len(calls) == 1:
                raise error
            return function(*arguments)

        return failing

    with monkeypatch.context() as patch:
        opened = patch_open(patch, change)
        for name, place, function in (
            ("sync", os, "fsync"),
            ("rename", os, "replace"),
            ("remove", Path, "unlink"),
        ):
            if step == name:
                patch.setattr(
                    place, function, fails_once(getattr(place, function))
                )
        outcome = bench.run(inputs)
    bench.assert_refused(outcome, f"{NOT_WRITTEN} {NOT_OPENED}")
    assert not {DEMOGRAPHIC, ANNUAL} & set(opened)


class Stopped(Spy):
    """A file handle whose notes are lines, the last one before an error."""

    def __iter__(self) -> Iterator[bytes]:
        *lines, error = self.notes
        yield from lines
        raise error


def stop_after(
    bench: Bench,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    lines: list[bytes] | None,
    error: BaseException,
) -> Outcome:
    """Run with an error after these lines of a file, or after 29 of its own.

    The lines come after the file's header.
    """
    inputs = bench.write(make_town())
    if lines is None:
        content = (inputs.folder / name).read_bytes()
        lines = content.splitlines(keepends=True)[1:30]
    patch_open(
        monkeypatch,
        lambda path, mode, times: (
            (lambda handle: Stopped(handle, [*lines, error]))
            if Path(path).name == name
            else None
        ),
    )
    return bench.run(inputs)


#: An error as the script reads a line, and what it says of it.
LINE_ERRORS = [
    (KeyboardInterrupt(), INTERRUPTED),
    (MemoryError(), NO_MEMORY),
    (OSError("12345678"), "{} could not be read."),
]


@pytest.mark.parametrize("error, sentence", LINE_ERRORS)
@pytest.mark.parametrize(
    "name, lines",
    [
        (DEMOGRAPHIC, [b"\n", b"7,1950,1,39,8,4\n"]),
        (ANNUAL, []),
        (ANNUAL, None),
    ],
)
def test_failure_after_so_many_lines(
    bench: Bench,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    lines: list[bytes] | None,
    error: BaseException,
    sentence: str,
) -> None:
    """A row was there, of this file or of the one before it."""
    bench.assert_refused(
        stop_after(bench, monkeypatch, name, lines, error),
        f"{sentence.format(name)} {ROWS_READ}",
    )


@pytest.mark.parametrize("error, sentence", LINE_ERRORS)
@pytest.mark.parametrize("lines", [[], [b"\n", b" \t\r\n"]])
def test_failure_as_the_first_row_is_awaited(
    bench: Bench,
    monkeypatch: pytest.MonkeyPatch,
    lines: list[bytes],
    error: BaseException,
    sentence: str,
) -> None:
    """The error can come with the row in hand, so the script assumes it."""
    bench.assert_refused(
        stop_after(bench, monkeypatch, DEMOGRAPHIC, lines, error),
        f"{sentence.format(DEMOGRAPHIC)} {ROWS_READ}",
    )


@pytest.mark.parametrize("error, sentence", LINE_ERRORS[:2])
@pytest.mark.parametrize("name", [DEMOGRAPHIC, ANNUAL])
def test_failure_with_the_first_row_just_in_hand(
    bench: Bench,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    error: BaseException,
    sentence: str,
) -> None:
    """It comes before the script has looked at the line at all.

    The annual file's first row is the first of the run here, because the
    demographic file has none.
    """
    town = make_town()
    if name == ANNUAL:
        town = town._replace(demographic=[])
    inputs = bench.write(town)
    is_blank, seen = donor.is_blank, []

    def failing(line: bytes) -> bool:
        if line[:1].isdigit():
            seen.append(line)
            raise error
        return is_blank(line)

    monkeypatch.setattr(donor, "is_blank", failing)
    outcome = bench.run(inputs)
    assert seen == [
        (inputs.folder / name).read_bytes().split(b"\n")[1] + b"\n"
    ]
    bench.assert_refused(outcome, f"{sentence} {ROWS_READ}")


@pytest.mark.parametrize("rows", [b"", b"\n \t\r\n  "])
@pytest.mark.parametrize(
    "name, ending", [(DEMOGRAPHIC, NO_ROW), (ANNUAL, ROWS_READ)]
)
def test_a_header_and_blank_lines_alone(
    bench: Bench, name: str, ending: str, rows: bytes
) -> None:
    """No row of the file was read. The file before it can have had some."""
    inputs = write_one_changed(
        bench, name, lambda content: with_rows(content, lambda _: rows)
    )
    bench.assert_refused(
        bench.run(inputs),
        f"{name} does not have the pinned number of rows. {ending}",
    )


ANY_ERRORS = [
    (KeyboardInterrupt(), INTERRUPTED),
    (MemoryError(), NO_MEMORY),
    (OSError("12345678"), NOT_WRITTEN),
    (KeyError("12345678"), "The run met an error that no rule names."),
]


@pytest.mark.parametrize("error, sentence", ANY_ERRORS)
def test_failure_before_the_files_get_their_names(
    bench: Bench,
    monkeypatch: pytest.MonkeyPatch,
    error: BaseException,
    sentence: str,
) -> None:
    """The three files are whole, and none has its final name yet."""
    inputs = bench.write(make_town())
    with monkeypatch.context() as patch:
        patch.setattr(os, "fsync", failing_sync(error))
        outcome = bench.run(inputs)
    bench.assert_refused(outcome, f"{sentence} {ROWS_READ}")


@pytest.mark.parametrize("error", [error for error, _ in ANY_ERRORS])
@pytest.mark.parametrize("renames", [0, 1, 2, 3])
def test_failure_while_the_files_get_their_names(
    bench: Bench,
    monkeypatch: pytest.MonkeyPatch,
    renames: int,
    error: BaseException,
) -> None:
    """It comes at the first rename, or right after one of the three.

    No file can be looked up from then on. The script neither tries that nor
    opens an output file, nor calls anything that removes a file or a folder.
    """
    inputs = bench.write(make_town())
    touched = []
    with monkeypatch.context() as patch:
        patch.setattr(
            os,
            "replace",
            failing_replace(
                renames, error, lambda: note_each_touch(patch, touched)
            ),
        )
        outcome = bench.run(inputs)
    assert touched == []
    assert outcome == failed(KEPT)
    assert_kept(bench, inputs, renames)


def note_each_touch(patch: pytest.MonkeyPatch, touched: list[str]) -> None:
    """Note each look-up, removal and opening of an output file.

    The look-ups fail.
    """

    def failing(name: str) -> Callable:
        def look_up(*_, **__) -> None:
            touched.append(name)
            raise OSError(errno.EIO, "an invented disk error")

        return look_up

    def noted(name: str, remove: Callable) -> Callable:
        def removal(*arguments, **options) -> None:
            touched.append(name)
            remove(*arguments, **options)

        return removal

    # ``os.path`` and ``Path`` look files up through these.
    for name in ("stat", "lstat", "listdir", "scandir"):
        patch.setattr(os, name, failing(name))
    for place, names in (
        (os, ("remove", "unlink", "rmdir", "removedirs")),
        (Path, ("unlink", "rmdir")),
        (shutil, ("rmtree",)),
    ):
        for name in names:
            patch.setattr(place, name, noted(name, getattr(place, name)))

    def noted_open(name: str, function: Callable) -> Callable:
        def opening(path, *arguments, **options):
            if "gate-h1-donor-file" in str(path):
                touched.append(name)
            return function(path, *arguments, **options)

        return opening

    # ``open`` and ``io.open`` are one function under two names.
    for place, names in (
        (builtins, ("open",)),
        (io, ("open",)),
        (os, ("open",)),
        (Path, ("open", "read_bytes", "read_text")),
    ):
        for name in names:
            patch.setattr(place, name, noted_open(name, getattr(place, name)))


def failing_sync(
    error: BaseException | None = None,
    prepare: Callable[[], object] = lambda: None,
) -> Callable:
    """An ``os.fsync`` that fails once the third file is on the disk.

    That is the last step before the first file gets its final name. The first
    sync is that of the small file that tries the folder.
    """
    synced = []
    sync = os.fsync

    def failing(descriptor):
        sync(descriptor)
        synced.append(descriptor)
        if len(synced) == 4:
            prepare()
            raise error or MemoryError

    return failing


def failing_replace(
    renames: int = 2,
    error: BaseException | None = None,
    prepare: Callable[[], object] = lambda: None,
) -> Callable:
    """An ``os.replace`` that fails once so many files have final names."""
    renamed = []
    replace = os.replace

    def failing(source, target):
        if str(target).endswith(".partial"):
            # The script tries the folder before it reads a row.
            return replace(source, target)
        if renames:
            replace(source, target)
            renamed.append(target)
        if len(renamed) == renames:
            prepare()
            raise error or MemoryError

    return failing


def names_after(renames: int) -> list[str]:
    """What is in the output folder once so many files have final names."""
    names = [EARLY, FULL, RECORD]
    partial = [f"{name}.partial" for name in names[renames:]]
    return sorted([*names[:renames], *partial])


def assert_kept(bench: Bench, inputs: Inputs, renames: int) -> None:
    """All the files of a run that failed after so many renames are there."""
    assert sorted(os.listdir(bench.out_dir)) == names_after(renames)
    # They are the files of a run that nothing stops.
    good = bench.folder / "good"
    assert bench.run(inputs, good).code == 0
    assert_equals_the_repositorys(good, inputs)
    for path in bench.out_dir.iterdir():
        whole = good / path.name.removesuffix(".partial")
        assert path.read_bytes() == whole.read_bytes()


class BadStream(io.StringIO):
    """A standard output that fails when it is written to, or flushed."""

    failing: tuple[str, BaseException]

    def write(self, text: str) -> int:
        if self.failing[0] == "write":
            raise self.failing[1]
        return super().write(text)

    def flush(self) -> None:
        if self.failing[0] == "flush":
            raise self.failing[1]


@pytest.mark.parametrize("renames", [None, 2, 3])
@pytest.mark.parametrize(
    "error", [BrokenPipeError(), KeyboardInterrupt(), ValueError("12345678")]
)
@pytest.mark.parametrize("failing", ["write", "flush"])
def test_result_that_cannot_be_printed(
    bench: Bench,
    monkeypatch: pytest.MonkeyPatch,
    failing: str,
    error: BaseException,
    renames: int | None,
) -> None:
    """The run gets that far, or fails before the renames or after two."""
    inputs = bench.write(make_town())
    stream = BadStream()
    stream.failing = failing, error
    with monkeypatch.context() as patch:
        patch.setattr(sys, "stdout", stream)
        if renames is None:
            patch.setattr(os, "fsync", failing_sync())
        elif renames == 2:
            patch.setattr(os, "replace", failing_replace())
        outcome = bench.run(inputs)
    # The stream took the place of standard output, so none shows here.
    if renames is None:
        assert outcome == Outcome(1, "", f"{NO_MEMORY} {ROWS_READ}\n")
        assert bench.files() == {} and not bench.out_dir.exists()
    else:
        assert outcome == Outcome(1, "", KEPT)
        assert_kept(bench, inputs, renames)
    # Python flushes an open stream again as it exits.
    assert stream.closed


class ExitingStream(io.StringIO):
    """A caller's own stream, which raises ``SystemExit(0)`` at one step.

    The script closes a stream only once it has failed. So one that is to
    raise as it is closed first fails to write, with another error.
    """

    def __init__(self, step: str) -> None:
        super().__init__()
        self.step = step

    def write(self, text: str) -> int:
        if self.step == "write":
            raise SystemExit(0)
        if self.step == "close":
            raise DISK_ERROR
        return super().write(text)

    def flush(self) -> None:
        if self.step == "flush":
            raise SystemExit(0)

    def close(self) -> None:
        super().close()
        if self.step == "close":
            raise SystemExit(0)


@pytest.mark.parametrize("step", ["write", "flush", "close"])
@pytest.mark.parametrize(
    "spoiled, healthy", [("stderr", "stdout"), ("stdout", "stderr")]
)
def test_failed_run_on_a_stream_that_exits(
    bench: Bench,
    monkeypatch: pytest.MonkeyPatch,
    spoiled: str,
    healthy: str,
    step: str,
) -> None:
    """The run returns 1, and the healthy stream has the whole text once."""
    inputs = bench.write(make_town())
    device = Device()
    # Python flushes a stream that nothing refers to, so this one is kept.
    kept = stream_on(device)
    exiting = ExitingStream(step)
    with monkeypatch.context() as patch:
        patch.setattr(sys, healthy, kept)
        patch.setattr(sys, spoiled, exiting)
        patch.setattr(os, "fsync", failing_sync())
        code = bench.run(inputs).code
        delivered = device.taken.decode()
    assert code == 1
    assert delivered == f"{NO_MEMORY} {ROWS_READ}\n"
    assert exiting.closed
    assert bench.files() == {} and not bench.out_dir.exists()


@pytest.mark.parametrize("step", ["write", "flush"])
def test_result_on_a_stream_that_exits(
    bench: Bench, monkeypatch: pytest.MonkeyPatch, step: str
) -> None:
    """The three files are whole, but the run can't print its result."""
    inputs = bench.write(make_town())
    with monkeypatch.context() as patch:
        patch.setattr(sys, "stdout", ExitingStream(step))
        outcome = bench.run(inputs)
    assert outcome == Outcome(1, "", KEPT)
    assert_kept(bench, inputs, 3)


class Device(io.RawIOBase):
    """What a stream writes to in the end. It can fail, or take too little."""

    def __init__(
        self,
        error: BaseException | None = None,
        failures: float = math.inf,
        most: int | None = None,
    ) -> None:
        super().__init__()
        self.error, self.failures, self.most = error, failures, most
        self.taken = b""

    def writable(self) -> bool:
        return True

    def write(self, content) -> int:
        if self.error and self.failures:
            self.failures -= 1
            raise self.error
        part = bytes(content)[: self.most]
        self.taken += part
        return len(part)


DISK_ERROR = OSError(errno.EIO, "an invented disk error")


def stream_on(device: Device, kind: str = "block") -> io.TextIOWrapper:
    """A stream as Python makes them.

    Python writes to a file by the block, so only a flush meets an error, and
    to standard error by the line. Under ``python -u`` it keeps nothing back,
    and doesn't see how much of a text was taken.
    """
    if kind == "unbuffered":
        return io.TextIOWrapper(device, encoding="ascii", write_through=True)
    return io.TextIOWrapper(
        io.BufferedWriter(device),
        encoding="ascii",
        line_buffering=kind == "line",
    )


class Short(io.StringIO):
    """A stream that takes ten characters of each text, and says so."""

    def write(self, text: str) -> int:
        return super().write(text[:10])


def closed_stream() -> io.TextIOWrapper:
    stream = stream_on(Device())
    stream.close()
    return stream


#: What can be wrong with one stream. A missing one isn't even in ``sys``.
SPOILED = {
    "missing": None,
    "None": lambda: None,
    "closed": closed_stream,
    "fails to write": lambda: stream_on(Device(DISK_ERROR), "line"),
    "fails to flush": lambda: stream_on(Device(DISK_ERROR)),
    "is interrupted": lambda: stream_on(Device(KeyboardInterrupt()), "line"),
    "takes a part": Short,
    "takes a part unseen": lambda: stream_on(Device(most=10), "unbuffered"),
    "fails to write once": lambda: stream_on(Device(DISK_ERROR, 1), "line"),
    "fails to flush once": lambda: stream_on(Device(DISK_ERROR, 1)),
}


@pytest.mark.parametrize("fault", SPOILED)
@pytest.mark.parametrize(
    "spoiled, healthy", [("stderr", "stdout"), ("stdout", "stderr")]
)
def test_a_spoiled_stream_does_not_touch_the_other(
    monkeypatch: pytest.MonkeyPatch, spoiled: str, healthy: str, fault: str
) -> None:
    """The healthy one has the whole text, flushed, exactly once.

    So has a spoiled one that fails once and then works. The script writes the
    text once. The stream still holds it then, and delivers it as it is closed.
    """
    text = f"{NO_MEMORY} {ROWS_READ}\nThe output folder may still be there."
    device = Device()
    # Python flushes a stream that nothing refers to, so this one is kept.
    kept = stream_on(device)
    bad = None if fault == "missing" else SPOILED[fault]()
    recovers = fault.endswith(" once")
    with monkeypatch.context() as patch:
        patch.setattr(sys, healthy, kept)
        if fault == "missing":
            patch.delattr(sys, spoiled)
        else:
            patch.setattr(sys, spoiled, bad)
        donor.print_failure(text)
        delivered = device.taken.decode()
        recovered = bad.buffer.raw.taken.decode() if recovers else None
    assert delivered == text + "\n"
    if recovers:
        assert recovered == text + "\n"


@pytest.mark.parametrize("failures", [1, math.inf])
def test_sentence_after_a_result_that_was_not_flushed(
    bench: Bench, monkeypatch: pytest.MonkeyPatch, failures: float
) -> None:
    """The result is printed by then, and doesn't count.

    If standard output works again, the sentence follows the result there.
    """
    inputs = bench.write(make_town())
    good = bench.run(inputs, bench.folder / "before")
    assert good.code == 0
    device = Device(DISK_ERROR, failures)
    with monkeypatch.context() as patch:
        patch.setattr(sys, "stdout", stream_on(device))
        outcome = bench.run(inputs)
    assert outcome == Outcome(1, "", KEPT)
    printed = good.out + KEPT if failures == 1 else ""
    assert device.taken.decode() == printed
    assert_kept(bench, inputs, 3)


#: Runs one of this module's functions with the options that it is given.
CHILD = """
import json, runpy, sys
sys.dont_write_bytecode = True
_, tests, function, options = sys.argv
sys.exit(runpy.run_path(tests)[function](**json.loads(options)))
"""


def child_command(
    function: str, bench: Bench, inputs: Inputs, **options
) -> list[str]:
    """The command that runs one of the two functions below in a child."""
    options |= {
        "epuf_dir": str(inputs.folder),
        "out_dir": str(bench.out_dir),
        "repository": str(bench.repository),
        "input_sha256": inputs.sha256,
        "input_rows": inputs.rows,
    }
    return [
        *(sys.executable, "-c", CHILD, __file__),
        *(function, json.dumps(options)),
    ]


def run_as_a_command(
    epuf_dir: str, out_dir: str, repository: str, **pins
) -> int:
    """In a child: run the script as when it is the command, with our pins."""
    donor.folders_above = lambda folder: []
    donor.free_bytes = lambda folder: 10**12
    donor.__name__ = "__main__"
    return donor.run(
        Path(epuf_dir), Path(out_dir), repository=Path(repository), **pins
    )


def run_and_stop(renames: int | None, **options) -> int:
    """In a child: interrupt the script after so many renames, if not 3.

    None stands for the last step before the first of them.
    """
    if renames is None:
        os.fsync = failing_sync(KeyboardInterrupt())
    elif renames != 3:
        os.replace = failing_replace(renames, KeyboardInterrupt())
    return run_as_a_command(**options)


def run_with_closed_output(
    bench: Bench, inputs: Inputs, closed: str, renames: int | None
) -> Outcome:
    """Stop a real command whose output is closed as the shell is told.

    Descriptor 3 is a pipe that nobody reads. Bash reads a descriptor number
    of two digits; some other shells don't.
    """
    reader, writer = os.pipe()
    os.close(reader)
    command = [
        *("/bin/bash", "-c", f'exec 3>&{writer}; exec "$@" {closed}', "bash"),
        *child_command("run_and_stop", bench, inputs, renames=renames),
    ]
    try:
        child = subprocess.run(
            command, pass_fds=[writer], capture_output=True, text=True
        )
    finally:
        os.close(writer)
    return Outcome(child.returncode, child.stdout, child.stderr)


@pytest.mark.parametrize(
    "closed, renames",
    [
        (closed, renames)
        for closed in (
            *("", "1>&-", "1>&3", "2>&-", "2>&3"),
            *("1>&- 2>&-", "1>&3 2>&3", "1>&3 2>&-"),
        )
        for renames in (None, 2, 3)
        # After all three renames, only a closed standard output fails a run.
        if renames != 3 or "1>" in closed
    ],
)
def test_failure_of_a_real_command(
    bench: Bench, closed: str, renames: int | None
) -> None:
    """The sentence is on each output that isn't closed, once."""
    inputs = bench.write(make_town())
    outcome = run_with_closed_output(bench, inputs, closed, renames)
    said = KEPT if renames else f"{INTERRUPTED} {ROWS_READ}\n"
    assert outcome == Outcome(
        1, "" if "1>" in closed else said, "" if "2>" in closed else said
    )
    if renames is None:
        assert not bench.out_dir.exists()
    else:
        assert_kept(bench, inputs, renames)


# --------------------------------------------------------------------------
# Real interrupts
# --------------------------------------------------------------------------
def interrupt(*_: object) -> None:
    """Send this process what Ctrl-C sends it."""
    signal.raise_signal(signal.SIGINT)


def stopped_run(
    first: str, renames: int | None, place: int, **options
) -> tuple[list, bool]:
    """In a child: fail at one step, then interrupt at each later line.

    The step is the one that :func:`run_and_stop` takes for ``renames``. The
    first interrupt comes so many of the script's lines after the failure.
    Returns the exit code or None, what was printed on each stream and the
    names in the folder, or None if it is gone, and then whether the run got
    as far as the first interrupt.
    """
    failed, lines = [], []
    sync, replace = os.fsync, os.replace
    out, err = io.StringIO(), io.StringIO()

    def fail() -> None:
        failed.append(first)
        if first == "interrupt":
            interrupt()

    def trace(frame, event, _):
        if frame.f_code.co_filename != donor.__file__:
            return None
        if event == "line" and failed:
            lines.append(frame.f_lineno)
            if len(lines) > place:
                interrupt()
        return trace

    code = None
    signal.signal(signal.SIGINT, signal.default_int_handler)
    if renames is None:
        os.fsync = failing_sync(prepare=fail)
    else:
        os.replace = failing_replace(renames, prepare=fail)
    sys.settrace(trace)
    try:
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = run_as_a_command(**options)
    except KeyboardInterrupt:
        pass
    finally:
        sys.settrace(None)
        os.fsync, os.replace = sync, replace
    left = Path(options["out_dir"])
    names = sorted(os.listdir(left)) if left.exists() else None
    ending = [code, out.getvalue(), err.getvalue(), names]
    return ending, len(lines) > place


def stop_at_every_line(
    first: str, renames: int | None, out_dir: str, **options
) -> None:
    """In a child: do that for every place. Print each different ending."""
    donor.clean_commit = lambda repository: "0" * 40
    endings = []
    for place in range(1_000):
        ending, reached = stopped_run(
            first, renames, place, out_dir=f"{out_dir} {place}", **options
        )
        if not reached:
            break
        if ending not in endings:
            endings.append(ending)
    print(json.dumps([place, endings]))


@pytest.mark.parametrize(
    "first, sentences",
    [
        ("interrupt", [INTERRUPTED]),
        # The interrupt can come before the script has taken note of the error.
        ("memory", [INTERRUPTED, NO_MEMORY]),
    ],
)
@pytest.mark.parametrize("renames", [None, 1])
def test_interrupts_at_every_line_after_a_failure(
    bench: Bench, renames: int | None, first: str, sentences: list[str]
) -> None:
    inputs = bench.write(make_town())
    command = child_command(
        "stop_at_every_line", bench, inputs, first=first, renames=renames
    )
    child = subprocess.run(command, capture_output=True, text=True)
    assert (child.returncode, child.stderr) == (0, "")
    places, endings = json.loads(child.stdout)
    assert places > 20
    left = None
    if renames is not None:
        sentences, left = [NAMES_BEGUN], names_after(renames)
    assert endings == [
        [*failed(f"{sentence} {ROWS_READ}\n"), left] for sentence in sentences
    ]


def interrupt_until_the_end(good: bool, **options) -> int:
    """In a child: interrupt a run among its rows, unless it is to be good.

    Then interrupt it as it prints its result, and as the process ends.
    """
    if not good:
        donor.read_earnings = interrupt
    write = sys.stdout.write

    def interrupted_write(text: str) -> int:
        interrupt()
        return write(text)

    sys.stdout.write = interrupted_write
    atexit.register(interrupt)
    return run_as_a_command(**options)


@pytest.mark.parametrize("good", [False, True])
def test_interrupts_as_a_command_ends(bench: Bench, good: bool) -> None:
    inputs = bench.write(make_town())
    command = child_command(
        "interrupt_until_the_end", bench, inputs, good=good
    )
    child = subprocess.run(command, capture_output=True, text=True)
    outcome = Outcome(child.returncode, child.stdout, child.stderr)
    if good:
        assert (outcome.code, outcome.err) == (0, "")
        lines = outcome.out.splitlines()
        assert [line.split(":")[0] for line in lines] == [EARLY, FULL]
        assert_equals_the_repositorys(bench.out_dir, inputs)
    else:
        bench.assert_refused(outcome, f"{INTERRUPTED} {ROWS_READ}")


def test_only_the_first_interrupt_counts() -> None:
    raised = []
    former = signal.signal(signal.SIGINT, signal.default_int_handler)
    try:
        with donor.one_interrupt(donor.Progress()):
            for _ in range(3):
                try:
                    interrupt()
                    raised.append(False)
                except KeyboardInterrupt:
                    raised.append(True)
    finally:
        signal.signal(signal.SIGINT, former)
    assert raised == [True, False, False]


def test_who_handles_an_interrupt(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The script takes the place of Python's own handler, and no other's."""
    inputs = bench.write(make_town())
    python, during, taken = signal.default_int_handler, [], []

    def own(*_: object) -> None:
        taken.append("one")

    def look(path, mode, times):
        during.append(signal.getsignal(signal.SIGINT))
        if during[-1] in (own, signal.SIG_IGN):
            interrupt()

    patch_open(monkeypatch, look)
    wrong = inputs._replace(rows=dict.fromkeys(inputs.rows, 1))
    for name, before, case in (
        ("a good run", python, inputs),
        ("a failed run", python, wrong),
        ("ignored", signal.SIG_IGN, inputs),
        ("own", own, inputs),
    ):
        during.clear()
        former = signal.signal(signal.SIGINT, before)
        try:
            code = bench.run(case, bench.folder / name).code
        finally:
            after = signal.signal(signal.SIGINT, former)
        assert (code, after) == (int(case is wrong), before), name
        if before is python:
            assert during and python not in during, name
        else:
            assert set(during) == {before}, name
    assert taken

    # A thread can set no handler, and its run goes on without one.
    codes = []
    thread = threading.Thread(
        target=lambda: codes.append(
            bench.run(inputs, bench.folder / "thread").code
        )
    )
    thread.start()
    thread.join()
    assert codes == [0]


@pytest.mark.parametrize(
    "failure, sentence",
    [("interrupt", INTERRUPTED), ("memory", NO_MEMORY)],
)
def test_failure_right_after_a_member_of_an_archive_is_opened(
    bench: Bench, monkeypatch: pytest.MonkeyPatch, failure: str, sentence: str
) -> None:
    """``zipfile`` then raises an error of its own in place of the first."""
    inputs = bench.write(make_town())
    open_member = zipfile.ZipFile.open

    def stopped(self, *arguments, **options):
        handle = open_member(self, *arguments, **options)
        if failure == "interrupt":
            interrupt()
        elif failure == "memory":
            raise MemoryError
        return handle

    with monkeypatch.context() as patch:
        patch.setattr(zipfile.ZipFile, "open", stopped)
        outcome = bench.run(inputs)
    bench.assert_refused(outcome, f"{sentence} {ROWS_READ}")


# --------------------------------------------------------------------------
# Files that a failed run can't remove
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    "stuck, there",
    [
        ([f"{EARLY}.partial"], f"may still hold {EARLY}.partial."),
        ([f"{RECORD}.partial"], f"may still hold {RECORD}.partial."),
        (
            [f"{name}.partial" for name in (RECORD, FULL, EARLY)],
            f"may still hold {EARLY}.partial, {FULL}.partial, "
            f"{RECORD}.partial.",
        ),
        (["out"], "may still be there."),
    ],
)
def test_output_that_cannot_be_removed(
    bench: Bench,
    monkeypatch: pytest.MonkeyPatch,
    stuck: list[str],
    there: str,
) -> None:
    inputs = bench.write(make_town())
    with monkeypatch.context() as patch:
        refuse_removal(patch, stuck, PermissionError(), 10**6)
        outcome = bench.run(inputs)
    said = f"{NO_MEMORY} {ROWS_READ}\nThe output folder {there}\n"
    assert outcome == failed(said)
    left = {path.name for path in bench.folder.rglob("*")}
    assert left - {*inputs.rows, "inputs"} == {"out", *stuck}


def refuse_removal(
    patch: pytest.MonkeyPatch,
    stuck: list[str],
    error: BaseException,
    times: int,
) -> None:
    """Fail a run that cleans up, and its first tries to remove each of these.

    The small file that tries the folder can still be removed.
    """
    tries = []

    def failing(remove: Callable) -> Callable:
        def method(self) -> None:
            tries.append(self.name)
            if self.name in stuck and tries.count(self.name) <= times:
                raise error
            remove(self)

        return method

    def prepare() -> None:
        patch.setattr(Path, "unlink", failing(Path.unlink))
        patch.setattr(Path, "rmdir", failing(Path.rmdir))

    patch.setattr(os, "fsync", failing_sync(prepare=prepare))


@pytest.mark.parametrize(
    "name",
    [*(f"{name}.partial" for name in (EARLY, FULL, RECORD)), "out"],
)
def test_interrupt_of_a_removal(
    bench: Bench, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """It comes from a caller's own handler, which the script leaves be."""
    inputs = bench.write(make_town())
    with monkeypatch.context() as patch:
        refuse_removal(patch, [name], KeyboardInterrupt(), 1)
        outcome = bench.run(inputs)
    bench.assert_refused(outcome, f"{NO_MEMORY} {ROWS_READ}")


#: Every name that a file of a run can have, in the order of the clean-up.
OUTPUT_NAMES = [
    name + ending
    for name in (EARLY, FULL, RECORD)
    for ending in (".partial", "")
]
#: What can't be removed, and what the clean-up says of it.
STUCK = [
    *(([name], f"may still hold {name}.") for name in OUTPUT_NAMES),
    (OUTPUT_NAMES, f"may still hold {', '.join(OUTPUT_NAMES)}."),
    (["another"], "may still be there."),
]
#: Answers of a look-up that say nothing of a file.
NO_ANSWERS = [DISK_ERROR, FileNotFoundError(errno.ENOENT, "an invented lack")]


def fill_output(out_dir: Path, stuck: list[str]) -> None:
    """Make every file of a run. Put a folder in the place of a stuck one.

    The system refuses to remove a folder as a file. One that has another name
    than the run's files keeps the output folder from being removed.
    """
    out_dir.mkdir()
    for name in {*OUTPUT_NAMES, *stuck}:
        if name in stuck:
            (out_dir / name).mkdir()
        else:
            (out_dir / name).write_text("made by the run")


def answer_look_ups(patch: pytest.MonkeyPatch, answer: object) -> None:
    """Let each look-up of a file raise this error, or return this."""
    if isinstance(answer, BaseException):
        look_up = Mock(side_effect=answer)
    else:
        look_up = Mock(return_value=answer)
    for name in ("stat", "lstat", "access", "listdir", "scandir", "open"):
        patch.setattr(os, name, look_up)


@pytest.mark.parametrize("answer", NO_ANSWERS)
@pytest.mark.parametrize("stuck, there", STUCK)
def test_clean_up_names_what_it_could_not_remove(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    stuck: list[str],
    there: str,
    answer: OSError,
) -> None:
    """A look-up would fail, or say that there is nothing."""
    out_dir = tmp_path / "out"
    fill_output(out_dir, stuck)
    with monkeypatch.context() as patch:
        answer_look_ups(patch, answer)
        said = donor.remove_output(out_dir)
    assert said == f"The output folder {there}"
    assert sorted(os.listdir(out_dir)) == sorted(stuck)


def test_clean_up_names_every_file_though_the_folder_is_gone(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The system refuses to remove each file, but removes the folder.

    The script goes by each answer alone, so it names all six.
    """
    out_dir = tmp_path / "out"
    out_dir.mkdir()
    with monkeypatch.context() as patch:
        patch.setattr(Path, "unlink", Mock(side_effect=PermissionError()))
        said = donor.remove_output(out_dir)
    named = ", ".join(OUTPUT_NAMES)
    assert said == f"The output folder may still hold {named}."
    assert not os.path.lexists(out_dir)


@pytest.mark.parametrize("found", [False, True])
@pytest.mark.parametrize("made", ["nothing", "the folder", "some files"])
def test_clean_up_does_not_name_what_is_not_there(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, made: str, found: bool
) -> None:
    """A look-up would fail, or say that every file and folder is there."""
    out_dir = tmp_path / "out"
    if made != "nothing":
        out_dir.mkdir()
    if made == "some files":
        for name in (EARLY, f"{FULL}.partial"):
            (out_dir / name).write_text("made by the run")
    answer = os.stat(tmp_path) if found else DISK_ERROR
    with monkeypatch.context() as patch:
        answer_look_ups(patch, answer)
        said = donor.remove_output(out_dir)
    assert said == ""
    assert not os.path.lexists(out_dir)


@pytest.mark.parametrize("removed", [False, True])
@pytest.mark.parametrize("stuck, there", STUCK)
def test_clean_up_that_is_interrupted_and_run_again(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    stuck: list[str],
    there: str,
    removed: bool,
) -> None:
    """The interrupt comes just before one of the removals, or just after."""
    for place in range(len(OUTPUT_NAMES) + 1):
        out_dir = tmp_path / str(place)
        fill_output(out_dir, stuck)
        tried = []

        def interrupted(
            remove: Callable, tried: list = tried, place: int = place
        ) -> Callable:
            def method(self) -> None:
                tried.append(self.name)
                now = len(tried) == place + 1
                try:
                    if removed or not now:
                        remove(self)
                finally:
                    if now:
                        raise KeyboardInterrupt

            return method

        with monkeypatch.context() as patch:
            for name in ("unlink", "rmdir"):
                patch.setattr(Path, name, interrupted(getattr(Path, name)))
            with pytest.raises(KeyboardInterrupt):
                donor.remove_output(out_dir)
        assert tried == [*OUTPUT_NAMES, str(place)][: place + 1]
        assert donor.remove_output(out_dir) == f"The output folder {there}"
        assert sorted(os.listdir(out_dir)) == sorted(stuck)


@pytest.mark.parametrize("name", ["remove_output", "print_failure"])
def test_interrupt_between_the_steps_of_a_failure(
    bench: Bench, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    inputs = bench.write(make_town())
    calls = []
    step = getattr(donor, name)

    def interrupted_once(*arguments):
        calls.append(name)
        if len(calls) == 1:
            raise KeyboardInterrupt
        return step(*arguments)

    monkeypatch.setattr(donor, name, interrupted_once)
    monkeypatch.setattr(os, "fsync", failing_sync())
    outcome = bench.run(inputs)
    assert len(calls) == 2
    bench.assert_refused(outcome, f"{NO_MEMORY} {ROWS_READ}")


def test_all_that_a_good_run_does_to_files_in_order(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It tries the folder, reads twice, writes, and names the record last."""
    inputs = bench.write(make_town())
    steps = []
    sync, replace, unlink = os.fsync, os.replace, Path.unlink

    def noted_open(path, mode, times):
        steps.append(("open", Path(path).name))

    def noted_sync(descriptor):
        # A disk that is full still takes an empty file.
        steps.append(("sync", os.fstat(descriptor).st_size > 0))
        sync(descriptor)

    def noted_replace(source, target):
        steps.append((Path(source).name, Path(target).name))
        replace(source, target)

    def noted_unlink(self):
        steps.append(("remove", self.name))
        unlink(self)

    with monkeypatch.context() as patch:
        patch_open(patch, noted_open)
        patch.setattr(os, "fsync", noted_sync)
        patch.setattr(os, "replace", noted_replace)
        patch.setattr(Path, "unlink", noted_unlink)
        assert bench.run(inputs).code == 0
    names = (EARLY, FULL, RECORD)
    written = [(("open", f"{name}.partial"), ("sync", True)) for name in names]
    assert steps == [
        *written[0],
        (f"{EARLY}.partial", f"{FULL}.partial"),
        ("remove", f"{FULL}.partial"),
        *(("open", name) for name in (DEMOGRAPHIC, ANNUAL) * 2),
        *(step for steps_of_one in written for step in steps_of_one),
        *((f"{name}.partial", name) for name in names),
    ]


def test_a_file_that_is_there_is_not_written_over(tmp_path: Path) -> None:
    path = tmp_path / f"{FULL}.partial"
    path.write_text("someone's work")
    with pytest.raises(FileExistsError):
        donor.write_partial(tmp_path, FULL, b"other")
    assert path.read_text() == "someone's work"


# --------------------------------------------------------------------------
# Refused output folders
# --------------------------------------------------------------------------
@pytest.mark.parametrize("kind", ["folder", "file", "dangling link"])
def test_output_folder_that_exists(bench: Bench, kind: str) -> None:
    inputs = bench.write(make_town())
    if kind == "folder":
        bench.out_dir.mkdir()
        (bench.out_dir / FULL).write_text("someone's work")
    elif kind == "file":
        bench.out_dir.write_text("someone's work")
    else:
        bench.out_dir.symlink_to(bench.folder / "nowhere")
    before = bench.files()
    assert bench.run(inputs) == failed(
        f"The output folder already exists. {NOT_OPENED}\n"
    )
    assert os.path.lexists(bench.out_dir)
    assert bench.files() == before


@pytest.mark.parametrize("inside", ["out", "scripts/out"])
def test_output_folder_inside_a_git_work_tree(
    bench: Bench, inside: str
) -> None:
    inputs = bench.write(make_town())
    tree = make_repository(bench.folder / "tree")
    before = bench.files()
    assert bench.run(inputs, tree / inside) == failed(
        f"The output folder lies inside a git work tree. {NOT_OPENED}\n"
    )
    assert not (tree / inside).exists()
    assert bench.files() == before


def test_output_folder_inside_a_linked_work_tree(bench: Bench) -> None:
    """A linked work tree has a file named .git, not a folder."""
    inputs = bench.write(make_town())
    linked = bench.folder / "linked"
    linked.mkdir()
    (linked / ".git").write_text("gitdir: elsewhere\n")
    assert bench.run(inputs, linked / "out") == failed(
        f"The output folder lies inside a git work tree. {NOT_OPENED}\n"
    )
    assert not (linked / "out").exists()


def test_output_folder_that_a_link_puts_in_a_work_tree(bench: Bench) -> None:
    inputs = bench.write(make_town())
    # The link leads to a folder below the one that holds ``.git``, which only
    # the real path shows.
    tree = bench.folder / "tree"
    (tree / ".git").mkdir(parents=True)
    (tree / "inside").mkdir()
    (bench.folder / "link").symlink_to(tree / "inside")
    assert bench.run(inputs, bench.folder / "link" / "out") == failed(
        f"The output folder lies inside a git work tree. {NOT_OPENED}\n"
    )
    assert not (tree / "inside" / "out").exists()


def test_the_search_for_a_work_tree_goes_up_to_the_root() -> None:
    folders = load_script(SCRIPT).folders_above(ROOT / "scripts" / "new")
    assert folders[0] == ROOT / "scripts"
    assert folders[1] == ROOT
    assert folders[-1] == Path(ROOT.anchor)


def test_output_folder_without_a_parent(bench: Bench) -> None:
    inputs = bench.write(make_town())
    bench.assert_refused(
        bench.run(inputs, bench.folder / "missing" / "out"),
        f"The folder that would hold the output doesn't exist. {NOT_OPENED}",
    )


@pytest.mark.parametrize("taken", [False, True])
def test_output_folder_that_cannot_be_made(
    bench: Bench, monkeypatch: pytest.MonkeyPatch, taken: bool
) -> None:
    """If another program has just made it, what it holds stays."""
    inputs = bench.write(make_town())
    mkdir = Path.mkdir

    def failing_mkdir(self):
        if taken:
            mkdir(self)
            (self / RECORD).write_text("someone's work")
        raise OSError(errno.EEXIST, "an invented refusal", str(self))

    with monkeypatch.context() as patch:
        patch.setattr(Path, "mkdir", failing_mkdir)
        outcome = bench.run(inputs)
    said = f"The output folder could not be made. {NOT_OPENED}\n"
    assert outcome == failed(said)
    kept = {f"out/{RECORD}": b"someone's work"} if taken else {}
    assert bench.files() == kept


def test_interrupt_right_after_the_output_folder_is_made(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    inputs = bench.write(make_town())
    mkdir = Path.mkdir

    def interrupted_mkdir(self):
        mkdir(self)
        raise KeyboardInterrupt

    with monkeypatch.context() as patch:
        patch.setattr(Path, "mkdir", interrupted_mkdir)
        outcome = bench.run(inputs)
    bench.assert_refused(outcome, f"{INTERRUPTED} {NOT_OPENED}")


def test_free_space(bench: Bench, monkeypatch: pytest.MonkeyPatch) -> None:
    inputs = bench.write(make_town())
    failure = OSError(errno.EIO, "an invented disk error")
    for free, rule in (
        ({"return_value": 1_999_999_999}, "has less than 2 GB free."),
        ({"side_effect": failure}, "'s free space could not be read."),
    ):
        monkeypatch.setattr(donor, "free_bytes", Mock(**free))
        sentence = f"The output disk {rule} {NOT_OPENED}".replace(" '", "'")
        bench.assert_refused(bench.run(inputs), sentence)
    enough = Mock(return_value=2_000_000_000)
    monkeypatch.setattr(donor, "free_bytes", enough)
    assert bench.run(inputs).code == 0
    # It asks about the disk that will hold the new folder.
    enough.assert_called_once_with(bench.folder)


@pytest.mark.parametrize(
    "problem, sentence",
    [
        ("repository", "The script's repository is not clean."),
        ("exists", "The output folder already exists."),
        ("inside git", "The output folder lies inside a git work tree."),
        ("disk", "The output disk has less than 2 GB free."),
    ],
)
def test_checks_that_need_no_input_come_first(
    bench: Bench, monkeypatch: pytest.MonkeyPatch, problem: str, sentence: str
) -> None:
    """With no input folder at all, these checks are still the ones to fail."""
    inputs = Inputs(bench.folder / "no inputs", {}, {})
    if problem == "repository":
        bench.repository = make_repository(bench.folder / "tree")
        (bench.repository / "new.txt").write_text("new\n")
    elif problem == "exists":
        bench.out_dir.mkdir()
    elif problem == "inside git":
        bench.out_dir = make_repository(bench.folder / "tree") / "out"
    else:
        monkeypatch.setattr(donor, "free_bytes", lambda folder: 0)
    assert bench.run(inputs) == failed(f"{sentence} {NOT_OPENED}\n")


def test_free_space_is_measured_on_the_folders_disk(tmp_path: Path) -> None:
    free = load_script(SCRIPT).free_bytes(tmp_path)
    assert 0 < free <= shutil.disk_usage(tmp_path).total


# --------------------------------------------------------------------------
# The script's own repository, and the command line
# --------------------------------------------------------------------------
def run_command(script: Path, capfd, *arguments: object) -> Outcome:
    """Run a copy of the script as its own command, in this process.

    A command ignores interrupts once its run is over. This process doesn't.
    """
    capfd.readouterr()
    former = signal.getsignal(signal.SIGINT)
    try:
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(sys, "argv", [str(script), *map(str, arguments)])
            with pytest.raises(SystemExit) as stop:
                runpy.run_path(str(script), run_name="__main__")
    finally:
        signal.signal(signal.SIGINT, former)
    return Outcome(stop.value.code, *capfd.readouterr())


@pytest.mark.parametrize("change", ["changed", "staged", "untracked"])
def test_repository_with_a_change(bench: Bench, change: str) -> None:
    inputs = bench.write(make_town())
    tree = make_repository(bench.folder / "tree")
    if change == "untracked":
        (tree / "new.txt").write_text("new\n")
    else:
        (tree / "note.txt").write_text("second\n")
    if change == "staged":
        subprocess.run(
            [
                *("git", f"--git-dir={tree / '.git'}"),
                *(f"--work-tree={tree}", "add", "note.txt"),
            ],
            env=donor.GIT_ENVIRONMENT,
            check=True,
        )
    sentence = f"The script's repository is not clean. {NOT_OPENED}\n"
    before = bench.files()
    bench.repository = tree
    assert bench.run(inputs) == failed(sentence)
    # As a command, the script looks at the repository it lies in.
    command = run_command(
        tree / "scripts" / SCRIPT.name,
        bench.capfd,
        *("--epuf-dir", inputs.folder, "--out-dir", bench.out_dir),
    )
    assert command == failed(sentence)
    assert not bench.out_dir.exists()
    assert bench.files() == before


def test_repository_that_git_cannot_read(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    inputs = bench.write(make_town())
    sentence = f"Git could not read the script's repository. {NOT_OPENED}"
    bench.repository, clean = bench.folder / "nowhere", bench.repository
    bench.assert_refused(bench.run(inputs), sentence)
    bench.repository = clean
    no_git = donor.GIT_ENVIRONMENT | {"PATH": str(bench.folder / "nowhere")}
    monkeypatch.setattr(donor, "GIT_ENVIRONMENT", no_git)
    bench.assert_refused(bench.run(inputs), sentence)


def test_git_variables_do_not_reach_git(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A clean repository named in the environment can't hide a change."""
    inputs = bench.write(make_town())
    clean = bench.repository
    bench.repository = make_repository(bench.folder / "tree")
    (bench.repository / "new.txt").write_text("new\n")
    monkeypatch.setenv("GIT_DIR", str(clean / ".git"))
    monkeypatch.setenv("GIT_WORK_TREE", str(clean))
    assert bench.run(inputs) == failed(
        f"The script's repository is not clean. {NOT_OPENED}\n"
    )


@pytest.mark.parametrize("whose", ["a person's", "the repository's"])
def test_git_setting_that_hides_a_new_file(
    bench: Bench, monkeypatch: pytest.MonkeyPatch, whose: str
) -> None:
    tree = make_repository(bench.folder / "tree")
    (tree / "new.txt").write_text("new\n")
    personal = bench.folder / "home" / ".config" / "git"
    personal.mkdir(parents=True)
    if whose == "a person's":
        (personal / "ignore").write_text("new.txt\n")
    else:
        with open(tree / ".git" / "config", "a") as settings_file:
            settings_file.write("[status]\n\tshowUntrackedFiles = no\n")
    home = str(bench.folder / "home")
    seen = subprocess.run(
        ["git", "-C", str(tree), "status", "--porcelain"],
        env={"PATH": donor.GIT_ENVIRONMENT["PATH"], "HOME": home},
        capture_output=True,
        check=True,
    )
    assert seen.stdout == b""
    monkeypatch.setenv("HOME", home)
    copy = load_script(SCRIPT)
    with pytest.raises(copy.Refusal, match="is not clean"):
        copy.clean_commit(tree)


def test_command_line(bench: Bench) -> None:
    inputs = bench.write(make_town())
    script = bench.repository / "scripts" / SCRIPT.name
    both = ("--epuf-dir", inputs.folder, "--out-dir", bench.out_dir)
    usage = failed(
        f"The command takes --epuf-dir DIR and --out-dir DIR. {NOT_OPENED}\n"
    )
    for arguments in (
        (),
        both[:2],
        both[2:],
        both[:3],
        (*both, "12345678"),
        (*both, "--input-rows", "1"),
        (*both, "--input-sha256", "0"),
        ("--epuf", inputs.folder, "--out", bench.out_dir),
    ):
        assert run_command(script, bench.capfd, *arguments) == usage
    # A right command goes on to the checks, with the real pins.
    bench.out_dir.mkdir()
    assert run_command(script, bench.capfd, *both) == failed(
        f"The output folder already exists. {NOT_OPENED}\n"
    )
    bench.out_dir.rmdir()
    copy = load_script(script)
    copy.folders_above = donor.folders_above
    copy.free_bytes = donor.free_bytes
    bench.capfd.readouterr()
    code = copy.main([str(argument) for argument in both])
    assert Outcome(code, *bench.capfd.readouterr()) == failed(
        f"{DEMOGRAPHIC} is not the pinned file. {NO_ROW}\n"
    )
    assert not bench.out_dir.exists()


# --------------------------------------------------------------------------
# The same bytes every time
# --------------------------------------------------------------------------
def test_same_bytes_at_any_time_in_any_folder_and_order(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    town = make_town()
    rng = random.Random(2)
    shuffled = town._replace(
        demographic=rng.sample(town.demographic, len(town.demographic)),
        annual=rng.sample(town.annual, len(town.annual)),
    )
    assert shuffled != town
    inputs = bench.write(town)
    cases = [
        (inputs, "first", 1_000_000_000),
        (inputs, "a second folder", 1_700_000_000),
        (bench.write(shuffled, "shuffled"), "third", 1_800_000_000),
        (
            bench.write(town, "ends", line_end="\r\n", spell=quoted),
            "fourth",
            1_900_000_000,
        ),
    ]
    outputs = []
    for case, folder, now in cases:
        with monkeypatch.context() as patch:
            patch.setattr(time, "time", lambda now=now: float(now))
            assert bench.run(case, bench.folder / folder).code == 0
        outputs.append(
            [
                (bench.folder / folder / name).read_bytes()
                for name in (EARLY, FULL, RECORD)
            ]
        )
    assert outputs[1] == outputs[0]
    # The record names the input's hash, so other inputs give another record.
    assert outputs[2][:2] == outputs[3][:2] == outputs[0][:2]
    assert outputs[2][2] != outputs[0][2] != outputs[3][2]


# --------------------------------------------------------------------------
# Every spelling, against the repository's reader
# --------------------------------------------------------------------------
@pytest.mark.parametrize("spelling", SPELLINGS, ids=", ".join)
def test_each_spelling_in_every_field(
    bench: Bench, spelling: Spelling
) -> None:
    """All fields but the quarters, which the reader takes as text."""
    town = make_town()
    respelled = town._replace(
        demographic=[
            [spelled(field, spelling) for field in row]
            for row in town.demographic
        ],
        annual=[
            [*(spelled(field, spelling) for field in row[:3]), row[3]]
            for row in town.annual
        ],
    )
    inputs = bench.write(respelled)
    assert bench.run(inputs).code == 0
    assert_equals_the_repositorys(bench.out_dir, inputs)


EXACT = (0, 1, 7, 10, 1951, 32_767, 99_999_999, 2**31 - 2, 2**31 - 1)


@pytest.mark.parametrize("spelling", SPELLINGS, ids=", ".join)
def test_the_field_reader_is_exact(spelling: Spelling) -> None:
    for number in EXACT:
        field = spelled(str(number), spelling).encode()
        assert donor.whole_number(field, "A field", "a file", 1) == number


@pytest.mark.parametrize(
    "text, number",
    [
        ("12.0", 12),
        ("12.", 12),
        ("0000000001951.00", 1951),
        ("9999999999999999", 10**16 - 1),
        (".0", 0),
        # These two fields are the script's alone: pandas refuses them.
        (' "1951"', 1951),
        ('\t" 1951 "\t', 1951),
    ],
)
def test_the_field_reader_accepts(text: str, number: int) -> None:
    read = donor.whole_number(text.encode(), "A field", "a file", 1)
    assert (type(read), read) == (int, number)


@st.composite
def spelled_files(draw) -> tuple[dict[str, bytes], Town]:
    """Two files with mixed spellings and layouts, and their rows as drawn.

    One person always enters and has a row, whose amount is never spelled in
    plain digits.
    """

    def field(number: int, among: list[Spelling] = SPELLINGS) -> str:
        return spelled(str(number), draw(st.sampled_from(among)))

    first = draw(st.integers(1, 5_000).filter(should_enter))
    others = draw(st.lists(st.integers(1, 5_000), unique=True, max_size=6))
    demographic, annual = [], []
    for person in [first, *(other for other in others if other != first)]:
        demographic.append(
            [
                field(person),
                field(draw(st.integers(0, 2**15 - 1))),
                field(draw(st.integers(0, 2**7 - 1))),
                *(field(draw(st.integers(0, 9))) for _ in range(3)),
            ]
        )
        years = draw(
            st.lists(
                st.integers(1951, 2006),
                unique=True,
                min_size=int(person == first),
                max_size=3,
            )
        )
        for year in years:
            # The first row has its quarters. In a file where no row has
            # them, the repository's reader fails on the empty column.
            quarters = [["4"], ["."], ['"3"'], ['"."'], []]
            annual.append(
                [
                    field(person),
                    field(year),
                    field(
                        draw(st.integers(0, 2**31 - 1)),
                        SPELLINGS if annual else ODD_SPELLINGS,
                    ),
                    *draw(
                        st.sampled_from(quarters if annual else quarters[:4])
                    ),
                ]
            )
    line_ends = draw(st.sampled_from([["\n"], ["\r\n"], ["\n", "\r\n"]]))
    blank = st.sampled_from(["", "", "", "\n", "\r\n", " \t\n", "\t\r\n\n"])
    contents = {}
    for name, header, rows in zip(
        (DEMOGRAPHIC, ANNUAL), HEADERS, (demographic, annual), strict=True
    ):
        names = header.split(",")
        if draw(st.booleans()):
            names = [quoted(column) for column in names]
        text = draw(st.sampled_from(["", "\ufeff"])) + draw(blank)
        for line in (names, *rows):
            text += ",".join(line) + draw(st.sampled_from(line_ends))
            text += draw(blank)
        contents[name] = text.encode()
    return contents, Town(demographic, annual, [first], [])


@settings(
    max_examples=25,
    deadline=None,
    phases=(Phase.explicit, Phase.reuse, Phase.generate, Phase.shrink),
)
@given(files=spelled_files())
def test_mixed_spellings_read_as_in_the_repository(
    files: tuple[dict[str, bytes], Town],
    repository: Path,
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    contents, town = files
    counts = (len(town.demographic), len(town.annual))
    with tempfile.TemporaryDirectory(
        dir=tmp_path_factory.getbasetemp()
    ) as folder:
        inputs = write_contents(Path(folder) / "inputs", contents, counts)
        out_dir = Path(folder) / "out"
        with contextlib.redirect_stdout(io.StringIO()):
            code = donor.run(
                inputs.folder,
                out_dir,
                input_sha256=inputs.sha256,
                input_rows=inputs.rows,
                repository=repository,
            )
        assert code == 0
        assert_equals_the_repositorys(out_dir, inputs)

        # The files hold a field that a reader of plain digits refuses, in a
        # row that the script converts.
        row = town.annual[0]
        assert not is_plain(row[2])
        assert len(ODD_SPELLINGS) == len(SPELLINGS) - 3

        # The comparison fails when that one amount changes.
        old = ",".join(row[:3]).encode()
        other = "8" if float(row[2].strip(' \t"')) == 7 else "7"
        new = ",".join([*row[:2], other]).encode()
        assert contents[ANNUAL].count(old) >= 1
        changed = contents | {ANNUAL: contents[ANNUAL].replace(old, new, 1)}
        others = write_contents(Path(folder) / "changed", changed, counts)
        with pytest.raises(AssertionError, match="row_earnings"):
            assert_equals_the_repositorys(out_dir, others)


#: How many rows pandas reads at a time, from a file of four or six columns.
PIECE = 131_072


@pytest.mark.parametrize("columns", [4, 6])
def test_how_many_rows_pandas_reads_at_a_time(columns: int) -> None:
    """A column with a text has texts in that piece, and numbers after it."""
    rows = ["x" + ",7" * (columns - 1), *[",".join("7" * columns)] * PIECE]
    file = io.StringIO("\n".join([",".join("abcdef"[:columns]), *rows]))
    with pytest.warns(pd.errors.DtypeWarning):
        values = pd.read_csv(file)["a"]
    texts = [isinstance(value, str) for value in values]
    assert texts == [True] * PIECE + [False]


@pytest.mark.parametrize("name", [DEMOGRAPHIC, ANNUAL])
@pytest.mark.parametrize("step", [-2, -1, 0, 1])
def test_a_field_too_many_where_pandas_starts_a_new_piece(
    bench: Bench, name: str, step: int
) -> None:
    """Some versions of pandas drop it from a piece's first row.

    The script refuses it there too, as it does on the rows round that one.
    """
    place, count = PIECE + step, PIECE + 10
    people = range(1, 1 + (count if name == DEMOGRAPHIC else count // 56 + 1))
    demographic = [[str(who), "1950", "1", "39", "8", "4"] for who in people]
    pairs = product(people, range(1951, 2007))
    annual = [
        [str(who), str(year), "7", "4"]
        for who, year in islice(pairs, 56 if name == DEMOGRAPHIC else count)
    ]
    town = Town(demographic, annual, [], [])
    plain = bench.write(town, "plain")
    rows = demographic if name == DEMOGRAPHIC else annual
    assert len(rows) == count
    rows[place].append("4")
    inputs = bench.write(town)
    bench.assert_refused(
        bench.run(inputs),
        f"A row has a wrong number of fields ({name}, line {place + 2}). "
        f"{ROWS_READ}",
    )
    try:
        theirs = repository_arrays(inputs)
    except ValueError:
        # The repository's reader refuses the file as well.
        return
    assert step == 0
    for field, values in repository_arrays(plain).items():
        np.testing.assert_array_equal(theirs[field], values, field)


def test_spellings_in_two_pieces_of_a_file(bench: Bench) -> None:
    """Each file has 200 rows after the edge, and many spellings around it."""
    rng = random.Random(5)
    count = PIECE + 200

    def fields(place: int, *numbers: int) -> list[str]:
        odd = abs(place - PIECE) <= 200
        return [
            spelled(str(number), rng.choice(SPELLINGS)) if odd else str(number)
            for number in numbers
        ]

    ids = rng.sample(range(1, 10**8), count)
    pairs = islice(product(ids, range(1951, 2007)), count)
    town = Town(
        [
            fields(place, person, 1900 + place % 90, 1 + place % 2, 39, 8, 4)
            for place, person in enumerate(ids)
        ],
        [
            [*fields(place, *pair, rng.randrange(2**31)), "4"]
            for place, pair in enumerate(pairs)
        ],
        [],
        [],
    )
    inputs = bench.write(town)
    assert bench.run(inputs).code == 0
    assert_equals_the_repositorys(bench.out_dir, inputs)
    # The record's hash is that of all the bytes, of over a mebibyte here.
    assert (bench.out_dir / FULL).stat().st_size > 2**20
    record = json.loads((bench.out_dir / RECORD).read_text())
    assert record["versions"][FULL]["sha256"] == sha256_of(bench, FULL)


# --------------------------------------------------------------------------
# What later code uses
# --------------------------------------------------------------------------
def test_read_version_refuses_other_bytes(bench: Bench) -> None:
    assert bench.run(bench.write(make_town())).code == 0
    path = bench.out_dir / FULL
    good = sha256_of(bench, FULL)
    assert donor.read_version(str(path), good)._fields == (
        "person_id",
        "birth_year",
        "sex",
        "row_person_id",
        "row_year",
        "row_earnings",
    )
    with pytest.raises(ValueError, match="SHA-256"):
        donor.read_version(path, sha256_of(bench, EARLY))
    path.write_bytes(path.read_bytes() + b"\0")
    with pytest.raises(ValueError, match="SHA-256"):
        donor.read_version(path, good)


def test_read_version_loads_no_pickle(tmp_path: Path) -> None:
    path = tmp_path / FULL
    np.savez(path, person_id=np.array([{}], dtype=object))
    sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
    with pytest.raises(ValueError, match="allow_pickle"):
        donor.read_version(path, sha256)


def repository_matrix(inputs: Inputs) -> gate.EPUFMatrix:
    """What ``epuf_matrix`` returns for the people who enter."""
    with repository_pins(inputs):
        parts = [
            gate.epuf_matrix(part, data_dir=inputs.folder)
            for part in (gate.TRAIN, gate.DEV)
        ]
    fields = ("person_id", "birth_year", "sex", "earnings")
    joined = [
        np.concatenate([getattr(part, name) for part in parts])
        for name in fields
    ]
    order = np.argsort(joined[0], kind="stable")
    keep = [split(H1_SALT, int(joined[0][row])) == 0 for row in order]
    return gate.EPUFMatrix(*(values[order][keep] for values in joined))


def donor_matrix(bench: Bench, inputs: Inputs):
    assert bench.run(inputs).code == 0
    version = donor.read_version(bench.out_dir / FULL, sha256_of(bench, FULL))
    return donor.career_matrix(version)


def assert_same_matrix(ours, theirs: gate.EPUFMatrix) -> None:
    for name in ("person_id", "birth_year", "sex", "earnings"):
        left, right = getattr(ours, name), getattr(theirs, name)
        assert (left.dtype, left.shape) == (right.dtype, right.shape), name
        assert left.tobytes() == right.tobytes(), name


@pytest.mark.parametrize("spell", [str, quoted])
def test_career_matrix_equals_the_repositorys(
    bench: Bench, spell: Callable[[str], str]
) -> None:
    town = make_town()
    zero = annual_row(town.entering[0], amount="0")
    inputs = bench.write(
        town._replace(annual=[*town.annual, zero]), spell=spell
    )
    ours = donor_matrix(bench, inputs)
    assert ours.earnings.shape == (6, 56) and ours.earnings.any()
    assert_same_matrix(ours, repository_matrix(inputs))


def test_career_matrix_refuses_a_version_without_a_late_row(
    bench: Bench,
) -> None:
    town = make_town()
    early = [row for row in town.annual if int(row[1]) <= 1988]
    assert bench.run(bench.write(town._replace(annual=early))).code == 0
    for name in (EARLY, FULL):
        path = bench.out_dir / name
        version = donor.read_version(path, sha256_of(bench, name))
        with pytest.raises(ValueError, match="needs the version through 2006"):
            donor.career_matrix(version)


# --------------------------------------------------------------------------
# The two career fills, refitted
# --------------------------------------------------------------------------
#: Invented caps, one a year.
CAPS = np.array([4_000 + 1_500 * place for place in range(56)], np.float64)


def make_workers(entering: int, seed: int = 3) -> Town:
    """People born from 1915 to 1979, most with earnings in the 1990s."""
    rng = random.Random(seed)
    demographic, annual, enter, left_out = [], [], [], []
    for person in rng.sample(range(10_000_000, 100_000_000), 4 * entering):
        if len(enter) == entering:
            break
        (enter if should_enter(person) else left_out).append(person)
        birth_year = rng.randrange(1915, 1980)
        sex = 3 if rng.random() < 0.02 else rng.randrange(1, 3)
        demographic.append(
            [str(person), str(birth_year), str(sex), "39", "8", "4"]
        )
        level = rng.uniform(0.1, 1.1)
        for year in range(max(1951, birth_year + 18), 2007):
            if year - birth_year <= 80 and rng.random() < 0.8:
                share = min(1.0, level * rng.uniform(0.6, 1.4))
                amount = max(1, int(share * CAPS[year - 1951]))
                annual.append([str(person), str(year), str(amount), "4"])
    assert len(enter) == entering
    return Town(demographic, annual, enter, left_out)


def with_zero_rows(town: Town) -> Town:
    """The town with a row of zero in each person's first year without one."""
    years = {row[0]: set() for row in town.demographic}
    for row in town.annual:
        years[row[0]].add(int(row[1]))
    zeros = [
        annual_row(
            person,
            str(next(year for year in range(1951, 2007) if year not in had)),
            "0",
        )
        for person, had in years.items()
        if len(had) < 56
    ]
    assert len(zeros) >= 400
    return town._replace(annual=[*town.annual, *zeros])


def fitted_bytes(
    person_id: np.ndarray,
    birth_year: np.ndarray,
    sex: np.ndarray,
    earnings: np.ndarray,
) -> tuple[bytes, bytes]:
    """Both career fills, fitted on these people, as bytes."""
    from populace_dynamics.estimates import epuf_fill

    person_id, birth_year, sex = (
        np.asarray(values, dtype=np.int64)
        for values in (person_id, birth_year, sex)
    )
    shares = earnings / CAPS[None, :]
    odd_forest, _ = epuf_fill.BySexFill.fit(
        epuf_fill.OddForestFill,
        shares,
        gate.YEARS,
        birth_year,
        sex,
        tuple(range(1991, 2006)),
        person_id,
        n_units=3_000_000,
        n_trees=10,
        min_leaf=15,
        max_features=0.8,
        seed=0,
        n_jobs=1,
    )
    pre_donor, _ = epuf_fill.PreDonorFill.fit(
        shares,
        np.asarray(gate.YEARS),
        birth_year,
        sex,
        person_id,
        k=3,
        birth_years=(1905, 1985),
        bank_size=100_000,
    )
    return odd_forest.to_bytes(), pre_donor.to_bytes()


@pytest.mark.parametrize("case", ["plain", "quoted", "zero rows"])
def test_both_fills_refit_to_the_same_bytes(bench: Bench, case: str) -> None:
    town = make_workers(400)
    options = {}
    if case == "quoted":
        options = {"spell": quoted, "line_end": "\r\n"}
    elif case == "zero rows":
        town = with_zero_rows(town)
    inputs = bench.write(town, **options)
    ours = donor_matrix(bench, inputs)
    theirs = repository_matrix(inputs)
    assert ours.earnings.shape == (400, 56)
    assert (ours.earnings <= CAPS).all()
    fields = ("person_id", "birth_year", "sex", "earnings")
    from_ours = fitted_bytes(*(getattr(ours, name) for name in fields))
    from_theirs = fitted_bytes(*(getattr(theirs, name) for name in fields))
    assert from_ours[0] == from_theirs[0]
    assert from_ours[1] == from_theirs[1]

    if case != "plain":
        return
    # The comparison can fail: without ten of the men, both fills change.
    men = np.flatnonzero((ours.sex == 1) & ours.earnings.any(axis=1))
    keep = np.ones(400, dtype=bool)
    keep[men[:10]] = False
    assert keep.sum() == 390
    fewer = fitted_bytes(*(getattr(ours, name)[keep] for name in fields))
    assert fewer[0] != from_ours[0]
    assert fewer[1] != from_ours[1]
