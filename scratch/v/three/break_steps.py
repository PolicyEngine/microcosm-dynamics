"""Break each step on purpose, one at a time in its own copy, and check that a test fails.

usage: break_steps.py SAVED_FILE SECONDS    start no break after SECONDS; call it again to carry on
       break_steps.py --only NAME           try that one break, and save nothing
       break_steps.py --list                count the breaks and their tests, and start nothing

One Python process. Each break is a forked child, one at a time, which loads its own changed copy of the
scripts. This parent never loads them. A child runs only the tests that break_tests.txt names for its
break, and a child that starts a program ends as an ERROR.

CAUGHT: a test failed. NOT CAUGHT: every test passed. TIMEOUT: killed after 60 seconds.
ERROR: the changed script doesn't load, a name in it is unknown, a test couldn't start, or the child broke down.
Exit code: 0 every break was caught, 1 something is wrong, 3 there is more to do, 4 too little disk.
"""
import ast
import collections
import contextlib
import hashlib
import json
import os
import pathlib
import resource
import shutil
import signal
import sys
import tempfile
import time
from typing import NamedTuple

HERE = pathlib.Path(__file__).resolve().parent
FLOOR = 40.0e9  # bytes free. This writes under 0.1 GB.
LIMIT, UNBROKEN = 60, 300  # seconds for a break, and for all the tests on the unbroken copy
STARTS = {"subprocess.Popen", "os.system", "os.exec", "os.posix_spawn", "os.spawn", "os.fork", "os.forkpty"}
real_usage = shutil.disk_usage  # kept, because time_full.py gives run_scan.py an invented reading
BREAKS = {
    "build_lists.py": [
        ("100 is left out", "or value(figure) == 100", "or False"),
        ("one-digit figures are left out", "elif number < 10", "elif number < 1"),
        ("nothing missing", "or not str(entry).strip()", ""),
        ("repeated cells", "or (table, *spot) in cells", ""),
        ("repeated ids", 'row["id"] in ids or', ""),
        ("whole numbers from 1", "or kinds is int and entry < 1", ""),
        ("whole numbers, not text", 'int if name.endswith("_number") else (str, int)', "(str, int)"),
        ("order from the numbers, not first appearance", 'spot = row["row_number"], row["column_number"]',
         'spot = [globals().setdefault("SEEN", {}).setdefault((str(path), table, way, row[way]), len(SEEN) + 1)'
         ' for way in ("row", "column")]'),
        ("a row number has one label", "!= label:", "!= label and way == 'column':"),
        ("a column number has one label", "!= label:", "!= label and way == 'row':"),
        ("one plain number", "PRINTED.fullmatch(", "PRINTED.match("),
        ("one sign", "[-+−]?[$£€]?", "[-+−]*[$£€]?"),
        ("no en dash", "[-+−]?[$£€]?", "[-+−–]?[$£€]?"),
        ("paired parentheses", r"(?(opening)\))", r"\)?"),
        ("no currency letters", "(?:[-+−]?", "(?:US)?(?:[-+−]?"),
        ("one currency mark", "[-+−]?[$£€]?", "[-+−]?[$£€]*"),
        ("thousands commas", "(?:,[0-9]{3})+", "(?:,[0-9]+)+"),
        ("one percent suffix", "(?:%|percent)?", "(?:%|percent)*"),
        ("at most 15 digits", "len(digits) > 15", "len(digits) > 20"),
        ("15 digits allowed", "len(digits) > 15", "len(digits) >= 15"),
        ("percents apart", "{'-percent' if f.percent else ''}", ""),
        ("the word percent", '["percent"] if f.percent else []', '["note"] if f.percent else []'),
        ("percent in the value", ' or PERCENT.search(row["value_text"])', ""),
        ("rows or columns", '"column") < average_step', '"column") > average_step'),
        ("a tenth of a step, up", "max(lowest, step // 10)", "max(lowest, 1)"),
        ("a tenth of a step, down", "min(highest, -step // 10)", "min(highest, -1)"),
        ("three steps, up", "min(highest, 3 * step)", "min(highest, 4 * step)"),
        ("three steps, down", "max(lowest, -3 * step)", "max(lowest, -2 * step)"),
        ("digit counts, going down", "lowest = max(", "lowest = min("),
        ("digit counts, going up", "highest = min(", "highest = max("),
        ("decimals apart", "f.row if by_row else f.column, f.decimals]", "f.row if by_row else f.column, 0]"),
        ("under five moves", "len(up) < 5", "len(up) < 4"),
        ("under five moves, not six", "len(up) < 5", "len(up) < 6"),
        ("the first digit stays", "low = max(first * unit,", "low = max(unit,"),
        ("the table's lowest", "math.ceil(ends[0] * 10 ** figure.decimals)", "0"),
        ("the table's highest", "math.floor(ends[1] * 10 ** figure.decimals)", "10 ** 99"),
        ("equal figures stay equal", "if key not in redrawn:", "if True:"),
        ("equal percent redraws", "if key not in redrawn:\n                    base = plain[key]",
         "base = plain[key]\n                key += (f.percent,)\n                if key not in redrawn:"),
        ("fewest decimals first", "lambda f: -f.decimals", "lambda f: f.decimals"),
        ("rescale the redraw", "10 ** f.decimals))", "10 ** base.decimals))"),
        ("one draw per table", "key = f.table, value(f)", "key = 1, value(f)"),
        ("never the real figure", "new + (new >= n)", "new"),
        ("the seed counts", 'f"{args.seed}/{number}"', 'f"{number}"'),
        ("each list differs", 'f"{args.seed}/{number}"', 'f"{args.seed}"'),
        ("long, without end zeros", '.rstrip("0")) >= 5', ") >= 5"),
        ("equal figures share a code", "codes.setdefault(value(f),", "codes.setdefault(f,"),
        ("the real list is the real one", '{REAL}.zip", figures)', '{REAL}.zip", new)'),
    ],
    "read_scan.py": [
        ("whole-line neighbors", "links[spot] = last.get(line)", "links[spot] = None"),
        ("along rows", 'along, ("row", table, row)', 'along, ("row", table, row, column)'),
        ("down columns", 'down, ("column", table, column)', 'down, ("column", table, column, row)'),
        ("one line on", "(line - 1, line - 2)", "(line - 2,)"),
        ("two lines on", "(line - 1, line - 2)", "(line - 1,)"),
        ("not three lines on", "(line - 1, line - 2)", "(line - 1, line - 2, line - 3)"),
        ("later on one line", "bisect.bisect_left(", "len(last[line][0]) + 0 * bisect.bisect_left("),
        ("same line counts", "if line in last and", "if False and"),
        ("exact or rounded", 'startswith("full precision")', 'startswith("")'),
        ("the thousand and fraction forms", '.startswith("full precision")', ' == "full precision"'),
        ("long matches are apart", "exact and entry.long:", "entry.long:"),
        ("three digits", "entry.digits >= 3", "entry.digits >= 2"),
        ("not four digits only", "entry.digits >= 3", "entry.digits >= 4"),
        ("rounded digits aren't in the spread", "elif exact and", "elif"),
        ("different figures", "codes[key].add(entry.code)", "codes[key].add(id(hit))"),
        ("a record's own sources", "for name in reports or every", "for name in every"),
        ("a record's own files", "sorted(numbers - skipped)", "sorted(scopes[ALL][0] - skipped)"),
        ("unsearched files have no score", "sorted(numbers - skipped)", "sorted(numbers)"),
        ("divide by 100", "100 * b - a * a", "99 * b - a * a"),
        ("a deviation of at least a half", "a * a, 2500", "a * a, 100"),
        ("keep the sign", "x * abs(x)", "x * x"),
        ("exact fractions", "Fraction(x * abs(x), d)", "x * abs(x) / d"),
        ("subtract exactly", "100 * s - a", "100 * (s - a // 100)"),
        ("save the exact cutoff", ",{limit},{shown:.8f}", ",{shown},{shown:.8f}"),
        ("show a negative cutoff", "math.copysign(math.sqrt(abs(limit)), limit)", "math.sqrt(abs(limit))"),
        ("lists 1-100 for the averages", "in range(1, 101)]", "in range(200, 300)]"),
        ("lists 101-299 for the cutoff", "in range(101, 300)]", "in range(1, 300)]"),
        ("the last list for the cutoff", "in range(101, 300)]", "in range(101, 299)]"),
        ("10th highest", "[9 if", "[8 if"),
        ("10th, not 11th", "[9 if", "[10 if"),
        ("2nd highest", "else 1]", "else 0]"),
        ("2nd, not 3rd", "else 1]", "else 2]"),
        ("the highest of three", "return max(Fraction(", "return min(Fraction("),
        ("the highest of any file", "highest = [max(", "highest = [min("),
        ("above, not at", "> limits[scope]", ">= limits[scope]"),
        ("always-finding", "over = real[key][0] or", "over ="),
        ("a file's own finding", "for s in (ALL, scope)", "for s in (scope,)"),
        ("not searched before chance", "(FINDING, UNSEARCHED, CHANCE)", "(FINDING, CHANCE, UNSEARCHED)"),
        ("a finding first", "(FINDING, UNSEARCHED, CHANCE)", "(UNSEARCHED, FINDING, CHANCE)"),
        ("Fleet ops' words", "WORDS if verdict == CHANCE else", '"" if verdict == CHANCE else'),
        ("nothing changed since", "or sha256(path) != digest", ""),
        ("settings", 'return "it ran with other settings"', "pass"),
        ("sources read", 'return "a source can\'t be read"', "pass"),
        ("numbers_searched", 'return "numbers_searched differs from the builder\'s count"', "pass"),
        ("held files", 'return "a file to scan changed"', "pass"),
        ("target places", '(t["list_line"], t["sha256"]) for t in report["targets"]) != sorted(\n'
         '            (number, digest) for number, (_, digest) in files.items()',
         't["sha256"] for t in report["targets"]) != sorted(digest for _, digest in files.values()'),
        ("source hashes", 'return "a list source changed"', "pass"),
        ("listed hit count", 'counts["listed"] != len(hits)', "False"),
        ("no counted-only hits", 'counts["counted_only"] != 0', "False"),
        ("per-target totals", "by_target != [(n, totals[n], 0)", "False and by_target != [(n, totals[n], 0)"),
        ("no counted-only target hits", 't["listed"], t["counted_only"]', 't["listed"], 0'),
        ("no hits on unreadable targets", "totals.keys() - readable or ", ""),
        ("reader checks the report", "problem(report, index, files, sources) or ", ""),
        ("reader checks saved sources", 'json.loads((run / "real-sources.json").read_text())',
         '[s["sha256"] for s in report["sources"]]'),
        ("share includes list one", "for n in range(1, REAL))", "for n in range(2, REAL))"),
        ("all lists complete", "if any(scores[n].keys() != scores[1].keys() for n in scores)", "if False"),
        ("cutoffs follow", "if not digest == sha256", "if False and digest == sha256"),
        ("the real scores follow", " or score(report, index, scopes) != scores[REAL]", ""),
        ("the lists stay closed", 'if kind != "list":', "if True:"),
        ("reader checks held files", 'if kind != "list":', 'if kind not in ("list", "file"):'),
        ("reader checks sources", 'if kind != "list":', 'if kind not in ("list", "source"):'),
        ("finished files exactly", "if saved.keys() != SAVED:", "if False:"),
        ("inventory paths", "hashes.keys() != expected", "False"),
        ("no duplicate hashes", "len(used) != len(expected)", "False"),
        ("complete hashes", 'not re.fullmatch("[0-9a-f]{64}", d or "")', "False"),
        ("hashes agree with pairs", 'hashes[r["kind"], r["path"]] != r["sha256"]', "False"),
        ("no work folder left", 'if (run / "work").exists():', "if False:"),
        ("no index, no reading", 'or "real-index.csv" not in saved', ""),
        ("two readers agree", '.read_text(encoding="utf-8") == out.getvalue()', ".exists()"),
        ("one folder only", "if len(argv) != 1:", "if not argv:"),
    ],
    "run_scan.py": [
        ("a finished run only", '(run / "finished.json").write_text(marker)', "pass"),
        ("ignore stray files", "name: sha256(run / name) for name in sorted(read_scan.SAVED)",
         "p.name: sha256(p) for p in sorted(run.iterdir())"),
        ("hashes first", "        for kind, path, digest in used:\n", "        for kind, path, digest in ():\n"),
        ("hashes again at the end", "in used:  # nothing", "in ():  # nothing"),
        ("lists checked at the end", "in used:  # nothing",
         'in (row for row in used if row[0] != "list"):  # nothing'),
        ("cutoffs before the real list", '            (run / "cutoffs.sha256").write_text(f"{digest}  cutoffs.csv\\n")\n'
         '            print(f"Cutoffs fixed before the real list: {digest}", flush=True)\n'
         "        facts, scores[number], raw = scan_list(lists, number, work, files, scopes)\n",
         "        facts, scores[number], raw = scan_list(lists, number, work, files, scopes)\n"
         '        if number == REAL:\n            (run / "cutoffs.sha256").write_text(f"{digest}  cutoffs.csv\\n")\n'),
        ("the real list last", "{number:03}.zip", "{REAL + 1 - number:03}.zip"),
        ("45 GB free", ".free < FREE", ".free < 0"),
        ("45 GB, not 40", "FREE = 45.0e9", "FREE = 40.0e9"),
        ("300 lists", "if [number for number, _ in made] !=", "if False and made !="),
        ("a new run folder", "        run.mkdir()", "        run.mkdir(exist_ok=True)"),
        ("a bad scan stops", "if why := read_scan.problem(report, index, files, sources):", "if False:"),
        ("zip source hashes", "index, files, sources):", 'index, files, [s["sha256"] for s in report["sources"]]):'),
        ("keep the real source hashes", "write_text(json.dumps(sources))", 'write_text("[]")'),
        ("own real paths", "path != os.path.realpath(path)", "False"),
        ("names as stored", " or (os.path.exists(path) and spelling_differs(path))", ""),
        ("non-UTF-8 held files", ', errors="replace"', ""),
        ("space before underscores", r"(?:,|[^\S\r\n\t ])\d+_+", r"(?!)\d+_+"),
        ("comma before underscores", r"(?:,|[^\S\r\n\t ])", r"[^\S\r\n\t ]"),
        ("dotted then decimal", r"\.\d+\.\d+,", r"(?!)"),
        ("dotted then grouped", r"\d*[.,]\d", r"\d*\.\d"),
        ("grouped decimal footnote", r"[,_\u00a0", r"(?!) [,_\u00a0"),
        ("other currency spaces", r"\u1680\u2000-\u2006", r"\u1680"),
        ("formatted units", "(?:-{MARKS}++|[‐‑–−]{MARKS}*+)", "(?!)"),
        ("digit before a hyphen", r"\d{MARKS}", "{MARKS}"),
        ("hyphens and formatting", r'rf"\d{MARKS}*+(?:-{MARKS}++|[‐‑–−]{MARKS}*+)"',
         r'r"\d(?:[\s*_~$\x60(){}\[\]\\]|<[^<>]*>)*[-‐‑–−](?:[\s*_~$\x60(){}\\]|<[^<>]*>)+"'),
        ("minus sign before a unit", "[‐‑–−]", "[‐‑–]"),
        ("unit words", "thousand|million", "million"),
        ("Unicode spaces", r"\u205f\u3000", r"\u205f"),
        ("grouping spaces", r"[,_\u00a0", "[,_"),
        ("currency signs", "[$£€¥] *{OTHER_SPACE}", "[$£€] *{OTHER_SPACE}"),
        ("formatting marks", r"*_~$\x60", r"*_$\x60"),
        ("bare backslash", r"[abfnrtv,;: ])?", r"[abfnrtv,;: ])"),
        ("backslash letters", "[abfnrtv,;: ]", "[abfnrt,;: ]"),
        ("backslash punctuation", "[abfnrtv,;: ]", "[abfnrtv,: ]"),
        ("backslash u", "u[0-9a-f]{4}|", ""),
        ("backslash x", "x[0-9a-f]{2}|", ""),
        ("all targets checked", "in files.values():", "in list(files.values())[:1]:"),
        ("folder ceiling", "> 200_000_000", ">= 200_000_000"),
        ("count work files", 'run.rglob("*")', 'run.glob("*")'),
        ("include completion bytes", " + extra > 200_000_000", " > 200_000_000"),
        ("size with marker", "    check_size(run, len(marker.encode()))\n", ""),
        ("size after each list", "        check_size(run)\n        if number", "        if number"),
        ("size in timing mode", "            check_size(run)\n", ""),
        ("exit code 2 stops", "if code not in (0, 1):", "if False:"),
        ("the same files each time", "if scores[number].keys() != scores[1].keys():", "if False:"),
        ("no lists left behind", "shutil.rmtree(folder, ignore_errors=True)", "pass"),
        ("nor after an error", "    finally:\n        try:\n            remove()",
         "    except ZeroDivisionError:\n        pass\n    else:\n        try:\n            remove()"),
        ("the work folder is really gone", "if folder.exists():", "if False:"),
        ("Ctrl-C", "in (signal.SIGINT, signal.SIGTERM,", "in (signal.SIGTERM,"),
        ("an ordinary kill", "signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}", "signal.SIGINT, signal.SIGHUP)}"),
        ("a closed window", "signal.SIGTERM, signal.SIGHUP)}", "signal.SIGTERM)} | {signal.SIGHUP: signal.SIG_IGN}"),
        ("the old handlers come back", "signal.signal(each, old)", "pass"),
        ("a stopped scan closes its pipe", "        finally:  # until",
         "        except ZeroDivisionError:\n            pass\n        if True:  # until"),
        ("a stop while the reader starts", "        try:  # a stop while the reader starts must close the pipe too\n            reader.start()\n",
         "        reader.start()\n        try:\n"),
        ("a stop before the reader begins", "if reader.is_alive():", "if True:"),
        ("time-one keeps nothing", "run if args.time_one else work", "work"),
        ("the same builder", 'if builder != sha256(HERE / "build_lists.py"):', "if False:"),
        ("the reader's index", '(run / "real-index.csv").write_text(real_index, encoding="utf-8")', "pass"),
        ("a source names a listed report", "report not in reports if", "False if"),
        ("a file names no report", "else report)):", "else False)):"),
        ("a hash is a hash", 'not re.fullmatch("[0-9a-f]{64}", digest)', "False"),
        ("absolute paths", "or not os.path.isabs(path)", ""),
        ("a file and a source", '!= {"file", "source"}:', "== 0:"),
        ("a record's own name", "in seen | {ALL}", "in {ALL}"),
    ],
}


