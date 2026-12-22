"""Fail the donor-file script's outputs, one at a time, in child processes.

Each case prints the exit code, what was printed and what is on disk, beside
what the specification says of it. The faults are real ones where the machine
can make them: closed descriptors, pipes that nobody reads, ``/dev/full``, a
folder whose mode forbids a change, a limit on the size of a file, a small
disk in memory (Linux, with ``sudo``) and signals that end a process. Where a
fault has to be placed inside the script, a function it calls is wrapped.
"""

from __future__ import annotations

import argparse
import contextlib
import errno
import json
import os
import resource
import shutil
import signal
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import fails_common as common
from fails_common import (
    ANNUAL,
    COMPLETE,
    EARLY,
    FULL,
    NAMES,
    NO_MEMORY,
    NO_ROW,
    NOT_OPENED,
    NOT_WRITTEN,
    RECORD,
    ROWS_READ,
)

#: Standard output or standard error, by how it is spoiled.
STREAMS = {
    "open": "",
    "closed": "{}>&-",
    "a dead pipe": "{}>&{dead}",
    "a full device": "{}>/dev/full",
}
PARTIALS = [f"{name}.partial" for name in NAMES]
USAGE = "The command takes --epuf-dir DIR and --out-dir DIR."
#: Before it opens an input, the script writes, syncs and renames a small file
#: in the new folder. So the first real file is the second one, and time 0
#: below is that of the small one.
TRIAL = 1


# --------------------------------------------------------------------------
# The child
# --------------------------------------------------------------------------
def before_call(module, name: str, time: int, act) -> None:
    """Have ``act`` run just before a function is called for this time."""
    function = getattr(module, name)
    calls = []

    def wrapped(*arguments, **options):
        calls.append(name)
        if len(calls) == time:
            act()
        return function(*arguments, **options)

    setattr(module, name, wrapped)


def child(plan: dict) -> None:
    donor, arguments = common.start_child(plan)
    out_dir = Path(plan["out_dir"])
    harm, time = plan["harm"], plan["time"]

    def fail(error: BaseException):
        def act() -> None:
            raise error

        return act

    def replace_partial() -> None:
        partial = out_dir / PARTIALS[1]
        partial.unlink()
        partial.mkdir()

    def add_file() -> None:
        (out_dir / "another.txt").write_text("not the script's")
        raise MemoryError

    def lock(mode: int):
        def act() -> None:
            out_dir.chmod(mode)

        return act

    def finish_then_fail() -> None:
        raise MemoryError

    if harm == "usage":
        arguments = arguments[:2]
    elif harm == "no input":
        arguments[1] = str(out_dir.parent)
    elif harm == "other bytes":
        donor.run.__kwdefaults__["input_sha256"] = dict.fromkeys(
            plan["sha256"], "0" * 64
        )
    elif harm == "row count":
        donor.run.__kwdefaults__["input_rows"] = {
            name: count + 1 for name, count in plan["rows"].items()
        }
    elif harm == "no memory at a rename":
        if time <= 3:
            before_call(donor.os, "replace", time + TRIAL, finish_then_fail)
        else:
            rename = donor.os.replace

            def last(source, target) -> None:
                rename(source, target)
                if Path(target).name == RECORD:
                    raise MemoryError

            donor.os.replace = last
    elif harm == "folder locked at a rename":
        before_call(donor.os, "replace", time + TRIAL, lock(0o500))
    elif harm == "folder hidden at a rename":
        before_call(donor.os, "replace", time + TRIAL, lock(0o000))
    elif harm == "folder removed before a file":
        before_call(
            *(donor, "write_partial", time + TRIAL),
            lambda: shutil.rmtree(out_dir),
        )
    elif harm == "a folder in a file's place":
        before_call(donor.os, "replace", time + TRIAL, replace_partial)
    elif harm == "another file in the folder":
        before_call(donor.os, "replace", time + TRIAL, add_file)
    elif harm == "a sync fails":
        error = OSError(errno.EIO, "an invented disk error")
        before_call(donor.os, "fsync", time + TRIAL, fail(error))
    elif harm == "nobody may write in new folders":
        os.umask(0o777)
    elif harm == "file size limit":
        resource.setrlimit(resource.RLIMIT_FSIZE, (time, time))
    elif harm == "annual file gone":
        gone = Path(plan["inputs"]) / ANNUAL
        before_call(donor, "read_earnings", 1, gone.unlink)
    elif harm == "small disk":
        # The space was there when the script looked, and is gone now.
        donor.free_bytes = lambda folder: 10**12
    elif harm.startswith("killed"):
        number = getattr(signal, harm.split()[1])

        def die() -> None:
            os.kill(os.getpid(), number)

        name = harm.split()[-1]
        if name == "read_earnings":
            before_call(donor, name, time, die)
        else:
            before_call(donor.os, name, time + TRIAL, die)
    elif harm == "planted: nothing is removed":
        before_call(donor.os, "replace", 2 + TRIAL, finish_then_fail)
        donor.remove_output = lambda out_dir: ""
    elif harm == "planted: a stream is left open":
        # Python flushes standard output again as it exits, and exits 120.
        donor.print_failure = lambda text: sys.stderr.write(text + "\n")
    elif harm != "none":
        raise SystemExit(f"no such harm: {harm}")
    sys.exit(donor.main(arguments))


