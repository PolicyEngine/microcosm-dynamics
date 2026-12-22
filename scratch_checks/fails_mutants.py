"""Plant one fault at a time in the donor-file script, and run its tests.

Each fault is one exact replacement. It goes into a copy of the script beside a
copy of its tests, never into the repository itself. The test module then runs
against the copy, with the repository's own package. The output names the tests
that caught the fault, or says that it survived. The copy without a fault must
pass first: a test that fails there is named, and left out of the other runs.
Two faults that the tests surely catch are the controls.
"""

from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import NamedTuple

import fails_common as common

TESTS = "test_build_gate_h1_donor_file.py"


class Fault(NamedTuple):
    name: str
    old: str
    new: str
    #: What goes wrong in a run with this fault.
    harm: str


CONTROLS = [
    Fault(
        "control-first-cut",
        "H1_TRAIN_BELOW = 0.6\n",
        "H1_TRAIN_BELOW = 0.7\n",
        "people of another part of the split enter",
    ),
    Fault(
        "control-early-year",
        "EARLY_LAST_YEAR = 1988\n",
        "EARLY_LAST_YEAR = 1989\n",
        "the first archive holds a later year",
    ),
]

FAULTS = [
    Fault(
        "space-on-another-disk",
        "if free_bytes(out_dir.parent) < FREE_BYTES_NEEDED:",
        "if free_bytes(Path.cwd()) < FREE_BYTES_NEEDED:",
        "a full output disk is found only after the rows have been read",
    ),
    Fault(
        "work-tree-through-a-link",
        "    return list(folder.resolve().parents)\n",
        "    return list(folder.absolute().parents)\n",
        "an output folder reached through a link may lie in a work tree",
    ),
    Fault(
        "large-id-of-a-left-out-person",
        "        if not enters(person):\n            left_out.add(person)\n",
        "        if person > LARGEST_INT32:\n"
        '            refuse("An id is too large", name, line_number)\n'
        "        if not enters(person):\n            left_out.add(person)\n",
        "the run stops, after rows, on a person whom it leaves out",
    ),
    Fault(
        "mark-after-the-first-row",
        "            progress.ending = ROWS_READ\n"
        "            row_count += 1\n"
        '            fields = line.rstrip(b"\\r\\n").split(b",")\n'
        "            if len(fields) not in ROW_FIELDS[name]:\n"
        "                refuse("
        '"A row has a wrong number of fields", name, line_number)\n'
        "            yield line_number, fields\n",
        "            row_count += 1\n"
        '            fields = line.rstrip(b"\\r\\n").split(b",")\n'
        "            if len(fields) not in ROW_FIELDS[name]:\n"
        "                refuse("
        '"A row has a wrong number of fields", name, line_number)\n'
        "            yield line_number, fields\n"
        "            progress.ending = ROWS_READ\n",
        "a bad first row is said to come before any row was read",
    ),
    Fault(
        "date-of-the-day-in-the-archive",
        'member = zipfile.ZipInfo(f"{name}.npy", (1980, 1, 1, 0, 0, 0))',
        'member = zipfile.ZipInfo(f"{name}.npy", '
        '(*__import__("time").localtime()[:3], 0, 0, 0))',
        "the same rows give other bytes on another day",
    ),
    Fault(
        "time-of-the-day-in-the-archive",
        'member = zipfile.ZipInfo(f"{name}.npy", (1980, 1, 1, 0, 0, 0))',
        'member = zipfile.ZipInfo(f"{name}.npy", '
        '__import__("time").localtime()[:6])',
        "the same rows give other bytes a few seconds later",
    ),
    Fault(
        "archives-named-before-the-record-is-written",
        '    write_partial(out_dir, RECORD, text.encode("ascii"))\n'
        "    for name in (*versions, RECORD):\n"
        "        os.replace(out_dir / (name + PARTIAL), out_dir / name)\n",
        "    for name in (*versions, RECORD):\n"
        "        if name == RECORD:\n"
        '            write_partial(out_dir, RECORD, text.encode("ascii"))\n'
        "        os.replace(out_dir / (name + PARTIAL), out_dir / name)\n",
        "a killed run can leave archives with final names and no record",
    ),
    Fault(
        "no-sync",
        "        os.fsync(handle.fileno())\n",
        "",
        "a power cut can leave a final name on missing bytes",
    ),
    Fault(
        "an-existing-partial-is-overwritten",
        'open(out_dir / (name + PARTIAL), "xb")',
        'open(out_dir / (name + PARTIAL), "wb")',
        "another program's file is overwritten",
    ),
    Fault(
        "two-goes-at-the-clean-up",
        "    for _ in range(3):\n",
        "    for _ in range(2):\n",
        "two interrupts during the clean-up end the run in silence",
    ),
    Fault(
        "byte-order-mark-on-a-later-line",
        "        if line_number == 1:\n",
        "        if line_number <= 2:\n",
        "a mark after a blank line is dropped, which pandas doesn't do",
    ),
    Fault(
        "hash-of-the-bytes-in-memory-cut",
        '            "sha256": hashlib.sha256(content).hexdigest(),\n',
        '            "sha256": hashlib.sha256('
        "content[: 1 << 20]).hexdigest(),\n",
        "the record's hash is wrong for an archive of over 1 MB",
    ),
    Fault(
        "large-block-loses-its-end",
        "                digest.update(block)\n"
        "                # What is left",
        "                digest.update(block)\n"
        "                block = block[: 1 << 21]\n"
        "                # What is left",
        "the second half of each full block isn't checked before the rows",
    ),
    Fault(
        "carry-only-within-small-blocks",
        "        fields = self._last_field + block.translate(FIELD_BYTES)\n",
        "        if len(block) == BLOCK_BYTES == 1 << 22:\n"
        '            self._last_field = b""\n'
        "        fields = self._last_field + block.translate(FIELD_BYTES)\n",
        "a long field across the edge of two real blocks is missed",
    ),
    Fault(
        "personal-git-settings-count",
        '    "GIT_CONFIG_GLOBAL": os.devnull,\n',
        '    "HOME": os.path.expanduser("~"),\n',
        "a personal list of ignored files can hide a change",
    ),
    Fault(
        "untracked-files-left-to-a-setting",
        '"status", "--porcelain", "--untracked-files=normal"',
        '"status", "--porcelain"',
        "a setting of the repository can hide a new file",
    ),
    Fault(
        "folder-noted-only-once-made",
        "    progress.out_dir = out_dir\n"
        "    try:\n"
        "        out_dir.mkdir()\n"
        "    except OSError:\n"
        "        progress.out_dir = None\n",
        "    try:\n"
        "        out_dir.mkdir()\n"
        "        progress.out_dir = out_dir\n"
        "    except OSError:\n",
        "an interrupt right after the folder is made leaves the folder",
    ),
]


