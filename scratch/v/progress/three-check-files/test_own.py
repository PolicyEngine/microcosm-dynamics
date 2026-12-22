"""The checker's own invented sets for the three scripts. Every scan runs inside this process
(three/stand_in.py), except in the last three tests, which start about 5 programs in all. The reading
of the free disk is invented.
"""
import contextlib, csv, hashlib, io, json, pathlib, random, shutil, signal, subprocess, sys, time, types, zipfile

import pytest

THREE = pathlib.Path(__file__).resolve().parents[2] / "three"
sys.path.insert(0, str(THREE))
import build_lists, read_scan, run_scan, stand_in  # noqa: E402

MAIN = {"build_lists.py": build_lists.main, "run_scan.py": run_scan.main, "read_scan.py": read_scan.main}
DRIVER = "import shutil, sys, run_scan, stand_in; shutil.disk_usage = stand_in.plenty; run_scan.main(sys.argv[1:])"
RATE = [f"{23.6 + 1.7 * i + 0.3 * (i % 4):.1f}" for i in range(18)]
FARES = [f"{538_219 + 12_683 * i + 41 * i * i:,}" for i in range(18)]
AGES = [f"{24 + 3 * i}" for i in range(18)]
# A triangle: the first row has only the last column, so first appearance gives the columns backwards.
TRI = {(r, c): f"{61.2 + 2.3 * c + 0.7 * r:.1f}" for r in range(1, 8) for c in range(8 - r, 8)}


def figure(rows, text, report, table, row, column, unit="count"):
    rows.append({"id": len(rows) + 1, "value_text": text, "report": report, "table": table,
                 "row": row, "column": column, "unit": unit, "row_number": int(str(row).strip("y")),
                 "column_number": {"Rate": 1, "Fares": 2, "Age": 1}.get(column) or int(column[1:])})


def notes(seed, extra=()):
    rng = random.Random(seed)
    lines = [f"we logged {rng.randrange(11, 999)} herons" if i % 7 == 0 else "still water" for i in range(70)]
    return "\n".join([*lines, *extra]) + "\n"


def make(folder, held):
    folder.mkdir()
    rows = []
    for i in range(18):
        figure(rows, RATE[i], "Lock", "A", i + 1, "Rate", "percent")
        figure(rows, FARES[i], "Lock", "A", i + 1, "Fares")
        figure(rows, AGES[i], "Weir", "B", i + 1, "Age")
    for (r, c), text in TRI.items():
        figure(rows, text, "Weir", "Triangle", f"y{r}", f"c{c}")
    (folder / "f.json").write_text(json.dumps(rows))
    sha = lambda p: hashlib.sha256(p.read_bytes()).hexdigest()
    tables = []
    for report in "Lock", "Weir":
        (folder / f"{report}.pdf").write_bytes(b"%PDF-" + report.encode())
    for record, texts in held.items():
        lines = ["kind,report,path,sha256"]
        for i, text in enumerate(texts):
            path = folder / f"{record}-{i}.md"
            path.write_text(text)
            lines.append(f"file,,{path},{sha(path)}")
        lines += [f"source,{r},{folder / r}.pdf,{sha(folder / f'{r}.pdf')}" for r in ("Lock", "Weir")]
        tables.append(folder / f"{record}.csv")
        tables[-1].write_text("\n".join(lines) + "\n")
    call("build_lists.py", folder / "f.json", folder / "lists", "--seed", 9)
    return [folder / "lists", folder / "run", *tables]


def call(name, *args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        MAIN[name](list(map(str, args)))
    return out.getvalue()


@pytest.fixture(scope="session", autouse=True)
def one_process():
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(run_scan, "subprocess", types.SimpleNamespace(run=stand_in.inside))
        patch.setattr(shutil, "disk_usage", stand_in.plenty)
        yield


def rows_of(path):
    with open(path, newline="") as file:
        return list(csv.DictReader(file))


def planted():
    return {
        "clean": [notes(1), notes(2), notes(3)], "column": [notes(4, RATE[5:12])],
        "long": [notes(5, [f"It took {FARES[3]}."])], "thousand": [notes(6, [f"It took {float(FARES[4].replace(',', '')) / 1000}k."])],
        "short": [notes(7, [f"She was {AGES[4]}."])],
        "triangle": [notes(8, [" ".join(TRI[7, c] for c in range(1, 8))])]}


def test_clean_and_planted(tmp_path):
    args = make(tmp_path.resolve() / "w", planted())
    out = call("run_scan.py", *args) + call("read_scan.py", args[1]) + call("read_scan.py", args[1])
    assert "Second reader: the verdicts match" in out
    assert not [t for t in (*FARES, *RATE, *TRI.values()) if f" {t}" in out]
    names = {r["file"]: pathlib.Path(r["path"]).name for r in rows_of(args[1] / "pairs.csv") if r["file"]}
    real = {names[r["file"]]: r for r in rows_of(args[1] / "scores.csv") if r["list"] == "300" and r["scope"] == "all files"}
    found = {r["scope"]: r["verdict"] for r in rows_of(args[1] / "verdicts.csv") if r["file"] == "the whole record"}
    print(found)
    assert int(real["column-0.md"]["exact"]) >= 7
    assert int(real["triangle-0.md"]["exact"]) >= 7
    assert [found[k] for k in ("column", "long", "thousand", "triangle")] == ["finding"] * 4
    # Chance alone can flag these two, at the rates in rule.md. Look before calling it a fault.
    assert (found["clean"], found["short"]) == ("no more than chance",) * 2


def test_the_real_program_gives_the_same_report_byte_for_byte(tmp_path, monkeypatch):
    args, work = make(tmp_path.resolve() / "w", planted()), tmp_path / "work"
    with zipfile.ZipFile(args[0] / "300.zip") as zipped:
        zipped.extractall(work)
    names = sorted(path.name for path in work.glob("*.txt"))
    (work / "sources.txt").write_text("\n".join(names) + "\n")
    (work / "targets.txt").write_text("".join(f"{path}\n" for path in sorted((tmp_path / "w").glob("*.md"))))
    here = run_scan.scan(work)
    monkeypatch.setattr(run_scan, "subprocess", subprocess)
    assert run_scan.scan(work) == here
    assert here[0] == 0 and len(json.loads(here[2])["hits"]) >= 17  # the figures planted, one hit each


@pytest.mark.parametrize("sent", [signal.SIGINT, signal.SIGTERM])
def test_a_stopped_run_leaves_no_list_behind(tmp_path, sent):  # a real run and a real scan
    slow = "\n".join(" ".join(str(11 + (i * j) % 88) for j in range(1, 40)) for i in range(20_000))
    args = make(tmp_path.resolve() / "w", {"big": [slow]})
    run = subprocess.Popen([sys.executable, "-c", DRIVER, *map(str, args)], cwd=THREE,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        end = time.monotonic() + 60
        while not (args[1] / "work" / "sources.txt").exists() and time.monotonic() < end:
            time.sleep(0.05)
        time.sleep(1)
        assert run.poll() is None
        run.send_signal(sent)
        run.wait(20)  # a deadlock shows as TimeoutExpired
        assert not (args[1] / "work").exists()
    finally:
        run.kill()
        run.wait()
