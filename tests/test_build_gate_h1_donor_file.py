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
    spec.loader.exec_module(module)
    return module


donor = load_script(SCRIPT)

DEMOGRAPHIC = "EPUF2006_DEMOGRAPHIC.csv"
ANNUAL = "EPUF2006_ANNUAL.csv"
EARLY = "gate-h1-donor-file-through-1988.npz"
FULL = "gate-h1-donor-file-through-2006.npz"
RECORD = "gate-h1-donor-file-record.json"

NOT_OPENED = "No input file was opened."
NO_ROW = "No row was read."
ROWS_READ = "Rows had been read."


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
    headers: tuple[str, str] = (
        "ID,YOB,SEX,TOT_COV_EARN3750,QC3750,QC5152",
        "ID,YEAR_EARN,ANNUAL_EARNINGS,ANNUAL_QTRS",
    ),
    line_end: str = "\n",
) -> Inputs:
    folder.mkdir()
    sha256, counts = {}, {}
    for name, header, rows in zip(
        (DEMOGRAPHIC, ANNUAL), headers, (demographic, annual), strict=True
    ):
        lines = [header, *(",".join(row) for row in rows)]
        content = "".join(line + line_end for line in lines).encode()
        (folder / name).write_bytes(content)
        sha256[name] = hashlib.sha256(content).hexdigest()
        counts[name] = len(rows)
    return Inputs(folder, sha256, counts)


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


def test_nothing_left_out_is_converted(bench: Bench) -> None:
    town = make_town()
    plain = bench.write(town, "plain")
    left_out = {str(person) for person in town.left_out}
    junk = ("x1", "", "1e3")
    demographic = [
        [
            row[0],
            *(
                (junk[place % 3], junk[(place + 1) % 3])
                if row[0] in left_out
                else row[1:3]
            ),
            *(junk[(place + step) % 3] for step in range(3)),
        ]
        for place, row in enumerate(town.demographic)
    ]
    annual = [
        [
            *row[:2],
            junk[place % 3] if row[0] in left_out else row[2],
            junk[(place + 1) % 3],
        ]
        for place, row in enumerate(town.annual)
    ]
    spoiled = write_inputs(bench.folder / "spoiled", demographic, annual)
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