class Job(NamedTuple):
    script: str
    name: str
    old: str
    new: str
    tests: list


def plan():
    """The unbroken copy and every break, each with its tests; and all that is wrong with the two lists."""
    tree = ast.parse((HERE / "test_three.py").read_text(encoding="utf-8"))
    found = {node.name for node in tree.body if isinstance(node, ast.FunctionDef)}
    named, jobs, wrong = {}, [], []
    for line in (HERE / "break_tests.txt").read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.startswith("#"):
            script, name, tests = (part.strip() for part in line.split("|"))
            wrong += [f"twice in break_tests.txt: {name}"] if (script, name) in named else []
            named[script, name] = tests.split()
    for script, entries in BREAKS.items():
        text = (HERE / script).read_text(encoding="utf-8")
        for name, old, new in entries:
            tests = named.pop((script, name), [])
            wrong += [] if tests else [f"no test: {name}"]
            wrong += [f"no such test, or it starts programs: {test} ({name})" for test in tests
                      if test not in found or test.startswith("test_real_process")]
            if text.count(old) != 1 or old == new:
                wrong.append(f"its text is in {script} {text.count(old)} times: {name}")
            else:
                try:
                    ast.parse(text.replace(old, new))
                except SyntaxError:
                    wrong.append(f"the changed script isn't Python: {name}")
            jobs.append(Job(script, name, old, new, tests))
    wrong += [f"in break_tests.txt, but not a break: {name}" for _, name in named]
    wrong += [f"two breaks have this name: {name}" for name, count in
              collections.Counter(job.name for job in jobs).items() if count > 1]
    every = [node.name for node in tree.body if any(getattr(node, "name", None) in job.tests for job in jobs)]
    return [Job("read_scan.py", "nothing broken", "import bisect\n", "import bisect\n", every), *jobs], wrong


