"""Scan 299 made-up lists, fix the cutoffs, then scan the real list (rule.md, part 3).

usage: python3.14 run_scan.py LISTS_FOLDER NEW_RUN_FOLDER RECORD.csv... [--time-one]
"""
import argparse
import contextlib
import csv
import datetime
import gzip
import hashlib
import json
import os
import pathlib
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import zipfile

import read_scan
from read_scan import ALL, HERE, REAL, SCAN, SCRIPTS, read_csv, sha256

FREE = 45.0e9  # bytes free at the start (Fleet ops' term 4)
OTHER_SPACE = r"[\u1680\u2000-\u2006\u2008\u200a\u205f\u3000]"
MARKS = (r"(?:[\s*_~$\x60(){}\[\]]|\\(?:u[0-9a-f]{4}|x[0-9a-f]{2}|[abfnrtv,;: ])?"
         r"|&[#\w]+;|<[^<>]*>)")
FORMS = {
    "space or comma before an underscore group": r"(?:,|[^\S\r\n\t ])\d+_+\d",
    "dotted number then a decimal or grouped whole number": r"\.\d+\.\d+,\s*\d*[.,]\d",
    "grouped decimal with a footnote": r"[,_\u00a0\u2007\u2009\u202f]\d+\.\d+\.\d",
    "currency next to a Unicode space": rf"[$£€¥] *{OTHER_SPACE}|{OTHER_SPACE} *[$£€¥]",
    "formatting after a hyphen": rf"\d{MARKS}*+(?:-{MARKS}++|[‐‑–−]{MARKS}*+)"
                                 r"(?:thousand|million|billion|trillion|[mbt]n|per[\s_-]*cent|pct|%)",
}


def write_rows(path, rows, mode="x"):
    with open(path, mode, newline="", encoding="utf-8") as file:
        csv.writer(file, lineterminator="\n").writerows(rows)


def spelling_differs(path):
    """Compare each name with the entry in its parent folder."""
    path = pathlib.Path(path)
    return any(part.name not in os.listdir(part.parent)
               for part in (path, *path.parents) if part.name)


def read_tables(tables, reports):
    """Rows for pairs.csv from one table per record; stop on anything missing."""
    rows, seen = [], set()
    for table in map(pathlib.Path, tables):
        if table.stem.casefold() in seen | {ALL} or not re.fullmatch(r"[\w -]+", table.stem):
            sys.exit(f"Each table needs a plain name of its own: {table.name}")
        seen.add(table.stem.casefold())
        for at, row in enumerate(read_csv(table), 2):
            kind, path, digest = (row.get(name) or "" for name in ("kind", "path", "sha256"))
            report = row.get("report") or ""
            if (kind not in ("file", "source") or not re.fullmatch("[0-9a-f]{64}", digest)
                    or not os.path.isabs(path) or not path.isprintable() or path != path.strip()
                    or (report not in reports if kind == "source" else report)):
                sys.exit(f"{table.name} line {at} needs kind, path, sha256 and, for a source, "
                         f"a report that the lists have. Path: {path}")
            if path != os.path.realpath(path) or (os.path.exists(path) and spelling_differs(path)):
                sys.exit(f"Use the file's own real path: {path}")
            rows.append([table.stem, kind, report, path, digest])
        if {row[1] for row in rows if row[0] == table.stem} != {"file", "source"}:
            sys.exit(f"{table.name} needs at least one file and one source.")
    names = sorted({row[3] for row in rows if row[1] == "file"})
    return [[r, k, names.index(p) + 1 if k == "file" else "", s, p, d] for r, k, s, p, d in rows]


def check_size(run, extra=0):
    if sum(p.stat().st_size for p in run.rglob("*") if p.is_file()) + extra > 200_000_000:
        sys.exit("The run folder exceeds 0.2 GB.")


