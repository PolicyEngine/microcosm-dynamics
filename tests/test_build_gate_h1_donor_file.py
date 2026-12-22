"""Tests of ``scripts/build_gate_h1_donor_file.py``, on invented files only.

Every person, year of birth, amount, cap and file here is made up by the test
that uses it, and lives in that test's temporary folder.
"""

from __future__ import annotations

import ast
import contextlib
import errno
import hashlib
import importlib.util
import io
import json
import os
import random
import re
import runpy
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Iterable, Iterator
from fractions import Fraction
from itertools import product
from pathlib import Path
from types import ModuleType
from typing import NamedTuple

import numpy as np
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
#: What the script says of a file whose layout it refuses, after its name.
ODD_LAYOUT = (
    "has a quote, a line end or an exponent in a place the script doesn't "
    "read."
)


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


def expected_arrays(
    demographic: list[list[str]], annual: list[list[str]], last_year: int
) -> dict[str, np.ndarray]:
    """One version's six arrays, by sorting plain tuples."""
    people = sorted(
        (int(row[0]), int(row[1]), int(row[2]))
        for row in demographic
        if should_enter(int(row[0]))
    )
    rows = sorted(
        (int(row[0]), int(row[1]), int(row[2]))
        for row in annual
        if should_enter(int(row[0])) and int(row[1]) <= last_year
    )
    return {
        "person_id": np.array([row[0] for row in people], np.int32),
        "birth_year": np.array([row[1] for row in people], np.int16),
        "sex": np.array([row[2] for row in people], np.int8),
        "row_person_id": np.array([row[0] for row in rows], np.int32),
        "row_year": np.array([row[1] for row in rows], np.int16),
        "row_earnings": np.array([row[2] for row in rows], np.int32),
    }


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
            years = (
                [1951, 1988, 1989, 2006],
                [],
                rng.sample(others, 6),
            )[place]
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


def point_after_the_first_digit(digits: str) -> str:
    return f"{digits[0]}.{digits[1:]}e{len(digits) - 1}"


def zeros_as_an_exponent(digits: str) -> str:
    short = digits.rstrip("0") or "0"
    return f"{short}e{len(digits) - len(short)}"


#: Ways to spell a number that is given as plain digits.
NUMBER_SPELLINGS: dict[str, Callable[[str], str]] = {
    "plain": str,
    "leading zeros": lambda digits: f"000{digits}",
    "hundreds of leading zeros": lambda digits: "0" * 400 + digits,
    "plus sign": lambda digits: f"+{digits}",
    "point": lambda digits: f"{digits}.",
    "zero fraction": lambda digits: f"{digits}.0",
    "long zero fraction": lambda digits: f"{digits}." + "0" * 60,
    "zero exponent": lambda digits: f"{digits}e0",
    "capital exponent with a plus": lambda digits: f"{digits}E+00",
    "zeros as an exponent": zeros_as_an_exponent,
    "point and exponent": point_after_the_first_digit,
    "leading point": lambda digits: f".{digits}e{len(digits)}",
    "all of them": lambda digits: "+00" + point_after_the_first_digit(digits),
}

#: Ways to put a number in a field.
FIELD_SPELLINGS: dict[str, Callable[[str], str]] = {
    "bare": str,
    "spaces": lambda text: f"  {text} ",
    "tabs": lambda text: f"\t{text}\t",
    "quotes": quoted,
    "blanks in quotes": lambda text: f'" \t{text}\t  "',
    "blanks after quotes": lambda text: f'"{text}" \t',
}

Spelling = tuple[str, str]
SPELLINGS: list[Spelling] = list(product(NUMBER_SPELLINGS, FIELD_SPELLINGS))


def spelled(digits: str, spelling: Spelling) -> str:
    number, field = spelling
    return FIELD_SPELLINGS[field](NUMBER_SPELLINGS[number](digits))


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


def repository_arrays(
    inputs: Inputs, last_year: int = 2006
) -> dict[str, np.ndarray]:
    """What the repository's reader returns, cut to the people who enter."""
    with repository_pins(inputs):
        people = epuf.read_demographic(data_dir=inputs.folder)
        rows = epuf.read_annual(data_dir=inputs.folder)
    people = people[[should_enter(person) for person in people["person_id"]]]
    rows = rows[
        [
            should_enter(person) and year <= last_year
            for person, year in zip(
                rows["person_id"], rows["year"], strict=True
            )
        ]
    ]
    people = people.sort_values("person_id")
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
    for name, last_year in ((EARLY, 1988), (FULL, 2006)):
        assert_arrays(out_dir / name, repository_arrays(inputs, last_year))


# --------------------------------------------------------------------------
# Repositories, and running the script
# --------------------------------------------------------------------------
def make_repository(folder: Path) -> Path:
    """A clean repository that holds a copy of the script and one note.

    Every command names the new repository, so none can reach another one.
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

    def everything_but(self, inputs: Inputs) -> dict[str, bytes]:
        """Each file in the test's folder, apart from the inputs."""
        return {
            str(path.relative_to(self.folder)): path.read_bytes()
            for path in self.folder.rglob("*")
            if path.is_file() and inputs.folder not in path.parents
        }

    def assert_refused(
        self, outcome: Outcome, sentence: str, inputs: Inputs, town: Town
    ) -> None:
        """A failure: its one sentence, no file, and nothing let slip."""
        assert outcome == Outcome(1, "", sentence + "\n")
        assert not os.path.lexists(self.out_dir)
        assert self.everything_but(inputs) == {}
        printed = [outcome.out.encode(), outcome.err.encode()]
        assert traces(left_out_numbers(town), printed) == set()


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
    for name, last_year in ((EARLY, 1988), (FULL, 2006)):
        assert_arrays(
            bench.out_dir / name,
            expected_arrays(town.demographic, town.annual, last_year),
        )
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
    town = make_town()
    inputs = bench.write(town)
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

    def write(self, content) -> None:
        self.notes.append(bytes(content))
        self.handle.write(content)

    def __getattr__(self, name: str):
        return getattr(self.handle, name)


@pytest.mark.parametrize("spell", [str, quoted])
def test_nothing_left_out_escapes_a_good_run(
    bench: Bench,
    monkeypatch: pytest.MonkeyPatch,
    spell: Callable[[str], str],
) -> None:
    town = make_town()
    inputs = bench.write(town, spell=spell)
    written: dict[str, list[bytes]] = {}

    def spying_open(path, mode):
        handle = open(path, mode)
        if mode == "rb":
            return handle
        return Spy(handle, written.setdefault(Path(path).name, []))

    monkeypatch.setattr(donor, "open", spying_open, raising=False)
    outcome = bench.run(inputs)
    assert outcome.code == 0
    printed = [outcome.out.encode(), outcome.err.encode()]
    files = bench.everything_but(inputs)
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