def test_nothing_left_out_escapes_a_good_run(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    town = make_town()
    inputs = bench.write(town)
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


BAD_WHOLE_NUMBERS = (
    "",
    "12x4",
    " 1951",
    "+1951",
    "-1951",
    "1_951",
    "1951.0",
    "1e3",
    "\uff11\uff19\uff15\uff11",
    "9" * 5000,
)
TOO_LARGE_ID = find_person(True, 2**31)

BAD_DEMOGRAPHIC_ROWS: list[tuple[Callable[[Town], list[str]], str]] = [
    (lambda town: newcomer()[:5], "A row has a wrong number of fields"),
    (lambda town: [*newcomer(), "4"], "A row has a wrong number of fields"),
    (lambda town: [""], "A row has a wrong number of fields"),
    *(
        (
            lambda town, text=text: newcomer(person=text),
            "An id is not a plain decimal integer",
        )
        for text in BAD_WHOLE_NUMBERS
    ),
    (
        lambda town: newcomer(person=str(town.entering[0])),
        "A person appears twice",
    ),
    (
        lambda town: newcomer(person=str(town.left_out[0])),
        "A person appears twice",
    ),
    *(
        (
            lambda town, text=text: newcomer(birth_year=text),
            "A birth year is not a plain decimal integer",
        )
        for text in BAD_WHOLE_NUMBERS
    ),
    (
        lambda town: newcomer(person=str(TOO_LARGE_ID)),
        "An id is too large",
    ),
    (
        lambda town: newcomer(birth_year="32768"),
        "A birth year is too large",
    ),
    (lambda town: newcomer(sex="0"), "A sex is not 1, 2 or 3"),
    (lambda town: newcomer(sex="4"), "A sex is not 1, 2 or 3"),
    (lambda town: newcomer(sex="M"), "A sex is not a plain decimal integer"),
]

BAD_ANNUAL_ROWS: list[tuple[Callable[[Town], list[str]], str]] = [
    (
        lambda town: [str(town.entering[0]), "1970", "500000000"],
        "A row has a wrong number of fields",
    ),
    (
        lambda town: [str(town.left_out[0]), "1970", "500000000", "4", ""],
        "A row has a wrong number of fields",
    ),
    *(
        (
            lambda town, text=text: [text, "1970", "500000000", "4"],
            "An id is not a plain decimal integer",
        )
        for text in BAD_WHOLE_NUMBERS
    ),
    *(
        (
            lambda town, text=text, who=who: [
                str(getattr(town, who)[0]),
                text,
                "500000000",
                "4",
            ],
            "A year is not a plain decimal integer",
        )
        for text in BAD_WHOLE_NUMBERS
        for who in ("entering", "left_out")
    ),
    *(
        (
            lambda town, year=year, who=who: [
                str(getattr(town, who)[0]),
                year,
                "500000000",
                "4",
            ],
            "A year is outside 1951 to 2006",
        )
        for year in ("1950", "2007", "0")
        for who in ("entering", "left_out")
    ),
    *(
        (
            lambda town, person=person: [
                str(person),
                "1970",
                "500000000",
                "4",
            ],
            "A person is not in the demographic file",
        )
        for person in (NEWCOMER, OUTSIDER)
    ),
    *(
        (
            lambda town, text=text: [
                str(town.entering[0]),
                "1970",
                text,
                "4",
            ],
            "An earnings amount is not a plain decimal integer",
        )
        for text in BAD_WHOLE_NUMBERS
    ),
    (
        lambda town: [str(town.entering[0]), "1970", "0", "4"],
        "An earnings amount is not positive",
    ),
    (
        lambda town: [str(town.entering[0]), "1970", "2147483648", "4"],
        "An earnings amount is too large",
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


def test_limits_themselves_are_accepted(bench: Bench) -> None:
    """The largest amount and birth year, and a sex of each kind, pass."""
    town = make_town()
    changed = town._replace(
        demographic=[*town.demographic, newcomer(birth_year="32767")],
        annual=[*town.annual, [str(NEWCOMER), "1970", "2147483647", "."]],
    )
    assert bench.run(bench.write(changed)).code == 0
    assert_arrays(
        bench.out_dir / FULL,
        expected_arrays(changed.demographic, changed.annual, 2006),
    )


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
        (1, "ID,YEAR,ANNUAL_EARNINGS,ANNUAL_QTRS"),
        (1, ""),
    ],
)
def test_wrong_header(bench: Bench, place: int, header: str) -> None:
    """Either file's header is refused before a row of either is read."""
    town = make_town()
    headers = [
        "ID,YOB,SEX,TOT_COV_EARN3750,QC3750,QC5152",
        "ID,YEAR_EARN,ANNUAL_EARNINGS,ANNUAL_QTRS",
    ]
    headers[place] = header
    inputs = bench.write(town, headers=tuple(headers))
    name = (DEMOGRAPHIC, ANNUAL)[place]
    bench.assert_refused(
        bench.run(inputs),
        f"{name} has a wrong header. {NO_ROW}",
        inputs,
        town,
    )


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


def test_interrupt_during_the_second_file(
    bench: Bench, monkeypatch: pytest.MonkeyPatch
) -> None:
    town = make_town()
    inputs = bench.write(town)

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
        (bench.write(town, "ends", line_end="\r\n"), "fourth", 1_900_000_000),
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
# Any small files
# --------------------------------------------------------------------------
JUNK = st.sampled_from(["", "x1", "1e3", ".", "-1", "7"])


@st.composite
def small_towns(draw) -> tuple[list[list[str]], list[list[str]]]:
    ids = draw(st.lists(st.integers(1, 5_000), unique=True, max_size=25))
    demographic, annual = [], []
    for person in ids:
        enters = should_enter(person)
        birth_year = st.integers(0, 2**15 - 1).map(str)
        demographic.append(
            [
                str(person),
                draw(birth_year if enters else JUNK),
                draw(st.sampled_from("123") if enters else JUNK),
                *(draw(JUNK) for _ in range(3)),
            ]
        )
        amounts = st.integers(1, 2**31 - 1).map(str)
        annual += [
            [str(person), str(year), draw(amounts if enters else JUNK), "."]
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
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(epuf, "EPUF_SHA256", inputs.sha256)
        patch.setattr(epuf, "EPUF_PERSONS", inputs.rows[DEMOGRAPHIC])
        patch.setattr(epuf, "EPUF_ANNUAL_ROWS", inputs.rows[ANNUAL])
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


def test_career_matrix_equals_the_repositorys(bench: Bench) -> None:
    inputs = bench.write(make_town())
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


def test_both_fills_refit_to_the_same_bytes(bench: Bench) -> None:
    inputs = bench.write(make_workers(400))
    ours = donor_matrix(bench, inputs)
    theirs = repository_matrix(inputs)
    assert ours.earnings.shape == (400, 56)
    assert (ours.earnings <= CAPS).all()
    fields = ("person_id", "birth_year", "sex", "earnings")
    from_ours = fitted_bytes(*(getattr(ours, name) for name in fields))
    from_theirs = fitted_bytes(*(getattr(theirs, name) for name in fields))
    assert from_ours[0] == from_theirs[0]
    assert from_ours[1] == from_theirs[1]

    # The comparison can fail: without ten of the men, both fills change.
    men = np.flatnonzero((ours.sex == 1) & ours.earnings.any(axis=1))
    keep = np.ones(400, dtype=bool)
    keep[men[:10]] = False
    assert keep.sum() == 390
    fewer = fitted_bytes(*(getattr(ours, name)[keep] for name in fields))
    assert fewer[0] != from_ours[0]
    assert fewer[1] != from_ours[1]
