"""Shared parts of the checks on how the donor-file script fails.

Every person, year and amount is invented here. Each check runs the script in
a child process of its own, on two small files with pins that fit them.
"""

from __future__ import annotations

import collections
import contextlib
import hashlib
import importlib.util
import io
import json
import os
import random
import shutil
import signal
import subprocess
import sys
import tempfile
from fractions import Fraction
from pathlib import Path
from typing import NamedTuple

NAME = "build_gate_h1_donor_file.py"
HERE = Path(__file__).resolve()
ROOT = HERE.parents[1]
if not (ROOT / "scripts" / NAME).is_file():
    # Not beside the scripts folder: start from the repository's root.
    ROOT = Path.cwd()
SCRIPT = ROOT / "scripts" / NAME

DEMOGRAPHIC = "EPUF2006_DEMOGRAPHIC.csv"
ANNUAL = "EPUF2006_ANNUAL.csv"
EARLY = "gate-h1-donor-file-through-1988.npz"
FULL = "gate-h1-donor-file-through-2006.npz"
RECORD = "gate-h1-donor-file-record.json"
NAMES = (EARLY, FULL, RECORD)
HEADERS = {
    DEMOGRAPHIC: "ID,YOB,SEX,TOT_COV_EARN3750,QC3750,QC5152",
    ANNUAL: "ID,YEAR_EARN,ANNUAL_EARNINGS,ANNUAL_QTRS",
}
NOT_OPENED = "No input file was opened."
NO_ROW = "No row was read."
ROWS_READ = "Rows had been read."
ENDINGS = (NOT_OPENED, NO_ROW, ROWS_READ)
NAMES_BEGUN = (
    "The files had begun to get their final names, and they count only if the "
    "record is there and every hash in it matches."
)
INTERRUPTED = "The run was interrupted."
NO_MEMORY = "The run ran out of memory."
NOT_WRITTEN = "The output could not be written."

GIT_ENVIRONMENT = {
    "PATH": "/usr/bin:/bin:/usr/local/bin",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
}


def place(salt: str, person: int) -> Fraction:
    digest = hashlib.sha256(f"{salt}{person}".encode()).hexdigest()
    return Fraction(int(digest[:16], 16), 16**16)


def should_enter(person: int) -> bool:
    first = place("populace_dynamics.history_attachment.split.v1|", person)
    second = place("populace_dynamics.epuf_fill.split.v1|", person)
    return first < Fraction(6, 10) and second < Fraction(8, 10)