#: No whole number of zero or more, in characters that a row may hold.
NOT_WHOLE_NUMBERS = {
    "an empty field": "",
    "spaces only": " \t ",
    "empty quotes": '""',
    "spaces in quotes": '"  "',
    "a fraction": "1951.5",
    "a fraction with an exponent": "1.9515e3",
    "a fraction in quotes": '"0.5"',
    "a space inside": "19 51",
    "a space after the sign": "+ 1951",
    "two signs": "++1951",
    "two points": "19.5.1",
    "a point alone": ".",
    "a sign alone": "+",
    "an exponent alone": "e3",
    "an exponent without digits": "1e",
    "an exponent with a sign only": "1e+",
    "more than a float holds": "1e400",
    "an endless exponent": "1e999999999",
    "5,000 nines": "9" * 5000,
    "5,000 nines and a point": "9" * 5000 + ".",
}
#: No such number either, and with a quote in a place no row may have one.
MISPLACED_QUOTES = {
    "a quote on the left": '"1951',
    "a quote on the right": '1951"',
    "a quote alone": '"',
    "two pairs of quotes": '""1951""',
    "three pairs of quotes": '"""1951"""',
    "text after a closing quote": '"19"51',
    "a quote inside": '19"51',
}
#: No such number either, and with a character that no row may hold.
UNREADABLE_NUMBERS = {
    "a minus sign": "-1951",
    "minus zero": "-0",
    "single quotes": "'1951'",
    "an underscore": "1_951",
    "a hexadecimal number": "0x10",
    "a letter inside": "19x51",
    "a letter alone": "M",
    "infinity": "inf",
    "not a number": "nan",
    "full-width digits": "\uff11\uff19\uff15\uff11",
    "a no-break space": "\u00a01951",
    "a vertical tab": "\v1951",
    "a form feed": "1951\f",
    "a zero byte": "1951\0",
}
#: What left-out people's fields hold: nothing that converts.
JUNK = ("", "1.5", "+", ".", "1e")
TOO_LARGE_ID = find_person(True, 2**31)


def annual_row(
    person: object, year: str = "1970", amount: str = "500000000"
) -> list[str]:
    return [str(person), year, amount, "4"]


#: Each field the script converts: its file, its name in a sentence, and a
#: row that holds a given text there and is right otherwise.
CONVERTED_FIELDS: dict[
    str, tuple[str, str, Callable[[Town, str], list[str]]]
] = {
    "demographic id": (
        DEMOGRAPHIC,
        "An id",
        lambda town, text: newcomer(person=text),
    ),
    "birth year": (
        DEMOGRAPHIC,
        "A birth year",
        lambda town, text: newcomer(birth_year=text),
    ),
    "sex": (DEMOGRAPHIC, "A sex", lambda town, text: newcomer(sex=text)),
    "annual id": (ANNUAL, "An id", lambda town, text: annual_row(text)),
    "year": (
        ANNUAL,
        "A year",
        lambda town, text: annual_row(town.entering[0], text),
    ),
    "left-out person's year": (
        ANNUAL,
        "A year",
        lambda town, text: annual_row(town.left_out[0], text),
    ),
    "earnings": (
        ANNUAL,
        "An earnings amount",
        lambda town, text: annual_row(town.entering[0], amount=text),
    ),
}


def with_row(town: Town, name: str, row: list[str]) -> tuple[Town, int]:
    """The town with one more row, after good ones, and that row's line."""
    if name == DEMOGRAPHIC:
        rows = [*town.demographic, row]
        return town._replace(demographic=rows), len(rows) + 1
    return (
        town._replace(annual=[*town.annual[:50], row, *town.annual[50:]]),
        52,
    )


@pytest.mark.parametrize("field", CONVERTED_FIELDS)
@pytest.mark.parametrize("text", NOT_WHOLE_NUMBERS)
def test_field_that_holds_no_whole_number(
    bench: Bench, field: str, text: str
) -> None:
    town = make_town()
    name, what, row = CONVERTED_FIELDS[field]
    changed, line = with_row(town, name, row(town, NOT_WHOLE_NUMBERS[text]))
    inputs = bench.write(changed)
    bench.assert_refused(
        bench.run(inputs),
        f"{what} is not a plain decimal integer ({name}, line {line}). "
        f"{ROWS_READ}",
        inputs,
        town,
    )


@pytest.mark.parametrize("field", CONVERTED_FIELDS)
@pytest.mark.parametrize("text", UNREADABLE_NUMBERS)
def test_field_with_an_unreadable_character(
    bench: Bench, field: str, text: str
) -> None:
    """The first pass over the file finds it, before any row is read."""
    town = make_town()
    name, _, row = CONVERTED_FIELDS[field]
    changed, _ = with_row(town, name, row(town, UNREADABLE_NUMBERS[text]))
    inputs = bench.write(changed)
    bench.assert_refused(
        bench.run(inputs),
        f"{name} holds a character the script doesn't read. {NO_ROW}",
        inputs,
        town,
    )


@pytest.mark.parametrize("field", CONVERTED_FIELDS)
@pytest.mark.parametrize("text", MISPLACED_QUOTES)
def test_field_with_a_misplaced_quote(
    bench: Bench, field: str, text: str
) -> None:
    """The first pass over the file finds it, before any row is read."""
    town = make_town()
    name, _, row = CONVERTED_FIELDS[field]
    changed, _ = with_row(town, name, row(town, MISPLACED_QUOTES[text]))
    inputs = bench.write(changed)
    bench.assert_refused(
        bench.run(inputs), f"{name} {ODD_LAYOUT} {NO_ROW}", inputs, town
    )


@pytest.mark.parametrize(
    "text", NOT_WHOLE_NUMBERS | MISPLACED_QUOTES | UNREADABLE_NUMBERS
)
def test_the_field_reader_refuses_by_itself(text: str) -> None:
    texts = NOT_WHOLE_NUMBERS | MISPLACED_QUOTES | UNREADABLE_NUMBERS
    field = texts[text].encode()
    with pytest.raises(donor.Refusal) as refused:
        donor.whole_number(field, "A field", "a file", 7)
    assert str(refused.value) == (
        "A field is not a plain decimal integer (a file, line 7)."
    )
    assert refused.value.__cause__ is None
    assert refused.value.__context__ is None


