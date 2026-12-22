"""Time the three scripts on invented files of a realistic size.

usage: time_full.py FOLDER SECONDS [one | ten]

It stops after SECONDS. Call it again with the same FOLDER to carry on from the next list: the run
starts again, and lists that were scanned before give their saved scores. `one` stops after one list.
`ten` scans ten of the 300 lists, prints their times, and stops.
It starts scan_values.py for each list, as the real run will. run_scan.py's own check of the free disk
gets an invented reading here, because these lists are invented; this script's check is a real one.
Exit code: 0 done, 1 something is wrong, 3 there is more to do, 4 too little disk. Delete FOLDER afterwards.

How the ten are chosen: by how many matches each list will have in the files to scan. All 300 lists have
the same number of figures, of the same lengths, and are scanned against the same files. So what makes one
scan longer than another is its matches: each is written to the report, read back and scored. They are
counted before any scan, from how often each value stands in the files. The ten go in even steps from the
fewest matches to the most, both included. So the real list, number 300, is always inside their range,
though it isn't always one of them.
"""
import collections
import csv
import hashlib
import json
import pathlib
import random
import resource
import shutil
import signal
import subprocess
import sys
import time
import zipfile

import run_scan
import stand_in
from break_steps import load, room, save, version

HERE = pathlib.Path(__file__).resolve().parent
WORDS = "the ferry crew logged a calm crossing and wrote their notes before dusk".split()


def stop_after(seconds):
    """End this script, and the scan it started, after `seconds` or on an ordinary kill."""
    signal.signal(signal.SIGALRM, lambda *_: sys.exit(3))
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(3))
    signal.alarm(int(seconds))


def invent(folder):
    rng = random.Random(90210)
    rows = []
    for table in range(60):  # 1,700 figures or so: percents, amounts and short counts
        kind, start = table % 4, rng.uniform(2, 60)
        for r in range(7):
            for c in range(4):
                x = start * (1 + 0.04 * r + 0.3 * c)
                text = (f"{x:.2f}", f"{x * 21_437:,.0f}", f"{x + 10:.0f}", f"{x * 3.1:.1f}")[kind]
                rows.append({"id": f"f{len(rows)}", "value_text": text, "report": f"R{table % 6}",
                             "table": f"T{table}", "row": f"r{r}", "column": f"c{c}",
                             "row_number": r + 1, "column_number": c + 1,
                             "unit": "percent" if kind == 0 else "count"})
    (folder / "figures.json").write_text(json.dumps(rows))
    names, size, numbers = [], 0, 0
    for i in range(350):
        lines = []
        if i % 60 == 0:  # six files full of numbers
            for _ in range(1500):
                lines.append(",".join(f"{rng.uniform(0, 100):.{rng.randrange(3)}f}" for _ in range(12)))
            numbers += 18_000
        else:
            for _ in range(rng.randrange(40, 160)):
                line = " ".join(rng.choices(WORDS, k=9))
                if rng.random() < 0.3:
                    line, numbers = f"{line} {rng.uniform(1, 9000):.{rng.randrange(3)}f}", numbers + 1
                lines.append(line)
        path = folder / f"held-{i}.{'csv' if i % 60 == 0 else 'md'}"
        path.write_text("\n".join(lines) + "\n")
        size += path.stat().st_size
        names.append(path)
    tables = []
    for record in range(5):
        lines = ["kind,report,path,sha256"]
        for path in names[record * 70:(record + 1) * 70]:
            lines.append(f"file,,{path},{hashlib.sha256(path.read_bytes()).hexdigest()}")
        for report in range(record, 6, 2):
            path = folder / f"R{report}.pdf"
            path.write_bytes(b"%PDF-" + str(report).encode())
            lines.append(f"source,R{report},{path},{hashlib.sha256(path.read_bytes()).hexdigest()}")
        tables.append(folder / f"record{record}.csv")
        tables[-1].write_text("\n".join(lines) + "\n")
    print(f"{len(rows)} figures, {len(names)} files, {size} bytes, about {numbers} numbers", flush=True)
    return tables