def show(jobs, wrong):
    breaks, tests = jobs[1:], (HERE / "test_three.py").read_text(encoding="utf-8")
    lists = {test for test in jobs[0].tests
             if {"done", "copy", "ready"} & set(tests.partition(f"def {test}(")[2].partition(")")[0].split(", "))}
    count = collections.Counter(job.script for job in breaks)
    print(f"{len(breaks)} breaks:", ", ".join(f"{number} in {script}" for script, number in count.items()))
    print(f"{len(jobs)} forked children, one at a time: one for each break, and first one with nothing broken")
    print("Python programs started: 1, this one")
    print(f"{len(jobs[0].tests)} different tests are named, {sum(len(job.tests) for job in breaks)} in all")
    print(f"{sum(bool(lists & set(job.tests)) for job in breaks)} breaks need a whole run of 300 lists before their tests")
    print("Breaks with no test:", ", ".join(job.name for job in breaks if not job.tests) or "none")
    print("Wrong:", "; ".join(wrong) or "nothing")


def room():
    if real_usage(HERE).free < FLOOR:
        print("Less than 40 GB is free. Call it again when there is more.", flush=True)
        sys.exit(4)


def version(*more):
    """A saved result counts only for the very same files."""
    names = "build_lists.py", "read_scan.py", "run_scan.py", "stand_in.py", *more
    files = HERE.parent / "tool" / "scan_values.py", *(HERE / name for name in names)
    return hashlib.sha256(b"".join(path.read_bytes() for path in files)).hexdigest()


