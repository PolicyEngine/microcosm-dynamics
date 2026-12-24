"""Measure test files against the planted faults in faults.json.

    python faults/plant.py OUT.tsv NAME=TESTFILE [NAME=TESTFILE...]

Run it from the repository's top folder. Each fault gets a copy of src/ with
one replacement, and each test file runs against that copy, four faults at a
time. OUT.tsv and the screen get one line for each fault: its id, and one word
for each test file.

caught   a test failed (pytest's exit code 1)
missed   every test passed (0)
error    anything else: a file that can't be collected, a stop at the time
         limit, or a fault that no longer fits the code

Three more lines say passed or failed. right-before and right-after run the
files on the right code. copy-is-read breaks the import of every file that has
a fault: a test file that still passes there isn't testing the copy.

The exit code is 0 only if those three lines pass and no word is error.
--faults=FILE reads another list. No test's name, value or output is shown.
"""

import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

LIMIT, AT_A_TIME = 120, 4
WORDS = {0: "missed", 1: "caught"}
BROKEN = 'raise ImportError("planted")\n'


def new_folder(kind):
    return Path(tempfile.mkdtemp(prefix=f"plant-{kind}-")).resolve()


def run(copy, test):
    """Run one test file against COPY, in a temporary folder of its own."""
    own = new_folder("run")
    env = {k: v for k, v in os.environ.items() if k != "PYTEST_ADDOPTS"}
    env.update(
        PYTHONPATH=str(copy / "src"),
        PYTHONDONTWRITEBYTECODE="1",
        HYPOTHESIS_STORAGE_DIRECTORY=str(own / "hypothesis"),
        **dict.fromkeys(("TMPDIR", "TEMP", "TMP"), str(own)),
    )
    command = [sys.executable, "-m", "pytest", "--tb=no", "-q", "-x"]
    process = subprocess.Popen(
        [*command, "-p", "no:cacheprovider", str(test)],
        cwd=copy,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    try:
        return WORDS.get(process.wait(timeout=LIMIT), "error")
    except subprocess.TimeoutExpired:
        return "error"
    finally:
        if process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                process.kill()
            process.wait()
        shutil.rmtree(own, ignore_errors=True)


def measure(top, tests, changes):
    """Copy src/, make CHANGES to it and give one word for each test file.

    CHANGES maps a file under src/ to a function of its text, which gives
    None if the change doesn't fit. The copy's other folders are links to the
    repository's own, so that data/ and the test settings are found.
    """
    copy = new_folder("copy")
    try:
        skip = shutil.ignore_patterns("__pycache__")
        shutil.copytree(top / "src", copy / "src", ignore=skip)
        for item in top.iterdir():
            if item.name != "src" and not item.name.startswith("."):
                (copy / item.name).symlink_to(item)
        for name, change in changes.items():
            file = (copy / name).resolve()
            if not file.is_file() or copy / "src" not in file.parents:
                return ["error"] * len(tests)
            text = change(file.read_bytes().decode())
            if text is None:
                return ["error"] * len(tests)
            file.write_bytes(text.encode())
        words = []
        for test in tests:
            inside = test.is_relative_to(top)
            there = copy / test.relative_to(top) if inside else test
            words.append(run(copy, there if there.exists() else test))
        return words
    finally:
        shutil.rmtree(copy, ignore_errors=True)


def one_change(fault):
    def change(text):
        if text.count(fault["find"]) != 1:
            return None
        return text.replace(fault["find"], fault["replace"])

    return {fault["file"]: change}


def main(arguments):
    listed = Path(__file__).with_name("faults.json")
    plain = []
    for argument in arguments:
        if argument.startswith("--faults="):
            listed = Path(argument.partition("=")[2])
        else:
            plain.append(argument)
    pairs = [argument.partition("=") for argument in plain[1:]]
    names = [name for name, _, _ in pairs]
    tests = [Path(file).resolve() for _, _, file in pairs]
    top = Path.cwd().resolve()
    if (
        not pairs
        or len(set(names)) != len(names)
        or not all(re.fullmatch(r"[\w.-]+", name) for name in names)
        or not all(test.is_file() for test in tests)
        or not (top / "src").is_dir()
    ):
        print(__doc__, file=sys.stderr)
        return 2
    # With SIGCHLD ignored, a failed test run would report the exit code 0.
    signal.signal(signal.SIGCHLD, signal.SIG_DFL)
    faults = json.loads(listed.read_text(encoding="utf-8"))
    good = True
    with (
        open(plain[0], "w", encoding="utf-8") as out,
        ThreadPoolExecutor(AT_A_TIME) as pool,
    ):

        def show(*line):
            print(*line, sep="\t", flush=True)
            print(*line, sep="\t", file=out, flush=True)

        def check(name, changes, wanted):
            """Run each test file by itself, up to four at a time."""
            runs = [pool.submit(measure, top, [t], changes) for t in tests]
            right = [run.result()[0] in wanted for run in runs]
            show(name, *("passed" if ok else "failed" for ok in right))
            return all(right)

        show("id", *names)
        if not check("right-before", {}, {"missed"}):
            return 1
        broken = {f["file"]: lambda text: BROKEN + text for f in faults}
        if not check("copy-is-read", broken, {"caught", "error"}):
            return 1
        runs = [
            pool.submit(measure, top, tests, one_change(fault))
            for fault in faults
        ]
        for fault, run_ in zip(faults, runs, strict=True):
            words = run_.result()
            good &= "error" not in words
            show(fault["id"], *words)
        good &= check("right-after", {}, {"missed"})
    return 0 if good else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
