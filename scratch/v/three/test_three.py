"""Tests for build_lists.py, run_scan.py and read_scan.py. Every number is invented.

Every scan runs inside this process (stand_in.py), and the reading of the free disk is invented. Only
the three tests named test_real_process start programs, 12 in all.
"""
import collections
import csv
import functools
import gzip
import hashlib
import io
import json
import os
import pathlib
import random
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import types
import zipfile
from fractions import Fraction

import pytest

HERE = pathlib.Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import break_steps  # noqa: E402
import build_lists as build  # noqa: E402
import read_scan as read  # noqa: E402
import run_scan as run  # noqa: E402
import stand_in  # noqa: E402
import time_full  # noqa: E402

NOTE = ("One or two copied short figures can't be seen. It clears a record only for the sources "
        "scanned, and only together with that record's own history of who read what.")
RATES = [f"{31.4 + 1.3 * i + 0.1 * (i * i % 7):.1f}" for i in range(16)]
TOLLS = [f"{412_357 + 9_871 * i + 37 * i * i:,}" for i in range(16)]
SHARES = [f"{18 + 3 * i}" for i in range(16)]


def row(at, text, report="Harbor", table="T1", line="1", column="Rate", unit="count"):
    return {"id": f"r{at}", "value_text": text, "report": report, "table": table,
            "row": line, "column": column, "unit": unit, "row_number": int(line) + 1,
            "column_number": 1 if column in ("Rate", "Share") else 2}


def sealed():
    rows = []
    for i in range(16):
        rows += [row(f"a{i}", RATES[i], line=str(i), unit="percent of tolls"),
                 row(f"b{i}", TOLLS[i], line=str(i), column="Tolls", unit="dollars"),
                 row(f"c{i}", SHARES[i], report="Quay", table="T9", line=str(i), column="Share")]
    return rows


@pytest.fixture(scope="session", autouse=True)
def one_process():
    """No new program for a scan, and no test that hangs on this Mac's free disk."""
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(run, "subprocess", types.SimpleNamespace(run=stand_in.inside))
        patch.setattr(shutil, "disk_usage", stand_in.plenty)
        yield


def digest(path):
    return hashlib.sha256(pathlib.Path(path).read_bytes()).hexdigest()


def prose(seed, extra=()):
    """Invented notes: a line of words with a short number now and then."""
    rng, lines = random.Random(seed), []
    for i in range(60):
        lines.append(f"the crew counted {rng.randrange(11, 999)} gulls" if i % 6 == 0 else "calm")
    return "\n".join([*lines, *extra]) + "\n"


def make(folder, planted=True):
    """Lists, held files and record tables."""
    folder.mkdir(exist_ok=True)
    (folder / "figures.json").write_text(json.dumps(sealed()))
    build.main([str(folder / "figures.json"), str(folder / "lists"), "--seed", "71"])
    held = {"clean": [prose(1), prose(2), prose(3)]}
    if planted:
        held |= {"column": [prose(4, RATES[4:11])], "long": [prose(5, [f"We saw {TOLLS[6]}."])],
                 "short": [prose(6, [f"We saw {SHARES[5]}."])], "words": ["no digits here\n"]}
    for name in ("Harbor", "Quay"):
        (folder / f"{name}.pdf").write_bytes(b"%PDF- " + name.encode())
    for record, texts in held.items():
        lines = ["kind,report,path,sha256"]
        for i, text in enumerate(texts):
            path = folder / f"{record}-{i}.md"
            path.write_text(text)
            lines.append(f"file,,{path},{digest(path)}")
        for name in ("Harbor", "Quay"):
            lines.append(f"source,{name},{folder / name}.pdf,{digest(folder / f'{name}.pdf')}")
        (folder / f"{record}.csv").write_text("\n".join(lines) + "\n")
    return [str(folder / "lists"), str(folder / "run"), *(str(folder / f"{r}.csv") for r in held)]


@pytest.fixture(scope="session")
def done(tmp_path_factory):
    """One finished run with planted copies, and what was on disk at each scan."""
    folder, seen = tmp_path_factory.mktemp("done").resolve(), []
    args, scan = make(folder / "a"), run.scan

    def watched(work):
        out = work.parent
        seen.append((sorted(p.name for p in out.iterdir()), (work / "t0001-percent.txt").read_text()))
        return scan(work)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(run, "scan", watched)
        run.main(args)
    assert len(seen) == 300
    return folder / "a", seen


@pytest.fixture
def copy(done, tmp_path):
    """The finished run's folders, free to spoil. Held files stay where they were."""
    for name in ("lists", "run"):
        shutil.copytree(done[0] / name, tmp_path / name)
    return tmp_path


def rows_of(path):
    with open(path, newline="", encoding="utf-8") as file:
        return list(csv.DictReader(file))


def index_of(path):
    with zipfile.ZipFile(path) as zipped:
        return list(csv.DictReader(io.StringIO(zipped.read("index.csv").decode()))), {
            name: zipped.read(name).decode() for name in zipped.namelist() if name != "index.csv"}


# The builder

def built(tmp_path, rows, seed="5"):
    (tmp_path / "f.json").write_text(json.dumps(rows))
    build.main([str(tmp_path / "f.json"), str(tmp_path / f"lists{seed}"), "--seed", seed])
    return tmp_path / f"lists{seed}"


@pytest.mark.parametrize("name", build.FIELDS)
@pytest.mark.parametrize("bad", [None, "", "  ", True, 4.5])
def test_a_row_without_one_of_the_nine_names_is_refused(tmp_path, name, bad):
    rows = sealed()
    rows[7][name] = bad
    if bad is None:
        del rows[7][name]
    with pytest.raises(SystemExit, match=f"Row 8 .* {name}"):
        built(tmp_path, rows)
    assert not (tmp_path / "lists5").exists()


@pytest.mark.parametrize("name", ["row_number", "column_number"])
@pytest.mark.parametrize("bad", [None, "2", 0, -1, 2.0, True])
def test_a_place_that_is_not_a_whole_number_from_1_is_refused(tmp_path, name, bad):
    with pytest.raises(SystemExit, match=f"Row 2 .* {name}"):
        built(tmp_path, [row(1, "38.2"), row(2, "41.7", line="2") | {name: bad}])


@pytest.mark.parametrize("other", [{"line": "2", "row_number": 2}, {"column": "P", "row": "9"},
                                   {"line": "2", "column": "P", "column_number": 1}])
def test_a_number_with_two_labels_is_refused(tmp_path, other):
    made = row(2, "41.7", line=other.get("line", "1"), column=other.get("column", "Rate"))
    with pytest.raises(SystemExit, match="Row 2 .* two labels"):
        built(tmp_path, [row(1, "38.2"), made | {k: v for k, v in other.items() if k != "line"}])


def test_the_same_label_at_two_numbers_is_fine(tmp_path):
    index, _ = index_of(built(tmp_path, [
        row(1, "38.2"), row(2, "41.7", line="2") | {"row": "1"}, row(3, "43.1") | {"column_number": 5}]) / "300.zip")
    assert [(r["row"], r["column"]) for r in index] == [("2", "1"), ("2", "5"), ("3", "1")]


def test_order_is_the_printed_one_even_where_the_first_row_has_blanks(tmp_path):
    cells = {(r, c): f"{61.2 + 2.3 * c + 0.7 * r:.1f}" for r in range(1, 8) for c in range(8 - r, 8)}
    rows = [row(f"{r}-{c}", text, line=str(r), column=f"c{c}") | {"row_number": r, "column_number": c}
            for (r, c), text in cells.items()]
    one = built(tmp_path, rows) / "300.zip"
    index, files = index_of(one)
    assert [(int(r["row"]), int(r["column"])) for r in index] == sorted(cells)
    assert files["t0001.txt"].split() == [cells[at] for at in sorted(cells)]
    (tmp_path / "again").mkdir()
    assert (built(tmp_path / "again", rows[::-1]) / "300.zip").read_bytes() == one.read_bytes()
    with zipfile.ZipFile(one) as zipped:
        _, entries = read.read_index(zipped.read("index.csv").decode())
    last = [int(r["line"]) for r in index if r["row"] == "7"]  # the whole row, copied onto one line
    assert scored(entries, [(line, 1, 10 * i, FULL) for i, line in enumerate(last, 1)])[2] == 7


@pytest.mark.parametrize("text", ["41.7a", "1,23", "about 41", "41.7 38.2", "1.2 million", "-", "4.1.7"])
def test_a_value_that_is_not_one_plain_number_is_refused_without_showing_it(tmp_path, text):
    with pytest.raises(SystemExit) as stop:
        built(tmp_path, [row(1, "38.2"), row(2, text, line="2")])
    assert "Row 2" in str(stop.value) and text not in str(stop.value)


@pytest.mark.parametrize("text", ["--45679", "++45679", "-$+45679", "(45679", "45679)", "US45679",
                                  "–45679", "$£45679", "45,67,9", "45679%%", "45679 percent%",
                                  "45678901234567890123", "0.123456789012345", "1,234,567,890,123,456"])
def test_printed_limits(tmp_path, text):
    path = tmp_path / "figures.json"
    path.write_text(json.dumps([row(1, "86"), row(2, text, line="2")]))
    with pytest.raises(SystemExit, match="Row 2 .*value_text") as stop:
        build.read_figures(path)
    assert text not in str(stop.value)


def test_valid_marks_and_fifteen_digits(tmp_path):
    texts = ["(−£45,679.00)", "€ +45679", "45679 percent", "$123,456,789,012.345"]
    index, files = index_of(built(tmp_path, [row(i, t, line=str(i)) for i, t in enumerate(texts)]) / "300.zip")
    assert files == {"t0001.txt": "45679.00\n45679\n123456789012.345\n",
                     "t0001-percent.txt": "percent\n45679\n"}
    assert index[-1]["digits"] == "15"