def load(path, key):
    """The lines saved for this version. A line cut short is skipped."""
    found = []
    for line in path.read_text().splitlines() if path.exists() else []:
        with contextlib.suppress(ValueError):
            found.append(json.loads(line))
    return [entry for entry in found if entry["key"] == key]


def save(path, **entry):
    with open(path, "a") as file:
        file.write(f"\n{json.dumps(entry)}\n")


class Watch:
    """A pytest plugin that notes the tests that failed, and the files and tests that couldn't start."""

    def __init__(self):
        self.failed, self.unloaded = [], []

    def pytest_collectreport(self, report):
        if report.failed:
            self.unloaded.append(str(report.longrepr).strip().splitlines()[-1])

    def pytest_runtest_logreport(self, report):
        if report.failed:
            crash = getattr(report.longrepr, "reprcrash", None)
            why = (crash.message if crash else str(report.longrepr)).strip().splitlines() or [""]
            name = report.nodeid.partition("::")[2]
            if report.when == "call":
                self.failed.append((name, why[0][:120]))
            else:  # what it needs broke, so the test itself noticed nothing
                self.unloaded.append(f"the {report.when} of {name} broke: {why[0][:120]}")


def judge(code, failed, unloaded):
    """What pytest's exit code, the failed tests and all that couldn't start say about a break."""
    if unloaded or code not in (0, 1) or bool(code) != bool(failed):
        return "ERROR", f"pytest ended with {code}: {'; '.join(unloaded)}"
    if not failed:
        return "NOT CAUGHT", "every test passed"
    name, why = failed[0]
    return "ERROR" if why.startswith(("NameError", "UnboundLocalError")) else "CAUGHT", f"by {name}: {why}"