# --------------------------------------------------------------------------
# The parent
# --------------------------------------------------------------------------
class Checks:
    def __init__(self, bench: common.Bench) -> None:
        self.bench = bench
        self.report = common.Report()
        reader, self.dead = os.pipe()
        # Nobody reads this pipe.
        os.close(reader)
        os.set_inheritable(self.dead, True)

    def run(self, harm: str, time: int = 1, streams: str = "", **more):
        plan = self.bench.plan(harm=harm, time=time, **more)
        return common.run_child(
            __file__, plan, streams=streams, descriptors=(self.dead,)
        )

    def compare(
        self,
        case: str,
        outcome: common.Outcome,
        *,
        code: int,
        err: str,
        names: list[str] | None,
        out: str = "",
        planted: bool = False,
    ) -> bool:
        """Print a case beside what was expected, and say if they agree."""
        found = common.leaks(self.bench, outcome)
        reference = self.bench.reference.files
        files = outcome.files
        if outcome.code != code:
            found.append("exit code")
        if outcome.err != err:
            found.append("standard error")
        if outcome.out != out:
            found.append("standard output")
        if (None if files is None else sorted(files)) != (
            None if names is None else sorted(names)
        ):
            found.append("files on disk")
        elif files and RECORD in files:
            if any(files[name] != reference[name] for name in NAMES):
                found.append("the bytes of the files")
        wanted = "no folder" if names is None else f"{sorted(names)}"
        print(f"\n{case}\n  exit {outcome.code}; {outcome.disk()}")
        print(f"  printed: {common.short(outcome.err)}")
        print(f"  expected: exit {code}; {wanted}; {common.short(err)}")
        print(f"  {'DIFFERS: ' + ', '.join(found) if found else 'agrees'}")
        if not planted:
            self.report.add(
                found, f"{case}: exit {outcome.code}, {outcome.disk()}"
            )
        return not found


def streams_case(checks: Checks, moment: str, out: str, err: str) -> tuple:
    """Run one moment with both streams as given, and what must come of it."""
    harms = {
        "success": ("none", 1, "", list(NAMES)),
        "a wrong command": ("usage", 1, f"{USAGE} {NOT_OPENED}\n", None),
        "an input is missing": (
            *("no input", 1),
            f"{common.DEMOGRAPHIC} is not in the input folder. "
            f"{NOT_OPENED}\n",
            None,
        ),
        "other bytes than the pins'": (
            *("other bytes", 1),
            f"{common.DEMOGRAPHIC} is not the pinned file. {NO_ROW}\n",
            None,
        ),
        "a wrong row count": (
            *("row count", 1),
            f"{common.DEMOGRAPHIC} does not have the pinned number of rows. "
            f"{ROWS_READ}\n",
            None,
        ),
        "no memory after two renames": (
            *("no memory at a rename", 3),
            f"{NO_MEMORY} {ROWS_READ}\n",
            None,
        ),
        "no memory after three renames": (
            *("no memory at a rename", 4),
            f"{COMPLETE} {ROWS_READ}\n",
            list(NAMES),
        ),
    }
    harm, time, said, names = harms[moment]
    redirect = " ".join(
        STREAMS[state].format(number, dead=checks.dead)
        for number, state in ((1, out), (2, err))
    )
    outcome = checks.run(harm, time, redirect)
    lines = checks.bench.reference.out
    code = 1
    if moment == "success":
        code = int(out != "open")
        said = f"{COMPLETE} {ROWS_READ}\n" if code else ""
    return outcome, {
        "code": code,
        "err": said if err == "open" else "",
        "names": names,
        "out": lines if moment == "success" and out == "open" else "",
    }