BAD_DEMOGRAPHIC_ROWS: list[tuple[Callable[[Town], list[str]], str]] = [
    (lambda town: newcomer()[:5], "A row has a wrong number of fields"),
    (lambda town: [*newcomer(), "4"], "A row has a wrong number of fields"),
    (lambda town: ['""'], "A row has a wrong number of fields"),
    (lambda town: [""] * 6, "An id is not a plain decimal integer"),
    (
        lambda town: newcomer(person=str(town.entering[0])),
        "A person appears twice",
    ),
    (
        lambda town: newcomer(person=str(town.left_out[0])),
        "A person appears twice",
    ),
    (
        lambda town: newcomer(person=f'" +0{town.entering[0]}.0"'),
        "A person appears twice",
    ),
    (
        lambda town: newcomer(person=str(TOO_LARGE_ID)),
        "An id is too large",
    ),
    (
        lambda town: newcomer(birth_year="32768"),
        "A birth year is too large",
    ),
    (lambda town: newcomer(birth_year="1e300"), "A birth year is too large"),
    (lambda town: newcomer(sex="128"), "A sex is too large"),
    (lambda town: newcomer(sex="256"), "A sex is too large"),
    (lambda town: newcomer(sex='"1.28e2"'), "A sex is too large"),
    (lambda town: newcomer(sex="9" * 300), "A sex is too large"),
]

BAD_ANNUAL_ROWS: list[tuple[Callable[[Town], list[str]], str]] = [
    (
        lambda town: annual_row(town.entering[0])[:2],
        "A row has a wrong number of fields",
    ),
    (
        lambda town: [*annual_row(town.left_out[0]), ""],
        "A row has a wrong number of fields",
    ),
    (lambda town: ['""'], "A row has a wrong number of fields"),
    (lambda town: [""] * 4, "An id is not a plain decimal integer"),
    *(
        (
            lambda town, year=year, who=who: annual_row(
                getattr(town, who)[0], year
            ),
            "A year is outside 1951 to 2006",
        )
        for year in ("1950", "2007", "0", "1e300")
        for who in ("entering", "left_out")
    ),
    *(
        (
            lambda town, person=person: annual_row(person),
            "A person is not in the demographic file",
        )
        for person in (NEWCOMER, OUTSIDER)
    ),
    *(
        (
            lambda town, amount=amount: annual_row(
                town.entering[0], amount=amount
            ),
            "An earnings amount is too large",
        )
        for amount in ("2147483648", '"2147483648.0"', "1e300")
    ),
]


@pytest.mark.parametrize("bad_row, rule", BAD_DEMOGRAPHIC_ROWS)
def test_bad_demographic_row(
    bench: Bench, bad_row: Callable[[Town], list[str]], rule: str
) -> None:
    town = make_town()
    good = town.demographic
    changed = town._replace(demographic=[*good, bad_row(town)])
    inputs = bench.write(changed)
    bench.assert_refused(
        bench.run(inputs),
        f"{rule} ({DEMOGRAPHIC}, line {len(good) + 2}). {ROWS_READ}",
        inputs,
        town,
    )


@pytest.mark.parametrize("bad_row, rule", BAD_ANNUAL_ROWS)
def test_bad_annual_row(
    bench: Bench, bad_row: Callable[[Town], list[str]], rule: str
) -> None:
    town = make_town()
    good = town.annual
    changed = town._replace(annual=[*good[:50], bad_row(town), *good[50:]])
    inputs = bench.write(changed)
    bench.assert_refused(
        bench.run(inputs),
        f"{rule} ({ANNUAL}, line 52). {ROWS_READ}",
        inputs,
        town,
    )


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
    expected = expected_arrays(changed.demographic, changed.annual, 2006)
    assert NEWCOMER in expected["person_id"]
    assert NEWCOMER in expected["row_person_id"]
    assert_arrays(bench.out_dir / FULL, expected)
    assert_equals_the_repositorys(bench.out_dir, inputs)


def test_two_rows_for_one_year(bench: Bench) -> None:
    town = make_town()
    row = next(row for row in town.annual if int(row[0]) == town.entering[0])
    again = [*row[:2], "500000000", "4"]
    inputs = bench.write(town._replace(annual=[*town.annual, again]))
    bench.assert_refused(
        bench.run(inputs),
        f"{ANNUAL} has two rows for one person and year. {ROWS_READ}",
        inputs,
        town,
    )