def run_tests(job, work):
    """In the child: a copy of the scripts with one change, and that break's tests on it."""
    import pytest
    (work / "tool").mkdir()
    (work / "three").mkdir()
    shutil.copy(HERE.parent / "tool" / "scan_values.py", work / "tool")
    for path in *HERE.glob("*.py"), HERE / "pytest.ini":
        shutil.copy(path, work / "three")
    text = (HERE / job.script).read_text(encoding="utf-8")
    (work / "three" / job.script).write_text(text.replace(job.old, job.new), encoding="utf-8")
    watch = Watch()
    code = pytest.main(["-q", "-x", "--tb=short", f"--basetemp={work / 'tmp'}",
                        *(f"three/test_three.py::{test}" for test in job.tests)], plugins=[watch])
    said = judge(int(code), watch.failed, watch.unloaded)
    for name in "build_lists", "read_scan", "run_scan", "break_steps", "stand_in", "time_full":
        if said[0] != "ERROR" and not os.path.samefile(sys.modules[name].__file__, work / "three" / f"{name}.py"):
            return "ERROR", f"the tests loaded another {name}.py"
    return said


def child(job, work, limit):
    """The forked child. It never returns."""
    try:
        signal.signal(signal.SIGTERM, signal.SIG_DFL)
        resource.setrlimit(resource.RLIMIT_CPU, (limit + 5, limit + 5))  # it ends even if the parent is gone
        log = os.open(work / "log", os.O_WRONLY | os.O_CREAT, 0o600)
        os.dup2(log, 1)
        os.dup2(log, 2)
        os.chdir(work)
        tempfile.tempdir = str(work)
        sys.path[:] = [entry for entry in sys.path if pathlib.Path(entry).resolve() != HERE]
        sys.addaudithook(lambda event, _: os._exit(99) if event in STARTS else None)
        said = run_tests(job, work)
    except BaseException as error:
        said = "ERROR", f"{type(error).__name__}: {error}"
    try:
        (work / "said").write_text(json.dumps(said))
    finally:
        os._exit(0)