def peak(who):
    """The largest process so far, in MiB. macOS counts bytes, Linux kilobytes."""
    return resource.getrusage(who).ru_maxrss // (1024 ** 2 if sys.platform == "darwin" else 1024)


def call(name, *args):
    start = time.monotonic()
    out = subprocess.run([sys.executable, HERE / name, *map(str, args)], check=True,
                         capture_output=True, text=True).stdout.splitlines()
    print(f"== {name}: {time.monotonic() - start:.1f} seconds; "
          f"largest process so far {peak(resource.RUSAGE_CHILDREN)} MiB")
    print("\n".join(line[:160] for line in (out if len(out) < 20 else [*out[:3], "...", out[-1]])), flush=True)


def total(folder):
    return sum(p.stat().st_size for p in folder.rglob("*") if p.is_file())


def matches(lists, tables):
    """{list: the matches its scan will report}, counted with the scan's own reading of numbers. It starts
    no scan. A number in the files that can be read in two ways may count twice."""
    scan, counts, sizes = stand_in.scan_values, collections.Counter(), {}
    rows = [row for table in tables for row in csv.DictReader(pathlib.Path(table).read_text().splitlines())]
    for path in {row["path"] for row in rows if row["kind"] == "file"}:
        _, text, _ = scan.read_file(path)
        for number in scan.read_numbers(text or "", pathlib.Path(path).suffix.lower()):
            if number.readings[0][0]:  # the scan skips a zero
                counts.update({scan.value(*reading) for reading in number.readings})
    for number in range(1, run_scan.REAL + 1):
        with zipfile.ZipFile(lists / f"{number:03}.zip") as zipped:
            texts = [zipped.read(name).decode() for name in zipped.namelist() if name != "index.csv"]
        sizes[number] = sum(counts[key] for text in texts for figure in scan.read_numbers(text, ".txt")
                            for key in scan.copies(figure, bool(scan.PERCENT.search(text))))
    return sizes


def choose(sizes):
    """Ten lists, smallest first: for each of ten even steps from the smallest size to the largest, the
    nearest list not yet taken."""
    low, high, left, ten = min(sizes.values()), max(sizes.values()), sorted(sizes), []
    for step in range(10):
        wanted = low + (high - low) * step / 9
        ten.append(min(left, key=lambda number: abs(sizes[number] - wanted)))
        left.remove(ten[-1])
    return sorted(ten, key=sizes.get)


def saving(saved, key):
    """run_scan.py's scan_list, with each made-up list's result saved, or loaded if it was saved before."""
    scan_list = run_scan.scan_list
    before = {entry["list"]: entry for entry in load(saved, key)}
    print(f"{len(before)} made-up lists were scanned before this call", flush=True)

    def scan_or_load(lists, number, *more):
        if entry := before.get(number):
            return entry["facts"], {(scope, at): tuple(four) for scope, at, *four in entry["scores"]}, b""
        room()
        facts, scores, raw = scan_list(lists, number, *more)
        if number < run_scan.REAL:  # the real list's report is needed whole, so it's never saved
            save(saved, key=key, list=number, facts=facts, scores=[[*k, *four] for k, four in scores.items()],
                 peaks=[peak(resource.RUSAGE_SELF), peak(resource.RUSAGE_CHILDREN)])
        return facts, scores, raw

    return scan_or_load