@contextlib.contextmanager
def cleared(folder):
    """However the block ends, `folder` goes: at its end, on an error, Ctrl-C, kill or hang-up."""
    def remove():
        shutil.rmtree(folder, ignore_errors=True)
        if folder.exists():
            sys.exit(f"Not finished. Delete this folder by hand, it can hold real figures: {folder}")

    def stop(number, _):
        for each in before:
            signal.signal(each, signal.SIG_IGN)  # a second signal can't cut this short
        remove()
        sys.exit(f"Stopped by {signal.Signals(number).name}. Run it again with the same lists.")

    before = {each: signal.getsignal(each) for each in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP)}
    if before[signal.SIGHUP] == signal.SIG_IGN:  # under nohup, closing the window doesn't stop it
        del before[signal.SIGHUP]
    try:
        for each in before:
            signal.signal(each, stop)
        yield
    finally:
        try:
            remove()
        finally:
            for each, old in before.items():
                signal.signal(each, old)


def scan(work):
    """Run scan_values.py in `work`: (exit code, its summary, the report's bytes)."""
    read_end, write_end = os.pipe()
    got = []
    with open(read_end, "rb") as pipe:
        reader = threading.Thread(target=lambda: got.append(pipe.read()))
        try:  # a stop while the reader starts must close the pipe too
            reader.start()
            done = subprocess.run(
                [sys.executable, SCAN, "sources.txt", "targets.txt", "--list-all",
                 "--report", f"/dev/fd/{write_end}"],
                cwd=work, pass_fds=[write_end], capture_output=True, text=True, check=False)
        finally:  # until this end is closed, the reader waits and the pipe can't be closed
            os.close(write_end)
            if reader.is_alive():  # else it's done, or a stop came before it began
                reader.join()
    return done.returncode, done.stdout, got[0]


def scan_list(lists, number, work, files, scopes):
    """Scan one list: ([start, seconds, exit code, bytes, summary], its scores, its report)."""
    start, clock = datetime.datetime.now(datetime.UTC).isoformat(timespec="seconds"), time.monotonic()
    with zipfile.ZipFile(lists / f"{number:03}.zip") as zipped:
        names, index = read_scan.read_index(zipped.read("index.csv").decode())
        sources = []
        for name in names:
            data = zipped.read(name)
            sources.append(hashlib.sha256(data).hexdigest())
            (work / name).write_bytes(data)
    if number == REAL:
        (work.parent / "real-sources.json").write_text(json.dumps(sources))
    (work / "sources.txt").write_text("\n".join(names) + "\n", encoding="utf-8")
    code, summary, raw = scan(work)
    if code not in (0, 1):
        sys.exit(f"List {number}: the scan stopped with exit code {code}.")
    try:
        report = json.loads(raw)
    except ValueError:
        sys.exit(f"List {number}: the scan's report was cut short.")
    if why := read_scan.problem(report, index, files, sources):
        sys.exit(f"List {number}: {why}. Run it again with the same lists.")
    scores = read_scan.score(report, index, scopes)
    return [start, f"{time.monotonic() - clock:.1f}", code, len(raw), summary], scores, raw


