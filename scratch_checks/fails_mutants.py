"""Plant one fault at a time in the donor-file script, and run its tests.

Each fault is one exact replacement. It goes into a copy of the script beside a
copy of its tests, never into the repository itself. The copy without a fault
runs first, with the whole test module and the repository's own package. A test
that fails there is named, and left out of the other runs. Then each fault runs
with the one test that is meant to catch it, so that a test which fails for
some other reason can't pass for a catch. Two faults that the tests surely
catch are the controls.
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
    #: The test that must catch it.
    test: str


#: The lines of ``build`` that try the new folder, and those that then read.
TRY_THE_FOLDER = (
    '    with file_errors_say("The output could not be written."):\n'
    "        try_output(out_dir)\n"
)
READ_THE_ROWS = """\
    progress.ending = NO_ROW_READ
    for name, path in paths.items():
        check_pinned_file(path, input_sha256[name])
    demographic, annual = (
        read_rows(path, input_sha256[name], input_rows[name], progress)
        for name, path in paths.items()
    )
    entering, left_out, *people = read_people(demographic)
    rows = read_earnings(annual, entering, left_out)
"""

#: The lines of ``read_rows`` that mark that a row may be in hand, and those
#: that take a line and see if it is a row.
LOOK = """\
        for line in lines:
            line_number += 1
            digest.update(line)
            if is_blank(line):
                continue
"""
MARK_AND_LOOK = (
    "        before, progress.ending = progress.ending, ROWS_READ\n" + LOOK
)
#: The lines that take the mark back.
TAKE_BACK = """\
        if not row_count:
            progress.ending = before
"""
#: The lines after them, which compare the file's second hash with the pin.
CHECK_THE_HASH = """\
    if digest.hexdigest() != pinned_sha256:
        raise Refusal(f"{name} changed while the script read it.")
"""
#: The lines of ``remove_output`` that remove, and note what may be left.
REMOVE = """\
    left = [path.name for path in paths if not is_gone(path.unlink)]
    folder_gone = is_gone(out_dir.rmdir)
"""
#: The lines of ``publish`` that say that the renames begin, and those that
#: rename.
FLAG = "    progress.names_begun = True\n"
RENAME = """\
    for name in (*versions, RECORD):
        os.replace(out_dir / (name + PARTIAL), out_dir / name)