def scan_ten(lists, run, tables, saved, key):
    """Scan ten lists through run_scan.py's own --time-one, which makes its usual checks and keeps nothing."""
    sizes = matches(lists, tables)
    ten, found, scan_or_load = choose(sizes), {}, saving(saved, key)
    print(f"matches counted beforehand: {min(sizes.values())} to {max(sizes.values())}, on average "
          f"{sum(sizes.values()) / len(sizes):.0f} for all 300 lists and "
          f"{sum(sizes[number] for number in ten) / 10:.0f} for the ten; "
          f"{sizes[run_scan.REAL]} for list {run_scan.REAL}", flush=True)

    def each(lists, _, *more):  # run_scan.py asks for list 1 and gets all ten. Its own line is on the last.
        for number in ten:
            _, seconds, _, size, _ = found[number] = scan_or_load(lists, number, *more)[0]
            print(f"list {number}: {sizes[number]} matches, {seconds} seconds, a report of {size} bytes", flush=True)
        return found[number], None

    run_scan.scan_list = each
    shutil.rmtree(run, ignore_errors=True)
    run_scan.main([str(lists), str(run), *map(str, tables), "--time-one"])
    seconds = [float(facts[1]) for facts in found.values()]
    average, longest = sum(seconds) / 10, max(seconds)
    peaks = [entry["peaks"] for entry in load(saved, key) if entry["list"] in ten]  # earlier calls' too
    own, scans = map(max, zip((peak(resource.RUSAGE_SELF), peak(resource.RUSAGE_CHILDREN)), *peaks, strict=True))
    print(f"== ten lists: shortest {min(seconds)} seconds, longest {longest}, average {average:.1f}")
    print(f"largest report: {max(facts[3] for facts in found.values())} bytes")
    print(f"peak memory: {own} MiB (this process, with run_scan.py in it) and {scans} MiB (a scan)")
    print(f"300 scans would take {300 * average:.0f} seconds at the average, {300 * longest:.0f} at the longest")


def scan_all(lists, run, tables, saved, key):
    """run_scan.py's own main, here in this process, with each made-up list's result saved."""
    run_scan.scan_list = saving(saved, key)
    shutil.rmtree(run, ignore_errors=True)
    start = time.monotonic()
    run_scan.main([str(lists), str(run), *map(str, tables)])
    print(f"== run_scan.py: this call's part took {time.monotonic() - start:.1f} seconds")


def main():
    if (len(sys.argv) < 3 or sys.argv[3:] not in ([], ["one"], ["ten"])
            or not sys.argv[2].isdecimal() or int(sys.argv[2]) < 1):
        sys.exit("usage: time_full.py FOLDER SECONDS [one | ten]")
    folder = pathlib.Path(sys.argv[1]).resolve()
    room()
    folder.mkdir(exist_ok=True)
    stop_after(sys.argv[2])
    shutil.disk_usage = stand_in.plenty  # for run_scan.py. room() keeps the real one.
    tables, lists, run = invent(folder), folder / "lists", folder / "run"  # the same files each time
    built, timed, key = lists / "built", lists / "timed", version("break_steps.py", "time_full.py")
    if not built.exists() or built.read_text() != key:  # else they were built before, by these scripts
        for left in lists, run:
            shutil.rmtree(left, ignore_errors=True)
        call("build_lists.py", folder / "figures.json", lists, "--seed", 71)
        built.write_text(key)
        room()
    if sys.argv[3:] == ["ten"]:
        scan_ten(lists, folder / "ten", tables, folder / "saved.jsonl", key)
        return
    if not timed.exists():  # a new build has none
        shutil.rmtree(folder / "one", ignore_errors=True)
        run_scan.main([str(lists), str(folder / "one"), *map(str, tables), "--time-one"])
        print(f"largest process so far: {peak(resource.RUSAGE_CHILDREN)} MiB")
        print(f"lists folder: {total(lists)} bytes; time-one left {(folder / 'one').exists()}", flush=True)
        timed.write_text(key)
    if sys.argv[3:] == ["one"]:
        return
    if not (run / "finished.json").exists():
        try:
            scan_all(lists, run, tables, folder / "saved.jsonl", key)
        finally:
            print(f"largest process in this call: {peak(resource.RUSAGE_SELF)} MiB (this one, with "
                  f"run_scan.py in it) and {peak(resource.RUSAGE_CHILDREN)} MiB (a scan)", flush=True)
    for path in sorted(run.iterdir()):
        print(f"{path.stat().st_size:>12} {path.name}")
    with open(run / "runs.csv", newline="") as file:
        rows = list(csv.DictReader(file))
    sizes, seconds = [int(row["bytes"]) for row in rows], [float(row["seconds"]) for row in rows]
    print(f"the 300 lists took {sum(seconds):.0f} seconds, the slowest {max(seconds)}")
    print(f"run folder: {total(run)} bytes; the 300 reports held {sum(sizes)} bytes, the largest {max(sizes)}")
    call("read_scan.py", run)


if __name__ == "__main__":
    main()