def test_a_repeated_id_or_cell_or_an_empty_file_is_refused(tmp_path):
    for rows in ([row(1, "38.2"), row(1, "41.7", line="2")], [row(1, "38.2"), row(2, "41.7")],
                 [], [row(1, "7")], {"a": 1}):
        with pytest.raises(SystemExit):
            built(tmp_path, rows)
        assert not (tmp_path / "lists5").exists()


def test_the_real_list_is_as_printed_with_percents_apart_and_small_ones_left_out(tmp_path, capsys):
    texts = ["$1,284,913", "(41.70)", "−38.2", "0", "0.00", "100", "7", "0.05", "100.0", ".052", "12,000"]
    rows = [row(i, text, line=str(i)) for i, text in enumerate(texts)]
    rows += [row("p1", "41.7%", line="1", column="P"), row("p2", "62.3", line="2", column="P", unit="per cent")]
    index, files = index_of(built(tmp_path, rows) / "300.zip")
    assert files == {"t0001.txt": "1284913\n41.70\n38.2\n0.052\n12000\n",
                     "t0001-percent.txt": "percent\n41.7\n62.3\n"}
    by_place = {(r["file"], r["line"]): r for r in index}
    percent, plain = by_place["t0001-percent.txt", "2"], by_place["t0001.txt", "2"]
    assert percent["code"] == plain["code"] and len({r["code"] for r in index}) == 6
    assert (plain["row"], plain["column"], percent["row"], percent["column"]) == ("2", "1", "2", "2")
    assert [(r["digits"], r["long"]) for r in index if r["file"] == "t0001.txt"] == [
        ("7", "1"), ("4", "0"), ("3", "0"), ("2", "0"), ("5", "0")]
    out = capsys.readouterr().out
    assert "left out: 0: 2\nleft out: 100: 2\nleft out: one digit: 2\n" in out
    assert not any(text.strip("$()") in out for text in texts if len(text) > 3)


def test_the_same_seed_gives_the_same_lists_and_another_seed_others(tmp_path):
    one = built(tmp_path, sealed())
    (tmp_path / "again").mkdir()
    same, other = built(tmp_path / "again", sealed()), built(tmp_path, sealed(), "6")
    names = sorted(p.name for p in one.iterdir())
    assert len(names) == 302 and (one / "manifest.csv").read_text() == (same / "manifest.csv").read_text()
    assert all((one / n).read_bytes() == (same / n).read_bytes() for n in names)
    assert (one / "300.zip").read_bytes() == (other / "300.zip").read_bytes()
    assert sum((one / n).read_bytes() == (other / n).read_bytes() for n in names[:299]) == 0


def test_every_made_up_figure_keeps_its_digit_count_place_and_decimals(done):
    real, texts = index_of(done[0] / "lists" / "300.zip")
    fixed = "file", "line", "report", "table", "row", "column", "digits"
    lists = set()
    for number in range(1, 300):
        index, files = index_of(done[0] / "lists" / f"{number:03}.zip")
        assert [[r[k] for k in fixed] for r in index] == [[r[k] for k in fixed] for r in real]
        for name, text in files.items():
            assert [(len(a), a.find(".")) for a in text.split()] == [
                (len(a), a.find(".")) for a in texts[name].split()]
        lists.add(str(files))
    assert len(lists) == 299


def figures(*texts, line="row"):
    """One table: each inner list is a row of figures."""
    out = []
    for r, cells in enumerate(texts, 1):
        for c, text in enumerate(cells, 1):
            whole, _, part = text.partition(".")
            out.append(build.Figure("Harbor", 1, r, c, False, int(whole + part), len(part)))
    return out


def shifts(table, seeds=200):
    groups = build.plan(table)
    return [[b.number - a.number for a, b in zip(table, build.made_up(table, groups, random.Random(s)))]
            for s in range(seeds)]


def test_the_way_with_smaller_steps_moves_together():
    down = shifts(figures(["41.2", "73.0"], ["41.9", "74.1"], ["42.3", "75.5"]))
    assert all(a == c == e and b == d == f for a, b, c, d, e, f in down)
    assert any(a != b for a, b, *_ in down)
    along = shifts(figures(["41.2", "41.9", "42.3"], ["73.0", "74.1", "75.5"]))
    assert all(a == b == c and d == e == f for a, b, c, d, e, f in along)
    assert any(a != d for a, _, _, d, *_ in along)


def test_a_move_is_a_tenth_of_a_step_to_three_steps_either_way():
    found = {abs(s) for (s,) in shifts(figures(["512"]), 20_000)}
    assert min(found) == 10 and max(found) == 300
    assert {s > 0 for (s,) in shifts(figures(["512"]))} == {True, False}
    assert build.moves([512]) == (range(-300, -9), range(10, 301))
    assert build.moves([120, 950]) == (range(-20, -9), range(10, 50))
    assert build.moves([52, 512]) == (range(-42, -9), range(10, 48))


def test_figures_with_different_decimals_move_separately():
    pairs = shifts(figures(["41.2"], ["41.25"], ["41.9"]))
    assert all(a == c for a, _, c in pairs)
    assert any(a * 10 != b for a, b, _ in pairs) and any(a != b for a, b, _ in pairs)


def test_under_five_moves_the_figures_are_redrawn_one_by_one():
    table = figures(["12"], ["97"], ["12"], ["95"])  # they could all move by 1 or 2 only
    assert sum(map(len, build.moves([12, 97, 95]))) == 4
    seen = collections.defaultdict(set)
    for seed in range(300):
        new = [f.number for f in build.made_up(table, build.plan(table), random.Random(seed))]
        assert new[0] == new[2] and new[0] != 12 and new[1] != 97
        for i, n in enumerate(new):
            seen[i].add(n)
    assert seen[0] == set(range(13, 20)) and seen[1] == set(range(90, 97))
    five = figures(["12"], ["96"])  # 1 or 2 down, 1 to 3 up: they still move together
    assert all(a == b for a, b in shifts(five))


def test_a_figure_that_nothing_else_fits_is_counted(tmp_path, capsys):
    built(tmp_path, [row(1, "9.9"), row(2, "10.0", line="2")])
    assert "redrawn one by one: 2\nredrawn, but nothing else fits: 2\n" in capsys.readouterr().out


def test_equal_redraws(tmp_path):
    texts = ["10", "99", "10.0", "99.9"]
    rows = [row(i, t) | {"column_number": i} for i, t in enumerate(texts, 1)]
    lists = built(tmp_path, rows, "3")
    for n in range(1, 301):
        index, files = index_of(lists / f"{n:03}.zip")
        a, _, b, _ = files["t0001.txt"].split()
        assert b == a + ".0" and index[0]["code"] == index[2]["code"]
        if n == 1:
            assert (a, b) == ("17", "17.0")
    table = figures(["10.0", "99.9", "10", "99"])
    new = build.made_up(table, build.plan(table), random.Random("3/1"))
    assert (new[0].number, new[2].number) == (170, 17)
    table = figures(["10", "99", "9.9", "10.0"]) + [f._replace(table=2) for f in figures(["9.9", "10.0"])]
    new = build.made_up(table, build.plan(table), random.Random("3/1"))
    assert new[0].number == 17 and new[-1].number == 100


def test_equal_percent_redraws():
    table = figures(["10", "99", "10"])
    table[2] = table[2]._replace(percent=True)
    groups = build.plan(table)
    for seed in range(10):
        plain, _, percent = build.made_up(table, groups, random.Random(seed))
        assert plain.number == percent.number != 10


# The reader's steps

def index_for(cells, digits=3, long=False):
    """One figure per line of list file 1: cells are (row, column)."""
    return {(1, i): read.Entry("Harbor", (1, *cell), digits, long, str(i))
            for i, cell in enumerate(cells, 1)}


def scored(index, hits, scopes=None):
    """hits: (source line, target line, target column, kind)."""
    report = {"no_numbers": [], "unreadable": [], "hits": [
        {"source_list_line": 1, "source_line": s, "target_list_line": 1, "target_line": t,
         "target_column": c, "kind": kind} for s, t, c, kind in hits]}
    return read.score(report, index, scopes or {read.ALL: ({1}, set())})[read.ALL, 1]


FULL, ROUND = "full precision", "rounded"
COLUMN = [(r, 1) for r in range(1, 6)]


@pytest.mark.parametrize("places, length", [
    ([(1, 1), (2, 1), (3, 1), (4, 1), (5, 1)], 5),
    ([(1, 1), (3, 1), (5, 1), (7, 1), (9, 1)], 5),
    ([(1, 1), (4, 1), (7, 1), (10, 1), (13, 1)], 1),  # three lines apart
    ([(1, 1), (1, 9), (1, 17), (2, 1), (2, 1)], 4),  # one place can't hold two neighbors
    ([(5, 1), (4, 1), (3, 1), (2, 1), (1, 1)], 1),  # the wrong order
    ([(1, 33), (1, 25), (1, 17), (1, 9), (1, 1)], 1),
    ([(1, 1), (2, 1), None, (3, 1), (4, 1)], 2),  # a gap ends the chain
])
def test_a_run_needs_neighbors_in_order_within_two_lines(places, length):
    hits = [(i, *at, FULL) for i, at in enumerate(places, 1) if at]
    assert scored(index_for(COLUMN), hits)[2:] == (length, length)


def test_a_run_goes_along_a_row_or_down_a_column_and_not_across():
    line = [(i, i, 1, FULL) for i in range(1, 4)]
    assert scored(index_for([(1, 1), (1, 2), (1, 3)]), line)[2] == 3
    assert scored(index_for([(1, 1), (2, 1), (3, 1)]), line)[2] == 3
    assert scored(index_for([(1, 1), (2, 2), (3, 3)]), line)[2] == 1