def attempt(job, limit):
    """Try one job in a child: (kind, details, seconds)."""
    work = pathlib.Path(tempfile.mkdtemp(prefix="three-break-")).resolve()
    waited, last, pid = 0.0, time.monotonic(), os.fork()
    if not pid:
        child(job, work, limit)
    try:
        while not (ended := os.waitpid(pid, os.WNOHANG))[0]:
            time.sleep(0.02)
            now = time.monotonic()
            waited, last = waited + min(now - last, 1), now  # not the time the whole Mac stood still
            if waited > limit:
                return "TIMEOUT", f"killed after {limit} seconds", round(waited, 1)
        pid = 0
        if code := os.waitstatus_to_exitcode(ended[1]):
            said = "it tried to start a program" if code == 99 else f"the child ended with {code}"
            return "ERROR", said, round(waited, 1)
        return *json.loads((work / "said").read_text()), round(waited, 1)
    finally:
        if pid:
            os.kill(pid, signal.SIGKILL)
            os.waitpid(pid, 0)
        shutil.rmtree(work, ignore_errors=True)


def main():
    args, begin, (jobs, wrong) = sys.argv[1:], time.monotonic(), plan()
    if args == ["--list"]:
        show(jobs, wrong)
        sys.exit(bool(wrong))
    if len(args) != 2 or args[0] != "--only" and not (args[1].isdecimal() and int(args[1])):
        sys.exit("usage: break_steps.py SAVED_FILE SECONDS, or --only NAME, or --list")
    if wrong:
        sys.exit("\n".join(wrong))
    os.environ |= {"PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1", "PYTEST_ADDOPTS": ""}
    sys.dont_write_bytecode = True
    import pytest  # noqa: F401  once, for every child
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(3))
    if args[0] == "--only":
        room()
        chosen = [job for job in jobs if job.name == args[1]] or sys.exit("No break has that name.")
        kind, said, seconds = attempt(chosen[0], LIMIT)
        print(f"{kind} {seconds}s {chosen[0].script}: {chosen[0].name}: {said}")
        sys.exit(kind != "CAUGHT")
    saved = pathlib.Path(args[0]).resolve()
    key = version("test_three.py", "time_full.py", "break_steps.py", "break_tests.txt", "pytest.ini")
    done = {entry["step"]: entry for entry in load(saved, key)}
    print(f"{len(done)} of {len(jobs)} were done before this call", flush=True)
    for step, job in enumerate(jobs):
        if step in done:
            continue
        if time.monotonic() - begin > int(args[1]):
            print("There is more to do. Call it again.")
            sys.exit(3)
        room()
        kind, said, seconds = attempt(job, LIMIT if step else UNBROKEN)
        if not step and kind != "NOT CAUGHT":
            sys.exit(f"The unbroken copy fails its own tests, so the breaks would show nothing. {kind} {said}")
        done[step] = {"step": step, "name": job.name, "kind": kind, "said": said, "seconds": seconds}
        save(saved, key=key, **done[step])
        print(f"{step:3} {kind:10} {seconds:5.1f}s {job.script}: {job.name}: {said}", flush=True)
    missed = [f"{jobs[step].name} ({done[step]['kind']})" for step in range(1, len(jobs))
              if done[step]["kind"] != "CAUGHT"]
    print(f"{len(jobs) - 1} breaks, {len(missed)} not caught {missed}. The unbroken copy passes. "
          f"{sum(entry['seconds'] for entry in done.values()):.0f} seconds in all.")
    sys.exit(bool(missed))


if __name__ == "__main__":
    main()