def run_all(lists, run, work, files, scopes):
    """Every made-up list, then the cutoffs, hashed, then the real list."""
    write_rows(run / "runs.csv", [("list", "start", "seconds", "exit", "bytes", "summary")])
    write_rows(run / "scores.csv", [("list", "scope", "file", "always", "spread", "exact", "any")])
    scores = {}
    for number in range(1, REAL + 1):
        if number == REAL:
            text = read_scan.cutoffs_text(*read_scan.cutoffs(scores))
            (run / "cutoffs.csv").write_text(text, encoding="utf-8")
            digest = sha256(run / "cutoffs.csv")
            (run / "cutoffs.sha256").write_text(f"{digest}  cutoffs.csv\n")
            print(f"Cutoffs fixed before the real list: {digest}", flush=True)
        facts, scores[number], raw = scan_list(lists, number, work, files, scopes)
        if scores[number].keys() != scores[1].keys():
            sys.exit(f"List {number}: other files were searched than for list 1.")
        write_rows(run / "runs.csv", [[number, *facts]], "a")
        write_rows(run / "scores.csv", [[number, *key, *four]
                                        for key, four in scores[number].items()], "a")
        if number == REAL:
            (run / "real-report.json.gz").write_bytes(gzip.compress(raw, mtime=0))
        check_size(run)
        if number % 50 == 0:
            print(f"{number} of {REAL} lists scanned", flush=True)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Scan the made-up lists, then the real one.")
    parser.add_argument("lists", type=pathlib.Path)
    parser.add_argument("run", type=pathlib.Path, help="a new folder")
    parser.add_argument("tables", nargs="+", help="one CSV per record: kind,report,path,sha256")
    parser.add_argument("--time-one", action="store_true", help="time list 1 and keep nothing")
    args = parser.parse_args(argv)
    lists, run = args.lists.resolve(), args.run.absolute()
    os.umask(0o077)
    os.nice(max(0, 10 - os.nice(0)))
    if shutil.disk_usage(run.parent).free < FREE:
        sys.exit("Less than 45 GB is free.")
    if sys.version_info[:2] != (3, 14) or not (lists / "manifest.csv").is_file():
        sys.exit("This needs Python 3.14 and a finished lists folder.")
    made = [(r["list"], r["sha256"]) for r in read_csv(lists / "manifest.csv")]
    if [number for number, _ in made] != [str(n) for n in range(1, REAL + 1)]:
        sys.exit("The manifest doesn't have 300 lists.")
    builder = json.loads((lists / "build.json").read_text()).get("build_lists.py")
    if builder != sha256(HERE / "build_lists.py"):
        sys.exit("A different build_lists.py made these lists.")
    with zipfile.ZipFile(lists / f"{REAL}.zip") as zipped:
        real_index = zipped.read("index.csv").decode()
    pairs = read_tables(args.tables, {entry.report for entry in read_scan.read_index(real_index)[1].values()})
    try:
        run.mkdir()
    except OSError:
        sys.exit("The run folder must be new, in a folder that exists.")
    work = run / "work"
    with cleared(run if args.time_one else work):
        write_rows(run / "pairs.csv", [("record", "kind", "file", "report", "path", "sha256"), *pairs])
        (run / "real-index.csv").write_text(real_index, encoding="utf-8")  # it holds no figure
        held = sorted({(row[1], row[4], row[5]) for row in pairs})
        used = [*(("script", path, sha256(path)) for path in SCRIPTS),
                *(("list", name, sha256(lists / name)) for name in ("manifest.csv", "build.json")),
                *(("list", f"{int(n):03}.zip", digest) for n, digest in made), *held]
        write_rows(run / "hashes.csv", [("kind", "path", "sha256"), *used])
        for kind, path, digest in used:
            read_scan.check(lists / path if kind == "list" else path, digest)
        files, scopes = read_scan.read_pairs(run)
        for path, _ in files.values():
            text = pathlib.Path(path).read_text(encoding="utf-8", errors="replace")
            for form, pattern in FORMS.items():
                if re.search(pattern, text, re.I):
                    sys.exit(f"{path}: {form}")
        work.mkdir()
        (work / "targets.txt").write_text("".join(f"{files[n][0]}\n" for n in sorted(files)), encoding="utf-8")
        if args.time_one:
            (_, seconds, code, size, _), *_ = scan_list(lists, 1, work, files, scopes)
            check_size(run)
            print(f"One made-up list: {seconds} seconds, a report of {size} bytes, exit code {code}")
            return
        run_all(lists, run, work, files, scopes)
        for kind, path, digest in used:  # nothing changed while it ran
            read_scan.check(lists / path if kind == "list" else path, digest)
    # The work folder is gone, so the run can count as finished.
    saved = {name: sha256(run / name) for name in sorted(read_scan.SAVED)}
    marker = json.dumps(saved, indent=1) + "\n"
    check_size(run, len(marker.encode()))
    (run / "finished.json").write_text(marker)
    print(f"Finished: {len(files)} files, {len(scopes) - 1} records, {REAL} lists")


if __name__ == "__main__":
    main()