def test_a_left_out_cell_does_not_part_its_neighbors():
    assert scored(index_for([(1, 1), (3, 1), (4, 1)]), [(i, i, 1, FULL) for i in (1, 2, 3)])[2] == 3


def test_rounded_matches_count_only_in_the_any_run():
    kinds = [FULL, ROUND, FULL + ", times a thousand", ROUND + ", percent as fraction", FULL]
    hits = [(i, i, 1, kind) for i, kind in enumerate(kinds, 1)]
    assert scored(index_for(COLUMN), hits) == (0, 3, 1, 5)


def test_spread_counts_different_figures_of_three_digits_or_more():
    index = index_for(COLUMN)
    index[1, 2] = index[1, 2]._replace(code="1")  # equal to the first
    index[1, 3] = index[1, 3]._replace(digits=2)
    index[1, 4] = index[1, 4]._replace(digits=6)  # such as 184,500: short without its zeros
    hits = [(i, 9 * i, 1, FULL) for i in (1, 1, 2, 3, 4)]
    assert scored(index, hits)[1] == 2


@pytest.mark.parametrize("kind, count", [
    (FULL, 1), (FULL + ", times a thousand", 1), (FULL + ", percent as fraction", 1), (ROUND, 0)])
def test_a_long_figure_at_full_precision_is_always_a_finding(kind, count):
    always, spread, *_ = scored(index_for(COLUMN, 6, True), [(1, 1, 1, kind)])
    assert (always, spread) == (count, 0)
    usual, limits = {(read.ALL, 1): ([0] * 3, [2500] * 3)}, {read.ALL: 99 ** 2}
    found = read.verdicts({(read.ALL, 1): (always, 0, 1, 1)}, usual, limits, {read.ALL: ({1}, set())})
    assert found[read.ALL, 1] == ("finding" if count else "no more than chance")


@pytest.mark.parametrize("real, averages, deviations, highest, verdict", [
    ((6, 2, 2), (5.1, 1.4, 1.7), (2.2, 0.5, 0.6), 1.20, "no more than chance"),
    ((41, 5, 6), (37.4, 3.9, 4.8), (5.6, 0.7, 0.8), 1.57, "no more than chance"),
    ((9, 7, 7), (5.2, 1.6, 1.9), (2.1, 0.6, 0.7), 9.00, "finding"),
])
def test_the_three_worked_examples(real, averages, deviations, highest, verdict):
    usual = [round(a * 100) for a in averages], [round(d * 100) ** 2 for d in deviations]
    limit = Fraction(49, 10) ** 2
    assert round(float(read.result(real, *usual)) ** 0.5, 2) == highest
    key, scopes = (read.ALL, 1), {read.ALL: ({1}, set())}
    found = read.verdicts({key: (0, *real)}, {key: usual}, {read.ALL: limit}, scopes)
    assert found == {key: verdict}
    assert read.verdicts({key: (1, *real)}, {key: usual}, {read.ALL: limit}, scopes) == {key: "finding"}


def test_average_and_deviation_divide_by_100_and_a_small_deviation_becomes_a_half():
    rows = [(8, 1, 0), (12, 1, 1)] * 50
    assert read.normal(rows) == ([1000, 100, 50], [40000, 2500, 2500])
    assert read.normal([(0, 0, 0)] * 99 + [(10, 0, 0)])[1][0] ** 0.5 / 100 == pytest.approx(0.99498743710662)


def test_signed_squares():
    assert read.result([0, 1, 1], [9, 109, 110], [2500] * 3) == Fraction(-81, 2500)
    assert read.result([1, 2, 2], [9, 109, 110], [2500] * 3) == Fraction(8281, 2500)
    assert read.result([0], [0], [2500]) == 0
    key = read.ALL, 1
    text = read.cutoffs_text({key: ([9] * 3, [2500] * 3)}, {read.ALL: Fraction(-81, 2500)})
    assert text.endswith(",-81/2500,-0.18000000\n")


def made_scores(scopes):
    """Lists 1-100 are one deviation (200) from their average (1000); the others are 1/200 to
    199/200 above it, out of order, with the two highest in lists 101 and 299."""
    order = [198, *random.Random(3).sample(range(1, 198), 197), 199]
    scores = {n: {(s, 1): (0, 800 if n % 2 else 1200, 0, 0) for s in scopes} for n in range(1, 101)}
    return scores | {100 + i: {(s, 1): (0, 1000 + k, 0, 0) for s in scopes}
                     for i, k in enumerate(order, 1)}


def test_the_cutoffs_are_the_10th_and_2nd_highest_of_lists_101_to_299_and_only_above_counts():
    usual, limits = read.cutoffs(made_scores([read.ALL, "a"]))
    assert limits == {read.ALL: Fraction(95, 100) ** 2, "a": Fraction(99, 100) ** 2}
    scopes = {read.ALL: ({1}, set()), "a": ({1}, {"Harbor"})}
    for spread, own, record in (1190, "no more than chance", "no more than chance"), (1191, "finding", "no more than chance"):
        real = {(s, 1): (0, spread, 0, 0) for s in scopes}
        found = read.verdicts(real, usual, limits, scopes)
        assert (found[read.ALL, 1], found["a", 1]) == (own, record)
        assert found["a", None] == own  # a file's own finding counts against its record
    at = {(s, 1): (0, 1198, 0, 0) for s in scopes}
    assert read.verdicts(at, usual, limits, scopes)["a", 1] == "no more than chance"
    assert read.verdicts({k: (0, 1199, 0, 0) for k in at}, usual, limits, scopes)["a", 1] == "finding"


def test_the_cutoff_takes_the_highest_of_any_file():
    scores = made_scores([read.ALL])
    for n in scores:
        scores[n][read.ALL, 2] = (0, 1200 if n % 2 and n < 101 else 800, 0, 0)
        scores[n][read.ALL, 1] = (1, *scores[n][read.ALL, 1][1:])  # an always-finding match changes nothing
    assert read.cutoffs(scores)[1] == {read.ALL: Fraction(95, 100) ** 2}


def test_a_record_uses_only_its_own_files_and_sources():
    index = index_for(COLUMN)
    index[1, 2] = index[1, 2]._replace(report="Quay", spot=(2, 1, 1))
    report = {"no_numbers": [], "unreadable": [], "hits": [
        {"source_list_line": 1, "source_line": s, "target_list_line": t, "target_line": 1,
         "target_column": s, "kind": FULL} for s, t in ((1, 1), (2, 1), (2, 2))]}
    got = read.score(report, index, {read.ALL: ({1, 2}, set()), "a": ({1}, {"Harbor"}), "b": ({2}, {"Harbor"})})
    assert {k: v[1] for k, v in got.items()} == {(read.ALL, 1): 2, (read.ALL, 2): 1, ("a", 1): 1, ("b", 2): 0}


def test_an_unsearched_file_makes_its_record_not_searched_unless_there_is_a_finding():
    scopes = {read.ALL: ({1, 2, 3}, set()), "a": ({1, 2}, {"Q"}), "b": ({1, 2, 3}, {"Q"})}
    keys = [(s, n) for s, (numbers, _) in scopes.items() for n in numbers if n != 2]
    usual, limits = {k: ([0] * 3, [10000] * 3) for k in keys}, dict.fromkeys(scopes, 25)
    real = {(s, n): (n == 3, 1, 1, 1) for s, n in keys}
    found = read.verdicts(real, usual, limits, scopes)
    assert found[read.ALL, 2] == "not searched"
    assert (found["a", None], found["b", None]) == ("not searched", "finding")


def change(name, value, role="sources"):
    def edit(report):
        report[role][0][name] = value
    return edit


BAD = [  # ways to spoil a report, and words from what is said about it
    (change("numbers_searched", 3), "builder's count"),
    (change("sha256", "0" * 64, "targets"), "changed"),
    (lambda r: r["unreadable"].append({"list": "sources", "list_line": 1}), "source can't be read"),
    (lambda r: r["settings"].update(list_all=False), "other settings"),
    (lambda r: r["no_numbers"].append({"list": "targets", "list_line": 1}), "other files were searched"),
]


@pytest.mark.parametrize("edit, words", BAD[:4])
def test_a_report_that_cannot_be_used_says_why(edit, words):
    report = {"settings": {"min_digits": 2, "list_all": True}, "no_numbers": [], "unreadable": [],
              "sources": [{"list_line": 1, "numbers_searched": 5, "sha256": "bb"}],
              "targets": [{"list_line": 1, "sha256": "aa"}], "hits": [],
              "counts": {"listed": 0, "counted_only": 0, "by_target": [
                  {"list_line": 1, "listed": 0, "counted_only": 0}]}}
    files = {1: ("/notes.md", "aa")}
    assert read.problem(report, index_for(COLUMN), files, ["bb"]) is None
    edit(report)
    assert words in (read.problem(report, index_for(COLUMN), files, ["bb"]) or "it can be used")


def test_hit_totals():
    files = {n: (f"file-{n}", str(n)) for n in range(1, 4)}
    first = {"list_line": 1, "listed": 1, "counted_only": 0}
    second = {"list_line": 2, "listed": 0, "counted_only": 0}
    report = {"settings": {"min_digits": 2, "list_all": True},
              "sources": [{"list_line": 1, "sha256": "a", "numbers_searched": 5}],
              "targets": [{"list_line": n, "sha256": str(n)} for n in files],
              "no_numbers": [{"list": "targets", "list_line": 2}],
              "unreadable": [{"list": "targets", "list_line": 3}],
              "counts": {"listed": 1, "counted_only": 0, "by_target": [first, second]},
              "hits": [{"target_list_line": 1}]}

    def why(**changes):
        return read.problem(report | changes, index_for(COLUMN), files, ["a"])

    assert why() is None
    assert why(hits=[]) == "the hit count disagrees with the hits"
    assert why(counts=report["counts"] | {"counted_only": 1}) == "the hit count disagrees with the hits"
    for wrong in ([first], [first, first, second], [first | {"counted_only": 1}, second],
                  [first | {"listed": 0}, second | {"listed": 1}]):
        assert why(counts=report["counts"] | {"by_target": wrong}) == "the target counts disagree with the hits"
    assert why(hits=[*report["hits"], {"target_list_line": 3}],
               counts=report["counts"] | {"listed": 2}) == "the target counts disagree with the hits"
    assert why(targets=report["targets"] * 2) == "a file to scan changed"
    assert why(sources=report["sources"] * 2) == "a list source changed"