def load_script():
    """The script as a module. No cache file is written beside it."""
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("donor_script", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Outcome(NamedTuple):
    code: int
    out: str
    err: str
    #: Each file's bytes in the output folder, or None if there is no folder.
    files: dict[str, bytes] | None
    #: What the child wrote down about itself.
    notes: list[dict]

    def disk(self) -> str:
        if self.files is None:
            return "no folder"
        return "folder with " + (", ".join(sorted(self.files)) or "nothing")


class Bench:
    """Two invented files, a clean repository, and room for the outputs."""

    def __init__(self, seed: int, stub_git: bool = False) -> None:
        self.top = Path(tempfile.mkdtemp(prefix="donor-checks-")).resolve()
        self.count = 0
        rng = random.Random(seed)
        people: dict[bool, list[int]] = {True: [], False: []}
        while min(map(len, people.values())) < 5:
            person = rng.randrange(10_000_000, 100_000_000)
            group = people[should_enter(person)]
            if len(group) < 5 and person not in group:
                group.append(person)
        self.entering, self.left_out = people[True], people[False]
        everyone = self.entering + self.left_out
        rng.shuffle(everyone)
        amounts = iter(rng.sample(range(100_000_000, 1_000_000_000), 60))
        rows = [
            (person, year, next(amounts))
            for person in everyone
            for year in (1951, 1988, 1989, 2006)
        ]
        rng.shuffle(rows)
        out = set(self.left_out)
        self.hidden = out | {row[2] for row in rows if row[0] in out}
        self.late = {
            row[2] for row in rows if row[1] > 1988 and row[0] not in out
        }
        lines = {
            DEMOGRAPHIC: [
                f"{person},{1900 + spot},{1 + spot % 3},39,8,4"
                for spot, person in enumerate(everyone)
            ],
            ANNUAL: [f"{who},{year},{pay},4" for who, year, pay in rows],
        }
        self.inputs = self.top / "inputs"
        self.inputs.mkdir()
        self.sha256, self.rows = {}, {}
        for name, body in lines.items():
            content = "\n".join([HEADERS[name], *body, ""]).encode()
            (self.inputs / name).write_bytes(content)
            self.sha256[name] = hashlib.sha256(content).hexdigest()
            self.rows[name] = len(body)
        self.stub_git = stub_git
        self.repository = self.top / "repository"
        (self.repository / "scripts").mkdir(parents=True)
        shutil.copyfile(SCRIPT, self.repository / "scripts" / NAME)
        if not stub_git:
            self._commit()
        self.reference = self._reference()

    def _commit(self) -> None:
        for arguments in (
            ("init", "--quiet"),
            ("add", "--all"),
            (
                *("-c", "user.name=Test", "-c", "user.email=test@example.org"),
                *("commit", "--quiet", "-m", "first"),
            ),
        ):
            subprocess.run(
                ["git", "-C", str(self.repository), *arguments],
                env=GIT_ENVIRONMENT,
                stdin=subprocess.DEVNULL,
                capture_output=True,
                check=True,
            )

    def _reference(self) -> Outcome:
        """A run that nothing disturbs, in this process."""
        plan = self.plan()
        donor = load_script()
        arguments = point_at(donor, plan)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = donor.main(arguments)
        files = read_folder(Path(plan["out_dir"]))
        outcome = Outcome(code, out.getvalue(), err.getvalue(), files, [])
        if code or err.getvalue() or sorted(files) != sorted(NAMES):
            raise SystemExit(f"The undisturbed run failed: {outcome}")
        if traces(self.hidden, files.values()):
            raise SystemExit("The undisturbed run holds a left-out number.")
        if traces(self.late, [files[FULL]]) != self.late:
            raise SystemExit("The search for numbers finds none.")
        return outcome

    def plan(self, **more) -> dict:
        """What a child needs to know. Each has a folder of its own."""
        self.count += 1
        own = self.top / "runs" / str(self.count)
        own.mkdir(parents=True)
        return {
            "inputs": str(self.inputs),
            "sha256": self.sha256,
            "rows": self.rows,
            "repository": str(self.repository),
            "stub_git": self.stub_git,
            "out_dir": str(own / "out"),
            "notes": str(own / "notes"),
            **more,
        }

    def close(self) -> None:
        shutil.rmtree(self.top, ignore_errors=True)


def point_at(donor, plan: dict) -> list[str]:
    """Fit the script to the invented files, and return its arguments.

    The pins and the repository are defaults of ``run``, so the script still
    goes through its own ``main``.
    """
    donor.run.__kwdefaults__.update(
        input_sha256=plan["sha256"],
        input_rows=plan["rows"],
        repository=Path(plan["repository"]),
    )
    if plan["stub_git"]:
        donor.clean_commit = lambda repository: "0" * 40
    return ["--epuf-dir", plan["inputs"], "--out-dir", plan["out_dir"]]


def start_child(plan: dict):
    """In a child: the script and its arguments, with interrupts as usual.

    The script takes itself for the command that the process runs. So its run
    ends as it does then, with interrupts ignored until the process has gone.
    """
    signal.signal(signal.SIGINT, signal.default_int_handler)
    donor = load_script()
    donor.__name__ = "__main__"
    return donor, point_at(donor, plan)


def note(plan: dict, **what) -> None:
    """In a child: add a line to its notes, without Python's own streams."""
    handle = os.open(
        plan["notes"], os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600
    )
    os.write(handle, (json.dumps(what) + "\n").encode())
    os.close(handle)


def read_folder(folder: Path) -> dict[str, bytes] | None:
    if not os.path.lexists(folder):
        return None
    folder.chmod(0o700)
    return {
        path.name: path.read_bytes() if path.is_file() else b"<not a file>"
        for path in folder.iterdir()
    }


def run_child(
    file: str, plan: dict, *, streams: str = "", descriptors: tuple = ()
) -> Outcome:
    """Run ``file`` as a child with this plan, and look at what it leaves.

    ``streams`` is a shell redirection such as ``1>&-``.
    """
    command = [sys.executable, "-B", str(file), "--child", json.dumps(plan)]
    if streams:
        # Some shells take no descriptor above 9 here. This one does.
        command = ["/bin/bash", "-c", f'exec "$@" {streams}', "sh", *command]
    done = subprocess.run(
        command,
        stdin=subprocess.DEVNULL,
        capture_output=True,
        pass_fds=descriptors,
        cwd=ROOT,
        timeout=300,
    )
    return finish(plan, done.returncode, done.stdout, done.stderr)


def finish(plan: dict, code: int, out: bytes, err: bytes) -> Outcome:
    notes = Path(plan["notes"])
    lines = notes.read_text().splitlines() if notes.exists() else []
    folder = Path(plan["out_dir"])
    files = read_folder(folder)
    shutil.rmtree(folder.parent, ignore_errors=True)
    return Outcome(
        code,
        out.decode(errors="replace"),
        err.decode(errors="replace"),
        files,
        [json.loads(line) for line in lines],
    )


def traces(numbers, contents) -> set[int]:
    """The numbers that appear in any content, as text or as an int32."""
    everything = b"\0\0\0\0".join(contents)
    return {
        number
        for number in numbers
        if str(number).encode() in everything
        or number.to_bytes(4, "little") in everything
    }


def leaks(bench: Bench, outcome: Outcome) -> list[str]:
    """Numbers that a file or a stream may not hold."""
    files = outcome.files or {}
    said = [outcome.out.encode(), outcome.err.encode()]
    found = []
    if traces(bench.hidden, [*files.values(), *said]):
        found.append("a left-out person's number got out")
    early = [body for name, body in files.items() if name.startswith(EARLY)]
    if traces(bench.late, early):
        found.append("the first archive holds a row after 1988")
    return found


def left_line(outcome: Outcome) -> str:
    """The line that must follow the sentence when something is left."""
    if outcome.files is None:
        return ""
    paths = [name + end for name in NAMES for end in (".partial", "")]
    left = [name for name in paths if name in outcome.files]
    if left:
        return f"The output folder may still hold {', '.join(left)}.\n"
    return "The output folder may still be there.\n"


def names_after(renames: int) -> list[str]:
    """What is in the folder once so many files have their final names."""
    return [*NAMES[:renames], *(f"{name}.partial" for name in NAMES[renames:])]


def judge(
    bench: Bench,
    outcome: Outcome,
    sentences: set[str],
    *,
    opened: bool,
    row: bool,
    renames: int | None = None,
    late: bool = False,
) -> list[str]:
    """How a run that failed differs from what the specification says.

    The whole text must be on standard error and, after the result if that was
    printed, on standard output.
    ``opened`` and ``row`` say whether the child had opened an input file, and
    had come to ask one for its first line after the header. ``renames`` says
    how many files had their final names, or is None if the script had not
    come to give them any. ``late`` says that nothing but interrupts came, and
    all of them once the record had its name. The script may ignore those, and
    end as an undisturbed run does.
    """
    found = leaks(bench, outcome)
    if late and outcome[:4] == bench.reference[:4]:
        return found
    err = outcome.err
    if outcome.code == 0:
        found.append("exit code 0")
    if "Traceback" in err or "Exception ignored" in err:
        found.append("a traceback")
    elif not err:
        found.append("nothing printed")
    # A traceback goes to standard error alone.
    copy = "" if "a traceback" in found else err
    if outcome.out not in (copy, bench.reference.out + copy):
        found.append("something else on standard output")
    begun = renames is not None
    if begun:
        whole = bench.reference.files
        kept = {
            name: whole[name.removesuffix(".partial")]
            for name in names_after(renames)
        }
        if outcome.files != kept:
            found.append("not every file stayed as it was")
    elif outcome.files is not None:
        if left_line(outcome) not in err:
            found.append("something left and not named")
    if found and ("a traceback" in found or "nothing printed" in found):
        return found
    # A run may say either of two true things if it opened no file.
    if row:
        endings = {ROWS_READ}
    else:
        endings = {NO_ROW} if opened else {NOT_OPENED, NO_ROW}
    said = [ending for ending in ENDINGS if ending in err]
    if not set(said) <= endings:
        found.append("a wrong ending")
    rest = "" if begun else left_line(outcome)
    right = {
        f"{sentence} {ending}\n{rest}"
        for sentence in ({NAMES_BEGUN} if begun else sentences)
        for ending in endings
    }
    if err not in right and "a wrong ending" not in found:
        first = err.splitlines()[0]
        twice = err.count(first) > 1
        found.append("the sentence twice" if twice else "another sentence")
    return found


def short(text: str) -> str:
    """What was printed, on one line. A traceback is cut to its last line."""
    if "Traceback" in text:
        head = text.split("Traceback")[0].strip()
        last = text.strip().splitlines()[-1]
        return f"{head} [traceback, ending: {last}]".strip()
    return " / ".join(text.strip().splitlines()) or "nothing"


class Report:
    """Differences by kind, printed smallest first, up to 40 of each."""

    def __init__(self) -> None:
        self.kinds: dict[str, list[str]] = collections.defaultdict(list)

    def add(self, kinds: list[str], what: str) -> None:
        for kind in kinds:
            self.kinds[kind].append(what)

    def print(self) -> int:
        print("\nDifferences from the specification:")
        if not self.kinds:
            print("  none")
        for kind, found in sorted(
            self.kinds.items(), key=lambda item: (len(item[1]), item[0])
        ):
            print(f"\n  {kind}: {len(found)}")
            for what in sorted(found, key=lambda text: (len(text), text))[:40]:
                print(f"    {what}")
            if len(found) > 40:
                print(f"    and {len(found) - 40} more")
        return int(bool(self.kinds))


def print_versions() -> None:
    import numpy

    digest = hashlib.sha256(SCRIPT.read_bytes()).hexdigest()
    print(f"python {sys.version.split()[0]}, numpy {numpy.__version__}")
    print(f"platform {sys.platform}, script SHA-256 {digest}", flush=True)