def check_streams(checks: Checks, pool: ThreadPoolExecutor) -> None:
    print("\n=== Standard output and standard error")
    states = [
        state
        for state in STREAMS
        if state != "a full device" or os.path.exists("/dev/full")
    ]
    moments = (
        *("success", "a wrong command", "an input is missing"),
        *("other bytes than the pins'", "a wrong row count"),
        *("no memory after two renames", "no memory after three renames"),
    )
    cases = [
        (moment, out, err)
        for moment in moments
        for out in states
        for err in states
    ]
    results = pool.map(lambda case: streams_case(checks, *case), cases)
    for case, (outcome, wanted) in zip(cases, results, strict=True):
        moment, out, err = case
        title = f"{moment}; standard output {out}, standard error {err}"
        checks.compare(title, outcome, **wanted)


def still_holds(names: list[str]) -> str:
    order = [name + end for name in NAMES for end in (".partial", "")]
    named = [name for name in order if name in names]
    if named:
        return f"The output folder still holds {', '.join(named)}.\n"
    return "The output folder is still there.\n"


def check_disk(checks: Checks) -> None:
    print("\n=== Files that can't be written, renamed or removed")
    root = os.geteuid() == 0
    if root:
        print("This runs as root, whom a folder's mode doesn't stop.")
    not_written = f"{NOT_WRITTEN} {ROWS_READ}\n"
    refused = f"{NOT_WRITTEN} {NOT_OPENED}\n"
    if not root:
        checks.compare(
            "folder locked at the small file's rename",
            checks.run("folder locked at a rename", 0),
            code=1,
            err=refused + still_holds(PARTIALS[:1]),
            names=PARTIALS[:1],
        )
    for harm in ("a sync fails", "folder removed before a file"):
        checks.compare(
            f"{harm}, at the small file",
            checks.run(harm, 0),
            code=1,
            err=refused,
            names=None,
        )
    checks.compare(
        "another file is in the folder, no memory at the small file's rename",
        checks.run("another file in the folder", 0),
        code=1,
        err=f"{NO_MEMORY} {NOT_OPENED}\n" + still_holds([]),
        names=["another.txt"],
    )
    for time in (1, 2, 3):
        left = [*NAMES[: time - 1], *PARTIALS[time - 1 :]]
        for harm in ("folder locked", "folder hidden"):
            if not root:
                checks.compare(
                    f"{harm} at rename {time}",
                    checks.run(f"{harm} at a rename", time),
                    code=1,
                    err=not_written + still_holds(left),
                    names=left,
                )
        checks.compare(
            f"sync {time} fails",
            checks.run("a sync fails", time),
            code=1,
            err=not_written,
            names=None,
        )
        checks.compare(
            f"the folder is removed before file {time} is written",
            checks.run("folder removed before a file", time),
            code=1,
            err=not_written,
            names=None,
        )
        checks.compare(
            f"another file is in the folder, no memory at rename {time}",
            checks.run("another file in the folder", time),
            code=1,
            err=f"{NO_MEMORY} {ROWS_READ}\n" + still_holds([]),
            names=["another.txt"],
        )
    # The second archive is a folder by now. It can be renamed, so the run
    # goes on to its end without seeing it. No rule covers this; it is shown.
    outcome = checks.run("a folder in a file's place", 1)
    print("\nanother program puts a folder in the second file's place")
    print(f"  exit {outcome.code}; {outcome.disk()} (shown only)")
    if not root:
        checks.compare(
            "nobody may write in the new folder",
            checks.run("nobody may write in new folders"),
            code=1,
            err=refused,
            names=None,
        )
    annual = checks.bench.top / "own inputs"
    shutil.copytree(checks.bench.inputs, annual)
    checks.compare(
        "the annual file is gone once the people's rows are read",
        checks.run("annual file gone", inputs=str(annual)),
        code=1,
        err=f"{ANNUAL} could not be read. {ROWS_READ}\n",
        names=None,
    )
    sizes = {n: len(b) for n, b in checks.bench.reference.files.items()}
    print(f"\nsizes of the three files: {sizes}")
    for limit in (1, sizes[EARLY] - 1, sizes[EARLY], sizes[FULL] - 1):
        checks.compare(
            f"no file may have more than {limit} bytes",
            checks.run("file size limit", limit),
            code=1,
            err=refused if limit == 1 else not_written,
            names=None,
        )
    checks.compare(
        f"no file may have more than {sizes[FULL]} bytes",
        checks.run("file size limit", sizes[FULL]),
        code=0,
        err="",
        out=checks.bench.reference.out,
        names=list(NAMES),
    )