# A whole run

def small_run(tmp_path, rows, *targets, seed="3"):
    folder = tmp_path.resolve()
    lists = built(folder, rows, seed)
    source = folder / "harbor.pdf"
    source.write_bytes(b"%PDF- Harbor")
    table = [("kind", "report", "path", "sha256"), ("source", "Harbor", source, digest(source))]
    for n, text in enumerate(targets):
        path = folder / f"notes-{n}.md"
        path.write_bytes(text if isinstance(text, bytes) else text.encode())
        table.append(("file", "", path, digest(path)))
    run.write_rows(folder / "notes.csv", table)
    return [str(lists), str(folder / "run"), str(folder / "notes.csv")]


def test_exact_tie(tmp_path):
    args = small_run(tmp_path, [row(1, "20"), row(2, "89", column="Tolls")],
                     "20 27", " ".join(map(str, range(10, 31))) + " 97")
    run.main(args)
    read.main(args[1:2])
    folder = tmp_path / "run"
    limits = rows_of(folder / "cutoffs.csv")
    assert [json.loads(r["sums"])[1] for r in limits[:2]] == [9, 109]
    assert all(json.loads(r["squares"])[1] == 2500 for r in limits[:2])
    assert all(r["signed_square"] == "8281/2500" and r["cutoff"] == "1.82000000" for r in limits[:2])
    verdicts = rows_of(folder / "verdicts.csv")
    assert verdicts[0]["verdict"] == verdicts[-2]["verdict"] == "no more than chance"


def test_spread_with_end_zeros(tmp_path):
    rows = [row(i, t, table=str(i)) for i, t in enumerate(["12000", "34000", "50"])]
    args = small_run(tmp_path, rows, "12000 34000 41 42 43 44 45 46 47 48")
    run.main(args)
    read.main(args[1:2])
    scores = rows_of(tmp_path / "run" / "scores.csv")[-1]
    assert [scores[k] for k in ("always", "spread", "exact", "any")] == ["0", "2", "1", "1"]
    assert rows_of(tmp_path / "run" / "verdicts.csv")[0]["verdict"] == "finding"


def test_share_includes_list_one(tmp_path):
    args = small_run(tmp_path, [row(1, "464016")], "300784", seed="4")
    run.main(args)
    read.main(args[1:2])
    folder = tmp_path / "run"
    assert {r["list"] for r in rows_of(folder / "scores.csv") if int(r["always"])} == {"1"}
    assert rows_of(folder / "verdicts.csv")[-1]["note"] == "1 of 299 had an always-finding match"


def fixed_run(tmp_path, monkeypatch, *targets):
    """Neither figure can move or be redrawn. Scan the identical made-up lists just once."""
    args = small_run(tmp_path, [row(1, "99999"), row(2, "100000", line="2")], *targets)
    manifest = rows_of(pathlib.Path(args[0]) / "manifest.csv")
    assert len({r["sha256"] for r in manifest}) == 1
    scan_list, saved = run.scan_list, None

    def scan(lists, number, *more):
        nonlocal saved
        if number == run.REAL:
            return scan_list(lists, number, *more)
        if saved is None:
            saved = scan_list(lists, number, *more)
        return saved

    monkeypatch.setattr(run, "scan_list", scan)
    return args


def test_non_utf8_held_file(tmp_path, monkeypatch):
    args = fixed_run(tmp_path, monkeypatch, b"\xff99999", "99999")
    run.main(args)
    read.main(args[1:2])
    verdicts = rows_of(tmp_path / "run" / "verdicts.csv")
    own = {pathlib.Path(r["file"]).name: r["verdict"] for r in verdicts if r["scope"] == "all files"}
    assert own == {"notes-0.md": "not searched", "notes-1.md": "finding"}


def test_stray_file(tmp_path, monkeypatch):
    args = fixed_run(tmp_path, monkeypatch, "99999")
    folder, run_all = tmp_path / "run", run.run_all
    stray = folder / ".DS_Store"

    def with_stray(*args):
        stray.touch()
        run_all(*args)

    monkeypatch.setattr(run, "run_all", with_stray)
    run.main(args)
    assert stray.exists() and json.loads((folder / "finished.json").read_text()).keys() == read.SAVED
    read.main(args[1:2])
    assert rows_of(folder / "verdicts.csv")[0]["verdict"] == "finding"


def test_the_planted_copies_and_the_clean_set(done, copy, capsys):
    read.main([str(copy / "run")])
    assert "First reader" in capsys.readouterr().out
    rows = rows_of(copy / "run" / "verdicts.csv")
    whole = {r["scope"]: r["verdict"] for r in rows if r["file"] == "the whole record"}
    assert whole == {"clean": "no more than chance", "column": "finding", "long": "finding",
                     "short": "no more than chance", "words": "not searched"}
    own = {pathlib.Path(r["file"]).name: r["verdict"] for r in rows if r["scope"] == "all files"}
    assert own == {**{f"clean-{i}.md": "no more than chance" for i in range(3)},
                   "column-0.md": "finding", "long-0.md": "finding",
                   "short-0.md": "no more than chance", "words-0.md": "not searched"}
    assert all((r["note"] == NOTE) == (r["verdict"] == "no more than chance") for r in rows)
    assert "of 299 had an always-finding match" in rows[-1]["note"]
    read.main([str(copy / "run")])
    assert "Second reader: the verdicts match" in capsys.readouterr().out


def test_a_clean_set_alone_comes_out_as_no_more_than_chance(tmp_path, capsys):
    args = make(tmp_path.resolve() / "c", planted=False)
    run.main(args)
    read.main(args[1:2])
    verdicts = {r["verdict"] for r in rows_of(pathlib.Path(args[1]) / "verdicts.csv")[:-1]}
    assert verdicts == {"no more than chance"}
    assert NOTE in capsys.readouterr().out


def test_the_cutoffs_are_hashed_before_the_real_list_which_comes_last(done):
    folder, seen = done
    _, real = index_of(folder / "lists" / "300.zip")
    assert [text == real["t0001-percent.txt"] for _, text in seen] == [False] * 299 + [True]
    assert all("pairs.csv" in names and "hashes.csv" in names for names, _ in seen)
    assert not any("cutoffs.sha256" in names for names, _ in seen[:299])
    assert {"cutoffs.csv", "cutoffs.sha256"} <= set(seen[299][0])
    assert not any("finished.json" in names or "real-report.json.gz" in names for names, _ in seen)
    line = (folder / "run" / "cutoffs.sha256").read_text().split()
    assert line == [digest(folder / "run" / "cutoffs.csv"), "cutoffs.csv"]


def test_what_a_run_leaves(done):
    folder, _ = done
    assert {p.name for p in (folder / "run").iterdir()} == {
        "pairs.csv", "hashes.csv", "runs.csv", "scores.csv", "cutoffs.csv", "cutoffs.sha256",
        "real-report.json.gz", "real-index.csv", "real-sources.json", "finished.json"}
    kinds = collections.Counter(r["kind"] for r in rows_of(folder / "run" / "hashes.csv"))
    assert kinds == {"script": 4, "list": 302, "file": 7, "source": 2}
    runs = rows_of(folder / "run" / "runs.csv")
    assert [r["list"] for r in runs] == [str(n) for n in range(1, 301)]
    assert all(r["exit"] == "1" and "Hits:" in r["summary"] for r in runs)  # one file has no numbers


def shown(text, figures):
    """The figures that stand in `text` as whole numbers, with or without their commas."""
    return [f for f in figures if re.search(
        rf"(?<![\w.])(?:{re.escape(f)}|{re.escape(f.replace(',', ''))})(?!\w)", text)]


def test_nothing_printed_or_left_by_the_runner_holds_a_figure(done, copy, capsys):
    read.main([str(copy / "run")])
    printed = capsys.readouterr().out + (copy / "run" / "verdicts.csv").read_text()
    left = "".join(p.read_text() for p in (copy / "run").iterdir() if p.suffix in (".csv", ".json", ".sha256"))
    assert shown(printed, [*TOLLS, *RATES]) == [] == shown(left, TOLLS)
    # The same search finds every figure in the sealed file, and none inside a hash or a longer number.
    assert shown((done[0] / "figures.json").read_text(), [*TOLLS, *RATES]) == [*TOLLS, *RATES]
    assert shown("5,412357,9", TOLLS) == [TOLLS[0]] and TOLLS[0] == "412,357"
    assert shown("a412357f 0.412357 1412357 4123570 131.4 31.47", [TOLLS[0], RATES[0]]) == []


def spoil(path, old, new):
    text = path.read_text()
    assert old in text
    path.write_text(text.replace(old, new, 1))


def reseal(folder):
    """As if the run itself had written what is there now."""
    saved = {p.name: digest(p) for p in folder.iterdir() if p.name != "finished.json"}
    (folder / "finished.json").write_text(json.dumps(saved))


