"""Plant one fault at a time in the bite check; its tests have to fail.

usage: bite_faults.py --part I --parts N   (--list only checks the edits)

A clean run comes first and has to pass. A fault is caught if pytest ends
with code 1 and names a failed test. Any other code is reported as odd.
"""

import argparse
import ast
import os
import re
import subprocess
import sys
from pathlib import Path

PROGRAM = Path("scripts/run_gate_h1_bite.py")
TESTS = "tests/test_run_gate_h1_bite.py"
MORE: list[str] = []
#: The tests that have to fail for each fault, by name. If this is empty, any
#: failed test will do.
EXPECTED: dict[str, tuple[str, ...]] = {}
NOTHING = "pass"

FAULTS = [
    ("miss at the margin", [("return abs(gap) > margin * tau", "return abs(gap) >= margin * tau")]),
    ("only positive gaps miss", [("return abs(gap) > margin * tau", "return gap > margin * tau")]),
    ("margin E", [("margin_e: float = 1.5", "margin_e: float = 2.0")]),
    ("margin P", [("margin_p: float = 2.0", "margin_p: float = 1.5")]),
    ("margins swapped", [('return self.margin_e if arm == "E" else self.margin_p', 'return self.margin_p if arm == "E" else self.margin_e')]),
    ("sum for mean", [("return math.fsum(gaps) / len(gaps)", "return math.fsum(gaps)")]),
    ("undefined folds left out", [("    if None in gaps:\n        return None\n", "    gaps = [g for g in gaps if g is not None]\n    if not gaps:\n        return None\n")]),
    ("cells that don't gate count", [(' and floor[cell]["gates"]\n', "\n")]),
    ("the other arm's list", [("in rules.long(arm) and", 'in rules.long("E") and')]),
    ("true value zero", [("if true <= 0 or strawman < 0:", "if true < 0 or strawman < 0:")]),
    ("strawman zero", [("if ratio else -math.inf", "if ratio else None")]),
    ("ten people hidden", [("return people < rules.fewest_shown and (", "return people <= rules.fewest_shown and (")]),
    ("arm E hidden", [('    if saved["cell"].startswith("E/"):\n', "    if False:\n")]),
    ("empty share shown", [("people > 0 or cell_gap(saved) is not None", "people > 0")]),
    ("small largest shown", [("largest, small = size, is_small(saved[cell], rules)", "largest, small = size, False")]),
    ("judged again, failure forgotten", [("met = verdict.met and arm not in past.failed", "met = verdict.met")]),
    ("hidden cell read as no miss", [("beyond.get(cell) is False", "beyond.get(cell) is not True")]),
    ("torn line kept", [('.split(b"\\n")[:-1]', ".splitlines()")]),
    ("today's margin for old cells", [('margin = start["rules"]["margins"][name[0]]', "margin = RULES.margin(name[0])")]),
    ("carried cells count as done", [("done = len(past.own) == len(ALL_CELLS)", "done = len(past.cells) == len(ALL_CELLS)")]),
    ("met check, changed program", [("moved or commit != past.commit or not done", "moved or not done")]),
    ("met check runs again", [("moved or commit != past.commit or not done", "True")]),
    ("refit may differ here", [("all(moved and f[:2] ==", "all(f[:2] ==")]),
    ("cells that may change are compared", [("return kept, seen", "return past.cells, seen")]),
    ("seen cells forgotten", [("if cell in past.seen]", "if cell in past.cells]")]),
    ("amendment's list as a set", [("(named and sorted(named)) == (seen and sorted(seen))", "set(named or ()) == set(seen or ())")]),
    ("late file in arm P", [("        check_opened(scorer, files)\n        saved[name]", '        if arm == "E":\n            check_opened(scorer, files)\n        saved[name]')]),
    ("printed before saved", [("        append(out_dir / CELLS_FILE, saved[name])\n", "        if same:\n            say(text)\n        append(out_dir / CELLS_FILE, saved[name])\n"), ("            return None\n        say(text)\n", "            return None\n")]),
    ("no partition check", [("    check_partition(floor, rules)\n    unreadable", "    unreadable")]),
    ("size not compared", [('if "bytes" in entry and path.stat().st_size != entry["bytes"]:', "if False:")]),
    ("repeated keys", [("if len(dict(pairs)) != len(pairs):", "if False:")]),
    ("scorer's error text shown", [('    except BaseException:\n        pass\n    raise Refusal("An error in the scorer stopped the program.")', '    except BaseException as error:\n        raise Refusal(f"An error in the scorer stopped the program. {error}")')]),
    ("extra cell accepted", [("require(ask(next, cells, None) is None, wrong)", NOTHING)]),
    ("tree for commit", [('git("rev-parse", "HEAD")', 'git("rev-parse", "HEAD^{tree}")')]),
    ("changed files pass as clean", [('git("status", "--porcelain", "--untracked-files=normal")', 'git("ls-files", "--others", "--exclude-standard")')]),
    ("new files pass as clean", [("--untracked-files=normal", "--untracked-files=no")]),
    ("no flush", [("        file.flush()\n", "")]),
    ("no sync", [("        os.fsync(file.fileno())\n", "")]),
    ("difference saved last", [('            append(out_dir / DIFFERS_FILE, {"cell": name})\n        append(out_dir / CELLS_FILE, saved[name])\n        if not same:\n', '            pass\n        append(out_dir / CELLS_FILE, saved[name])\n        if not same:\n            append(out_dir / DIFFERS_FILE, {"cell": name})\n')]),
    ("git file isn't seen", [('os.path.lexists(folder / ".git") for folder', '(folder / ".git").is_dir() for folder')]),
    ("link into a work tree", [("above = out_dir.resolve().parents", "above = out_dir.absolute().parents")]),
    ("dangling link as folder", [("require(not os.path.lexists(out_dir),", "require(not os.path.exists(out_dir),")]),
    ("any number of folds", [("[2] * PAIRS[cell[0]]", "[2] * len(values)")]),
    ("gaps compared, not values", [('return entry["values"] == saved["values"]', "return cell_gap(entry) == cell_gap(saved)")]),
    ("true as a value", [("if isinstance(value, bool) or not isinstance(value, numbers.Real):", "if not isinstance(value, numbers.Real):")]),
    ("true as a count", [("if isinstance(people, bool) or not isinstance(people, numbers.Integral):", "if not isinstance(people, numbers.Integral):")]),
    ("folder made too early", [("    check_output_folder(options)\n\n", "    check_output_folder(options)\n    options.out_dir.mkdir()\n\n"), ("    options.out_dir.mkdir()\n    scorer", "    scorer")]),
    ("interrupt not caught", [('    except KeyboardInterrupt:\n        sentence = "An interrupt stopped the program."\n', "")]),
    ("failed verdict line ignored", [('failed=failed | {v["arm"] for v in verdicts if not v["met"]},', "failed=failed,")]),
    ("cut header accepted", [('require(once["earlier:"] == str(len(earlier)), broken)', NOTHING)]),
    ("verdict without its cells", [('require(all(set(counts[v["arm"]]) <= set(names) for v in verdicts), broken)', NOTHING)]),
    ("no empty cells file", [("    (options.out_dir / CELLS_FILE).touch()\n", "")]),
    ("judged again on carried cells", [("saved = past.own", "saved = past.cells")]),
    ("failed arm with a hidden cell", [("if not any(beyond[cell] for cell in counts[arm]):", "if False:")]),
    ("strawman blamed always", [("strawman = strawman and any(pair[0] is None for pair in pairs)", NOTHING)]),
    ("refit from another computer", [('refit["computer"] == computer', "True")]),
    ("failed check starts again", [("require(not past.failed, FAILED_BEFORE)", NOTHING)]),
    ("amendment names a failure", [('require(amendment["verdict_before"] != "failed", FAILED_BEFORE)', NOTHING)]),
    ("fills' hashes printed", [('        if entry["source"] != "fill":\n', "        if True:\n")]),
    ("printed difference ignored", [("            raise Refusal(DIFFERED_BEFORE)", "            pass")]),
    ("saved difference ignored", [("require(not os.path.lexists(folder / DIFFERS_FILE), DIFFERED_BEFORE)", NOTHING)]),
    ("generator not closed", [("                cells.close()", "                pass")]),
    ("arm E's failure forgotten", [("met = met and verdict.met", "met = verdict.met")]),
    ("failed check exits 0", [("return 0 if met else 2", "return 0")]),
    ("lock without lifetime zeros", [('for statistic in ("M_p50", "Zr_mean")', 'for statistic in ("M_p50",)')]),
    ("verdict at the arm's end", [("if name == counting[-1]:", "if name == CELLS[arm][-1]:")]),
    ("unlisted file of the floor build", [('all(entry in files for entry in floor_record["files"])', "True")]),
    ("carried cells not printed", [('        say(f"earlier {text}")', "        pass")]),
]


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--part", type=int, default=1)
    parser.add_argument("--parts", type=int, default=1)
    parser.add_argument("--list", action="store_true")
    parser.add_argument("--program", type=Path, default=PROGRAM)
    options = parser.parse_args()
    clean = options.program.read_text()
    names = [name for name, _ in FAULTS]
    if len(set(names)) != len(names):
        sys.exit("two faults have the same name")
    if EXPECTED:
        if set(EXPECTED) != set(names):
            sys.exit(f"no test named, or no fault: {set(EXPECTED) ^ set(names)}")
        there = set(re.findall(r"^def (test_\w+)", Path(TESTS).read_text(), re.M))
        unknown = {test for tests in EXPECTED.values() for test in tests} - there
        if unknown:
            sys.exit(f"no such test: {unknown}")
    planted = []
    for name, edits in FAULTS:
        text = clean
        for old, new in edits:
            if text.count(old) != 1:
                sys.exit(f"{name}: found {text.count(old)} times: {old!r}")
            text = text.replace(old, new)
        ast.parse(text)
        planted.append((name, text))
    print(f"{len(planted)} faults, each edit found once", flush=True)
    if options.list:
        return 0

    def tests() -> tuple[int, str]:
        done = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-x", "-rfE", "--no-header",
             "--tb=no", "-p", "no:cacheprovider", *MORE, TESTS],
            capture_output=True, text=True, check=False,
        )
        first = re.search(r"^FAILED \S+::(\S+)", done.stdout, re.M)
        code = done.returncode
        if code == 1 and not first:
            code = 99
        return code, first[1] if first else done.stdout[-300:]

    def named_tests(expected: tuple[str, ...]) -> tuple[int, str]:
        """Run these tests alone, all of them. Each has to fail by its name."""
        done = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-rfE", "--no-header",
             "--tb=no", "-p", "no:cacheprovider",
             *(f"{TESTS}::{name}" for name in expected)],
            capture_output=True, text=True, check=False,
        )
        failed = re.findall(r"^FAILED \S+::(test_\w+)", done.stdout, re.M)
        code = done.returncode
        if code == 1 and set(failed) != set(expected):
            code = 98
        return code, " ".join(f"{name} x{failed.count(name)}" for name in expected)

    # A fault of the same size, planted within a second, would leave its
    # compiled file in place of the next one.
    os.environ["PYTHONDONTWRITEBYTECODE"] = "1"
    code, detail = tests()
    print(f"clean run: code {code}", flush=True)
    if code:
        sys.exit(f"the clean run doesn't pass: {detail}")
    missed = []
    try:
        for name, text in planted[options.part - 1 :: options.parts]:
            options.program.write_text(text)
            if EXPECTED:
                code, detail = named_tests(EXPECTED[name])
            else:
                code, detail = tests()
            state = {0: "MISSED", 1: "caught"}.get(code, f"ODD {code}")
            if state != "caught":
                missed.append(name)
            print(f"{state}: {name}: {detail if code else ''}", flush=True)
    finally:
        options.program.write_text(clean)
    code, detail = tests()
    print(f"clean run again: code {code} {detail if code else ''}")
    print(f"not caught: {len(missed)} {missed}")
    return 1 if missed or code else 0


if __name__ == "__main__":
    sys.exit(main())
