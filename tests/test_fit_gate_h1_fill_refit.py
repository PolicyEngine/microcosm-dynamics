"""Tests of ``scripts/fit_gate_h1_fill_refit.py``, on invented data only.

Every person, amount and file here is made up by the test that uses it, and
lives in that test's temporary folder. The functions that open the real
earnings files raise in every test but one, which gives them invented files.
"""

from __future__ import annotations

import ast
import errno
import hashlib
import importlib.metadata
import importlib.util
import json
import os
import platform
import random
import re
import subprocess
import sys
import sysconfig
import textwrap
import warnings
from collections.abc import Callable
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import NamedTuple

import numpy as np
import pytest

import populace_dynamics
from populace_dynamics.data import epuf
from populace_dynamics.harness import epuf_fill_gate as gate
from populace_dynamics.harness.epuf_operator import wage_base

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "fit_gate_h1_fill_refit.py"
DONOR_SCRIPT = ROOT / "scripts" / "build_gate_h1_donor_file.py"
FIT_SCRIPT = ROOT / "scripts" / "fit_epuf_fills.py"
PACKAGE = Path(populace_dynamics.__path__[0]).resolve()


def load(name: str, path: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


refit = load("gate_h1_fill_refit", SCRIPT)
donor = load("gate_h1_donor_file_to_refit", DONOR_SCRIPT)

DEMOGRAPHIC = "EPUF2006_DEMOGRAPHIC.csv"
ANNUAL = "EPUF2006_ANNUAL.csv"
EARLY = "gate-h1-donor-file-through-1988.npz"
FULL = "gate-h1-donor-file-through-2006.npz"
DONOR_RECORD = "gate-h1-donor-file-record.json"
ODD_FOREST = "gate-h1-fill-odd-forest.bin"
PRE_DONOR = "gate-h1-fill-pre-donor.bin"
RECORD = "gate-h1-refit-record.json"
#: The three files of a run, in the order they get their names.
OUTPUT = [ODD_FOREST, PRE_DONOR, RECORD]
SOFTWARE = {
    "python": "3.14.7",
    "numpy": "2.5.5",
    "pandas": "3.1.1",
    "scipy": "1.18.1",
    "scikit-learn": "1.8.0",
    "quantile-forest": "1.4.2",
}
#: What Python calls the five packages.
MODULES = {
    "numpy": "numpy",
    "pandas": "pandas",
    "scipy": "scipy",
    "sklearn": "scikit-learn",
    "quantile_forest": "quantile-forest",
}
EPUF_DIR = "POPULACE_DYNAMICS_EPUF_DIR"
COMPUTER_SALT = "populace_dynamics.history_attachment.computer.v1|"

#: What can open the real earnings files, and the function itself.
READERS = [
    (module, name, getattr(module, name))
    for module, names in (
        (
            epuf,
            ("read_demographic", "read_annual", "epuf_status", "_member_path"),
        ),
        (gate, ("epuf_matrix", "test_part")),
    )
    for name in names
]


def forbidden(*_: object, **__: object) -> None:
    raise AssertionError("no test may call this")


@pytest.fixture(autouse=True)
def _no_real_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    empty = tmp_path / "no earnings files"
    empty.mkdir()
    monkeypatch.setenv(EPUF_DIR, str(empty))
    for module, name, _ in READERS:
        monkeypatch.setattr(module, name, forbidden)


# --------------------------------------------------------------------------
# An invented donor folder
# --------------------------------------------------------------------------
#: The second person has no row, and the third has sex 3.
IDS = [11, 25, 40, 77]
BIRTH_YEARS = [1905, 1940, 1962, 1990]
SEXES = [1, 2, 3, 1]
#: Earnings by person and year. One row gives zero.
ROWS = {
    (11, 1951): 1_801,
    (11, 1988): 0,
    (40, 1980): 7_003,
    (40, 1989): 31_337,
    (40, 2005): 1,
    (77, 2006): 54_321,
}


def donor_version(**changed: list[int]) -> donor.DonorVersion:
    """The version through 2006, with some of its columns changed."""
    columns = {
        "person_id": IDS,
        "birth_year": BIRTH_YEARS,
        "sex": SEXES,
        "row_person_id": [person for person, _ in ROWS],
        "row_year": [year for _, year in ROWS],
        "row_earnings": list(ROWS.values()),
    } | changed
    types = ("<i4", "<i2", "<i1", "<i4", "<i2", "<i4")
    return donor.DonorVersion(
        *(
            np.array(values, dtype=kind)
            for values, kind in zip(columns.values(), types, strict=True)
        )
    )


def write_donor_folder(folder: Path, version: donor.DonorVersion) -> None:
    """Write both versions and the record as the donor script does.

    The record names the real input files, or the program would refuse it.
    """
    folder.mkdir()
    donor.publish(
        folder,
        {EARLY: donor.through(version, 1988), FULL: version},
        donor.INPUT_SHA256,
        "c" * 40,
        donor.Progress(),
    )


# --------------------------------------------------------------------------
# Invented repositories
# --------------------------------------------------------------------------
STAND_IN_SCRIPT = """
def fit(*_):
    raise RuntimeError


def main():
    raise RuntimeError
"""


def git(folder: Path, *arguments: str) -> str:
    done = subprocess.run(
        ["git", "-C", str(folder), *arguments],
        env=donor.GIT_ENVIRONMENT,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=True,
        text=True,
    )
    return done.stdout.strip()


def make_repository(
    folder: Path,
    fit_script: str | Path = STAND_IN_SCRIPT,
    package: Path = PACKAGE,
    program: str | None = None,
) -> Path:
    """A clean repository with the three scripts and a link to the package.

    The script of the fit is a text, or a link to the file that is given. The
    program is the real one, or this text.
    """
    (folder / "src").mkdir(parents=True)
    (folder / "src" / "populace_dynamics").symlink_to(package)
    (folder / "scripts").mkdir()
    for script in (SCRIPT, DONOR_SCRIPT):
        copy = folder / "scripts" / script.name
        copy.write_bytes(script.read_bytes())
    if program is not None:
        (folder / "scripts" / SCRIPT.name).write_text(program)
    if isinstance(fit_script, Path):
        (folder / "scripts" / FIT_SCRIPT.name).symlink_to(fit_script)
    else:
        (folder / "scripts" / FIT_SCRIPT.name).write_text(fit_script)
    (folder / ".gitignore").write_text("__pycache__/\n")
    (folder / "note.txt").write_text("first\n")
    git(folder, "init", "--quiet")
    git(folder, "add", "--all")
    git(
        folder,
        *("-c", "user.name=Test", "-c", "user.email=test@example.org"),
        *("-c", "gc.auto=0", "-c", "maintenance.auto=false"),
        *("-c", "commit.gpgsign=false", "commit", "--quiet", "-m", "first"),
    )
    return folder


@pytest.fixture(scope="module")
def repository(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return make_repository(tmp_path_factory.mktemp("repository") / "clean")


# --------------------------------------------------------------------------
# Running the program
# --------------------------------------------------------------------------
class Outcome(NamedTuple):
    code: int
    out: str
    err: str


class Fill(NamedTuple):
    """What a stand-in for the fit returns first."""

    content: bytes

    def to_bytes(self) -> bytes:
        return self.content


class Case:
    """One test's folder, what surrounds the program there, and its runs."""

    def __init__(
        self,
        folder: Path,
        repository: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        self.folder = folder
        self.patch = monkeypatch
        self.donor_dir = folder / "donor"
        self.out_dir = folder / "out"
        self.software = dict(SOFTWARE)
        self.hardware_id: str | Exception = "0123456789abcdef" * 2 + "\n"
        #: What it finds when it imports the packages. None is what is there.
        self.modules: dict[str, object] | None = {
            name: SimpleNamespace(
                __version__=SOFTWARE[package],
                __file__=str(OWN_FOLDER / name / "__init__.py"),
            )
            for name, package in MODULES.items()
        }
        self.free: int | Exception = 2_000_000_000
        #: The folders whose disk the program asked about.
        self.measured: list[Path] = []
        #: The scripts that it loaded, and where the readers looked by then.
        self.loaded: list[tuple[str, str]] = []
        #: What it gave the fit, a copy for each call.
        self.calls: list[tuple] = []
        #: What takes the place of the fit. None leaves the script's own.
        self.fit = self.stand_in
        write_donor_folder(self.donor_dir, donor_version())
        self.use(repository)

        self.load_script = refit.load_script
        monkeypatch.setattr(refit, "load_script", self.load)
        monkeypatch.setattr(refit, "version", self.version)
        self.import_module = refit.import_module
        monkeypatch.setattr(refit, "import_module", self.module)
        monkeypatch.setattr(
            refit, "python_version", lambda: self.software["python"]
        )
        monkeypatch.setattr(
            refit, "hardware_id", lambda: value_or_raise(self.hardware_id)
        )
        # The program changes both, and the test's end puts them back.
        monkeypatch.setattr(sys, "path", list(sys.path))
        for name in ("build_gate_h1_donor_file", "fit_epuf_fills"):
            monkeypatch.setitem(sys.modules, name, ModuleType(name))

    def use(self, repository: Path) -> None:
        """Make this the program's repository, and its HEAD the commit."""
        self.repository = repository
        self.commit = git(repository, "rev-parse", "HEAD")
        self.patch.setattr(refit, "ROOT", repository)

    def version(self, name: str) -> str:
        if name not in self.software:
            raise importlib.metadata.PackageNotFoundError(name)
        return self.software[name]

    def module(self, name: str) -> object:
        if self.modules is None:
            return self.import_module(name)
        return value_or_raise(self.modules[name])

    def load(self, name: str) -> ModuleType:
        """Load a script as the program does, then change what it must."""
        self.loaded.append((name, os.environ[EPUF_DIR]))
        module = self.load_script(name)
        if name == "build_gate_h1_donor_file":
            # The temporary folders can lie inside a git work tree.
            search, top = module.folders_above, self.folder.resolve()
            module.folders_above = lambda folder: [
                above for above in search(folder) if above.is_relative_to(top)
            ]
            module.free_bytes = self.free_bytes
        else:
            module.main = forbidden
            if self.fit is not None:
                module.fit = self.fit
        return module

    def free_bytes(self, folder: Path) -> int:
        self.measured.append(folder)
        return value_or_raise(self.free)

    def stand_in(self, name: str, *arrays: np.ndarray) -> tuple[Fill, dict]:
        """A fill whose bytes hold all that the fit was given."""
        self.calls.append((name, *(values.copy() for values in arrays)))
        assert len(arrays) == 4
        assert not os.path.lexists(os.environ[EPUF_DIR])
        everything = b"".join(values.tobytes() for values in arrays)
        return Fill(name.encode() + everything), {"people": 4}

    def arguments(self) -> list[str]:
        return [
            *("--donor-dir", str(self.donor_dir)),
            *("--commit", self.commit),
            *("--out-dir", str(self.out_dir)),
        ]

    def run(self, arguments: list[str] | None = None) -> Outcome:
        """Run the program here, and give the two outputs back after it."""
        if arguments is None:
            arguments = self.arguments()
        paths = [self.folder / f"output-{number}" for number in (1, 2)]
        kept, copies, hide = (os.dup(1), os.dup(2)), [], refit.hide_outputs

        def noted_hide() -> tuple[int, int]:
            copies.extend(hide())
            return tuple(copies)

        try:
            for number, path in enumerate(paths, start=1):
                file = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
                os.dup2(file, number)
                os.close(file)
            with (
                open(1, "w", closefd=False) as out,
                open(2, "w", closefd=False) as err,
                pytest.MonkeyPatch.context() as patch,
            ):
                patch.setattr(sys, "stdout", out)
                patch.setattr(sys, "stderr", err)
                patch.setattr(refit, "hide_outputs", noted_hide)
                try:
                    code = refit.main(arguments)
                except (KeyboardInterrupt, SystemExit):
                    # Pytest would stop at it, and no test would have a name.
                    raise AssertionError("an interrupt got out") from None
        finally:
            for output, copy in enumerate(kept, start=1):
                os.dup2(copy, output)
            for copy in (*kept, *copies):
                os.close(copy)
        return Outcome(code, *(path.read_text() for path in paths))

    def good_outcome(self) -> Outcome:
        """What a good run prints about the files that are there."""
        paths = [
            *(self.out_dir / name for name in OUTPUT),
            self.donor_dir / FULL,
        ]
        lines = [f"{sha256_of(path)}  {path.name}\n" for path in paths]
        return Outcome(0, "".join(lines) + "exit status 0\n", "")

    def assert_refused(
        self, code: int, fits: int = 0, arguments: list[str] | None = None
    ) -> None:
        """A failure prints its number alone, and leaves no record.

        ``fits`` is how often the fit was called by then.
        """
        there = os.path.lexists(self.out_dir)
        assert self.run(arguments) == Outcome(
            code, "", f"exit status {code}\n"
        )
        assert len(self.calls) == fits
        assert not (self.out_dir / RECORD).exists()
        if code < 92:
            assert os.path.lexists(self.out_dir) == there

    def output_names(self) -> list[str]:
        return sorted(os.listdir(self.out_dir))

    def edit_record(self, keys: tuple[str, ...], value: object) -> None:
        """Set one field of the donor file's record, or remove it."""
        path = self.donor_dir / DONOR_RECORD
        record = json.loads(path.read_text())
        *above, last = keys
        place = record
        for key in above:
            place = place[key]
        if value is REMOVED:
            del place[last]
        else:
            place[last] = value
        path.write_text(json.dumps(record))

    def write_other_people(self, version: donor.DonorVersion) -> None:
        """Take another donor folder, with these people."""
        self.donor_dir = self.folder / "other donor"
        write_donor_folder(self.donor_dir, version)


REMOVED = object()

#: Where this environment keeps its packages.
OWN_FOLDER = Path(sysconfig.get_path("purelib")).resolve()


def value_or_raise(value: object) -> object:
    if isinstance(value, Exception):
        raise value
    return value


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def case(
    tmp_path: Path,
    repository: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> Case:
    return Case(tmp_path, repository, monkeypatch)


# --------------------------------------------------------------------------
# A good run
# --------------------------------------------------------------------------
def test_the_record_and_what_is_printed(case: Case) -> None:
    outcome = case.run()
    assert outcome == case.good_outcome()
    assert case.output_names() == sorted(OUTPUT)
    own_id = "0123456789abcdef0123456789abcdef"
    content = (case.out_dir / RECORD).read_bytes()
    assert content.endswith(b"}\n")
    assert json.loads(content) == {
        "schema": "gate_h1_refit_record.v1",
        "commit": case.commit,
        "computer": hashlib.sha256(
            (COMPUTER_SALT + own_id).encode()
        ).hexdigest(),
        "software": SOFTWARE,
        "fills": {
            fill: {
                "file": name,
                "sha256": sha256_of(case.out_dir / name),
            }
            for fill, name in (
                ("odd_forest", ODD_FOREST),
                ("pre_donor", PRE_DONOR),
            )
        },
        "donor_file": {
            "file": FULL,
            "sha256": sha256_of(case.donor_dir / FULL),
        },
        "donor_record": {
            "file": DONOR_RECORD,
            "sha256": sha256_of(case.donor_dir / DONOR_RECORD),
        },
        "code_sha256": {
            name: sha256_of(case.repository / name)
            for name in (
                "src/populace_dynamics/estimates/epuf_fill.py",
                "src/populace_dynamics/harness/epuf_fill_gate.py",
                "src/populace_dynamics/harness/epuf_operator.py",
                "scripts/fit_epuf_fills.py",
            )
        },
    }
    # The two files hold what the fit returned, each its own.
    for name, start in ((ODD_FOREST, b"odd"), (PRE_DONOR, b"pre")):
        assert (case.out_dir / name).read_bytes().startswith(start)


def test_what_the_fit_receives(case: Case) -> None:
    assert case.run().code == 0
    assert [name for name, *_ in case.calls] == ["odd_forest", "pre_donor"]
    earnings = np.zeros((4, 56), dtype=np.float64)
    for (person, year), amount in ROWS.items():
        earnings[IDS.index(person), year - 1951] = amount
    caps = np.array([wage_base(year) for year in range(1951, 2007)], float)
    expected = earnings / caps[None, :]
    for _, shares, birth, sex, person_id in case.calls:
        assert (shares.dtype, shares.shape) == (np.float64, (4, 56))
        assert shares.tobytes() == expected.tobytes()
        assert not shares[1].any() and shares[2].any()
        assert (birth.dtype, birth.tolist()) == (np.int64, BIRTH_YEARS)
        assert (sex.dtype, sex.tolist()) == (np.int64, SEXES)
        assert person_id.dtype.kind == "i"
        assert person_id.tolist() == IDS


def test_the_scripts_and_where_the_readers_look(case: Case) -> None:
    """By the time the fit's script is loaded, they would find nothing."""
    before = os.environ[EPUF_DIR]
    assert case.run().code == 0
    names, places = zip(*case.loaded, strict=True)
    assert names == ("build_gate_h1_donor_file", "fit_epuf_fills")
    assert places[0] == before
    assert Path(places[1]).parent == case.out_dir
    assert not os.path.lexists(places[1])


def test_each_file_is_synced_before_the_first_gets_its_name(
    case: Case,
) -> None:
    steps = []
    sync, replace = os.fsync, os.replace

    def noted_sync(descriptor: int) -> None:
        steps.append("sync")
        sync(descriptor)

    def noted_replace(source: Path, target: Path) -> None:
        steps.append((Path(source).name, Path(target).name))
        replace(source, target)

    with case.patch.context() as patch:
        patch.setattr(os, "fsync", noted_sync)
        patch.setattr(os, "replace", noted_replace)
        assert case.run().code == 0
    assert steps == [
        *(["sync"] * 3),
        *((f"{name}.partial", name) for name in OUTPUT),
    ]


# --------------------------------------------------------------------------
# The numbers, and the program's own text
# --------------------------------------------------------------------------
def test_the_text_at_the_top_explains_every_number() -> None:
    explained = re.findall(r"^(\d+) +\S", refit.__doc__, re.MULTILINE)
    numbers = [code.value for code in refit.Exit.__members__.values()]
    assert [int(number) for number in explained] == numbers
    assert sorted(set(numbers)) == numbers


def test_it_starts_with_the_standard_library_alone() -> None:
    """A package that is missing can't make Python print an error."""
    imported = set()
    for node in ast.parse(SCRIPT.read_text(encoding="utf-8")).body:
        if isinstance(node, ast.Import):
            imported |= {name.name.split(".")[0] for name in node.names}
        elif isinstance(node, ast.ImportFrom):
            imported.add(node.module.split(".")[0])
    assert imported and imported <= set(sys.stdlib_module_names)


# --------------------------------------------------------------------------
# Step 1: the command
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    "change",
    [
        lambda right: [],
        lambda right: right[2:],
        lambda right: right[:2] + right[4:],
        lambda right: right[:4],
        lambda right: right[:5],
        lambda right: [*right, "987654321"],
        lambda right: [*right, "--seed", "0"],
        lambda right: ["--donor", *right[1:]],
        lambda right: [*right, "--help"],
        lambda right: [*right, "-h"],
    ],
)
def test_wrong_command(case: Case, change) -> None:
    case.assert_refused(12, arguments=change(case.arguments()))
    assert case.loaded == []


def test_a_wrong_command_in_its_own_process() -> None:
    child = subprocess.run(
        [sys.executable, str(SCRIPT), "--help"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        text=True,
    )
    assert Outcome(child.returncode, child.stdout, child.stderr) == (
        Outcome(12, "", "exit status 12\n")
    )


# --------------------------------------------------------------------------
# Step 2: the software
# --------------------------------------------------------------------------
@pytest.mark.parametrize("name", SOFTWARE)
def test_another_version(case: Case, name: str) -> None:
    case.software[name] += "1"
    case.assert_refused(21)
    assert case.loaded == []


@pytest.mark.parametrize("name", [name for name in SOFTWARE][1:])
def test_missing_package(case: Case, name: str) -> None:
    del case.software[name]
    case.assert_refused(21)
    assert case.loaded == []


def test_the_versions_come_from_the_metadata() -> None:
    assert refit.version is importlib.metadata.version
    assert refit.python_version is platform.python_version


# --------------------------------------------------------------------------
# Step 3: the computer
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    "own_id",
    [
        "",
        "0" * 31,
        "0" * 37,
        "g" * 32,
        "0" * 16 + " " + "0" * 16,
        FileNotFoundError("987654321"),
        UnicodeDecodeError("ascii", b"\xff", 0, 1, "987654321"),
        subprocess.CalledProcessError(1, "987654321"),
    ],
)
def test_computer_without_an_id(case: Case, own_id: str | Exception) -> None:
    case.hardware_id = own_id
    case.assert_refused(31)
    assert case.loaded == []


def test_the_id_keeps_its_case_and_loses_blanks_at_its_ends(
    case: Case,
) -> None:
    own_id = "0123ABCD-4567-89AB-CDEF-0123456789AB"
    case.hardware_id = f" {own_id}\r\n"
    assert case.run().code == 0
    record = json.loads((case.out_dir / RECORD).read_text())
    named = hashlib.sha256((COMPUTER_SALT + own_id).encode()).hexdigest()
    assert record["computer"] == named


def test_where_linux_keeps_the_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "machine-id").write_text("0f" * 16 + "\n")
    assert refit.MACHINE_ID == Path("/etc/machine-id")
    with monkeypatch.context() as patch:
        patch.setattr(refit, "MACHINE_ID", tmp_path / "machine-id")
        patch.setattr(sys, "platform", "linux")
        found = refit.hardware_id()
    assert found == "0f" * 16 + "\n"


@pytest.mark.parametrize(
    "own_id", ["0123ABCD-4567-89AB-CDEF-0123456789AB", ""]
)
def test_where_a_mac_keeps_the_id(
    monkeypatch: pytest.MonkeyPatch, own_id: str
) -> None:
    said = '+-o Mac\n    {\n      "IOPlatformSerialNumber" = "INVENTED"\n'
    if own_id:
        said += f'      "IOPlatformUUID" = "{own_id}"\n'
    commands = []

    def run(command: list[str], **_: object) -> subprocess.CompletedProcess:
        commands.append(command)
        return subprocess.CompletedProcess(command, 0, said, "")

    with monkeypatch.context() as patch:
        patch.setattr(subprocess, "run", run)
        patch.setattr(sys, "platform", "darwin")
        found = refit.hardware_id()
    assert found == own_id
    assert commands == [
        ["/usr/sbin/ioreg", "-rd1", "-c", "IOPlatformExpertDevice"]
    ]


# --------------------------------------------------------------------------
# Step 4: the commit and the package
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    "change",
    [
        lambda commit: "HEAD",
        lambda commit: commit[:39],
        lambda commit: commit + "0",
        lambda commit: commit + "\n",
        lambda commit: "A" * 40,
    ],
)
def test_commit_that_is_no_full_sha(case: Case, change) -> None:
    case.commit = change(case.commit)
    case.assert_refused(41)


@pytest.mark.parametrize("problem", ["changed", "untracked", "unreadable"])
def test_repository_that_is_not_clean(case: Case, problem: str) -> None:
    tree = make_repository(case.folder / "tree")
    case.use(tree)
    if problem == "changed":
        (tree / "note.txt").write_text("second\n")
    elif problem == "untracked":
        (tree / "new.txt").write_text("new\n")
    else:
        (tree / ".git" / "config").write_text("[broken\n")
    case.assert_refused(42)


def test_commit_that_is_not_the_head(case: Case) -> None:
    case.commit = "0" * 40
    case.assert_refused(43)


def test_package_from_another_place(case: Case) -> None:
    another = case.folder / "another"
    another.mkdir()
    case.use(make_repository(case.folder / "tree", package=another))
    case.assert_refused(44)


def test_package_that_cannot_be_imported(case: Case) -> None:
    case.patch.setitem(sys.modules, "populace_dynamics", None)
    case.assert_refused(44)


@pytest.mark.parametrize("name", MODULES)
@pytest.mark.parametrize("fault", ["version", "no version", "folder", "none"])
def test_package_that_python_loads(case: Case, name: str, fault: str) -> None:
    """The installed records are right, and what Python loads is not."""
    right = vars(case.modules[name])
    case.modules[name] = {
        "version": SimpleNamespace(**right | {"__version__": "9.9.9"}),
        "no version": SimpleNamespace(__file__=right["__file__"]),
        "folder": SimpleNamespace(
            **right | {"__file__": str(case.folder / name / "__init__.py")}
        ),
        "none": ImportError("987654321"),
    }[fault]
    case.donor_dir = case.folder / "not there"
    case.assert_refused(45)


def test_packages_of_this_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two real packages pass, with the versions that are installed here."""
    names = {"numpy": "numpy", "pandas": "pandas"}
    monkeypatch.setattr(refit, "MODULES", names)
    for name in names:
        installed = importlib.metadata.version(name)
        monkeypatch.setitem(refit.SOFTWARE, name, installed)
    refit.check_modules()


# --------------------------------------------------------------------------
# Step 5: the output folder
# --------------------------------------------------------------------------
@pytest.mark.parametrize("kind", ["folder", "file", "dangling link"])
def test_output_folder_that_exists(case: Case, kind: str) -> None:
    if kind == "folder":
        case.out_dir.mkdir()
    elif kind == "file":
        case.out_dir.write_text("someone's work")
    else:
        case.out_dir.symlink_to(case.folder / "nowhere")
    # None of these checks needs the donor file.
    case.donor_dir = case.folder / "no donor"
    case.assert_refused(51)


def test_output_folder_without_a_parent(case: Case) -> None:
    case.donor_dir = case.folder / "no donor"
    case.out_dir = case.folder / "missing" / "out"
    case.assert_refused(52)


@pytest.mark.parametrize("place", ["tree/out", "tree/deep/out", "link/out"])
@pytest.mark.parametrize("kind", ["folder", "file"])
def test_output_folder_inside_a_git_work_tree(
    case: Case, place: str, kind: str
) -> None:
    """A linked work tree has a file named .git, not a folder."""
    tree = case.folder / "tree"
    (tree / "deep").mkdir(parents=True)
    (case.folder / "link").symlink_to(tree / "deep")
    if kind == "folder":
        (tree / ".git").mkdir()
    else:
        (tree / ".git").write_text("gitdir: elsewhere\n")
    case.donor_dir = case.folder / "no donor"
    case.out_dir = case.folder / place
    case.assert_refused(53)


@pytest.mark.parametrize("free", [1_999_999_999, OSError("987654321")])
def test_disk_without_room(case: Case, free: int | Exception) -> None:
    case.free = free
    case.donor_dir = case.folder / "no donor"
    case.assert_refused(54)
    assert case.measured == [case.folder]


# --------------------------------------------------------------------------
# Step 6: the donor file's record, and partial folders
# --------------------------------------------------------------------------
@pytest.mark.parametrize("left", [None, f"{DONOR_RECORD}.partial"])
def test_donor_folder_without_a_record(case: Case, left: str | None) -> None:
    path = case.donor_dir / DONOR_RECORD
    if left is None:
        path.unlink()
    else:
        path.rename(case.donor_dir / left)
    case.assert_refused(61)


@pytest.mark.parametrize(
    "content",
    [b"", b"{", b"\xff", b"[]", b"null", b"[" * 100_000],
    ids=["empty", "open", "no text", "list", "null", "too deep"],
)
def test_record_that_is_no_object(case: Case, content: bytes) -> None:
    (case.donor_dir / DONOR_RECORD).write_bytes(content)
    case.assert_refused(62)


def test_record_that_python_gives_up_on(case: Case) -> None:
    """How deep a text may be depends on the computer, so this is the error."""

    def too_deep(content: bytes) -> None:
        raise RecursionError("987654321")

    case.patch.setattr(refit.json, "loads", too_deep)
    case.assert_refused(62)


@pytest.mark.parametrize(
    "keys, value",
    [
        (("extra",), 1),
        (("commit",), REMOVED),
        (("commit",), "c" * 39),
        (("commit",), "C" * 40),
        (("commit",), 7),
        (("versions",), REMOVED),
        (("versions",), []),
        (("versions", EARLY), REMOVED),
        (("versions", FULL), REMOVED),
        (("versions", "third.npz"), {}),
        (("versions", FULL), "3" * 64),
        (("versions", FULL, "extra"), 1),
        (("versions", FULL, "sha256"), REMOVED),
        (("versions", FULL, "sha256"), "A" * 64),
        (("versions", EARLY, "sha256"), "3" * 63),
        (("versions", FULL, "people"), REMOVED),
        (("versions", FULL, "people"), "4"),
        (("versions", FULL, "people"), 4.0),
        (("versions", FULL, "people"), True),
        (("versions", EARLY, "people"), None),
        (("versions", FULL, "earnings_rows"), REMOVED),
        (("versions", FULL, "earnings_rows"), True),
        (("input_sha256",), REMOVED),
        (("input_sha256", DEMOGRAPHIC), REMOVED),
        (("input_sha256", ANNUAL), "2" * 65),
        (("input_sha256", "third.csv"), "3" * 64),
    ],
)
def test_record_of_another_form(
    case: Case, keys: tuple[str, ...], value: object
) -> None:
    """It is refused before either version is looked for."""
    case.edit_record(keys, value)
    (case.donor_dir / EARLY).unlink()
    (case.donor_dir / FULL).unlink()
    case.assert_refused(62)


@pytest.mark.parametrize("name", [EARLY, FULL])
def test_missing_version(case: Case, name: str) -> None:
    (case.donor_dir / name).unlink()
    case.assert_refused(63)


@pytest.mark.parametrize("name", [EARLY, FULL])
def test_version_under_its_temporary_name(case: Case, name: str) -> None:
    path = case.donor_dir / name
    path.rename(case.donor_dir / f"{name}.partial")
    case.assert_refused(63)


@pytest.mark.parametrize("name", [EARLY, FULL])
def test_version_with_one_byte_changed(case: Case, name: str) -> None:
    path = case.donor_dir / name
    content = bytearray(path.read_bytes())
    content[len(content) // 2] ^= 1
    path.write_bytes(content)
    case.assert_refused(64)


@pytest.mark.parametrize("name", [EARLY, FULL, DONOR_RECORD, "other"])
def test_whole_folder_with_a_partial_name(case: Case, name: str) -> None:
    (case.donor_dir / f"{name}.partial").write_bytes(b"left over")
    case.assert_refused(65)


@pytest.mark.parametrize(
    "changed",
    [
        {DEMOGRAPHIC: "1" * 64},
        {ANNUAL: "2" * 64},
        {
            DEMOGRAPHIC: donor.INPUT_SHA256[ANNUAL],
            ANNUAL: donor.INPUT_SHA256[DEMOGRAPHIC],
        },
    ],
    ids=["people", "earnings", "swapped"],
)
def test_donor_file_from_other_inputs(
    case: Case, changed: dict[str, str]
) -> None:
    """Such as a donor file of invented people."""
    case.edit_record(("input_sha256",), {**donor.INPUT_SHA256, **changed})
    case.assert_refused(66)


# --------------------------------------------------------------------------
# Step 7: the version through 2006
# --------------------------------------------------------------------------
def test_version_that_is_no_archive(case: Case) -> None:
    """The record names its hash, so only reading it shows the fault."""
    path = case.donor_dir / FULL
    path.write_bytes(b"987654321")
    case.edit_record(("versions", FULL, "sha256"), sha256_of(path))
    case.assert_refused(71)


def test_version_without_a_late_row(case: Case) -> None:
    case.write_other_people(donor.through(donor_version(), 1988))
    case.assert_refused(71)


def test_version_replaced_between_the_two_reads(case: Case) -> None:
    """Another whole version, with as many people and rows as the record's."""
    other = donor_version(row_earnings=[2 * paid for paid in ROWS.values()])
    write_donor_folder(case.folder / "other donor", other)
    read = refit.read_donor_record

    def replacing(*arguments: object) -> tuple[dict, str]:
        record = read(*arguments)
        os.replace(case.folder / "other donor" / FULL, case.donor_dir / FULL)
        return record

    case.patch.setattr(refit, "read_donor_record", replacing)
    case.assert_refused(71)


@pytest.mark.parametrize("field, right", [("people", 4), ("earnings_rows", 6)])
@pytest.mark.parametrize("step", [-1, 1])
def test_counts_that_are_not_the_records(
    case: Case, field: str, right: int, step: int
) -> None:
    case.edit_record(("versions", FULL, field), right + step)
    case.assert_refused(72)


@pytest.mark.parametrize("ids", [[11, 25, 25, 77], [25, 11, 40, 77]])
def test_ids_that_do_not_rise(case: Case, ids: list[int]) -> None:
    case.write_other_people(donor_version(person_id=ids))
    case.assert_refused(73)


@pytest.mark.parametrize("sex", [0, 4])
def test_another_sex(case: Case, sex: int) -> None:
    case.write_other_people(donor_version(sex=[1, 2, sex, 3]))
    case.assert_refused(74)


# --------------------------------------------------------------------------
# Step 9: the fit
# --------------------------------------------------------------------------
def test_output_folder_that_cannot_be_made(case: Case) -> None:
    def refused(*_: object, **__: object) -> None:
        raise OSError("987654321")

    with case.patch.context() as patch:
        patch.setattr(Path, "mkdir", refused)
        case.assert_refused(91)


def test_output_folder_that_somebody_makes_after_the_check(
    case: Case,
) -> None:
    def making(folder: Path) -> int:
        case.out_dir.mkdir()
        return 10**12

    case.free_bytes = making
    assert case.run() == Outcome(91, "", "exit status 91\n")
    assert case.output_names() == []


def test_error_that_no_rule_names(case: Case) -> None:
    def failing(path: Path) -> str:
        if path.name == FIT_SCRIPT.name:
            raise RuntimeError("987654321")
        return sha256_of(path)

    case.patch.setattr(refit, "file_sha256", failing)
    case.assert_refused(121)
    assert case.output_names() == []


def test_script_of_the_fit_that_cannot_be_loaded(case: Case) -> None:
    script = 'raise ImportError("987654321")\n'
    case.use(make_repository(case.folder / "tree", fit_script=script))
    case.assert_refused(92)
    assert case.output_names() == []


@pytest.mark.parametrize("fits", [1, 2])
@pytest.mark.parametrize(
    "returned",
    [
        ValueError("987654321"),
        None,
        (None, None),
        (37, {"people": 37}),
        (0, {}),
        (True, {}),
        b"oops",
        (Fill(b"987654321"),),
        (Fill(b"987654321"), {}, {}),
        [Fill(b"987654321"), {}],
        (Fill(b""), {}),
        (Fill("987654321"), {}),
        (Fill(bytearray(b"987654321")), {}),
    ],
    ids=[
        "an error",
        "None",
        "no fill",
        "a number",
        "the number 0",
        "a truth value",
        "bytes",
        "one thing",
        "three things",
        "a list",
        "an empty fill",
        "a fill of text",
        "a fill that can change",
    ],
)
def test_fit_that_fails(case: Case, fits: int, returned: object) -> None:
    """The first of the two calls fails, or the second."""

    def failing(name: str, *arrays: np.ndarray) -> object:
        good = case.stand_in(name, *arrays)
        return good if len(case.calls) < fits else value_or_raise(returned)

    case.fit = failing
    case.assert_refused(93, fits=fits)
    assert case.output_names() == []


# --------------------------------------------------------------------------
# Nothing leaks
# --------------------------------------------------------------------------
PRINTED, WARNED, RETURNED, RAISED, FITTED = (
    "987654321",
    "876543219",
    "765432198",
    "654321987",
    "543219876",
)


def make_loud(case: Case, error: BaseException | None = None) -> None:
    """Take a fit that says all it can, and raises the error if any."""

    def loud(name: str, *arrays: np.ndarray) -> tuple[Fill, dict]:
        case.stand_in(name, *arrays)
        print(PRINTED, flush=True)
        print(PRINTED, file=sys.stderr, flush=True)
        warnings.warn(WARNED, stacklevel=1)
        if error is not None:
            raise error
        return Fill(FITTED.encode()), {"people": int(RETURNED)}

    case.fit = loud


def test_nothing_leaks_from_a_good_run(case: Case) -> None:
    make_loud(case)
    with warnings.catch_warnings():
        # A warning that isn't off would stop the fit.
        warnings.simplefilter("error")
        outcome = case.run()
    assert outcome == case.good_outcome()
    assert len(case.calls) == 2
    fills = (case.out_dir / ODD_FOREST, case.out_dir / PRE_DONOR)
    for path in fills:
        assert path.read_bytes() == FITTED.encode()
    others = [
        path.read_text()
        for path in case.out_dir.rglob("*")
        if path.is_file() and path not in fills
    ]
    assert len(others) == 1
    everything = "\n".join([outcome.out, outcome.err, *others])
    for figure in (PRINTED, WARNED, RETURNED, FITTED):
        assert figure not in everything


@pytest.mark.parametrize(
    "error, code",
    [
        (ValueError(RAISED), 93),
        (SystemExit(RAISED), 121),
        (KeyboardInterrupt(RAISED), 121),
    ],
)
def test_nothing_leaks_from_a_fit_that_raises(
    case: Case, error: BaseException, code: int
) -> None:
    """The number is all that is printed, and no file is left."""
    make_loud(case, error)
    case.assert_refused(code, fits=1)
    assert case.output_names() == []


def test_interrupt_right_after_the_result(case: Case) -> None:
    """The three files are there, and no hash is printed."""

    class Interrupted(warnings.catch_warnings):
        def __exit__(self, *error: object) -> None:
            super().__exit__(*error)
            raise KeyboardInterrupt

    stand_in = SimpleNamespace(
        catch_warnings=Interrupted, simplefilter=warnings.simplefilter
    )
    case.patch.setattr(refit, "warnings", stand_in)
    assert case.run() == Outcome(121, "", "exit status 121\n")
    assert case.output_names() == sorted(OUTPUT)


# --------------------------------------------------------------------------
# Steps 10 and 11: the output
# --------------------------------------------------------------------------
@pytest.mark.parametrize("synced", [0, 1, 2])
def test_file_that_cannot_be_written(case: Case, synced: int) -> None:
    sync, done = os.fsync, []

    def failing(descriptor: int) -> None:
        if len(done) == synced:
            raise OSError("987654321")
        sync(descriptor)
        done.append(descriptor)

    with case.patch.context() as patch:
        patch.setattr(os, "fsync", failing)
        case.assert_refused(101, fits=2)
    assert case.output_names() == sorted(
        f"{name}.partial" for name in OUTPUT[: synced + 1]
    )


@pytest.mark.parametrize("renamed", [0, 1, 2])
@pytest.mark.parametrize(
    "error, code", [(OSError("987654321"), 101), (KeyboardInterrupt(), 121)]
)
def test_stop_before_each_rename(
    case: Case, renamed: int, error: BaseException, code: int
) -> None:
    """The files stay where they are, and the record has no name yet."""
    replace, done = os.replace, []

    def failing(source: Path, target: Path) -> None:
        if len(done) == renamed:
            raise error
        replace(source, target)
        done.append(target)

    with case.patch.context() as patch:
        patch.setattr(os, "replace", failing)
        case.assert_refused(code, fits=2)
    assert case.output_names() == sorted(
        [
            *OUTPUT[:renamed],
            *(f"{name}.partial" for name in OUTPUT[renamed:]),
        ]
    )


# --------------------------------------------------------------------------
# The program in a process of its own
# --------------------------------------------------------------------------
#: Runs the program from the path that it is given, on an invented computer.
#: Its log handlers are there before the program starts. Of the packages, it
#: finds the real pandas if it is told to, and stand-ins for the others.
CHILD = """
import importlib.util
import json
import logging
import os
import sys
import sysconfig
from types import SimpleNamespace

_, script, software, arguments, real_pandas = sys.argv
software = json.loads(software)
for stream in (sys.stdout, sys.stderr):
    logging.getLogger().addHandler(logging.StreamHandler(stream))
if "OWN_COPY" in os.environ:
    own = os.fdopen(os.dup(int(os.environ["OWN_COPY"])), "w")
    logging.getLogger().addHandler(logging.StreamHandler(own))
if "STALE" in os.environ:
    stale = open(os.environ["STALE"], "w")
    os.close(stale.fileno())
    logging.getLogger().addHandler(logging.StreamHandler(stale))
spec = importlib.util.spec_from_file_location("refit", script)
refit = importlib.util.module_from_spec(spec)
spec.loader.exec_module(refit)
load_script = refit.load_script


def load(name):
    module = load_script(name)
    if name == refit.DONOR_SCRIPT:
        module.folders_above = lambda folder: []
        module.free_bytes = lambda folder: 10**12
    return module


def import_module(name):
    if name == "pandas" and real_pandas == "yes":
        return importlib.import_module(name)
    package = {"sklearn": "scikit-learn"}.get(name, name.replace("_", "-"))
    return SimpleNamespace(
        __version__=software[package],
        __file__=sysconfig.get_path("purelib") + "/stand_in.py",
    )


refit.load_script = load
refit.import_module = import_module
refit.version = software.__getitem__
refit.python_version = lambda: software["python"]
refit.hardware_id = lambda: "0" * 32
sys.exit(refit.main(json.loads(arguments)))
"""

#: Stands in for the package. It notes where the readers look at its import.
PACKAGE_FILES = {
    "__init__.py": f'import os\n\nPLACE = os.environ["{EPUF_DIR}"]\n',
    "estimates/epuf_fill.py": "",
    "harness/epuf_fill_gate.py": "",
    "harness/epuf_operator.py": "def wage_base(year):\n    return 1000.0\n",
}

#: A script of the fit that prints as it is loaded, and leaves two objects
#: that print and fail when they are freed. The second is part of a cycle.
LOUD_SCRIPT = """
import sys
import warnings

import populace_dynamics

print("987654321", flush=True)
print("987654321", file=sys.stderr, flush=True)
warnings.warn("876543219")


class Late:
    def __del__(self):
        print("765432198", flush=True)
        raise ValueError("654321987")


class Fill:
    def to_bytes(self):
        return populace_dynamics.PLACE.encode()


def fit(name, shares, birth, sex, person_id):
    late, cycle = Late(), Late()
    cycle.itself = cycle
    if FAILS:
        raise FAILS("543219876")
    return Fill(), {}
"""


def use_loud_repository(case: Case, fails: str = "None") -> None:
    """Take a repository with the package and the script above."""
    package = case.folder / "package"
    for name, text in PACKAGE_FILES.items():
        (package / name).parent.mkdir(parents=True, exist_ok=True)
        (package / name).write_text(text)
    script = f"FAILS = {fails}\n{LOUD_SCRIPT}"
    case.use(make_repository(case.folder / "tree", script, package))


def run_child(
    case: Case,
    closed: str = "",
    arguments: list[str] | None = None,
    packages: Path | None = None,
    unread: str = "",
    own_copy: int | None = None,
    stale: bool = False,
    limit: int | None = None,
) -> Outcome:
    """Run the repository's program, with outputs closed as the shell is told.

    The unread output, if any, is a pipe that nobody reads. The folder of
    packages, if any, comes early on Python's path. A log handler may have
    its own copy of an output, or a stream of its own whose descriptor is
    closed. The limit is on the number of open files.
    """
    reader, writer = os.pipe()
    os.close(reader)
    if arguments is None:
        arguments = case.arguments()
    least = "" if limit is None else f"ulimit -n {limit}; "
    command = [
        *("/bin/bash", "-c", f'{least}exec "$@" {closed}', "bash"),
        *(sys.executable, "-c", CHILD),
        str(case.repository / "scripts" / SCRIPT.name),
        *(json.dumps(SOFTWARE), json.dumps(arguments)),
        "no" if packages is None else "yes",
    ]
    early = {} if packages is None else {"PYTHONPATH": str(packages)}
    if own_copy is not None:
        early["OWN_COPY"] = str(own_copy)
    if stale:
        early["STALE"] = str(case.folder / "another log")
    outputs = dict.fromkeys(("stdout", "stderr"), subprocess.PIPE)
    if unread:
        outputs[unread] = writer
    try:
        child = subprocess.run(
            command,
            env=os.environ | early,
            stdin=subprocess.DEVNULL,
            text=True,
            **outputs,
        )
    finally:
        os.close(writer)
    return Outcome(child.returncode, child.stdout or "", child.stderr or "")


@pytest.mark.parametrize("unread", ["", "stdout"])
def test_good_run_in_its_own_process(case: Case, unread: str) -> None:
    """If the result can't be printed, the three files are there and count.

    The package comes from the program's own repository, and the readers
    look in a folder that isn't there before it is imported.
    """
    use_loud_repository(case)
    outcome = run_child(case, unread=unread)
    if unread:
        assert outcome == Outcome(111, "", "")
    else:
        assert outcome == case.good_outcome()
    assert case.output_names() == sorted(OUTPUT)
    place = str(case.out_dir / "no-epuf-files").encode()
    for name in (ODD_FOREST, PRE_DONOR):
        assert (case.out_dir / name).read_bytes() == place


@pytest.mark.parametrize(
    "error, code", [("ValueError", 93), ("KeyboardInterrupt", 121)]
)
def test_fit_that_fails_in_its_own_process(
    case: Case, error: str, code: int
) -> None:
    """What the failed fit held prints nothing as it is freed."""
    use_loud_repository(case, fails=error)
    assert run_child(case) == Outcome(code, "", f"exit status {code}\n")
    assert case.output_names() == []


def test_number_that_cannot_be_printed(case: Case) -> None:
    """It is still the exit code, and standard output stays empty."""
    outcome = run_child(case, unread="stderr", arguments=["--help"])
    assert outcome == Outcome(12, "", "")


@pytest.mark.parametrize("closed", ["1>&-", "2>&-", "1>&- 2>&-"])
def test_output_that_is_closed_at_the_start(case: Case, closed: str) -> None:
    use_loud_repository(case)
    assert run_child(case, closed) == Outcome(11, "", "")
    assert not case.out_dir.exists()


#: Ways in which something could hold an output already: its own copy, a high
#: number, descriptor 0, and the output's file opened once more by its name.
HOLDERS = {
    "copy": lambda number, path: os.dup(number),
    "high number": lambda number, path: os.dup2(number, 200),
    "input": lambda number, path: os.dup2(number, 0),
    "name": lambda number, path: os.open(path, os.O_RDONLY),
}


def run_after(case: Case, first: Callable[[], object]) -> Outcome:
    """Run the program, and do this before its first step."""
    hide = refit.hide_outputs

    def late_hide() -> tuple[int, int]:
        first()
        return hide()

    with case.patch.context() as patch:
        patch.setattr(refit, "hide_outputs", late_hide)
        return case.run()


@pytest.mark.parametrize("number", [1, 2])
@pytest.mark.parametrize("holder", HOLDERS)
def test_another_descriptor_that_leads_to_an_output(
    case: Case, holder: str, number: int
) -> None:
    """The donor file's record isn't even there."""
    (case.donor_dir / DONOR_RECORD).unlink()
    path, opened = case.folder / f"output-{number}", []
    before = os.dup(0)
    try:
        outcome = run_after(
            case, lambda: opened.append(HOLDERS[holder](number, path))
        )
    finally:
        os.dup2(before, 0)
        for descriptor in {before, *opened} - {0}:
            os.close(descriptor)
    assert len(opened) == 1
    assert outcome == Outcome(11, "", "")
    assert not case.out_dir.exists()


@pytest.mark.parametrize("number", [1, 2])
def test_output_that_is_closed_after_the_start(
    case: Case, number: int
) -> None:
    outcome = run_after(case, lambda: os.close(number))
    assert outcome == Outcome(11, "", "")
    assert not case.out_dir.exists()


@pytest.mark.parametrize("name", ["__stdout__", "__stderr__"])
def test_a_file_that_took_the_number_of_an_output(
    case: Case, name: str
) -> None:
    """Python has no stream for the output then, and the number is open."""
    case.patch.setattr(sys, name, None)
    assert case.run() == Outcome(11, "", "")
    assert not case.out_dir.exists()


@pytest.mark.parametrize("fault", ["list", "file"])
def test_descriptors_that_cannot_be_read(case: Case, fault: str) -> None:
    listdir, file_of = os.listdir, refit.file_of

    def failing_list(folder: object = ".") -> list[str]:
        if folder == "/dev/fd":
            raise PermissionError(errno.EACCES, "987654321")
        return listdir(folder)

    def failing_file(descriptor: int) -> tuple[int, int]:
        if descriptor not in (1, 2):
            raise OSError(errno.EIO, "987654321")
        return file_of(descriptor)

    if fault == "list":
        case.patch.setattr(os, "listdir", failing_list)
    else:
        case.patch.setattr(refit, "file_of", failing_file)
    assert case.run() == Outcome(11, "", "")
    assert not case.out_dir.exists()


@pytest.mark.parametrize("number", [1, 2])
def test_log_handler_with_its_own_copy(case: Case, number: int) -> None:
    """The program stops, and a copy without the look at them would leak."""
    use_speaking_repository(case, "log handler")
    assert run_child(case, own_copy=number) == Outcome(11, "", "")
    assert not case.out_dir.exists()


def test_log_stream_whose_descriptor_is_closed(case: Case) -> None:
    """Its number is free, and no private copy may take it."""
    use_speaking_repository(case, "log handler")
    assert run_child(case, stale=True) == case.good_outcome()


def test_that_stream_would_get_text_out(case: Case) -> None:
    """If the copies took the lowest free numbers."""
    low = {
        text: text.replace("200", "3")
        for text in (KEEPING.format(1), KEEPING.format(2))
    }
    use_speaking_repository(case, "log handler", low)
    outcome = run_child(case, stale=True)
    assert outcome.code == 0
    assert "987654321" in outcome.out


@pytest.mark.parametrize("limit", [150, 256])
def test_limit_on_open_files(case: Case, limit: int) -> None:
    """A job of launchd has 256."""
    use_loud_repository(case)
    outcome = run_child(case, limit=limit)
    if limit == 256:
        assert outcome == case.good_outcome()
    else:
        assert outcome == Outcome(11, "", "")
        assert not case.out_dir.exists()


@pytest.mark.parametrize("number", [1, 2])
def test_that_handler_would_get_text_out(case: Case, number: int) -> None:
    look = "            raise SharedOutput(descriptor)\n"
    use_speaking_repository(case, "log handler", {look: "            pass\n"})
    outcome = run_child(case, own_copy=number)
    assert outcome.code == 0
    assert "987654321" in (outcome.out, outcome.err)[number - 1]


@pytest.mark.parametrize("its_version", ["9.9.9", SOFTWARE["pandas"]])
def test_second_pandas_early_on_the_path(case: Case, its_version: str) -> None:
    """The installed record is right. Even the same version is refused."""
    use_loud_repository(case)
    packages = case.folder / "early"
    packages.mkdir()
    (packages / "pandas.py").write_text(f"__version__ = {its_version!r}\n")
    outcome = run_child(case, packages=packages)
    assert outcome == Outcome(45, "", "exit status 45\n")
    assert not case.out_dir.exists()


# --------------------------------------------------------------------------
# Every way in which text could get out, in a process of its own
# --------------------------------------------------------------------------
#: A program that writes to every output that it was given.
WRITER = """
import os
for output in range(1, 256):
    try:
        os.write(output, b"987654321")
    except OSError:
        pass
"""
WAYS = {
    "original streams": """
        for stream in (sys.__stdout__, sys.__stderr__):
            print("987654321", file=stream, flush=True)
    """,
    "log handler": 'logging.getLogger().error("987654321")',
    "direct write": """
        os.write(1, b"987654321")
        os.write(2, b"987654321")
    """,
    "compiled code": """
        library = ctypes.CDLL(None)
        library.puts(b"987654321")
        library.fflush(None)
    """,
    "compiled code at the end": 'ctypes.CDLL(None).puts(b"987654321")',
    "child process": f"""
        command = [sys.executable, "-c", {WRITER!r}]
        subprocess.run(command, close_fds=False)
    """,
    "shutdown": """
        for stream in (sys.stdout, sys.stderr):
            atexit.register(print, "987654321", file=stream, flush=True)
    """,
}
SPEAKING_SCRIPT = """
import atexit
import ctypes
import logging
import os
import subprocess
import sys


class Fill:
    def to_bytes(self):
        return b"a fill"


def fit(name, shares, birth, sex, person_id):
{way}
    return Fill(), {{}}
"""
HIDING = "    os.dup2(nowhere, 1)\n    os.dup2(nowhere, 2)\n"
KEEPING = "        fcntl.fcntl({0}, fcntl.F_DUPFD_CLOEXEC, 200),\n"


def use_speaking_repository(
    case: Case, way: str, changes: dict[str, str] | None = None
) -> None:
    """Take a fit that speaks in this way, and the program or a changed copy.

    The copy has other text in the place of each text that is changed.
    """
    use_loud_repository(case)
    body = textwrap.indent(textwrap.dedent(WAYS[way]).strip(), "    ")
    program = SCRIPT.read_text(encoding="utf-8")
    for removed, instead in (changes or {}).items():
        assert program.count(removed) == 1
        program = program.replace(removed, instead)
    case.use(
        make_repository(
            case.folder / "speaking tree",
            SPEAKING_SCRIPT.format(way=body),
            case.folder / "package",
            program,
        )
    )


@pytest.mark.parametrize("way", WAYS)
def test_no_other_text_gets_out(case: Case, way: str) -> None:
    use_speaking_repository(case, way)
    assert run_child(case) == case.good_outcome()


@pytest.mark.parametrize("way", WAYS)
def test_it_would_get_out_of_a_program_that_hides_nothing(
    case: Case, way: str
) -> None:
    """So the test above can fail."""
    use_speaking_repository(case, way, {HIDING: ""})
    outcome = run_child(case)
    assert outcome.code == 0
    assert "987654321" in outcome.out + outcome.err


def test_a_child_process_would_write_to_the_private_copies(case: Case) -> None:
    """If it got them. The outputs themselves are hidden here."""
    kept = {
        text: text.replace("_CLOEXEC", "")
        for text in (KEEPING.format(1), KEEPING.format(2))
    }
    use_speaking_repository(case, "child process", kept)
    outcome = run_child(case)
    assert outcome.code == 0
    assert "987654321" in outcome.out
    assert "987654321" in outcome.err


# --------------------------------------------------------------------------
# Writing the result
# --------------------------------------------------------------------------
def test_output_that_takes_a_few_bytes_at_a_time(case: Case) -> None:
    write = os.write
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(
            os, "write", lambda output, content: write(output, content[:7])
        )
        outcome = case.run()
    assert outcome == case.good_outcome()


@pytest.mark.parametrize(
    "answer",
    [0, OSError("987654321"), BlockingIOError(), KeyboardInterrupt()],
    ids=["nothing taken", "error", "full pipe", "interrupt"],
)
@pytest.mark.parametrize("good", [True, False])
def test_output_that_fails_after_a_few_bytes(
    case: Case, answer: object, good: bool
) -> None:
    """Nothing more is written to either output. The exit code says it."""
    write, calls = os.write, []

    def failing(output: int, content: bytes) -> int:
        calls.append(output)
        if len(calls) == 1:
            return write(output, content[:7])
        if isinstance(answer, BaseException):
            raise answer
        return answer

    # Pytest itself may write after a failed test, so this ends before.
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(os, "write", failing)
        outcome = case.run(None if good else ["--help"])
    assert len(calls) == 2
    if good:
        whole = case.good_outcome().out
        assert outcome == Outcome(111, whole[:7], "")
        assert case.output_names() == sorted(OUTPUT)
    else:
        assert outcome == Outcome(12, "", "exit st")


# --------------------------------------------------------------------------
# The real fit
# --------------------------------------------------------------------------
#: How many invented people enter the donor file for the real fit.
PEOPLE = 500


def has_the_software() -> bool:
    """Whether this computer has the six versions."""
    try:
        return all(
            wanted
            == (
                platform.python_version()
                if name == "python"
                else importlib.metadata.version(name)
            )
            for name, wanted in SOFTWARE.items()
        )
    except importlib.metadata.PackageNotFoundError:
        return False


def invented_rows(
    should_enter,
) -> tuple[list[list[str]], list[list[str]]]:
    """The rows of the two EPUF files for enough people that enter.

    They are born from 1905 to 1990. About one in fifty has sex 3, and one in
    twenty has no earnings row.
    """
    rng = random.Random(7)
    demographic, annual = [], []
    entering = 0
    for person in rng.sample(range(10_000_000, 100_000_000), 6 * PEOPLE):
        if entering == PEOPLE:
            break
        entering += should_enter(person)
        birth_year = 1905 + len(demographic) % 86
        sex = 3 if rng.random() < 0.02 else rng.randrange(1, 3)
        demographic.append(
            [str(person), str(birth_year), str(sex), "39", "8", "4"]
        )
        if rng.random() < 0.05:
            continue
        level = rng.uniform(0.1, 1.1)
        for year in range(max(1951, birth_year + 18), 2007):
            if year - birth_year <= 75 and rng.random() < 0.8:
                share = min(1.0, level * rng.uniform(0.6, 1.4))
                amount = max(1, int(share * wage_base(year)))
                annual.append([str(person), str(year), str(amount), "4"])
    assert entering == PEOPLE
    return demographic, annual


@pytest.mark.skipif(
    not has_the_software(), reason="needs the six versions of the record"
)
def test_the_fills_equal_those_from_the_repositorys_matrix(
    case: Case,
) -> None:
    """Byte for byte, and again when the program runs a second time."""
    helpers = load(
        "donor_file_test_helpers",
        ROOT / "tests" / "test_build_gate_h1_donor_file.py",
    )
    inputs = helpers.write_inputs(
        case.folder / "inputs", *invented_rows(helpers.should_enter)
    )
    case.donor_dir = case.folder / "real donor"
    with case.patch.context() as patch:
        patch.setattr(helpers.donor, "folders_above", lambda folder: [])
        patch.setattr(helpers.donor, "free_bytes", lambda folder: 10**12)
        code = helpers.donor.run(
            inputs.folder,
            case.donor_dir,
            input_sha256=inputs.sha256,
            input_rows=inputs.rows,
            repository=case.repository,
        )
    assert code == 0
    # The program refuses a donor file of invented people by its inputs.
    case.assert_refused(66)
    case.edit_record(("input_sha256",), dict(donor.INPUT_SHA256))

    # The repository's readers come back for the invented files alone.
    with case.patch.context() as patch:
        for module, name, reader in READERS:
            if name != "test_part":
                patch.setattr(module, name, reader)
        matrix = helpers.repository_matrix(inputs)
    assert matrix.earnings.shape == (PEOPLE, 56)
    assert set(matrix.sex.tolist()) == {1, 2, 3}
    assert not matrix.earnings.any(axis=1).all()
    caps = np.array([wage_base(year) for year in range(1951, 2007)], float)
    shares = matrix.earnings / caps[None, :]
    arrays = shares, matrix.birth_year, matrix.sex, matrix.person_id
    given = [values.tobytes() for values in arrays]

    # First without the program, so that an error of the fit shows itself.
    case.fit = case.modules = None
    case.use(make_repository(case.folder / "tree", fit_script=FIT_SCRIPT))
    every_second = tuple(values[::2].copy() for values in arrays)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        script = refit.load_script("fit_epuf_fills")
        fills, others = (
            [
                script.fit(name, *people)[0].to_bytes()
                for name in ("odd_forest", "pre_donor")
            ]
            for people in (arrays, every_second)
        )
    # "is True", because a failed comparison would show the bytes.
    assert ([values.tobytes() for values in arrays] == given) is True
    # The comparisons below can fail: each fill depends on the people.
    assert (fills[0] != others[0]) is True
    assert (fills[1] != others[1]) is True

    runs = []
    for name in ("first", "second"):
        case.out_dir = case.folder / name
        assert case.run() == case.good_outcome()
        runs.append([(case.out_dir / file).read_bytes() for file in OUTPUT])
    assert (runs[0] == runs[1]) is True
    assert (fills[0] == runs[0][0]) is True
    assert (fills[1] == runs[0][1]) is True