def test_finished_inventory(copy):
    folder = copy / "run"
    marker = folder / "finished.json"
    saved = json.loads(marker.read_text())
    (folder / "extra.csv").write_text("extra")
    for wrong in [saved | {"extra.csv": digest(folder / "extra.csv")},
                  {"real-index.csv": saved["real-index.csv"]}]:
        marker.write_text(json.dumps(wrong))
        with pytest.raises(SystemExit, match="finished.json"):
            read.main([str(folder)])
    (folder / "runs.csv").unlink()
    with pytest.raises(SystemExit, match="finished.json"):
        read.main([str(folder)])


def test_hash_inventory(copy):
    folder = copy / "run"
    path = folder / "hashes.csv"
    lines = path.read_text().splitlines(keepends=True)
    held = next(line for line in lines if line.startswith("file,"))
    for prefix in ("file,", "source,", "script,", "list,001.zip,", "list,build.json,", "list,manifest.csv,"):
        first = next(line for line in lines if line.startswith(prefix))
        path.write_text("".join(line for line in lines if line != first))
        reseal(folder)
        with pytest.raises(SystemExit, match="hashes.csv"):
            read.main([str(folder)])
    for extra in (held, "list,301.zip," + "a" * 64 + "\n"):
        path.write_text("".join(lines) + extra)
        reseal(folder)
        with pytest.raises(SystemExit, match="hashes.csv"):
            read.main([str(folder)])
    path.write_text("".join("list,001.zip,abc\n" if line.startswith("list,001.zip,") else line for line in lines))
    reseal(folder)
    with pytest.raises(SystemExit, match="hashes.csv"):
        read.main([str(folder)])
    path.write_text("".join(lines))
    spoil(path, "list,001.zip,", "list,301.zip,")
    reseal(folder)
    with pytest.raises(SystemExit, match="hashes.csv"):
        read.main([str(folder)])
    path.write_text("".join(lines))
    spoil(folder / "pairs.csv", held.strip().split(",")[-1], "a" * 64)
    reseal(folder)
    with pytest.raises(SystemExit, match="hashes.csv"):
        read.main([str(folder)])


@pytest.mark.parametrize("name", ["notes-0.md", "harbor.pdf"])
def test_changed_since_run(tmp_path, monkeypatch, name):
    args = fixed_run(tmp_path, monkeypatch, "99999")
    run.main(args)
    path = tmp_path.resolve() / name
    path.write_bytes(b"changed")
    with pytest.raises(SystemExit, match="changed since the run") as stop:
        read.main(args[1:2])
    assert str(path) in str(stop.value)
    assert not (tmp_path / "run" / "verdicts.csv").exists()


def test_missing_held_row(tmp_path, monkeypatch):
    args = small_run(tmp_path, [row(1, "476251")], "476251000")
    folder, real = tmp_path / "run", run.scan

    def scan(work):
        if (folder / "cutoffs.sha256").exists():
            path = folder / "hashes.csv"
            path.write_text("".join(s for s in path.read_text().splitlines(True) if not s.startswith("file,")))
        return real(work)

    monkeypatch.setattr(run, "scan", scan)
    run.main(args)
    with pytest.raises(SystemExit, match="hashes.csv"):
        read.main(args[1:2])
    (tmp_path / "notes-0.md").write_text("96")
    with pytest.raises(SystemExit, match="hashes.csv"):
        read.main(args[1:2])


def test_real_sources_and_counts(tmp_path):
    args = small_run(tmp_path, [row(1, "476251")], "476251000")
    run.main(args)
    folder = tmp_path / "run"
    saved = folder / "real-sources.json"
    expected = hashlib.sha256(b"476251\n").hexdigest()
    assert json.loads(saved.read_text()) == [expected]
    path = folder / "real-report.json.gz"
    report = json.loads(gzip.decompress(path.read_bytes()))
    assert report["counts"]["listed"] == len(report["hits"]) == 1
    assert report["hits"][0]["kind"] == "full precision, times a thousand"
    saved.write_text(json.dumps([hashlib.sha256(b"873555\n").hexdigest()]))
    reseal(folder)
    with pytest.raises(SystemExit, match="real report"):
        read.main(args[1:2])
    saved.write_text(json.dumps([expected]))
    for edit in [change("sha256", "0" * 64), change("sha256", "0" * 64, "targets"),
                 lambda r: r["counts"].update(listed=0), lambda r: r["hits"].clear()]:
        wrong = json.loads(json.dumps(report))
        edit(wrong)
        path.write_bytes(gzip.compress(json.dumps(wrong).encode()))
        reseal(folder)
        with pytest.raises(SystemExit, match="real report"):
            read.main(args[1:2])
    path.write_bytes(gzip.compress(json.dumps(report).encode()))
    reseal(folder)
    read.main(args[1:2])
    assert rows_of(folder / "verdicts.csv")[0]["verdict"] == "finding"


def test_the_reader_refuses_a_run_that_did_not_finish_or_has_changed(copy):
    folder = copy / "run"

    def refused(words):
        with pytest.raises(SystemExit, match=words):
            read.main([str(folder)])
        assert not (folder / "verdicts.csv").exists()

    whole = (folder / "finished.json").read_text()
    for broken in "", whole[:40]:
        (folder / "finished.json").write_text(broken)
        refused("didn't finish")
    (folder / "finished.json").unlink()
    refused("didn't finish")
    (folder / "finished.json").write_text(whole)
    scores = (folder / "scores.csv").read_text()
    (folder / "scores.csv").write_text(scores + "\n")
    refused("changed since")
    lines = scores.splitlines(keepends=True)
    (folder / "scores.csv").write_text("".join(lines[:-1]))
    reseal(folder)
    refused("same files")
    at = next(i for i, line in enumerate(lines) if line.startswith("50,all files,"))
    more = lines[at].rsplit(",", 1)[0] + ",9\n"
    (folder / "scores.csv").write_text("".join([*lines[:at], more, *lines[at + 1:]]))
    reseal(folder)
    refused("cutoffs.csv doesn't follow")
    at = next(i for i, line in enumerate(lines) if line.startswith("300,all files,"))
    (folder / "scores.csv").write_text("".join([*lines[:at], lines[at].rsplit(",", 1)[0] + ",9\n", *lines[at + 1:]]))
    reseal(folder)
    refused("real report")


def test_the_reader_takes_one_folder_and_refuses_two(tmp_path):
    for folders in [], [tmp_path, tmp_path], ["a", "b", "c"]:
        with pytest.raises(SystemExit, match="usage: read_scan.py RUN_FOLDER"):
            read.main([str(folder) for folder in folders])


def test_the_reader_never_needs_the_lists_folder(copy):
    with zipfile.ZipFile(copy / "lists" / "300.zip") as zipped:
        assert (copy / "run" / "real-index.csv").read_bytes() == zipped.read("index.csv")
    assert "real-index.csv" in json.loads((copy / "run" / "finished.json").read_text())
    shutil.rmtree(copy / "lists")
    read.main([str(copy / "run")])
    assert (copy / "run" / "verdicts.csv").exists()


def test_the_reader_refuses_a_run_without_its_index_or_with_its_work_folder(copy):
    args = [str(copy / "run")]
    (copy / "run" / "work").mkdir()
    with pytest.raises(SystemExit, match="still has"):
        read.main(args)
    (copy / "run" / "work").rmdir()
    (copy / "run" / "real-index.csv").unlink()
    with pytest.raises(SystemExit, match="Missing"):
        read.main(args)
    reseal(copy / "run")
    with pytest.raises(SystemExit, match="no index"):
        read.main(args)
    assert not (copy / "run" / "verdicts.csv").exists()


def test_a_second_reader_who_differs_stops(copy):
    args = [str(copy / "run")]
    read.main(args)
    spoil(copy / "run" / "verdicts.csv", "finding", "no more than chance")
    with pytest.raises(SystemExit, match="differ"):
        read.main(args)


# What stops the runner

def never(work):
    raise AssertionError("it scanned")


def test_listed_paths(tmp_path):
    folder = tmp_path.resolve()
    data, link = folder / "table.data", folder / "harvest.csv"
    data.write_text("1,471.731")
    link.symlink_to(data)
    shift = folder / "shift.md"
    shift.write_text("471731")
    (folder / "via").symlink_to(folder, target_is_directory=True)
    (folder / "t.md").touch()
    table = folder / "paths.csv"
    for path in [str(link), f"{folder}/via/shift.md", f"{folder}/noexist/../shift.md",
                 f"{folder}/./shift.md", f"{folder}//shift.md", f"{folder}/t.md/../gone"]:
        for kind in ["source", "file"]:
            listed = kind, "Harbor" if kind == "source" else "", path, digest(data if path == str(link) else shift)
            run.write_rows(table, [("kind", "report", "path", "sha256"), ("file", "", data, digest(data)),
                                   ("source", "Harbor", shift, digest(shift)), listed], "w")
            with pytest.raises(SystemExit) as stop:
                run.read_tables([table], {"Harbor"})
            assert path in str(stop.value)


@pytest.mark.parametrize("stored, listed", [
    ("b.md", "B.MD"), ("notes/b.md", "NOTES/b.md"), ("café.md", "cafe\u0301.md")])
def test_path_spelling(tmp_path, stored, listed):
    folder = tmp_path.resolve()
    data, alias = folder / stored, folder / listed
    data.parent.mkdir(exist_ok=True)
    data.write_text("471731")
    if not alias.exists() or data.name not in os.listdir(data.parent):
        pytest.skip("This disk doesn't resolve both spellings to the stored name.")
    table = folder / "paths.csv"
    run.write_rows(table, [("kind", "report", "path", "sha256"), ("file", "", alias, digest(data)),
                           ("source", "Harbor", data, digest(data))])
    with pytest.raises(SystemExit) as stop:
        run.read_tables([table], {"Harbor"})
    assert str(stop.value) == f"Use the file's own real path: {alias}"


