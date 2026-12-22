"""Write verdicts or compare them to the first reading, without opening the lists (rule.md, part 3).

usage: python3.14 read_scan.py RUN_FOLDER
"""
import bisect
import collections
import csv
import gzip
import hashlib
import io
import json
import math
import pathlib
import re
import sys
from fractions import Fraction

ALL, REAL = "all files", 300  # the scope of a file's own verdict; the real list's number
FINDING, CHANCE, UNSEARCHED = "finding", "no more than chance", "not searched"
WORDS = ("One or two copied short figures can't be seen. It clears a record only for the sources "
         "scanned, and only together with that record's own history of who read what.")
Entry = collections.namedtuple("Entry", "report spot digits long code")
HERE = pathlib.Path(__file__).resolve().parent
SCAN = HERE.parent / "tool" / "scan_values.py"
SCRIPTS = SCAN, HERE / "build_lists.py", HERE / "run_scan.py", HERE / "read_scan.py"
SAVED = {"pairs.csv", "hashes.csv", "runs.csv", "scores.csv", "cutoffs.csv", "cutoffs.sha256",
         "real-index.csv", "real-sources.json", "real-report.json.gz"}


def sha256(path):
    with open(path, "rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def check(path, digest, why="its hash changed"):
    if not pathlib.Path(path).is_file() or sha256(path) != digest:
        sys.exit(f"Missing, or {why}: {path}")


def read_index(text):
    """From a list's index.csv: its .txt names in scan order, and {(name's place, line): Entry}."""
    rows = list(csv.DictReader(io.StringIO(text)))
    names = sorted({row["file"] for row in rows})
    return names, {(names.index(r["file"]) + 1, int(r["line"])): Entry(
        r["report"], (int(r["table"]), int(r["row"]), int(r["column"])), int(r["digits"]),
        r["long"] == "1", r["code"]) for r in rows}


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as file:
        return list(csv.DictReader(file))


def read_pairs(run):
    """{file number: (path, sha256)} and {scope: (its file numbers, its reports)}."""
    files, scopes = {}, {ALL: (set(), set())}
    for row in read_csv(run / "pairs.csv"):
        numbers, reports = scopes.setdefault(row["record"], (set(), set()))
        if row["kind"] == "source":
            reports.add(row["report"])
        else:
            files[int(row["file"])] = row["path"], row["sha256"]
            numbers.add(int(row["file"]))
    scopes[ALL][0].update(files)  # its reports stay empty, which means every report
    return files, scopes


def problem(report, index, files, sources):
    """Why this scan can't be used, or None."""
    if report["settings"] != {"min_digits": 2, "list_all": True}:
        return "it ran with other settings"
    if any(f["list"] == "sources" for f in report["no_numbers"] + report["unreadable"]):
        return "a source can't be read"
    wanted = collections.Counter(place for place, _ in index)
    if {s["list_line"]: s["numbers_searched"] for s in report["sources"]} != wanted:
        return "numbers_searched differs from the builder's count"
    if sorted((s["list_line"], s["sha256"]) for s in report["sources"]) != list(enumerate(sources, 1)):
        return "a list source changed"
    if sorted((t["list_line"], t["sha256"]) for t in report["targets"]) != sorted(
            (number, digest) for number, (_, digest) in files.items()):
        return "a file to scan changed"
    counts, hits = report["counts"], report["hits"]
    if counts["listed"] != len(hits) or counts["counted_only"] != 0:
        return "the hit count disagrees with the hits"
    totals = collections.Counter(h["target_list_line"] for h in hits)
    readable = files.keys() - {f["list_line"] for f in report["unreadable"]}
    by_target = sorted((t["list_line"], t["listed"], t["counted_only"]) for t in counts["by_target"])
    if totals.keys() - readable or by_target != [(n, totals[n], 0) for n in sorted(readable)]:
        return "the target counts disagree with the hits"
    return None


def neighbors(spots):
    """Each figure's neighbor before it: {spot: spot} along rows, and down columns."""
    along, down, last = {}, {}, {}
    for spot in sorted(spots):
        table, row, column = spot
        for links, line in (along, ("row", table, row)), (down, ("column", table, column)):
            links[spot] = last.get(line)
            last[line] = spot
    return along, down


def longest(places, before):
    """The longest chain of neighbors. `places` has each figure's matches, (line, column)."""
    best, ends = 0, {}
    for spot in sorted(places):
        last, here = ends.get(before[spot], {}), {}
        for line, column in sorted(places[spot]):
            length = 1 + max(last[up][1][-1] if up in last else 0 for up in (line - 1, line - 2))
            if line in last and (at := bisect.bisect_left(last[line][0], column)):
                length = max(length, 1 + last[line][1][at - 1])  # on one line, it comes later
            columns, tops = here.setdefault(line, ([], []))
            columns.append(column)
            tops.append(max(length, tops[-1] if tops else 0))  # the best chain up to here
            best = max(best, length)
        ends[spot] = here
    return best


def score(report, index, scopes):
    """{(scope, file number): (always, spread, exact run, any run)} for each searched file."""
    always, codes = collections.Counter(), collections.defaultdict(set)
    runs = collections.Counter(), collections.Counter()
    places = [collections.defaultdict(lambda: collections.defaultdict(list)) for _ in runs]
    for hit in report["hits"]:
        entry = index[hit["source_list_line"], hit["source_line"]]
        key, at = (hit["target_list_line"], entry.report), (hit["target_line"], hit["target_column"])
        if exact := hit["kind"].startswith("full precision"):
            places[0][*key, entry.spot[0]][entry.spot].append(at)
        places[1][*key, entry.spot[0]][entry.spot].append(at)
        if exact and entry.long:
            always[key] += 1
        elif exact and entry.digits >= 3:  # with five or more, zeros at the end made it short
            codes[key].add(entry.code)
    before = neighbors(entry.spot for entry in index.values())
    for run, found in zip(runs, places):
        for (number, name, _), spots in found.items():
            chain = max(longest(spots, links) for links in before)
            run[number, name] = max(run[number, name], chain)
    every = {entry.report for entry in index.values()}
    skipped = {f["list_line"] for f in report["no_numbers"] + report["unreadable"]}
    scores = {}
    for scope, (numbers, reports) in scopes.items():
        for number in sorted(numbers - skipped):
            keys = [(number, name) for name in reports or every]
            scores[scope, number] = (
                sum(always[key] for key in keys), len(set().union(*(codes[key] for key in keys))),
                *(max(run[key] for key in keys) for run in runs))
    return scores


def normal(rows):
    """For each score, 100 times the average and the square of 100 times the deviation."""
    sums = [(sum(s), sum(x * x for x in s)) for s in zip(*rows, strict=True)]
    return [a for a, _ in sums], [max(100 * b - a * a, 2500) for a, b in sums]


def result(three, sums, squares):
    """Signed squares have the same order as the results, including below zero."""
    gaps = (100 * s - a for s, a in zip(three, sums, strict=True))
    return max(Fraction(x * abs(x), d) for x, d in zip(gaps, squares, strict=True))


def cutoffs(scores):
    """{(scope, file): (sums, squares)} and {scope: signed square of cutoff}, from lists 1-299."""
    usual = {key: normal([scores[n][key][1:] for n in range(1, 101)]) for key in scores[1]}
    limits = {}
    for scope in {scope for scope, _ in usual}:
        highest = [max(result(scores[n][key][1:], *usual[key]) for key in usual if key[0] == scope)
                   for n in range(101, 300)]
        limits[scope] = sorted(highest, reverse=True)[9 if scope == ALL else 1]
    return usual, limits


def cutoffs_text(usual, limits):
    lines = ["scope,file,sums,squares,signed_square,cutoff"]
    for (scope, number), (sums, squares) in usual.items():
        limit = limits[scope]
        shown = math.copysign(math.sqrt(abs(limit)), limit)
        lines.append(f'"{scope}",{number},"{sums}","{squares}",{limit},{shown:.8f}')
    return "\n".join([*lines, ""])


def verdicts(real, usual, limits, scopes):
    """{(scope, file number, or None for the whole record): verdict}"""
    found = {}
    for scope, (numbers, _) in scopes.items():
        for key in ((scope, number) for number in sorted(numbers)):
            found[key] = UNSEARCHED
            if key in usual:
                over = real[key][0] or result(real[key][1:], *usual[key]) > limits[scope]
                found[key] = FINDING if over else CHANCE
    for scope in list(scopes)[1:]:  # a file's own finding counts against its record too
        each = {found[s, number] for number in scopes[scope][0] for s in (ALL, scope)}
        found[scope, None] = next(v for v in (FINDING, UNSEARCHED, CHANCE) if v in each)
    return found


def check_run(run):
    """Stop unless the run finished and nothing it used or wrote has changed."""
    if (run / "work").exists():
        sys.exit("This run still has its work folder, which can hold real figures. "
                 "Delete the folder by hand, and run again with the same lists.")
    try:
        saved = json.loads((run / "finished.json").read_text())
    except (OSError, ValueError):
        sys.exit("This run didn't finish. Run it again with the same lists.")
    if not isinstance(saved, dict) or "real-index.csv" not in saved:
        sys.exit("This run has no index for the real list.")
    if saved.keys() != SAVED:
        sys.exit("Wrong files in finished.json.")
    for name, digest in saved.items():
        check(run / name, digest, "changed since the run")
    pairs, used = read_csv(run / "pairs.csv"), read_csv(run / "hashes.csv")
    hashes = {(r["kind"], r["path"]): r["sha256"] for r in used}
    lists = ["manifest.csv", "build.json", *(f"{n:03}.zip" for n in range(1, REAL + 1))]
    expected = {("script", str(p)) for p in SCRIPTS} | {("list", name) for name in lists}
    expected.update((r["kind"], r["path"]) for r in pairs)
    if (hashes.keys() != expected or len(used) != len(expected)
            or any(not re.fullmatch("[0-9a-f]{64}", d or "") for d in hashes.values())
            or any(hashes[r["kind"], r["path"]] != r["sha256"] for r in pairs)):
        sys.exit("Wrong files or hashes in hashes.csv.")
    for (kind, path), digest in hashes.items():
        if kind != "list":
            check(path, digest, "changed since the run")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        sys.exit("usage: read_scan.py RUN_FOLDER")
    run = pathlib.Path(argv[0])
    check_run(run)
    files, scopes = read_pairs(run)
    scores = {number: {} for number in range(1, REAL + 1)}
    for r in read_csv(run / "scores.csv"):
        four = tuple(int(r[k]) for k in ("always", "spread", "exact", "any"))
        scores[int(r["list"])][r["scope"], int(r["file"])] = four
    if any(scores[n].keys() != scores[1].keys() for n in scores):
        sys.exit("scores.csv doesn't have the same files for all 300 lists.")
    usual, limits = cutoffs(scores)
    text = cutoffs_text(usual, limits)
    digest = hashlib.sha256(text.encode()).hexdigest()
    if not digest == sha256(run / "cutoffs.csv") == (run / "cutoffs.sha256").read_text().split()[0]:
        sys.exit("cutoffs.csv doesn't follow from the made-up lists' scores.")
    _, index = read_index((run / "real-index.csv").read_text(encoding="utf-8"))
    report = json.loads(gzip.decompress((run / "real-report.json.gz").read_bytes()))
    sources = json.loads((run / "real-sources.json").read_text())
    if problem(report, index, files, sources) or score(report, index, scopes) != scores[REAL]:
        sys.exit("The real report can't be used, or scores.csv doesn't follow from it.")
    out = io.StringIO()
    rows = csv.writer(out, lineterminator="\n")
    rows.writerow(["scope", "file", "verdict", "note"])
    for (scope, number), verdict in verdicts(scores[REAL], usual, limits, scopes).items():
        name = files[number][0] if number else "the whole record"
        rows.writerow([scope, name, verdict, WORDS if verdict == CHANCE else ""])
    share = sum(any(four[0] for four in scores[n].values()) for n in range(1, REAL))
    rows.writerow(["made-up lists", "", "", f"{share} of 299 had an always-finding match"])
    if not (run / "verdicts.csv").exists():
        (run / "verdicts.csv").write_text(out.getvalue(), encoding="utf-8")
        print("First reader: wrote verdicts.csv.")
    elif (run / "verdicts.csv").read_text(encoding="utf-8") == out.getvalue():
        print("Second reader: the verdicts match verdicts.csv.")
    else:
        sys.exit("The two readers' verdicts differ. Use neither.")
    print(out.getvalue(), end="")


if __name__ == "__main__":
    main()
