r"""Fit gate_epuf_fill's two career fills again, on the H1 gate's donor file.

The H1 registration names this script. It reads the version of the donor file
through 2006, gives everybody in it to the function that gate_epuf_fill
registered, which fits ``odd_forest`` and ``pre_donor`` with its own parameters
and decides whom it uses, and writes three files into a new folder outside any
git work tree:

- ``gate-h1-fill-odd-forest.bin`` and ``gate-h1-fill-pre-donor.bin``: the
  fills;
- ``gate-h1-refit-record.json``: their SHA-256, the SHA-256 of the donor file
  and its record, the commit, the SHA-256 of the code of the fit, the software
  and the computer. It leaves out their sizes, because a size can give away
  how many people a fill holds.

The three files get their final names last, the record's after the others'. A
folder without the record holds no result. A run that fails leaves what it
wrote where it is.

    python scripts/fit_gate_h1_fill_refit.py --donor-dir DIR --commit SHA \
        --out-dir DIR

A good run prints the SHA-256 of the two fills, of its record and of the donor
file, then ``exit status 0``. A failed run prints ``exit status N`` on standard
error. Neither prints anything else. Before the script loads anything but the
standard library, it points outputs 1 and 2 of the process at nothing and keeps
a private copy of each for its own lines. So nothing else gets out: no text of
Python, of a log handler, of compiled code or of a child process, not even
while Python shuts down. A crash in compiled code leaves no message either,
only its exit code and the lines that were printed before it. If another
descriptor of the process leads to the same file as output 1 or 2, a log
handler's own copy for example, the script stops before it reads anything. It
can't see code that opens such a file by its name later on, a stream that still
holds the number of a private copy, 200 or a little more, though its own
descriptor is closed, or text from before its own first step.

N is also the exit code of the process, and the exit code is what counts. The
``exit status`` line is the last thing that is printed. If the script can't
write its lines, it writes nothing more, so the line can be missing. After an
interrupt once the files are there, or a failure after the last line, the exit
code can be another than the line's, 111 or one of Python's own among them. A
run without the line, or with another number in it than the exit code, isn't a
good run.

The script relies on the donor script for a sound donor file: every row belongs
to a person on the list, no person has a year twice, and the years are right.
It checks the file's SHA-256 against the donor file's record. It can't tell
whether that record comes from the approved run.

The numbers:

0    The run was good.
11   Output 1 or 2 is closed or can't be copied, or another descriptor leads
     to the same file, or the list of descriptors can't be read, or the
     system allows no number from 200 up. The script prints nothing, and has
     read no data. The outputs aren't hidden then, so other code can still
     print as Python shuts down.
12   The command doesn't have the three options, or has another.
21   Python or one of the five packages is missing or has another version.
31   The computer's own id can't be read, or has another form.
41   ``--commit`` is not a full SHA.
42   The script's repository isn't clean, or git can't read it.
43   ``--commit`` is not the HEAD of the script's repository.
44   ``populace_dynamics`` doesn't come from ``src/`` in that repository, or
     it or a package it loads can't be imported.
45   One of the five packages that Python loads can't be loaded, has another
     version or none, or doesn't come from the environment's own folder. The
     script looks at the package itself. It can't see that a part of it was
     loaded earlier from an older version.
51   The output folder exists already.
52   The folder that would hold the output folder doesn't exist.
53   The output folder lies inside a git work tree.
54   The output disk has less than 2 GB free, or can't be read.
61   The donor file's record is missing or can't be read.
62   The donor file's record has another form than the donor script gives it.
63   A version that the record names is missing or can't be read.
64   A version has another SHA-256 than the record names.
65   A name in the donor folder ends in ``.partial``.
66   The record names other input files than the donor script reads.
71   The version through 2006 can't be read, or not be made into a matrix.
72   Its numbers of people and rows aren't the record's.
73   Its ids don't rise from each person to the next.
74   It has a sex other than 1, 2 and 3.
91   The output folder can't be made.
92   The script that holds the fit can't be loaded.
93   The fit failed, or returned something other than a fill.
101  An output file can't be written or renamed.
111  The three files are there and count, but the result can't be printed.
     Nothing says so but the exit code.
121  An error that no rule names, or an interrupt. The three files count if the
     record is there. A NumPy that can't be imported ends in this number,
     because the donor script loads it first.

A number is ten times the step of the run, plus the rule's place in it. Python
itself can end with 1, 2 or 120.
"""

from __future__ import annotations