def planted(source: str, fault: Fault) -> str:
    """The script with the fault, which must fit in exactly one place."""
    places = source.count(fault.old)
    if places != 1:
        raise ValueError(f"fits in {places} places, not in one")
    changed = source.replace(fault.old, fault.new)
    compile(changed, fault.name, "exec")
    return changed


def copy_tree(folder: Path) -> Path:
    """The script, its tests and their settings. The package isn't copied."""
    (folder / "scripts").mkdir(parents=True)
    (folder / "tests").mkdir()
    shutil.copyfile(common.SCRIPT, folder / "scripts" / common.NAME)
    for name in (TESTS, "conftest.py"):
        shutil.copyfile(common.ROOT / "tests" / name, folder / "tests" / name)
    shutil.copyfile(common.ROOT / "pyproject.toml", folder / "pyproject.toml")
    return folder


def run_tests(
    top: Path,
    fault: Fault | None,
    minutes: float,
    most: int,
    left_out: list[str],
) -> tuple[str, str, list[str]]:
    """Run the tests on one copy.

    Returns a verdict, what to print of it, and the names of failed tests.
    """
    name = fault.name if fault else "no-fault"
    folder = top / name
    begun = time.monotonic()
    tree = copy_tree(folder / "tree")
    script = tree / "scripts" / common.NAME
    if fault:
        source = script.read_text(encoding="utf-8")
        script.write_text(planted(source, fault), encoding="utf-8")
    environment = os.environ | {
        "PYTHONPATH": str(common.ROOT / "src"),
        "PYTHONDONTWRITEBYTECODE": "1",
        "OPENBLAS_NUM_THREADS": "1",
        "OMP_NUM_THREADS": "1",
        "HYPOTHESIS_STORAGE_DIRECTORY": str(folder / "hypothesis"),
    }
    command = [
        *(sys.executable, "-m", "pytest", "-q", "--tb=line", "-rfE"),
        *("-p", "no:cacheprovider", f"--maxfail={most}"),
        *("--basetemp", str(folder / "temporary")),
        *(word for name in left_out for word in ("--deselect", name)),
        str(tree / "tests" / TESTS),
    ]
    log = folder / "log.txt"
    with open(log, "wb") as handle:
        try:
            done = subprocess.run(
                command,
                cwd=tree,
                env=environment,
                stdin=subprocess.DEVNULL,
                stdout=handle,
                stderr=subprocess.STDOUT,
                timeout=minutes * 60,
            )
            code = done.returncode
        except subprocess.TimeoutExpired:
            code = None
    lines = log.read_text(errors="replace").splitlines()
    failed = [line for line in lines if line.startswith(("FAILED", "ERROR"))]
    seconds = time.monotonic() - begun
    verdict = {0: "SURVIVED", 1: "caught", None: "TOO SLOW"}.get(
        code, f"NO RESULT (pytest exit {code})"
    )
    shown = failed[:most] if failed else lines[-3:]
    text = "\n".join(f"    {line[:240]}" for line in shown)
    summary = lines[-1] if lines else ""
    shutil.rmtree(folder, ignore_errors=True)
    names = [line.split(" ", 1)[1].split(" - ")[0] for line in failed]
    return verdict, f"  {seconds:.0f} s; {summary}\n{text}", names


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--part", type=int, default=1)
    parser.add_argument("--parts", type=int, default=1)
    parser.add_argument("--workers", type=int, default=4)
    parser.add_argument("--minutes", type=float, default=12)
    parser.add_argument("--most-failures", type=int, default=3)
    options = parser.parse_args()
    common.print_versions()
    source = common.SCRIPT.read_text(encoding="utf-8")
    unfit = 0
    for fault in CONTROLS + FAULTS:
        try:
            planted(source, fault)
        except (ValueError, SyntaxError) as error:
            unfit += 1
            print(f"NOT PLANTED {fault.name}: {error}")
    count = len(CONTROLS + FAULTS)
    print(f"{count - unfit} of {count} faults fit in exactly one place")
    if options.list or unfit:
        return int(bool(unfit))
    top = Path(tempfile.mkdtemp(prefix="donor-faults-")).resolve()
    survived, bad = [], []
    try:
        verdict, text, failing = run_tests(top, None, options.minutes, 40, [])
        said = {"SURVIVED": "passes", "caught": "FAILS"}.get(verdict, verdict)
        print(f"\nno fault: {said}\n{text}", flush=True)
        if verdict not in ("SURVIVED", "caught") or len(failing) >= 40:
            print("The tests don't run without a fault, so none is planted.")
            return 1
        bad += [f"fails without a fault: {name}" for name in failing]
        limits = options.minutes, options.most_failures, failing
        mine = FAULTS[options.part - 1 :: options.parts]
        with ThreadPoolExecutor(options.workers) as pool:
            jobs = [
                (fault, pool.submit(run_tests, top, fault, *limits))
                for fault in CONTROLS + mine
            ]
            for fault, job in jobs:
                verdict, text, _ = job.result()
                print(f"\n{fault.name}: {verdict}\n  harm: {fault.harm}")
                print(text, flush=True)
                if fault in CONTROLS:
                    if verdict != "caught":
                        bad.append(f"control {fault.name}: {verdict}")
                elif verdict == "SURVIVED":
                    survived.append(fault.name)
                elif verdict != "caught":
                    bad.append(f"{fault.name}: {verdict}")
        print(f"\nplanted {len(mine)}, survived {len(survived)}: {survived}")
        print(f"no result, or failing without a fault: {bad}")
        return int(bool(survived or bad))
    finally:
        shutil.rmtree(top, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