def test_expected_unreadable_traversal(tmp_path):
    good = tmp_path / "t.md"
    good.write_text("47")
    sources, targets, report = (tmp_path / n for n in ("sources.txt", "targets.txt", "report.json"))
    sources.write_text(str(good))
    targets.write_text(f"{good}/../gone\n{tmp_path}/missing/../gone\n")
    assert stand_in.scan_values.main([str(sources), str(targets), "--report", str(report),
                                      "--expect-unreadable", str(tmp_path / "gone")]) == 0
    assert [r["expected"] for r in json.loads(report.read_text())["unreadable"]] == [True, True]


FORMS = {  # Each example gives the source, target, listed hits and counted-only hits.
    "space or comma before an underscore group": [
        ("471731", "Table 2\u00a0471_731", 0, 0), ("471731", "Q3\u00a0471_731", 0, 0),
        ("195119", "4\u202f195_119", 0, 0), ("471731", "f(1,471_731)", 0, 0)],
    "dotted number then a decimal or grouped whole number": [
        ("74.552", "7.391.452,74.552", 0, 0), ("74.552", "v2.123.456,74.552", 0, 0),
        ("31.7", "4.28.592, 31.7", 1, 0), ("471731", "v2.123.456,471,731", 0, 0)],
    "grouped decimal with a footnote": [
        ("471731", "471,731.0.2", 1, 0), ("5482.7", "5_482.7.2", 1, 0),
        ("6823.77", "6\u2007823.77.12", 1, 0)],
    "currency next to a Unicode space": [
        ("2047", "2047\u2003€", 0, 1), ("2047", "€\u20022047", 0, 1), ("2081", "£\u200a2081", 0, 1)],
    "formatting after a hyphen": [
        ("73914000", "73.914-**million**", 0, 0), ("2047", "2047-**percent**", 0, 1),
        ("42000000000", "42–<i>BN</i>", 0, 0),
        ("73914000", "73.914**-**million", 0, 0), ("2047", "2047_-_percent", 0, 1),
        ("73914000", "73.914\n-**million**", 0, 0), ("42000000000", "<i>42</i> [ ]–<i>BN</i>", 0, 0),
        ("73914000", "73.914‑million", 0, 0), ("73914000", "73.914–million", 0, 0),
        ("73914000", r'"73.914-\nmillion"', 0, 0), ("73914000", "73.914-&nbsp;million", 0, 0),
        ("73914000", r"73.914\,-**million**", 0, 0), ("73914000", "73.914-[million](u)", 0, 0)],
}


def form_target(folder, text):
    """Quoted examples are JSON strings. The others are lines in a Markdown file."""
    if text.startswith('"'):
        path = folder / "z.json"
        path.write_text(text)
    else:
        path = folder / "z.md"
        path.write_text("Private text\n" + text + "\n63")
    return path


def test_preflight(tmp_path, monkeypatch):
    folder = tmp_path.resolve()
    lists = built(folder, [row(1, "476251")])
    first, source = folder / "a.md", folder / "h.pdf"
    first.write_text("73.914 **million** 7.391.452,85 471731.0.2 €\u00a02047")
    source.write_text("Harbor")
    table = folder / "names.csv"
    trial = folder / "trial"
    calls, scan = [], run.scan
    monkeypatch.setattr(run, "scan", lambda work: calls.append(work) or scan(work))
    monkeypatch.setattr(read, "check", functools.cache(read.check))  # only the last file changes its hash

    def check(last):
        run.write_rows(table, [("kind", "report", "path", "sha256"), ("file", "", first, digest(first)),
                               ("file", "", last, digest(last)), ("source", "Harbor", source, digest(source))], "w")
        run.main([str(lists), str(trial), str(table), "--time-one"])

    for form, examples in FORMS.items():
        for _, text, _, _ in examples:
            last = form_target(folder, text)
            with pytest.raises(SystemExit) as stop:
                check(last)
            assert str(stop.value) == f"{last}: {form}"
            assert not calls and not trial.exists()

    check(form_target(folder, "- percent of adults\n- `million`\n* - **percent**\nthe per-**percent** column\n"
                              "Table – (million)\nf(1, 471_731)\n(1_000, 2_000)"))
    assert calls == [trial / "work"] and not trial.exists()


def test_scanner_forms(tmp_path):
    scan = stand_in.scan_values
    source = tmp_path / "source.txt"
    flags = types.SimpleNamespace(expect_no_numbers=[], expect_unreadable=[])
    for examples in FORMS.values():
        for value, text, listed, counted in examples:
            source.write_text(value)
            target = form_target(tmp_path, text)
            report = scan.build_report(scan.load("sources", {str(source): 1}, 2, flags),
                                       scan.load("targets", {str(target): 1}, 0, flags), False)
            assert (report["counts"]["listed"], report["counts"]["counted_only"]) == (listed, counted)


def test_form_members():
    def check(form, text):
        assert re.search(run.FORMS[form], text, re.I), (form, text)

    groups = "\u00a0\u2007\u2009\u202f"
    other = "\u1680\u2000\u2001\u2002\u2003\u2004\u2005\u2006\u2008\u200a\u205f\u3000"
    spaces = groups + other + "\v\f\x1c\x1d\x1e\x1f\x85\u2028\u2029"
    for mark in "," + spaces:
        check("space or comma before an underscore group", f"1{mark}471_731")
    for mark in ".,":
        check("dotted number then a decimal or grouped whole number", f"v2.123.456,471{mark}731")
    for mark in ",_" + groups:
        check("grouped decimal with a footnote", f"6{mark}823.77.12")
    for sign in "$£€¥":
        for space in other:
            check("currency next to a Unicode space", f"2047{space} {sign}")
            check("currency next to a Unicode space", f"{sign} {space}2047")

    form = "formatting after a hyphen"
    check(form, "Table 3 - Percent of adults")
    for hyphen in "-‐‑–−":
        check(form, f"73.914{hyphen}**million**")
        if hyphen != "-":
            check(form, f"73.914{hyphen}million")
    for unit in ("thousand", "million", "billion", "trillion", "mn", "bn", "tn",
                 "percent", "per cent", "per_cent", "per-cent", "pct", "%"):
        check(form, f"73.914-**{unit}**")
    marks = [*spaces, *" \r\n\t*_~$\x60(){}[]\\", "&nbsp;", "&#160;", "&#xA0;", "<i>", "</i>",
             r"\u00a0", r"\xAf", *("\\" + c for c in "abfnrtv,;: ")]
    for mark in marks:
        check(form, f"73.914-{mark}million")
        check(form, f"73.914{mark}-**million**")


@pytest.fixture
def ready(done, tmp_path):
    """Fresh held files and tables beside the finished lists: arguments for a new run."""
    folder = tmp_path.resolve()
    for path in done[0].glob("*.*"):
        shutil.copy(path, folder)
    for table in folder.glob("*.csv"):
        table.write_text(table.read_text().replace(str(done[0]), str(folder)))
    shutil.copytree(done[0] / "lists", folder / "lists")
    return folder, [str(folder / "lists"), str(folder / "new"), str(folder / "clean.csv")]


@pytest.mark.parametrize("name", ["clean-1.md", "Quay.pdf", "lists/017.zip", "lists/300.zip"])
@pytest.mark.parametrize("gone", [True, False])
def test_a_changed_or_missing_file_stops_the_run_before_any_scan(ready, monkeypatch, name, gone):
    folder, args = ready
    monkeypatch.setattr(run, "scan", never)
    if gone and name != "lists/300.zip":
        (folder / name).unlink()
    else:
        (folder / name).write_bytes((folder / name).read_bytes() + b" ")
    with pytest.raises(SystemExit, match="its hash changed"):
        run.main(args)
    assert (folder / "new" / "pairs.csv").exists() and not (folder / "new" / "finished.json").exists()


@pytest.mark.parametrize("old, new", [
    ("kind,", "sort,"), (",path,", ",place,"), (",sha256", ",hash"), ("file,,/", "file,,"),
    ("file,,", "file,Harbor,"), ("source,Harbor", "source,"), ("source,Harbor", "source,Harbour"),
    ("source,", "origin,"), ("report,", "name,")])
def test_a_record_table_with_something_missing_is_refused(ready, monkeypatch, old, new):
    folder, args = ready
    monkeypatch.setattr(run, "scan", never)
    spoil(folder / "clean.csv", old, new)
    with pytest.raises(SystemExit, match="needs kind, path"):
        run.main(args)


def test_a_record_needs_a_file_a_source_and_a_name_of_its_own(ready, monkeypatch):
    folder, args = ready
    monkeypatch.setattr(run, "scan", never)
    with pytest.raises(SystemExit, match="plain name"):
        run.main([*args, args[-1]])
    lines = (folder / "clean.csv").read_text().splitlines(keepends=True)
    for kind in "file", "source":
        (folder / "clean.csv").write_text("".join(x for x in lines if not x.startswith(kind)))
        with pytest.raises(SystemExit, match="at least one"):
            run.main(args)


def test_the_runner_needs_room_a_finished_lists_folder_and_a_new_run_folder(ready, monkeypatch):
    folder, args = ready
    monkeypatch.setattr(run, "scan", never)
    with monkeypatch.context() as patch:
        patch.setattr(shutil, "disk_usage", lambda path: stand_in.Usage(9e12, 1, 44.9e9))
        with pytest.raises(SystemExit, match="45 GB"):
            run.main(args)
        assert not (folder / "new").exists()
        patch.setattr(shutil, "disk_usage", lambda path: stand_in.Usage(9e12, 1, 45.0e9))  # enough
        with pytest.raises(SystemExit, match="must be new"):
            run.main([args[0], str(folder / "lists"), args[2]])
    manifest = folder / "lists" / "manifest.csv"
    lines = manifest.read_text().splitlines(keepends=True)
    manifest.write_text("".join(lines[:200]))
    with pytest.raises(SystemExit, match="300 lists"):
        run.main(args)
    manifest.unlink()
    with pytest.raises(SystemExit, match="finished lists folder"):
        run.main(args)