import argparse
import contextlib
import errno
import fcntl
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
import sysconfig
import warnings
from collections.abc import Iterator
from enum import IntEnum
from importlib import import_module
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from platform import python_version
from types import ModuleType
from typing import NoReturn


class Exit(IntEnum):
    """What the run can end in. The text at the top explains each number."""

    GOOD = 0
    NO_OUTPUTS = 11
    WRONG_COMMAND = 12
    OTHER_SOFTWARE = 21
    NO_COMPUTER_ID = 31
    NOT_A_FULL_SHA = 41
    NOT_CLEAN = 42
    NOT_THE_HEAD = 43
    OTHER_PACKAGE = 44
    OTHER_MODULE = 45
    OUTPUT_EXISTS = 51
    NO_PARENT = 52
    INSIDE_GIT = 53
    DISK_TOO_FULL = 54
    NO_DONOR_RECORD = 61
    DONOR_RECORD_FORM = 62
    VERSION_MISSING = 63
    VERSION_CHANGED = 64
    PARTIAL_NAME = 65
    OTHER_INPUTS = 66
    VERSION_UNREADABLE = 71
    OTHER_COUNTS = 72
    IDS_DO_NOT_RISE = 73
    OTHER_SEX = 74
    NO_OUTPUT_FOLDER = 91
    FIT_NOT_LOADED = 92
    FIT_FAILED = 93
    NOT_WRITTEN = 101
    NOT_PRINTED = 111
    NO_RULE = 121


#: The script's own repository.
ROOT = Path(__file__).resolve().parents[1]
DONOR_SCRIPT = "build_gate_h1_donor_file"
FIT_SCRIPT = "fit_epuf_fills"

SOFTWARE = {
    "python": "3.14.7",
    "numpy": "2.5.5",
    "pandas": "3.1.1",
    "scipy": "1.18.1",
    "scikit-learn": "1.8.0",
    "quantile-forest": "1.4.2",
}

#: What Python calls each of the five packages.
MODULES = {
    "numpy": "numpy",
    "pandas": "pandas",
    "scipy": "scipy",
    "scikit-learn": "sklearn",
    "quantile-forest": "quantile_forest",
}

#: The code that the fit runs on, which the record names by its SHA-256.
FIT_CODE = (
    "src/populace_dynamics/estimates/epuf_fill.py",
    "src/populace_dynamics/harness/epuf_fill_gate.py",
    "src/populace_dynamics/harness/epuf_operator.py",
    "scripts/fit_epuf_fills.py",
)

#: The two fills, in the order they are fitted, and their files.
FILLS = {
    "odd_forest": "gate-h1-fill-odd-forest.bin",
    "pre_donor": "gate-h1-fill-pre-donor.bin",
}
RECORD = "gate-h1-refit-record.json"
SCHEMA = "gate_h1_refit_record.v1"

MACHINE_ID = Path("/etc/machine-id")
COMPUTER_SALT = "populace_dynamics.history_attachment.computer.v1|"

#: Where the repository's readers look for the real earnings files.
EPUF_DIR_VARIABLE = "POPULACE_DYNAMICS_EPUF_DIR"


class Stop(Exception):
    """A rule that failed. It holds the rule's number and nothing else."""

    def __init__(self, code: Exit) -> None:
        super().__init__()
        self.code = code


@contextlib.contextmanager
def errors_end_in(code: Exit, *errors: type[Exception]) -> Iterator[None]:
    """Turn these errors into a rule's number, and leave a failed rule's."""
    try:
        yield
    except Stop:
        raise
    except errors:
        raise Stop(code) from None


class Parser(argparse.ArgumentParser):
    """A parser that says nothing about a wrong command."""

    def error(self, message: str) -> NoReturn:
        raise Stop(Exit.WRONG_COMMAND)