@contextlib.contextmanager
def small_disk(folder: Path):
    """A disk of 1 MB in memory at ``folder``, or None if there can be none."""
    folder.mkdir()
    mount = ["sudo", "-n", "mount", "-t", "tmpfs", "-o", "size=1m,mode=777"]
    try:
        made = subprocess.run(
            [*mount, "tmpfs", str(folder)], capture_output=True, check=False
        )
        ready = sys.platform == "linux" and made.returncode == 0
    except OSError:
        ready = False
    try:
        yield folder if ready else None
    finally:
        if ready:
            subprocess.run(["sudo", "-n", "umount", str(folder)], check=False)


def check_small_disk(checks: Checks) -> None:
    print("\n=== A disk that fills up")
    if sys.platform != "linux":
        print("Not run: it needs Linux.")
        return
    page = os.sysconf("SC_PAGE_SIZE")
    needed = [
        -(-len(checks.bench.reference.files[name]) // page) for name in NAMES
    ]
    with small_disk(checks.bench.top / "disk") as disk:
        if disk is None:
            print("NOT RUN: no small disk could be made.")
            return
        for free in range(sum(needed) + 1):
            filler = disk / "filler"
            space = os.statvfs(disk)
            pages = space.f_bavail * space.f_frsize // page
            filler.write_bytes(b"x" * page * (pages - free))
            own = disk / "own"
            own.mkdir()
            outcome = checks.run("small disk", out_dir=str(own / "out"))
            filler.unlink()
            enough = free >= sum(needed)
            # The small file needs a page.
            ending = ROWS_READ if free else NOT_OPENED
            checks.compare(
                f"{free} pages free, {needed} needed",
                outcome,
                code=int(not enough),
                err="" if enough else f"{NOT_WRITTEN} {ending}\n",
                out=checks.bench.reference.out if enough else "",
                names=list(NAMES) if enough else None,
            )


def check_kills(checks: Checks) -> None:
    """The specification doesn't cover these. What is left is still checked."""
    print("\n=== Signals that end the process (what is left is shown)")
    for name in ("SIGTERM", "SIGHUP", "SIGKILL"):
        for function, times in (
            ("read_earnings", (1,)),
            ("fsync", (0, 1, 2, 3)),
            ("replace", (0, 1, 2, 3)),
        ):
            for time in times:
                case = f"{name} just before {function} {time}"
                outcome = checks.run(f"killed {name} at {function}", time)
                print(f"\n{case}\n  exit {outcome.code}; {outcome.disk()}")
                print(f"  printed: {common.short(outcome.err)}")
                found = common.leaks(checks.bench, outcome)
                files = outcome.files or {}
                reference = checks.bench.reference.files
                if any(files[n] != reference[n] for n in NAMES if n in files):
                    found.append("a final name on unfinished bytes")
                if outcome.code != -getattr(signal, name):
                    found.append("exit code")
                print(f"  {', '.join(found) or 'nothing let slip'}")
                checks.report.add(found, case)


def check_controls(checks: Checks) -> int:
    print("\n=== Controls: a fault planted in the script")
    caught = [
        not checks.compare(
            "planted: nothing is removed",
            checks.run("planted: nothing is removed"),
            code=1,
            err=f"{NO_MEMORY} {ROWS_READ}\n",
            names=None,
            planted=True,
        ),
        not checks.compare(
            "planted: a stream is left open",
            checks.run(
                "planted: a stream is left open",
                streams=f"1>&{checks.dead}",
            ),
            code=1,
            err=f"{COMPLETE} {ROWS_READ}\n",
            names=list(NAMES),
            planted=True,
        ),
    ]
    print(f"\ncontrols caught: {sum(caught)} of {len(caught)}")
    return len(caught) - sum(caught)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=2)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument(
        "--smoke",
        action="store_true",
        help="start one child alone, without git, to see that this runs",
    )
    options = parser.parse_args()
    common.print_versions()
    print(f"seed {options.seed}")
    bench = common.Bench(options.seed, stub_git=options.smoke)
    checks = Checks(bench)
    pool = ThreadPoolExecutor(options.workers)
    try:
        if options.smoke:
            left = [EARLY, *PARTIALS[1:]]
            checks.compare(
                "folder locked at rename 2",
                checks.run("folder locked at a rename", 2),
                code=1,
                err=f"{NOT_WRITTEN} {ROWS_READ}\n" + still_holds(left),
                names=left,
            )
            return checks.report.print()
        check_streams(checks, pool)
        check_disk(checks)
        check_small_disk(checks)
        check_kills(checks)
        missed = check_controls(checks)
        differed = checks.report.print()
        return int(bool(missed or differed))
    finally:
        pool.shutdown()
        bench.close()


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        child(json.loads(sys.argv[2]))
    sys.exit(main())