def test_lists_made_by_another_builder_are_refused(ready, monkeypatch):
    folder, args = ready
    monkeypatch.setattr(run, "scan", never)
    path = folder / "lists" / "build.json"
    made = json.loads(path.read_text())
    assert made["build_lists.py"] == digest(HERE / "build_lists.py")
    for other in made | {"build_lists.py": "0" * 64}, {"seed": 71}:
        path.write_text(json.dumps(other))
        with pytest.raises(SystemExit, match="different build_lists"):
            run.main(args)
    assert not (folder / "new").exists()


# What stops a run partway

SIGNALS = signal.SIGINT, signal.SIGTERM, signal.SIGHUP


def left_in(folder):
    return {p.name for p in folder.iterdir()} & {"work", "finished.json", "real-report.json.gz"}


def test_list_changed_during_run(tmp_path, monkeypatch):
    args = fixed_run(tmp_path, monkeypatch, "99999")
    archive, scan = pathlib.Path(args[0]) / "001.zip", run.scan

    def first(work):
        archive.write_bytes(b"changed after extraction")
        monkeypatch.setattr(run, "scan", scan)
        return scan(work)

    monkeypatch.setattr(run, "scan", first)
    with pytest.raises(SystemExit, match="its hash changed") as stop:
        run.main(args)
    assert str(archive) in str(stop.value)
    folder = tmp_path / "run"
    assert len(rows_of(folder / "runs.csv")) == 300
    assert not (folder / "finished.json").exists()


def test_targets_change_places(tmp_path, monkeypatch):
    args = small_run(tmp_path, [row(1, "476251")], "476251", "873555")
    scan = run.scan

    def swapped(work):
        path = work / "targets.txt"
        first, second = path.read_text().splitlines(keepends=True)
        path.write_text(second + first)
        return scan(work)

    monkeypatch.setattr(run, "scan", swapped)
    with pytest.raises(SystemExit, match="List 1: a file to scan changed"):
        run.main([*args, "--time-one"])


@pytest.mark.parametrize("at", [1, 300])
def test_extracted_source(tmp_path, monkeypatch, at):
    args = small_run(tmp_path, [row(1, "476251")], "476251000")
    real, calls = run.scan, []

    def scan(work):
        calls.append(1)
        if len(calls) == at:
            path = work / "t0001.txt"
            if at == 300:
                assert path.read_text() == "476251\n"
            path.write_text("873555\n")
        return real(work)

    monkeypatch.setattr(run, "scan", scan)
    with pytest.raises(SystemExit, match=rf"List {at}: a list source changed"):
        run.main(args)
    assert len(calls) == at and not left_in(tmp_path / "run")


def test_lost_hit(tmp_path, monkeypatch):
    args = small_run(tmp_path, [row(1, "476251")], "476251000")
    real = run.scan

    def scan(work):
        code, summary, raw = real(work)
        if (work.parent / "cutoffs.sha256").exists():
            report = json.loads(raw)
            assert report["counts"]["listed"] == len(report["hits"]) == 1
            report["hits"].clear()
            raw = json.dumps(report).encode()
        return code, summary, raw

    monkeypatch.setattr(run, "scan", scan)
    with pytest.raises(SystemExit, match="List 300: the hit count"):
        run.main(args)
    assert not left_in(tmp_path / "run")


def test_folder_limit(tmp_path):
    work = tmp_path / "work"
    work.mkdir()
    (work / "target").write_bytes(b"123")
    (tmp_path / "scores.csv").write_bytes(b"45")
    run.check_size(tmp_path, 199_999_995)
    with pytest.raises(SystemExit, match="0.2 GB"):
        run.check_size(tmp_path, 199_999_996)


def test_marker_size(tmp_path, monkeypatch):
    args = fixed_run(tmp_path, monkeypatch, "99999")
    check_size = run.check_size

    def check(folder, extra=0):
        if (folder / "work").exists():
            return check_size(folder, extra)
        # Leave room for all but the last byte of the marker.
        saved = {name: digest(folder / name) for name in sorted(read.SAVED)}
        size = len((json.dumps(saved, indent=1) + "\n").encode())
        used = sum((folder / name).stat().st_size for name in saved)
        padding = 200_000_000 - used - size + 1
        check_size(folder, padding)
        check_size(folder, padding + extra)

    monkeypatch.setattr(run, "check_size", check)
    with pytest.raises(SystemExit, match="0.2 GB"):
        run.main(args)
    assert not (tmp_path / "run" / "finished.json").exists()


def test_trial_size(done, tmp_path, monkeypatch):
    folder = done[0]
    trial = tmp_path / "trial"

    def too_big(path):
        assert path == trial and (path / "work" / "sources.txt").exists()
        sys.exit("over limit")

    monkeypatch.setattr(run, "check_size", too_big)
    with pytest.raises(SystemExit, match="over limit"):
        run.main([str(folder / "lists"), str(trial), str(folder / "clean.csv"), "--time-one"])
    assert not trial.exists()


def test_size_after_each_list(tmp_path, monkeypatch):
    args = small_run(tmp_path, [row(1, "9.9"), row(2, "10.0", line="2")], "9.9")
    targets = [{"list_line": i, "path": "a" * 700, "listed": 1, "counted_only": 0, "numbers_read": 1}
               for i in range(1, 1001)]
    counts = {"listed": 1000, "counted_only": 0, "by_kind": {}, "by_target": targets}
    summary = "\n".join(stand_in.scan_values.summarize({"sources": [], "targets": targets, "counts": counts,
                                                        "no_numbers": [], "unreadable": []}))
    assert 300 * len(summary) > 200_000_000
    real, calls = run.scan, []

    def scan(work):
        calls.append(1)
        assert len(calls) <= 2
        return real(work)

    def check(folder, extra=0):
        assert len(rows_of(folder / "runs.csv")) == len(calls)
        if len(calls) == 2:
            check_size(folder, 300 * len(summary))

    check_size = run.check_size
    monkeypatch.setattr(run, "scan", scan)
    monkeypatch.setattr(run, "check_size", check)
    with pytest.raises(SystemExit, match="0.2 GB"):
        run.main(args)
    assert len(calls) == 2 and not left_in(tmp_path / "run")


@pytest.mark.parametrize("sent", SIGNALS)
@pytest.mark.parametrize("during", ["just before the reader", "just after it starts", "the scan"])
def test_a_stop_signal_ends_a_scan_at_once_and_leaves_no_figures(tmp_path, monkeypatch, sent, during):
    work = tmp_path / "work"
    work.mkdir()
    (work / "sources.txt").write_text(RATES[0])
    pipes, hung, pipe = [], [], os.pipe

    def noted():
        pipes.append(pipe())
        return pipes[-1]

    def rescue():  # a run that hangs would hang this test too, so its pipe is closed after 10 seconds
        hung.append(True)
        os.close(pipes[0][1])

    late = threading.Timer(10, rescue)

    def stop(*_, **__):
        late.start()
        time.sleep(0.2)  # by now the reader waits for the report
        signal.raise_signal(sent)
        raise AssertionError("the signal did nothing")

    class Reader(threading.Thread):
        def start(self):
            if during == "just before the reader":
                stop()
            super().start()
            if during == "just after it starts":
                stop()

    monkeypatch.setattr(os, "pipe", noted)
    monkeypatch.setattr(run, "threading", types.SimpleNamespace(Thread=Reader))
    monkeypatch.setattr(run, "subprocess", types.SimpleNamespace(run=stop))
    mine = lambda *_: None  # noqa: E731  so that a signal run_scan.py doesn't catch isn't the end of pytest
    old = signal.signal(sent, mine)
    try:
        with pytest.raises(SystemExit, match=f"Stopped by {sent.name}"), run.cleared(work):
            run.scan(work)
        assert signal.getsignal(sent) is mine
    finally:
        late.cancel()
        signal.signal(sent, old)
    assert not hung, "the stopped scan hung on its open pipe"
    for end in pipes[0]:
        with pytest.raises(OSError):  # it's closed
            os.fstat(end)
    assert not work.exists()


def test_an_error_while_a_scan_starts_ends_the_run(ready, monkeypatch):
    folder, args = ready

    def missing(*_, **__):
        raise FileNotFoundError("no such Python")

    monkeypatch.setattr(run, "subprocess", types.SimpleNamespace(run=missing))
    with pytest.raises(FileNotFoundError, match="no such Python"):
        run.main(args)
    assert not left_in(folder / "new")


def test_a_run_whose_work_folder_will_not_go_is_not_finished(ready, monkeypatch):
    folder, args = ready
    monkeypatch.setattr(run, "run_all", lambda *_: None)
    monkeypatch.setattr(run.shutil, "rmtree", lambda *_, **__: None)
    with pytest.raises(SystemExit, match="by hand"):
        run.main(args)
    assert not (folder / "new" / "finished.json").exists()


@pytest.mark.parametrize("edit, words, at", [*((*bad, 2) for bad in BAD), (*BAD[0], 300)])
def test_a_bad_scan_stops_the_run_and_leaves_no_figures_behind(ready, monkeypatch, edit, words, at):
    folder, args = ready
    calls, real = [], run.scan

    def scan(work):
        calls.append(1)
        code, summary, raw = real(work)
        if len(calls) == at:
            report = json.loads(raw)
            edit(report)
            raw = json.dumps(report).encode()
        return code, summary, raw

    monkeypatch.setattr(run, "scan", scan)
    with pytest.raises(SystemExit, match=words):
        run.main(args)
    assert len(calls) == at
    assert not left_in(folder / "new")
    with pytest.raises(SystemExit, match="didn't finish"):
        read.main(args[1:2])