def read_command(arguments: list[str] | None) -> argparse.Namespace:
    """The three options."""
    parser = Parser(add_help=False, allow_abbrev=False)
    parser.add_argument("--donor-dir", type=Path, required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--out-dir", type=Path, required=True)
    return parser.parse_args(arguments)


def check_software() -> None:
    """Refuse any other version installed than the registration's."""
    with errors_end_in(Exit.OTHER_SOFTWARE, PackageNotFoundError):
        installed = {
            name: python_version() if name == "python" else version(name)
            for name in SOFTWARE
        }
    if installed != SOFTWARE:
        raise Stop(Exit.OTHER_SOFTWARE)


def hardware_id() -> str:
    """The id that the computer keeps when its system is updated."""
    if sys.platform != "darwin":
        return MACHINE_ID.read_text(encoding="ascii")
    done = subprocess.run(
        ["/usr/sbin/ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        check=True,
        text=True,
    )
    found = re.search(r'"IOPlatformUUID" = "([^"]*)"', done.stdout)
    return found[1] if found else ""


def computer_sha256() -> str:
    """What the record calls this computer. The record is public."""
    with errors_end_in(
        Exit.NO_COMPUTER_ID, OSError, ValueError, subprocess.SubprocessError
    ):
        own_id = hardware_id().strip()
    if not re.fullmatch("[0-9A-Fa-f-]{32,36}", own_id):
        raise Stop(Exit.NO_COMPUTER_ID)
    return hashlib.sha256((COMPUTER_SALT + own_id).encode()).hexdigest()


def load_script(name: str) -> ModuleType:
    """Load one of the repository's scripts from its path."""
    path = ROOT / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    # A dataclass looks its module up here.
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


def check_commit(donor: ModuleType, commit: str) -> None:
    """Check that the run is at this commit, with nothing changed."""
    if not re.fullmatch("[0-9a-f]{40}", commit):
        raise Stop(Exit.NOT_A_FULL_SHA)
    with errors_end_in(Exit.NOT_CLEAN, donor.Refusal):
        head = donor.clean_commit(ROOT)
    if commit != head:
        raise Stop(Exit.NOT_THE_HEAD)


def check_package() -> None:
    """Import the package, and check that it is this repository's own."""
    sys.path.insert(0, str(ROOT / "src"))
    with errors_end_in(Exit.OTHER_PACKAGE, ImportError):
        import populace_dynamics
    places = [Path(place).resolve() for place in populace_dynamics.__path__]
    if places != [(ROOT / "src" / "populace_dynamics").resolve()]:
        raise Stop(Exit.OTHER_PACKAGE)


def check_modules() -> None:
    """Check the packages that Python loads, and not their records alone."""
    own_folders = {
        Path(sysconfig.get_path(kind)).resolve()
        for kind in ("purelib", "platlib")
    }
    for name, module_name in MODULES.items():
        with errors_end_in(Exit.OTHER_MODULE, Exception):
            module = import_module(module_name)
            if module.__version__ != SOFTWARE[name]:
                raise Stop(Exit.OTHER_MODULE)
            if own_folders.isdisjoint(Path(module.__file__).resolve().parents):
                raise Stop(Exit.OTHER_MODULE)


def check_output_folder(donor: ModuleType, out_dir: Path) -> None:
    """Check that the output folder is new, outside git and has room."""
    if os.path.lexists(out_dir):
        raise Stop(Exit.OUTPUT_EXISTS)
    if not out_dir.parent.is_dir():
        raise Stop(Exit.NO_PARENT)
    if any(
        os.path.lexists(above / ".git")
        for above in donor.folders_above(out_dir)
    ):
        raise Stop(Exit.INSIDE_GIT)
    with errors_end_in(Exit.DISK_TOO_FULL, OSError):
        free = donor.free_bytes(out_dir.parent)
    if free < donor.FREE_BYTES_NEEDED:
        raise Stop(Exit.DISK_TOO_FULL)


def file_sha256(path: Path) -> str:
    """The SHA-256 of a file, read a piece at a time."""
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        while block := handle.read(1 << 22):
            digest.update(block)
    return digest.hexdigest()


def has_fields(value: object, *names: str) -> bool:
    """Whether a value is an object with these fields and no other."""
    return isinstance(value, dict) and set(value) == set(names)


def is_hex(value: object, digits: int) -> bool:
    """Whether a value is a text of so many lowercase hex digits."""
    return isinstance(value, str) and bool(
        re.fullmatch(f"[0-9a-f]{{{digits}}}", value)
    )


def is_donor_record(donor: ModuleType, record: object) -> bool:
    """Whether this has the form that the donor script gives its record."""
    return (
        has_fields(record, "versions", "input_sha256", "commit")
        and is_hex(record["commit"], 40)
        and has_fields(
            record["input_sha256"], donor.DEMOGRAPHIC_FILE, donor.ANNUAL_FILE
        )
        and all(is_hex(value, 64) for value in record["input_sha256"].values())
        and has_fields(
            record["versions"], donor.EARLY_VERSION, donor.FULL_VERSION
        )
        and all(
            has_fields(entry, "sha256", "people", "earnings_rows")
            and is_hex(entry["sha256"], 64)
            and type(entry["people"]) is int
            and type(entry["earnings_rows"]) is int
            for entry in record["versions"].values()
        )
    )


def read_donor_record(donor: ModuleType, donor_dir: Path) -> tuple[dict, str]:
    """The donor file's record and its SHA-256, if the folder is whole."""
    with errors_end_in(Exit.NO_DONOR_RECORD, OSError):
        content = (donor_dir / donor.RECORD).read_bytes()
    # Python gives up on too many brackets with a RecursionError.
    with errors_end_in(Exit.DONOR_RECORD_FORM, ValueError, RecursionError):
        record = json.loads(content)
    if not is_donor_record(donor, record):
        raise Stop(Exit.DONOR_RECORD_FORM)
    for name, entry in record["versions"].items():
        with errors_end_in(Exit.VERSION_MISSING, OSError):
            found = file_sha256(donor_dir / name)
        if found != entry["sha256"]:
            raise Stop(Exit.VERSION_CHANGED)
    if any(name.endswith(donor.PARTIAL) for name in os.listdir(donor_dir)):
        raise Stop(Exit.PARTIAL_NAME)
    # A donor file of invented people passes every check but this one.
    if record["input_sha256"] != dict(donor.INPUT_SHA256):
        raise Stop(Exit.OTHER_INPUTS)
    return record, hashlib.sha256(content).hexdigest()


def read_careers(donor: ModuleType, path: Path, entry: dict) -> tuple:
    """The version through 2006 as people by years, everybody in it."""
    with errors_end_in(Exit.VERSION_UNREADABLE, Exception):
        people = donor.read_version(path, entry["sha256"])
        counts = len(people.person_id), len(people.row_year)
        if counts != (entry["people"], entry["earnings_rows"]):
            raise Stop(Exit.OTHER_COUNTS)
        if not (people.person_id[1:] > people.person_id[:-1]).all():
            raise Stop(Exit.IDS_DO_NOT_RISE)
        if not set(people.sex.tolist()) <= {1, 2, 3}:
            raise Stop(Exit.OTHER_SEX)
        return donor.career_matrix(people)


def arrays_to_fit(donor: ModuleType, careers: tuple) -> tuple:
    """The shares, birth years, sexes and ids that the fit takes."""
    import numpy as np

    from populace_dynamics.harness.epuf_operator import wage_base

    years = range(donor.FIRST_YEAR, donor.LAST_YEAR + 1)
    caps = np.array([wage_base(year) for year in years], dtype=np.float64)
    # One division of the whole matrix. Another order can change a last bit.
    shares = careers.earnings / caps[None, :]
    return shares, careers.birth_year, careers.sex, careers.person_id


def fill_bytes(returned: object) -> bytes:
    """The bytes of the fill that the fit returned, first of two things."""
    if not (isinstance(returned, tuple) and len(returned) == 2):
        raise Stop(Exit.FIT_FAILED)
    fill = returned[0]
    # A whole number has a to_bytes() too.
    if isinstance(fill, int):
        raise Stop(Exit.FIT_FAILED)
    content = fill.to_bytes()
    if not (isinstance(content, bytes) and content):
        raise Stop(Exit.FIT_FAILED)
    return content


def fit_both(arrays: tuple) -> dict[str, bytes]:
    """The bytes of each fill, by its file's name."""
    with errors_end_in(Exit.FIT_NOT_LOADED, Exception):
        script = load_script(FIT_SCRIPT)
    with errors_end_in(Exit.FIT_FAILED, Exception):
        # The second thing that the fit returns is dropped here.
        return {
            file: fill_bytes(script.fit(name, *arrays))
            for name, file in FILLS.items()
        }


def write_output(
    donor: ModuleType, out_dir: Path, files: dict[str, bytes]
) -> None:
    """Write and sync every file, then give each its name, in order."""
    with errors_end_in(Exit.NOT_WRITTEN, OSError):
        for name, content in files.items():
            donor.write_partial(out_dir, name, content)
        for name in files:
            os.replace(out_dir / (name + donor.PARTIAL), out_dir / name)


def run(arguments: list[str] | None) -> list[str]:
    """Check, read, fit and write. Return the lines to print."""
    options = read_command(arguments)
    out_dir = options.out_dir
    check_software()
    computer = computer_sha256()
    donor = load_script(DONOR_SCRIPT)
    check_commit(donor, options.commit)
    # Nothing is ever there, so a reader that is called by mistake finds no
    # real file. This comes before any module of the package is imported.
    os.environ[EPUF_DIR_VARIABLE] = str(out_dir / "no-epuf-files")
    check_package()
    check_modules()
    check_output_folder(donor, out_dir)

    donor_dir = options.donor_dir
    donor_record, donor_record_sha256 = read_donor_record(donor, donor_dir)
    entry = donor_record["versions"][donor.FULL_VERSION]
    careers = read_careers(donor, donor_dir / donor.FULL_VERSION, entry)
    arrays = arrays_to_fit(donor, careers)
    # The fit needs the room.
    del careers

    with errors_end_in(Exit.NO_OUTPUT_FOLDER, OSError):
        out_dir.mkdir()
    code_sha256 = {name: file_sha256(ROOT / name) for name in FIT_CODE}
    files = fit_both(arrays)
    sha256 = {
        name: hashlib.sha256(content).hexdigest()
        for name, content in files.items()
    }
    record = {
        "schema": SCHEMA,
        "commit": options.commit,
        "computer": computer,
        "software": SOFTWARE,
        "fills": {
            fill: {"file": name, "sha256": sha256[name]}
            for fill, name in FILLS.items()
        },
        "donor_file": {"file": donor.FULL_VERSION, "sha256": entry["sha256"]},
        "donor_record": {"file": donor.RECORD, "sha256": donor_record_sha256},
        "code_sha256": code_sha256,
    }
    files[RECORD] = (json.dumps(record, indent=1) + "\n").encode()
    sha256[RECORD] = hashlib.sha256(files[RECORD]).hexdigest()
    write_output(donor, out_dir, files)
    sha256[donor.FULL_VERSION] = entry["sha256"]
    return [f"{value}  {name}" for name, value in sha256.items()]


class SharedOutput(OSError):
    """Another descriptor leads to an output. This holds its number."""


def file_of(descriptor: int) -> tuple[int, int]:
    """The device and number of the file, the same however it was opened."""
    about = os.fstat(descriptor)
    return about.st_dev, about.st_ino


def hide_outputs() -> tuple[int, int]:
    """Point outputs 1 and 2 at nothing, and return a private copy of each."""
    # Python has no stream for an output that was closed when it started. A
    # file opened since then may have taken its number.
    if sys.__stdout__ is None or sys.__stderr__ is None:
        raise OSError
    outputs = file_of(1), file_of(2)
    for descriptor in map(int, os.listdir("/dev/fd")):
        try:
            shared = (
                descriptor not in (1, 2) and file_of(descriptor) in outputs
            )
        except OSError as error:
            if error.errno != errno.EBADF:
                raise
            # The list itself was read through this one, which is closed now.
            continue
        if shared:
            raise SharedOutput(descriptor)
    # A program that this process starts doesn't get the copies. A low number
    # may belong to an old stream whose descriptor was closed behind its back,
    # and that stream would then write into the copy.
    copies = (
        fcntl.fcntl(1, fcntl.F_DUPFD_CLOEXEC, 200),
        fcntl.fcntl(2, fcntl.F_DUPFD_CLOEXEC, 200),
    )
    nowhere = os.open(os.devnull, os.O_WRONLY)
    os.dup2(nowhere, 1)
    os.dup2(nowhere, 2)
    os.close(nowhere)
    return copies


def write_lines(output: int, lines: list[str]) -> None:
    """Write these lines to a private copy, whole, or raise an error."""
    rest = "".join(f"{line}\n" for line in lines).encode()
    while rest:
        # Python itself tries again after a signal.
        written = os.write(output, rest)
        if not written:
            raise OSError
        rest = rest[written:]


def main(arguments: list[str] | None = None) -> int:
    """Run the command line, and print its result or its number."""
    try:
        output, errors = hide_outputs()
    except OSError:
        return int(Exit.NO_OUTPUTS)
    lines = []
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            lines = run(arguments)
        code = Exit.GOOD
    except Stop as stop:
        code = stop.code
    except BaseException:
        code = Exit.NO_RULE
    # An interrupt can come between the result and the end of the block.
    good_lines = lines if code == Exit.GOOD else []
    try:
        write_lines(
            output if code == Exit.GOOD else errors,
            [*good_lines, f"exit status {int(code)}"],
        )
    except BaseException:
        # Nothing more is written, so no second number can stand anywhere.
        if code == Exit.GOOD:
            code = Exit.NOT_PRINTED
    return int(code)


if __name__ == "__main__":
    sys.exit(main())