@pytest.mark.parametrize(
    "place, header",
    [
        (0, "ID,YOB,SEX,TOT_COV_EARN3750,QC3750"),
        (0, "ID,SEX,YOB,TOT_COV_EARN3750,QC3750,QC5152"),
        (0, HEADERS[0] + ","),
        (0, "\ufeff\ufeff" + HEADERS[0]),
        (0, HEADERS[0].replace("ID", "'ID'")),
        (0, HEADERS[0].replace("ID", '""ID""')),
        (0, HEADERS[0].replace("ID", '"ID')),
        (0, HEADERS[0].lower()),
        (1, "ID,YEAR,ANNUAL_EARNINGS,ANNUAL_QTRS"),
        (1, ""),
        (1, '""'),
        (1, HEADERS[1] + " " * 1_000),
        # pandas takes a blank for a part of the name.
        (0, HEADERS[0] + "\t"),
        (0, HEADERS[0].replace(",TOT", ", TOT")),
        (0, HEADERS[0].replace("SEX", '" SEX"')),
        (1, " " + HEADERS[1]),
        (1, HEADERS[1].replace("ANNUAL_QTRS", '"ANNUAL_QTRS" ')),
        (1, " " * 1_001 + "\n" + HEADERS[1]),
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
        bench.run(inputs),
        f"{name} has a wrong header. {NO_ROW}",
        inputs,
        town,
    )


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


def write_town_contents(
    bench: Bench, town: Town, change: Callable[[bytes], bytes]
) -> Inputs:
    """Write a town's files, each one's bytes changed by ``change``."""
    contents = {
        name: change(content) for name, content in town_contents(town).items()
    }
    counts = (len(town.demographic), len(town.annual))
    return write_contents(bench.folder / "inputs", contents, counts)


def assert_town_was_written(bench: Bench, town: Town) -> None:
    for name, last_year in ((EARLY, 1988), (FULL, 2006)):
        assert_arrays(
            bench.out_dir / name,
            expected_arrays(town.demographic, town.annual, last_year),
        )


LAYOUTS: dict[str, Callable[[bytes], bytes]] = {
    "byte-order mark": lambda content: b"\xef\xbb\xbf" + content,
    "byte-order mark, then a blank line": lambda content: (
        b"\xef\xbb\xbf\n" + content
    ),
    "byte-order mark, then a quote": lambda content: (
        b"\xef\xbb\xbf" + content.replace(b"ID", b'"ID"', 1)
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
    town = make_town()
    inputs = write_town_contents(bench, town, LAYOUTS[layout])
    assert bench.run(inputs).code == 0
    assert_town_was_written(bench, town)
    assert_equals_the_repositorys(bench.out_dir, inputs)


def test_header_names_in_quotes(bench: Bench) -> None:
    town = make_town()
    headers = tuple(
        ",".join(map(quoted, header.split(","))) for header in HEADERS
    )
    assert bench.run(bench.write(town, headers=headers)).code == 0
    assert_town_was_written(bench, town)


def test_line_of_the_longest_length_before_the_header(bench: Bench) -> None:
    """One more byte is too many: ``test_wrong_header`` has such a line."""
    town = make_town()
    headers = tuple(" " * 999 + "\n" + header for header in HEADERS)
    assert bench.run(bench.write(town, headers=headers)).code == 0


@pytest.mark.parametrize("name", [DEMOGRAPHIC, ANNUAL])
def test_line_numbers_count_blank_lines(bench: Bench, name: str) -> None:
    """The bad row is the last, after three blank lines for each line end."""
    town = make_town()
    rows = town.demographic if name == DEMOGRAPHIC else town.annual
    inputs = write_town_contents(
        bench,
        town,
        lambda content: (
            b"\xef\xbb\xbf \n"
            + content.replace(b"\n", b"\n\n\t\r\n \n")
            + b"1e,1970\n"
        ),
    )
    line = 1 + 4 * (len(rows) + 1) + 1
    if name == ANNUAL:
        # Take the bad row out of the first file, so the second one's counts.
        path = inputs.folder / DEMOGRAPHIC
        content = path.read_bytes().removesuffix(b"1e,1970\n")
        path.write_bytes(content)
        inputs.sha256[DEMOGRAPHIC] = hashlib.sha256(content).hexdigest()
    bench.assert_refused(
        bench.run(inputs),
        f"A row has a wrong number of fields ({name}, line {line}). "
        f"{ROWS_READ}",
        inputs,
        town,
    )


@pytest.mark.parametrize("place", [0, 1])
def test_file_without_a_line_end(
    bench: Bench, monkeypatch: pytest.MonkeyPatch, place: int
) -> None:
    """No read of it takes more than a block."""
    town = make_town()
    contents = town_contents(town)
    name = (DEMOGRAPHIC, ANNUAL)[place]
    contents[name] = HEADERS[place].encode() + b"," * (2 * BLOCK)
    inputs = write_contents(bench.folder / "inputs", contents, (27, 1))
    sizes = []

    class Measured(Spy):
        """A file handle that notes how much each read returns."""

        def read(self, size: int) -> bytes:
            sizes.append(len(content := self.handle.read(size)))
            return content

        def readline(self, *limit: int) -> bytes:
            sizes.append(len(content := self.handle.readline(*limit)))
            return content

    monkeypatch.setattr(
        donor, "open", lambda *how: Measured(open(*how), []), raising=False
    )
    bench.assert_refused(
        bench.run(inputs),
        f"{name} has a wrong header. {NO_ROW}",
        inputs,
        town,
    )
    assert max(sizes) == BLOCK


# --------------------------------------------------------------------------
# Characters that no row may hold
# --------------------------------------------------------------------------
#: How many bytes the first pass takes at a time, after the header line.
BLOCK = donor.BLOCK_BYTES

FORBIDDEN = {
    "minus sign": b"-",
    "letter": b"x",
    "vertical tab": b"\v",
    "form feed": b"\f",
    "zero byte": b"\0",
    "end-of-file byte": b"\x1a",
    "byte above 127": b"\xb7",
}
#: Where the byte goes, counted from the first byte after the header line of
#: a file with two whole blocks and a part of a third.
PLACES = {
    "the first after the header": 0,
    "the last of a block": BLOCK - 1,
    "the first of the next block": BLOCK,
    "near the end of the file": 2 * BLOCK + 990,
    "the last of the file": 2 * BLOCK + 999,
}


def long_contents(town: Town) -> dict[str, bytes]:
    """The town's files, each made long by blank lines after its rows."""
    long = {}
    for (name, content), header in zip(
        town_contents(town).items(), HEADERS, strict=True
    ):
        size = len(header) + 1 + 2 * BLOCK + 1_000
        long[name] = content.ljust(size, b"\n")
    return long


def run_and_count_openings(
    bench: Bench, monkeypatch: pytest.MonkeyPatch, inputs: Inputs
) -> tuple[Outcome, list[str]]:
    opened = []

    def noting_open(path, mode):
        opened.append(Path(path).name)
        return open(path, mode)

    with monkeypatch.context() as patch:
        patch.setattr(donor, "open", noting_open, raising=False)
        return bench.run(inputs), opened


@pytest.mark.parametrize("name", [DEMOGRAPHIC, ANNUAL])
@pytest.mark.parametrize(
    "character, place",
    [
        *((character, "near the end of the file") for character in FORBIDDEN),
        *(
            (character, place)
            for character in ("letter", "end-of-file byte")
            for place in PLACES
            if place != "near the end of the file"
        ),
    ],
)
def test_forbidden_character_anywhere(
    bench: Bench,
    monkeypatch: pytest.MonkeyPatch,
    name: str,
    character: str,
    place: str,
) -> None:
    """It is refused before either file is opened again to read its rows."""
    town = make_town()
    contents = long_contents(town)
    content = bytearray(contents[name])
    first = content.index(b"\n") + 1
    content[first + PLACES[place]] = FORBIDDEN[character][0]
    assert len(content) == len(contents[name])
    contents[name] = bytes(content)
    inputs = write_contents(bench.folder / "inputs", contents, (27, 90))
    outcome, opened = run_and_count_openings(bench, monkeypatch, inputs)
    bench.assert_refused(
        outcome,
        f"{name} holds a character the script doesn't read. {NO_ROW}",
        inputs,
        town,
    )
    assert opened == [DEMOGRAPHIC, ANNUAL][: 1 + (name == ANNUAL)]


def test_the_same_long_files_without_a_forbidden_character(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    town = make_town()
    counts = (len(town.demographic), len(town.annual))
    inputs = write_contents(
        bench.folder / "inputs", long_contents(town), counts
    )
    outcome, opened = run_and_count_openings(bench, monkeypatch, inputs)
    assert outcome.code == 0
    assert opened[:4] == [DEMOGRAPHIC, ANNUAL] * 2
    assert_town_was_written(bench, town)


def test_every_byte_is_either_read_or_refused(tmp_path: Path) -> None:
    read = set()
    for value in range(256):
        # Twice, because one quote alone has its own refusal.
        content = (
            HEADERS[1].encode() + b"\n1,1970,5,4\n1,1970," + bytes([value] * 2)
        )
        path = tmp_path / "file"
        path.write_bytes(content)
        try:
            donor.check_pinned_file(
                path,
                ANNUAL,
                hashlib.sha256(content).hexdigest(),
                HEADERS[1].encode(),
            )
        except donor.Refusal as refusal:
            assert str(refusal) == (
                f"{ANNUAL} holds a character the script doesn't read."
            )
        else:
            read.add(value)
    assert read == set(b'0123456789," \t\r\n.+eE')


# --------------------------------------------------------------------------
# Quotes, line ends and exponents in places that no row may have them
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
    "text after a closing quote": lambda rows: in_quotes(rows, b'%b"0', b""),
    "a blank after a plus sign's exponent": lambda rows: in_quotes(
        rows, b"+%bE 0"
    ),
    "a tab after a small one": lambda rows: in_quotes(rows, b"+%be\t+0"),
}


def in_quotes(rows: bytes, inside: bytes, close: bytes = b'"') -> bytes:
    """The rows with their second field quoted, in a row and in the last."""
    lines = rows.splitlines(keepends=True)
    for place in (3, -1):
        first, second, rest = lines[place].split(b",", 2)
        if inside.startswith(b'%b"'):
            # The text after the quote is the number's own last digit.
            second, inside_now = second[:-1], b'%b"' + second[-1:]
        else:
            inside_now = inside
        field = b'"' + inside_now % second + close
        lines[place] = b",".join([first, field, rest])
    return b"".join(lines)


def with_rows(content: bytes, change: Callable[[bytes], bytes]) -> bytes:
    header, line_end, rows = content.partition(b"\n")
    return header + line_end + change(rows)


@pytest.mark.parametrize("name", [DEMOGRAPHIC, ANNUAL])
@pytest.mark.parametrize("layout", ODD_LAYOUTS)
def test_layout_that_only_the_repositorys_reader_accepts(
    bench: Bench, monkeypatch: pytest.MonkeyPatch, name: str, layout: str
) -> None:
    """It is refused before either file is opened again to read its rows."""
    town = make_town()
    contents = town_contents(town)
    contents[name] = with_rows(contents[name], ODD_LAYOUTS[layout])
    counts = (len(town.demographic), len(town.annual))
    inputs = write_contents(bench.folder / "inputs", contents, counts)
    theirs = repository_arrays(inputs)
    for member, values in expected_arrays(
        town.demographic, town.annual, 2006
    ).items():
        np.testing.assert_array_equal(theirs[member], values, member)
    outcome, opened = run_and_count_openings(bench, monkeypatch, inputs)
    bench.assert_refused(
        outcome, f"{name} {ODD_LAYOUT} {NO_ROW}", inputs, town
    )
    assert opened == [DEMOGRAPHIC, ANNUAL][: 1 + (name == ANNUAL)]


@pytest.mark.parametrize(
    "quarters, reader_accepts",
    [
        ('"4\n"', True),
        ('"\r4"', True),
        ('"4"4', True),
        ('"4,1"', False),
        ('4"', False),
        ('4""', False),
    ],
)
def test_odd_layout_of_a_field_that_is_never_converted(
    bench: Bench, quarters: str, reader_accepts: bool
) -> None:
    town = make_town()
    town.annual[7][3] = quarters
    inputs = bench.write(town)
    if reader_accepts:
        assert len(repository_arrays(inputs)["row_year"]) == sum(
            should_enter(int(row[0])) for row in town.annual
        )
    else:
        with pytest.raises(ValueError, match="invalid literal"):
            repository_arrays(inputs)
    bench.assert_refused(
        bench.run(inputs), f"{ANNUAL} {ODD_LAYOUT} {NO_ROW}", inputs, town
    )


@pytest.mark.parametrize("name", [DEMOGRAPHIC, ANNUAL])
def test_field_too_many_that_only_the_repositorys_reader_accepts(
    bench: Bench, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """pandas takes the first field of each row for a row's label."""
    town = make_town()
    contents = town_contents(town)
    contents[name] = with_rows(
        contents[name],
        lambda rows: b"".join(
            b"9," + row for row in rows.splitlines(keepends=True)
        ),
    )
    counts = (len(town.demographic), len(town.annual))
    inputs = write_contents(bench.folder / "inputs", contents, counts)
    theirs = repository_arrays(inputs)
    for member, values in expected_arrays(
        town.demographic, town.annual, 2006
    ).items():
        np.testing.assert_array_equal(theirs[member], values, member)
    outcome, opened = run_and_count_openings(bench, monkeypatch, inputs)
    bench.assert_refused(
        outcome,
        f"{name} has a wrong number of fields in its first row. {NO_ROW}",
        inputs,
        town,
    )
    assert opened == [DEMOGRAPHIC, ANNUAL][: 1 + (name == ANNUAL)]


def test_first_annual_row_without_its_quarters(bench: Bench) -> None:
    town = make_town()
    del town.annual[0][3]
    inputs = bench.write(town)
    assert bench.run(inputs).code == 0
    assert_town_was_written(bench, town)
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
        if "\r" in line or "e " in line:
            return True
        for field in line.replace(" ", "").split(","):
            if '"' in field and not re.fullmatch('"[^"]*"', field):
                return True
    return False


def test_every_short_text_has_the_layout_that_its_lines_have() -> None:
    """In one block, and in blocks of a single byte."""
    odd = 0
    for length in range(7):
        for letters in product('4", \r\ne', repeat=length):
            text = "".join(letters)
            whole, by_byte = donor.LayoutCheck(), donor.LayoutCheck()
            whole.add(text.encode())
            for letter in letters:
                by_byte.add(letter.encode())
            expected = has_odd_layout(text)
            assert whole.is_odd() == expected, repr(text)
            assert by_byte.is_odd() == expected, repr(text)
            odd += expected
    assert 0 < odd < sum(7**length for length in range(7))


@pytest.mark.parametrize("name", [DEMOGRAPHIC, ANNUAL])
def test_layouts_are_told_apart_in_blocks_of_any_size(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    town = make_town()
    good = town_contents(town)[name]
    quoted_rows = with_rows(
        good, lambda rows: re.sub(rb"[^,\n]+", rb' "\g<0> " ', rows)
    )
    header = HEADERS[name == ANNUAL].encode()
    path = tmp_path / "file"

    def is_refused(content: bytes) -> bool:
        path.write_bytes(content)
        digest = hashlib.sha256(content).hexdigest()
        try:
            donor.check_pinned_file(path, name, digest, header)
        except donor.Refusal as refusal:
            assert str(refusal) == f"{name} {ODD_LAYOUT}"
            return True
        return False

    for size in (1, 2, 3, 5, 7, 11, 64):
        monkeypatch.setattr(donor, "BLOCK_BYTES", size)
        for layout in LAYOUTS.values():
            assert not is_refused(layout(good))
        assert not is_refused(quoted_rows)
        for change in ODD_LAYOUTS.values():
            assert is_refused(with_rows(good, change))


@pytest.mark.parametrize(
    "added, rule",
    [
        (b'9,"x', "holds a character the script doesn't read."),
        (b'9,"', ODD_LAYOUT),
        (b"9,", "has a wrong number of fields in its first row."),
    ],
)
def test_the_characters_then_the_layout_then_the_first_row(
    bench: Bench, added: bytes, rule: str
) -> None:
    town = make_town()
    contents = town_contents(town)
    contents[DEMOGRAPHIC] = with_rows(
        contents[DEMOGRAPHIC], lambda rows: added + rows
    )
    inputs = write_contents(bench.folder / "inputs", contents, (27, 90))
    bench.assert_refused(
        bench.run(inputs), f"{DEMOGRAPHIC} {rule} {NO_ROW}", inputs, town
    )


def test_the_hash_then_the_header_then_the_characters(bench: Bench) -> None:
    town = make_town()
    contents = town_contents(town)
    contents[DEMOGRAPHIC] = b"IDS" + contents[DEMOGRAPHIC][2:] + b"x"
    inputs = write_contents(bench.folder / "inputs", contents, (27, 90))
    pins = inputs.sha256 | {DEMOGRAPHIC: "0" * 64}
    for case, rule in (
        (inputs._replace(sha256=pins), "is not the pinned file."),
        (inputs, "has a wrong header."),
    ):
        bench.assert_refused(
            bench.run(case), f"{DEMOGRAPHIC} {rule} {NO_ROW}", inputs, town
        )


# --------------------------------------------------------------------------
# Numbers of rows
# --------------------------------------------------------------------------
@pytest.mark.parametrize("name", [DEMOGRAPHIC, ANNUAL])
@pytest.mark.parametrize("extra", [-1, 1])
def test_wrong_number_of_rows(bench: Bench, name: str, extra: int) -> None:
    town = make_town()
    inputs = bench.write(town)
    pins = inputs.rows | {name: inputs.rows[name] + extra}
    bench.assert_refused(
        bench.run(inputs._replace(rows=pins)),
        f"{name} does not have the pinned number of rows. {ROWS_READ}",
        inputs,
        town,
    )


# --------------------------------------------------------------------------
# Refused files, disks and interrupts
# --------------------------------------------------------------------------
@pytest.mark.parametrize("name", [DEMOGRAPHIC, ANNUAL])
def test_other_bytes_than_the_pinned_ones(bench: Bench, name: str) -> None:
    town = make_town()
    inputs = bench.write(town)
    pins = inputs.sha256 | {name: "0" * 64}
    bench.assert_refused(
        bench.run(inputs._replace(sha256=pins)),
        f"{name} is not the pinned file. {NO_ROW}",
        inputs,
        town,
    )


@pytest.mark.parametrize("name", [DEMOGRAPHIC, ANNUAL])
def test_bytes_that_change_before_the_rows_are_read(
    bench: Bench, monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """The changed byte is in a field the script never converts."""
    town = make_town()
    inputs = bench.write(town)
    opened = []

    def changing_open(path, mode):
        opened.append(Path(path).name)
        if opened.count(name) == 2:
            content = Path(path).read_bytes()
            assert content.endswith(b",4\n")
            Path(path).write_bytes(content[:-2] + b"3\n")
        return open(path, mode)

    monkeypatch.setattr(donor, "open", changing_open, raising=False)
    outcome = bench.run(inputs)
    assert opened.count(name) == 2
    bench.assert_refused(
        outcome,
        f"{name} changed while the script read it. {ROWS_READ}",
        inputs,
        town,
    )


@pytest.mark.parametrize("name", [DEMOGRAPHIC, ANNUAL])
def test_missing_input_file(bench: Bench, name: str) -> None:
    town = make_town()
    inputs = bench.write(town)
    (inputs.folder / name).unlink()
    bench.assert_refused(
        bench.run(inputs),
        f"{name} is not in the input folder. {NOT_OPENED}",
        inputs,
        town,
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
    town = make_town()
    inputs = bench.write(town)
    opened = []

    def failing_open(path, mode):
        opened.append(Path(path).name)
        if Path(path).name == name and opened.count(name) == time_opened:
            raise OSError(errno.EIO, "an invented disk error", str(path))
        return open(path, mode)

    monkeypatch.setattr(donor, "open", failing_open, raising=False)
    bench.assert_refused(
        bench.run(inputs),
        f"{name} could not be read. {ending}",
        inputs,
        town,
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
    town = make_town()
    inputs = bench.write(town)
    failed = []

    def failing_open(path, mode):
        handle = open(path, mode)
        if mode != "rb" and Path(path).name.startswith(name):
            failed.append(name)
            return FullDisk(handle, [])
        return handle

    monkeypatch.setattr(donor, "open", failing_open, raising=False)
    outcome = bench.run(inputs)
    assert failed == [name]
    bench.assert_refused(
        outcome,
        f"The output could not be written. {ROWS_READ}",
        inputs,
        town,
    )


class Interrupted(Spy):
    """A file handle that is interrupted after its first thirty rows."""

    def __iter__(self) -> Iterator[bytes]:
        for count, line in enumerate(self.handle):
            if count == 30:
                raise KeyboardInterrupt
            yield line


@pytest.mark.parametrize("spell", [str, quoted])
def test_interrupt_during_the_second_file(
    bench: Bench,
    monkeypatch: pytest.MonkeyPatch,
    spell: Callable[[str], str],
) -> None:
    town = make_town()
    inputs = bench.write(town, spell=spell)

    def interrupted_open(path, mode):
        handle = open(path, mode)
        if Path(path).name == ANNUAL:
            return Interrupted(handle, [])
        return handle

    monkeypatch.setattr(donor, "open", interrupted_open, raising=False)
    bench.assert_refused(
        bench.run(inputs),
        f"The run was interrupted. {ROWS_READ}",
        inputs,
        town,
    )


@pytest.mark.parametrize(
    "error, sentence",
    [
        (KeyboardInterrupt(), "The run was interrupted."),
        (MemoryError(), "The run ran out of memory."),
        (OSError("12345678"), "The output could not be written."),
        (KeyError("12345678"), "The run met an error that no rule names."),
    ],
)
@pytest.mark.parametrize("renames_before", [0, 1, 2])
def test_failure_while_the_files_get_their_names(
    bench: Bench,
    monkeypatch: pytest.MonkeyPatch,
    renames_before: int,
    error: BaseException,
    sentence: str,
) -> None:
    town = make_town()
    inputs = bench.write(town)
    renamed = []
    replace = os.replace

    def failing_replace(source, target):
        if len(renamed) == renames_before:
            raise error
        renamed.append(Path(target).name)
        replace(source, target)

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", failing_replace)
        outcome = bench.run(inputs)
    assert renamed == [EARLY, FULL][:renames_before]
    bench.assert_refused(outcome, f"{sentence} {ROWS_READ}", inputs, town)


def test_the_record_gets_its_name_last(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    inputs = bench.write(make_town())
    seen = []
    replace = os.replace

    def watching_replace(source, target):
        names = {path.name for path in bench.out_dir.iterdir()}
        seen.append((Path(target).name, names & {EARLY, FULL, RECORD}))
        replace(source, target)

    with monkeypatch.context() as patch:
        patch.setattr(os, "replace", watching_replace)
        assert bench.run(inputs).code == 0
    assert seen == [(EARLY, set()), (FULL, {EARLY}), (RECORD, {EARLY, FULL})]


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
    before = bench.everything_but(inputs)
    assert bench.run(inputs) == Outcome(
        1, "", f"The output folder already exists. {NOT_OPENED}\n"
    )
    assert os.path.lexists(bench.out_dir)
    assert bench.everything_but(inputs) == before


@pytest.mark.parametrize("inside", ["out", "scripts/out"])
def test_output_folder_inside_a_git_work_tree(
    bench: Bench, inside: str
) -> None:
    town = make_town()
    inputs = bench.write(town)
    tree = make_repository(bench.folder / "tree")
    before = bench.everything_but(inputs)
    assert bench.run(inputs, tree / inside) == Outcome(
        1, "", f"The output folder lies inside a git work tree. {NOT_OPENED}\n"
    )
    assert not (tree / inside).exists()
    assert bench.everything_but(inputs) == before


def test_output_folder_inside_a_linked_work_tree(bench: Bench) -> None:
    """A linked work tree has a file named .git, not a folder."""
    inputs = bench.write(make_town())
    linked = bench.folder / "linked"
    linked.mkdir()
    (linked / ".git").write_text("gitdir: elsewhere\n")
    assert bench.run(inputs, linked / "out") == Outcome(
        1, "", f"The output folder lies inside a git work tree. {NOT_OPENED}\n"
    )
    assert not (linked / "out").exists()


def test_the_search_for_a_work_tree_goes_up_to_the_root() -> None:
    folders = load_script(SCRIPT).folders_above(ROOT / "scripts" / "new")
    assert folders[0] == ROOT / "scripts"
    assert folders[1] == ROOT
    assert folders[-1] == Path(ROOT.anchor)


def test_output_folder_without_a_parent(bench: Bench) -> None:
    town = make_town()
    inputs = bench.write(town)
    bench.assert_refused(
        bench.run(inputs, bench.folder / "missing" / "out"),
        f"The folder that would hold the output doesn't exist. {NOT_OPENED}",
        inputs,
        town,
    )


def test_output_folder_that_cannot_be_made(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    town = make_town()
    inputs = bench.write(town)

    def failing_mkdir(self, *arguments, **options):
        raise PermissionError(errno.EACCES, "an invented refusal", str(self))

    with monkeypatch.context() as patch:
        patch.setattr(Path, "mkdir", failing_mkdir)
        outcome = bench.run(inputs)
    bench.assert_refused(
        outcome,
        f"The output folder could not be made. {NOT_OPENED}",
        inputs,
        town,
    )


def test_free_space(bench: Bench, monkeypatch: pytest.MonkeyPatch) -> None:
    town = make_town()
    inputs = bench.write(town)
    monkeypatch.setattr(donor, "free_bytes", lambda folder: 1_999_999_999)
    bench.assert_refused(
        bench.run(inputs),
        f"The output disk has less than 2 GB free. {NOT_OPENED}",
        inputs,
        town,
    )
    monkeypatch.setattr(donor, "free_bytes", lambda folder: 2_000_000_000)
    assert bench.run(inputs).code == 0


def test_free_space_that_cannot_be_read(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    town = make_town()
    inputs = bench.write(town)

    def failing_free_bytes(folder: Path) -> int:
        raise OSError(errno.EIO, "an invented disk error", str(folder))

    monkeypatch.setattr(donor, "free_bytes", failing_free_bytes)
    bench.assert_refused(
        bench.run(inputs),
        f"The output disk's free space could not be read. {NOT_OPENED}",
        inputs,
        town,
    )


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
    bench: Bench,
    monkeypatch: pytest.MonkeyPatch,
    problem: str,
    sentence: str,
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
    assert bench.run(inputs) == Outcome(1, "", f"{sentence} {NOT_OPENED}\n")


def test_free_space_is_measured_on_the_folders_disk(tmp_path: Path) -> None:
    free = load_script(SCRIPT).free_bytes(tmp_path)
    assert 0 < free <= shutil.disk_usage(tmp_path).total


# --------------------------------------------------------------------------
# The script's own repository, and the command line
# --------------------------------------------------------------------------
def run_command(script: Path, capfd, *arguments: object) -> Outcome:
    """Run a copy of the script as its own command, in this process."""
    capfd.readouterr()
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(sys, "argv", [str(script), *map(str, arguments)])
        with pytest.raises(SystemExit) as stop:
            runpy.run_path(str(script), run_name="__main__")
    return Outcome(stop.value.code, *capfd.readouterr())


@pytest.mark.parametrize("change", ["changed", "staged", "untracked"])
def test_repository_with_a_change(bench: Bench, change: str) -> None:
    town = make_town()
    inputs = bench.write(town)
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
    before = bench.everything_but(inputs)
    bench.repository = tree
    assert bench.run(inputs) == Outcome(1, "", sentence)
    # As a command, the script looks at the repository it lies in.
    command = run_command(
        tree / "scripts" / SCRIPT.name,
        bench.capfd,
        *("--epuf-dir", inputs.folder, "--out-dir", bench.out_dir),
    )
    assert command == Outcome(1, "", sentence)
    assert not bench.out_dir.exists()
    assert bench.everything_but(inputs) == before


def test_repository_that_git_cannot_read(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    town = make_town()
    inputs = bench.write(town)
    sentence = f"Git could not read the script's repository. {NOT_OPENED}"
    bench.repository, clean = bench.folder / "nowhere", bench.repository
    bench.assert_refused(bench.run(inputs), sentence, inputs, town)
    bench.repository = clean
    no_git = donor.GIT_ENVIRONMENT | {"PATH": str(bench.folder / "nowhere")}
    monkeypatch.setattr(donor, "GIT_ENVIRONMENT", no_git)
    bench.assert_refused(bench.run(inputs), sentence, inputs, town)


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
    assert bench.run(inputs) == Outcome(
        1, "", f"The script's repository is not clean. {NOT_OPENED}\n"
    )


def test_command_line(bench: Bench) -> None:
    inputs = bench.write(make_town())
    script = bench.repository / "scripts" / SCRIPT.name
    both = ("--epuf-dir", inputs.folder, "--out-dir", bench.out_dir)
    usage = Outcome(
        1,
        "",
        f"The command takes --epuf-dir DIR and --out-dir DIR. {NOT_OPENED}\n",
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
    assert run_command(script, bench.capfd, *both) == Outcome(
        1, "", f"The output folder already exists. {NOT_OPENED}\n"
    )
    bench.out_dir.rmdir()
    copy = load_script(script)
    copy.folders_above = donor.folders_above
    copy.free_bytes = donor.free_bytes
    bench.capfd.readouterr()
    assert copy.main([str(argument) for argument in both]) == 1
    assert bench.capfd.readouterr() == (
        "",
        f"{DEMOGRAPHIC} is not the pinned file. {NO_ROW}\n",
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
    assert_town_was_written(bench, town)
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
        ("1e3", 1000),
        ("1.2e1", 12),
        ("10e-1", 1),
        ("21474836470e-1", 2**31 - 1),
        (".0", 0),
        ("0e999999999", 0),
        # These two fields are the script's alone: pandas refuses them.
        (' "1951"', 1951),
        ('\t" 1951 "\t', 1951),
    ],
)
def test_the_field_reader_accepts(text: str, number: int) -> None:
    read = donor.whole_number(text.encode(), "A field", "a file", 1)
    assert (type(read), read) == (int, number)


def test_a_long_field_is_read_in_little_time() -> None:
    """A million characters, in shapes that a slow reader would stumble on."""
    many = 1_000_000
    started = time.process_time()
    for field, number in (
        (b"0" * many + b"7", 7),
        (b"7." + b"0" * many, 7),
        (b" " * many + b"7" + b"\t" * many, 7),
        (b"7e" + b"0" * many, 7),
        (b"9" * many, None),
        (b"9" * many + b".0", None),
        (b"9" * many + b"x", None),
        (b"9" * many + b"." + b"9" * many + b"x", None),
        (b"." + b"0" * many + b"x", None),
        (b"1e" + b"9" * many, None),
        (b"1e" + b"9" * many + b"x", None),
        (b'"' * many, None),
        (b"+" * many, None),
        (b" " * many, None),
    ):
        try:
            read = donor.whole_number(field, "A field", "a file", 1)
        except donor.Refusal as refusal:
            assert str(refusal) == (
                "A field is not a plain decimal integer (a file, line 1)."
            )
            read = None
        assert read == number
    assert time.process_time() - started < 5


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


# --------------------------------------------------------------------------
# Any small files
# --------------------------------------------------------------------------
@st.composite
def small_towns(draw) -> tuple[list[list[str]], list[list[str]]]:
    junk = st.sampled_from([*JUNK, "7"])
    ids = draw(st.lists(st.integers(1, 5_000), unique=True, max_size=25))
    demographic, annual = [], []
    for person in ids:
        enters = should_enter(person)
        birth_year = st.integers(0, 2**15 - 1).map(str)
        sex = st.integers(0, 2**7 - 1).map(str)
        demographic.append(
            [
                str(person),
                draw(birth_year if enters else junk),
                draw(sex if enters else junk),
                *(draw(junk) for _ in range(3)),
            ]
        )
        amounts = st.integers(0, 2**31 - 1).map(str)
        annual += [
            [str(person), str(year), draw(amounts if enters else junk), "."]
            for year in draw(
                st.lists(st.integers(1951, 2006), unique=True, max_size=4)
            )
        ]
    return draw(st.permutations(demographic)), draw(st.permutations(annual))


@settings(
    max_examples=25,
    deadline=None,
    phases=(Phase.explicit, Phase.reuse, Phase.generate, Phase.shrink),
)
@given(rows=small_towns())
def test_output_equals_a_plain_reference(
    rows: tuple[list[list[str]], list[list[str]]],
    repository: Path,
    tmp_path_factory: pytest.TempPathFactory,
) -> None:
    printed = io.StringIO()
    with tempfile.TemporaryDirectory(
        dir=tmp_path_factory.getbasetemp()
    ) as folder:
        inputs = write_inputs(Path(folder) / "inputs", *rows)
        out_dir = Path(folder) / "out"
        with contextlib.redirect_stdout(printed):
            code = donor.run(
                inputs.folder,
                out_dir,
                input_sha256=inputs.sha256,
                input_rows=inputs.rows,
                repository=repository,
            )
        assert code == 0
        for name, last_year in ((EARLY, 1988), (FULL, 2006)):
            expected = expected_arrays(*rows, last_year)
            assert_arrays(out_dir / name, expected)
            counts = json.loads((out_dir / RECORD).read_text())["versions"]
            assert counts[name]["people"] == len(expected["person_id"])
            assert counts[name]["earnings_rows"] == len(expected["row_year"])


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


def test_career_matrix_refuses_the_first_version(bench: Bench) -> None:
    assert bench.run(bench.write(make_town())).code == 0
    early = donor.read_version(bench.out_dir / EARLY, sha256_of(bench, EARLY))
    with pytest.raises(ValueError, match="needs the version through 2006"):
        donor.career_matrix(early)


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