@pytest.mark.parametrize("answer, words", [
    ((2, "", b""), "exit code 2"), ((-9, "", b""), "exit code -9"), ((0, "", b'{"a'), "cut short")])
def test_a_scan_that_fails_stops_the_run(ready, monkeypatch, answer, words):
    monkeypatch.setattr(run, "scan", lambda work: answer)
    with pytest.raises(SystemExit, match=words):
        run.main(ready[1])


def test_a_held_file_that_changes_after_the_last_scan_stops_the_run(ready, monkeypatch):
    folder, args = ready
    calls, real = [], run.scan

    def scan(work):
        got = real(work)
        calls.append(1)
        if len(calls) == 300:
            (folder / "Quay.pdf").write_bytes(b"other")
        return got

    monkeypatch.setattr(run, "scan", scan)
    with pytest.raises(SystemExit, match="its hash changed"):
        run.main(args)
    assert not (folder / "new" / "finished.json").exists()


def test_time_one_scans_one_made_up_list_and_keeps_nothing(ready, monkeypatch, capsys):
    folder, args = ready
    got, real = [], run.scan
    monkeypatch.setattr(run, "scan", lambda work: got.append(real(work)) or got[-1])
    before = signal.getsignal(signal.SIGTERM)
    run.main([*args, "--time-one"])
    assert signal.getsignal(signal.SIGTERM) == before
    assert len(got) == 1 and not (folder / "new").exists()
    out = capsys.readouterr().out
    assert re.fullmatch(rf"One made-up list: [\d.]+ seconds, a report of {len(got[0][2])} bytes, exit code 0\n", out)


# break_steps.py and time_full.py

def test_saved_steps_count_only_for_the_same_files(tmp_path):
    path = tmp_path / "saved.jsonl"
    assert break_steps.load(path, "a") == []
    break_steps.save(path, key="a", step=1)
    break_steps.save(path, key="b", step=2)
    with open(path, "a") as file:
        file.write('{"key": "a", "st')  # stopped while writing
    break_steps.save(path, key="a", step=3)
    assert [entry["step"] for entry in break_steps.load(path, "a")] == [1, 3]


def test_every_break_is_there_once_and_has_tests():
    assert break_steps.plan()[1] == []


def test_only_a_failed_test_is_a_catch():
    failed = ("test_a", "AssertionError: it scanned")
    assert break_steps.judge(1, [failed], []) == ("CAUGHT", "by test_a: AssertionError: it scanned")
    assert break_steps.judge(0, [], [])[0] == "NOT CAUGHT"
    for code, tests, unloaded in ((2, [], ["SyntaxError: invalid syntax"]), (1, [failed], ["NameError: x"]),
                                  (1, [("test_a", "NameError: name 'x' is not defined")], []),
                                  (4, [], []), (5, [], []), (1, [], []), (0, [failed], [])):
        assert break_steps.judge(code, tests, unloaded)[0] == "ERROR"
    watch = break_steps.Watch()
    for when in "setup", "call", "teardown":  # a run that breaks before a test begins is no catch
        watch.pytest_runtest_logreport(types.SimpleNamespace(
            failed=True, when=when, nodeid=f"test_three.py::test_{when}", longrepr="KeyError: 299"))
    assert watch.failed == [("test_call", "KeyError: 299")] and len(watch.unloaded) == 2


def test_a_timed_run_carries_on_from_the_next_list(ready, monkeypatch):
    folder, args = ready
    calls, real, scan_list = [], run.scan, run.scan_list

    def scan(work):
        calls.append(1)
        if len(calls) == 5:
            sys.exit(3)
        return real(work)

    def part():
        monkeypatch.setattr(run, "scan_list", scan_list)
        time_full.scan_all(pathlib.Path(args[0]), folder / "new", args[2:], folder / "saved.jsonl", "key")

    monkeypatch.setattr(break_steps, "real_usage", stand_in.plenty)
    monkeypatch.setattr(run, "scan", scan)
    with pytest.raises(SystemExit):
        part()
    assert not left_in(folder / "new")
    part()
    assert len(calls) == 301  # the list it stopped on ran twice
    read.main([str(folder / "new")])


def test_the_ten_timed_lists_go_in_even_steps_from_the_fewest_matches_to_the_most(tmp_path, monkeypatch, capsys):
    squares = {number: number * number for number in range(1, 301)}  # even steps in size, not in rank
    assert time_full.choose(squares) == [1, 100, 141, 173, 200, 224, 245, 265, 283, 300]
    assert len(set(time_full.choose(dict.fromkeys(squares, 7)))) == 10
    lists, new, *tables = make(tmp_path.resolve())
    monkeypatch.setattr(break_steps, "real_usage", stand_in.plenty)
    monkeypatch.setattr(run, "scan_list", run.scan_list)  # put back afterwards
    sizes = time_full.matches(pathlib.Path(lists), tables)
    ten, saved = time_full.choose(sizes), tmp_path / "saved.jsonl"
    assert len(sizes) == 300 and len(set(ten)) == 10
    assert min(sizes.values()) == sizes[ten[0]] < sizes[ten[-1]] == max(sizes.values())
    time_full.scan_ten(pathlib.Path(lists), pathlib.Path(new), tables, saved, "key")
    entries = {entry["list"]: entry["facts"] for entry in break_steps.load(saved, "key")}
    assert entries.keys() == set(ten) - {300}
    for number, facts in entries.items():  # the count made beforehand is the scan's own
        assert f"\nHits: {sizes[number]} (" in facts[4]
    out = capsys.readouterr().out
    assert [int(number) for number in re.findall(r"^list (\d+): ", out, re.MULTILINE)] == ten
    assert re.search(r"== ten lists: shortest [\d.]+ seconds, longest [\d.]+, average [\d.]+\n", out)
    assert not pathlib.Path(new).exists()


def test_both_stop_with_exit_code_4_under_40_gb(ready, monkeypatch):
    folder, args = ready
    monkeypatch.setattr(run, "scan_list", run.scan_list)  # put back afterwards
    monkeypatch.setattr(run, "scan", never)
    monkeypatch.setattr(break_steps, "real_usage", lambda path: stand_in.Usage(9e12, 1, 40.0e9))
    break_steps.room()
    monkeypatch.setattr(break_steps, "real_usage", lambda path: stand_in.Usage(9e12, 1, 39.9e9))
    with pytest.raises(SystemExit) as stop:
        break_steps.room()
    assert stop.value.code == 4
    with pytest.raises(SystemExit) as stop:
        time_full.scan_all(pathlib.Path(args[0]), folder / "new", args[2:], folder / "saved.jsonl", "key")
    assert stop.value.code == 4 and not left_in(folder / "new")


# The three that start programs. The breaks don't use them.

def test_real_process_and_this_one_give_the_same_report_byte_for_byte(tmp_path, monkeypatch):
    for name, lines in {"rates.txt": ["percent", *RATES], "tolls.txt": [t.replace(",", "") for t in TOLLS],
                        "notes.md": [prose(4, [*RATES, *TOLLS] * 20)], "words.md": ["no digits here"],
                        "sources.txt": ["rates.txt", "tolls.txt"], "targets.txt": ["notes.md", "words.md"]}.items():
        (tmp_path / name).write_text("\n".join(lines) + "\n")
    here = run.scan(tmp_path)
    with monkeypatch.context() as patch:
        patch.setattr(run, "subprocess", subprocess)
        there = run.scan(tmp_path)
        (tmp_path / "targets.txt").unlink()
        assert run.scan(tmp_path) == (2, "", b"")
    assert run.scan(tmp_path) == (2, "", b"")
    assert here == there and here[0] == 1  # one file has no numbers
    assert len(json.loads(here[2])["hits"]) >= 640 and len(here[2]) > 65_536  # more than a pipe holds


DRIVER = ("import pathlib, shutil, signal, sys, run_scan as run, stand_in; shutil.disk_usage = stand_in.plenty; "
          "signal.signal(signal.SIGHUP, signal.SIG_DFL); run.SCAN = pathlib.Path(sys.argv[1]); run.main(sys.argv[2:])")


def test_real_process_stops_at_once_on_each_signal(ready):
    folder, args = ready
    slow = folder / "slow.py"  # in place of the scan
    slow.write_text("import pathlib, time\npathlib.Path('started').touch()\ntime.sleep(30)\n")
    for sent in SIGNALS:
        new, end = folder / sent.name, time.monotonic() + 60
        process = subprocess.Popen([sys.executable, "-c", DRIVER, slow, args[0], new, args[2]], cwd=HERE,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True)
        try:
            while not (new / "work" / "started").exists():
                assert process.poll() is None and time.monotonic() < end
                time.sleep(0.05)
            process.send_signal(sent)
            _, said = process.communicate(timeout=20)  # a hang shows as TimeoutExpired
        finally:
            process.kill()
        assert process.returncode == 1 and f"Stopped by {sent.name}" in said
        assert not left_in(new)


def test_real_process_for_each_command_line(tmp_path):
    folder = tmp_path.resolve() / "w"
    args = make(folder)

    def call(name, *more):
        return subprocess.run([sys.executable, HERE / name, *more], capture_output=True, text=True,
                              check=True, cwd=tmp_path).stdout

    out = call("build_lists.py", folder / "figures.json", folder / "again", "--seed", "71")
    assert digest(folder / "again" / "manifest.csv") == digest(folder / "lists" / "manifest.csv")
    out += call("stand_in.py", "run_scan.py", *args)  # its 300 scans run inside that one program
    out += call("read_scan.py", args[1]) + call("read_scan.py", args[1])
    assert "Finished: 7 files, 5 records, 300 lists" in out and "Second reader" in out
    assert shown(out, [*TOLLS, *RATES]) == []
    assert {p.name for p in tmp_path.iterdir()} == {"w"}