"""

CONTROLS = [
    Fault(
        "control-first-cut",
        "H1_TRAIN_BELOW = 0.6\n",
        "H1_TRAIN_BELOW = 0.7\n",
        "people of another part of the split enter",
        "test_places_at_the_edges_of_the_splits",
    ),
    Fault(
        "control-early-year",
        "EARLY_LAST_YEAR = 1988\n",
        "EARLY_LAST_YEAR = 1989\n",
        "the first archive holds a later year",
        "test_the_two_versions_the_record_and_what_is_printed",
    ),
]

FAULTS = [
    Fault(
        "space-on-another-disk",
        "if free_bytes(out_dir.parent) < FREE_BYTES_NEEDED:",
        "if free_bytes(Path.cwd()) < FREE_BYTES_NEEDED:",
        "a full output disk is found only after the rows have been read",
        "test_free_space",
    ),
    Fault(
        "work-tree-through-a-link",
        "    return list(folder.resolve().parents)\n",
        "    return list(folder.absolute().parents)\n",
        "an output folder reached through a link may lie in a work tree",
        "test_output_folder_that_a_link_puts_in_a_work_tree",
    ),
    Fault(
        "large-id-of-a-left-out-person",
        "        if not enters(person):\n            left_out.add(person)\n",
        "        if person > LARGEST_INT32:\n"
        '            refuse("An id is too large", name, line_number)\n'
        "        if not enters(person):\n            left_out.add(person)\n",
        "the run stops, after rows, on a person whom it leaves out",
        "test_too_large_an_id_of_a_person_who_is_left_out",
    ),
    Fault(
        "mark-after-the-first-row",
        MARK_AND_LOOK + "            row_count += 1\n"
        '            fields = line.rstrip(b"\\r\\n").split(b",")\n'
        "            if len(fields) not in ROW_FIELDS[name]:\n"
        "                refuse("
        '"A row has a wrong number of fields", name, line_number)\n'
        "            yield line_number, fields\n",
        LOOK + "            row_count += 1\n"
        '            fields = line.rstrip(b"\\r\\n").split(b",")\n'
        "            if len(fields) not in ROW_FIELDS[name]:\n"
        "                refuse("
        '"A row has a wrong number of fields", name, line_number)\n'
        "            yield line_number, fields\n"
        "            progress.ending = ROWS_READ\n",
        "a bad first row is said to come before any row was read",
        "test_bad_first_row",
    ),
    Fault(
        "mark-once-the-line-is-in-hand",
        MARK_AND_LOOK,
        LOOK + "            progress.ending = ROWS_READ\n",
        "a failure with the first row in hand says that no row was read",
        "test_failure_with_the_first_row_just_in_hand",
    ),
    Fault(
        "mark-not-taken-back",
        TAKE_BACK,
        "",
        "a file without a row is said to have had one",
        "test_a_header_and_blank_lines_alone",
    ),
    Fault(
        "mark-taken-back-after-a-second-file-without-a-row",
        TAKE_BACK,
        "        if not row_count:\n"
        "            progress.ending = NO_ROW_READ\n",
        "the first file's rows are forgotten, and a second run looks allowed",
        "test_a_header_and_blank_lines_alone",
    ),
    Fault(
        "mark-taken-back-after-every-file",
        TAKE_BACK,
        "        progress.ending = NO_ROW_READ\n",
        "a file's own rows are forgotten once it has ended",
        "test_files_that_do_not_match_their_pins",
    ),
    Fault(
        "flag-set-after-the-first-rename",
        FLAG + RENAME,
        RENAME + "        progress.names_begun = True\n",
        "a failure right after the first rename removes every file",
        "test_failure_while_the_files_get_their_names",
    ),
    Fault(
        "flag-never-set",
        FLAG,
        "",
        "a failure once the record has its name removes every file",
        "test_failure_while_the_files_get_their_names",
    ),
    Fault(
        "flag-set-before-the-files-are-written",
        "    written = {}\n",
        "    progress.names_begun = True\n    written = {}\n",
        "a failed write leaves half a file, and names no rule",
        "test_full_disk",
    ),
    Fault(
        "a-look-up-decides-what-stays",
        "    if progress.names_begun:\n",
        "    if progress.names_begun and os.path.lexists(progress.out_dir):\n",
        "a look-up that fails for a moment removes every file",
        "test_failure_while_the_files_get_their_names",
    ),
    Fault(
        "mark-taken-back-after-the-hash-check",
        TAKE_BACK + CHECK_THE_HASH,
        CHECK_THE_HASH
        + "    if not row_count:\n        progress.ending = before\n",
        "a changed file without a row is said to have had one",
        "test_rows_that_are_gone_before_they_are_read",
    ),
    Fault(
        "record-opened-after-the-flag",
        "    if progress.names_begun:\n",
        "    if progress.names_begun:\n"
        "        with contextlib.suppress(OSError):\n"
        '            open(progress.out_dir / RECORD, "rb").close()\n',
        "a failure after the renames begin goes by what it can open",
        "test_failure_while_the_files_get_their_names",
    ),
    Fault(
        "sentence-on-standard-error-alone",
        '    for name in ("stderr", "stdout"):\n',
        '    for name in ("stderr",):\n',
        "a run whose standard error is closed doesn't say how it ended",
        "test_a_spoiled_stream_does_not_touch_the_other",
    ),
    Fault(
        "sentence-on-standard-output-alone",
        '    for name in ("stderr", "stdout"):\n',
        '    for name in ("stdout",):\n',
        "a run whose standard output is closed doesn't say how it ended",
        "test_a_spoiled_stream_does_not_touch_the_other",
    ),
    Fault(
        "standard-output-only-when-standard-error-raises",
        "            stream.flush()\n",
        "            stream.flush()\n            break\n",
        "a sentence that standard error took a part of is lost",
        "test_a_spoiled_stream_does_not_touch_the_other",
    ),
    Fault(
        "stream-looked-up-without-a-default",
        "        stream = getattr(sys, name, None)\n",
        "        stream = getattr(sys, name)\n",
        "a missing stream ends the run in a traceback, or in silence",
        "test_a_spoiled_stream_does_not_touch_the_other",
    ),
    Fault(
        "error-in-one-stream-stops-the-other",
        "                stream.close()\n",
        "                stream.close()\n            break\n",
        "a broken standard error keeps the sentence from standard output",
        "test_a_spoiled_stream_does_not_touch_the_other",
    ),
    Fault(
        "failed-stream-left-open",
        "            with contextlib.suppress(BaseException):\n"
        "                stream.close()\n",
        "            pass\n",
        "Python fails on the stream again as it exits, with another code",
        "test_failure_of_a_real_command",
    ),
    Fault(
        "exit-in-a-write-or-a-flush-let-through",
        "        except BaseException:\n",
        "        except (Exception, KeyboardInterrupt):\n",
        "a stream that raises SystemExit(0) ends a failed run with code 0",
        "test_failed_run_on_a_stream_that_exits",
    ),
    Fault(
        "exit-in-a-close-let-through",
        "            with contextlib.suppress(BaseException):\n",
        "            with contextlib.suppress(Exception, "
        "KeyboardInterrupt):\n",
        "a stream that raises SystemExit(0) ends a failed run with code 0",
        "test_failed_run_on_a_stream_that_exits",
    ),
    Fault(
        "exit-in-the-result-let-through",
        "            except BaseException as error:\n",
        "            except (Exception, KeyboardInterrupt) as error:\n",
        "a run that can't print its result ends in silence, with code 0",
        "test_result_on_a_stream_that_exits",
    ),
    Fault(
        "standard-error-not-flushed",
        "            stream.flush()\n",
        '            if name != "stderr":\n                stream.flush()\n',
        "a sentence can stay in standard error's buffer",
        "test_a_spoiled_stream_does_not_touch_the_other",
    ),
    Fault(
        "second-write-after-a-failure",
        "            # Python would flush it again as it exits, unless it is "
        "closed.\n",
        "            with contextlib.suppress(BaseException):\n"
        '                stream.write(text + "\\n")\n',
        "a stream that fails once and then works has the sentence twice",
        "test_a_spoiled_stream_does_not_touch_the_other",
    ),
    Fault(
        "nothing-named-once-the-folder-is-gone",
        "    if left:\n",
        "    if left and not folder_gone:\n",
        "the run is silent on files that the system refused to remove",
        "test_clean_up_names_every_file_though_the_folder_is_gone",
    ),
    Fault(
        "failed-removal-passed-over",
        "    except OSError:\n        return False\n",
        "    except OSError:\n        pass\n",
        "a file that couldn't be removed isn't named",
        "test_clean_up_names_what_it_could_not_remove",
    ),
    Fault(
        "look-up-in-place-of-the-removals-result",
        REMOVE,
        "    for path in paths:\n"
        "        is_gone(path.unlink)\n"
        "    is_gone(out_dir.rmdir)\n"
        "    left = [path.name for path in paths if os.path.lexists(path)]\n"
        "    folder_gone = not os.path.lexists(out_dir)\n",
        "a file that couldn't be removed isn't named if the look-up fails",
        "test_clean_up_names_what_it_could_not_remove",
    ),
    Fault(
        "missing-file-taken-for-a-failed-removal",
        "    except FileNotFoundError:\n        pass\n",
        "",
        "files that were never made are named",
        "test_clean_up_does_not_name_what_is_not_there",
    ),
    Fault(
        "date-of-the-day-in-the-archive",
        'member = zipfile.ZipInfo(f"{name}.npy", (1980, 1, 1, 0, 0, 0))',
        'member = zipfile.ZipInfo(f"{name}.npy", '
        '(*__import__("time").localtime()[:3], 0, 0, 0))',
        "the same rows give other bytes on another day",
        "test_the_two_versions_the_record_and_what_is_printed",
    ),
    Fault(
        "time-of-the-day-in-the-archive",
        'member = zipfile.ZipInfo(f"{name}.npy", (1980, 1, 1, 0, 0, 0))',
        'member = zipfile.ZipInfo(f"{name}.npy", '
        '__import__("time").localtime()[:6])',
        "the same rows give other bytes a few seconds later",
        "test_the_two_versions_the_record_and_what_is_printed",
    ),
    Fault(
        "archives-named-before-the-record-is-written",
        '    write_partial(out_dir, RECORD, text.encode("ascii"))\n'
        + FLAG
        + RENAME,
        FLAG + "    for name in (*versions, RECORD):\n"
        "        if name == RECORD:\n"
        '            write_partial(out_dir, RECORD, text.encode("ascii"))\n'
        "        os.replace(out_dir / (name + PARTIAL), out_dir / name)\n",
        "a killed run can leave archives with final names and no record",
        "test_all_that_a_good_run_does_to_files_in_order",
    ),
    Fault(
        "no-sync",
        "        os.fsync(handle.fileno())\n",
        "",
        "a power cut can leave a final name on missing bytes",
        "test_all_that_a_good_run_does_to_files_in_order",
    ),
    Fault(
        "an-existing-partial-is-overwritten",
        'open(out_dir / (name + PARTIAL), "xb")',
        'open(out_dir / (name + PARTIAL), "wb")',
        "another program's file is overwritten",
        "test_a_file_that_is_there_is_not_written_over",
    ),
    Fault(
        "one-go-at-the-clean-up",
        "            # A caller's own handler raised it. "
        "Each step can be repeated.\n"
        "            print_failure(end_failed_run(sentence, progress))\n",
        "            pass\n",
        "an interrupt that a caller's handler raises ends the run in silence",
        "test_interrupt_of_a_removal",
    ),
    Fault(
        "byte-order-mark-on-a-later-line",
        "        if line_number == 1:\n",
        "        if line_number <= 2:\n",
        "a mark after a blank line is dropped, which pandas doesn't do",
        "test_wrong_header",
    ),
    Fault(
        "hash-of-the-bytes-in-memory-cut",
        '            "sha256": hashlib.sha256(content).hexdigest(),\n',
        '            "sha256": hashlib.sha256('
        "content[: 1 << 20]).hexdigest(),\n",
        "the record's hash is wrong for an archive of over 1 MB",
        "test_spellings_in_two_pieces_of_a_file",
    ),
    Fault(
        "large-block-loses-its-end",
        "                digest.update(block)\n"
        "                # What is left",
        "                digest.update(block)\n"
        "                block = block[: 1 << 21]\n"
        "                # What is left",
        "the second half of each full block isn't checked before the rows",
        "test_a_fault_near_the_end_of_a_whole_block",
    ),
    Fault(
        "carry-only-within-small-blocks",
        "        fields = self._last_field + block.translate(FIELD_BYTES)\n",
        "        if len(block) == BLOCK_BYTES == 1 << 22:\n"
        '            self._last_field = b""\n'
        "        fields = self._last_field + block.translate(FIELD_BYTES)\n",
        "a long field across the edge of two real blocks is missed",
        "test_a_long_field_across_the_edge_of_two_whole_blocks",
    ),
    Fault(
        "personal-git-settings-count",
        '    "GIT_CONFIG_GLOBAL": os.devnull,\n',
        '    "HOME": os.path.expanduser("~"),\n',
        "a personal list of ignored files can hide a change",
        "test_git_setting_that_hides_a_new_file",
    ),
    Fault(
        "untracked-files-left-to-a-setting",
        '"status", "--porcelain", "--untracked-files=normal"',
        '"status", "--porcelain"',
        "a setting of the repository can hide a new file",
        "test_git_setting_that_hides_a_new_file",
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
        "test_interrupt_right_after_the_output_folder_is_made",
    ),
    Fault(
        "a-later-interrupt-counts",
        "        if not progress.over:\n",
        "        if True:\n",
        "a second interrupt ends the run in a traceback, its folder left",
        "test_interrupts_at_every_line_after_a_failure",
    ),
    Fault(
        "an-interrupt-after-another-failure-counts",
        "                progress.over = True\n"
        "                sentence = what_failed(error)\n",
        "                sentence = what_failed(error)\n",
        "an interrupt after another failure ends the run in a traceback",
        "test_interrupts_at_every_line_after_a_failure",
    ),
    Fault(
        "an-interrupt-of-the-result-counts",
        "                progress.over = True\n"
        "                sys.stdout.write(",
        "                sys.stdout.write(",
        "a run whose files are complete is said to have failed",
        "test_interrupts_as_a_command_ends",
    ),
    Fault(
        "an-interrupt-as-the-process-ends-counts",
        "after = signal.SIG_IGN if command else signal.default_int_handler",
        "after = signal.default_int_handler",
        "an interrupt after the sentence adds a traceback to it",
        "test_interrupts_as_a_command_ends",
    ),
    Fault(
        "an-ignored-interrupt-counts",
        "if signal.getsignal(signal.SIGINT) is signal.default_int_handler:",
        "if True:",
        "an interrupt stops a run whose starter had it ignored",
        "test_who_handles_an_interrupt",
    ),
    Fault(
        "handler-not-given-back",
        "            signal.signal(signal.SIGINT, after)\n",
        "",
        "a caller in the same process can't be interrupted any more",
        "test_who_handles_an_interrupt",
    ),
    Fault(
        "no-run-outside-the-main-thread",
        "            with contextlib.suppress(ValueError):\n",
        "            with contextlib.nullcontext():\n",
        "a run in a thread stops at once, because it can't set a handler",
        "test_who_handles_an_interrupt",
    ),
    Fault(
        "folder-not-tried",
        TRY_THE_FOLDER,
        "",
        "a disk that refuses a file is found only after the rows are read",
        "test_folder_that_refuses_its_first_file",
    ),
    Fault(
        "folder-tried-after-the-rows",
        TRY_THE_FOLDER + READ_THE_ROWS,
        READ_THE_ROWS + TRY_THE_FOLDER,
        "a disk that refuses a file is found only after the rows are read",
        "test_folder_that_refuses_its_first_file",
    ),
    Fault(
        "small-file-left-behind",
        "    renamed.unlink()\n",
        "",
        "the second archive can't be written, after the rows are read",
        "test_all_that_a_good_run_does_to_files_in_order",
    ),
    Fault(
        "error-of-zipfile-hides-the-interrupt",
        "    for cause in (error, error.__context__):\n",
        "    for cause in (error,):\n",
        "an interrupted run says that it met an error that no rule names",
        "test_failure_right_after_a_member_of_an_archive_is_opened",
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
    """Run the tests on one copy: all without a fault, else the fault's own.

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
    if fault:
        command[-1] += f"::{fault.test}"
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
                print(f"  test: {fault.test}")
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
