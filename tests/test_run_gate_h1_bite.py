"""Tests of the H1 gate's bite check, on invented numbers only."""

import ast
import contextlib
import dataclasses
import errno
import fcntl
import hashlib
import importlib.metadata
import importlib.util
import json
import math
import os
import platform
import re
import stat
import subprocess
import sys
import sysconfig
import tempfile
import textwrap
import warnings
from fractions import Fraction
from pathlib import Path
from types import SimpleNamespace
from typing import NamedTuple

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

HERE = Path(__file__).resolve().parent
PROGRAM = next(
    path
    for path in (
        HERE / "run_gate_h1_bite.py",
        HERE.parent / "scripts" / "run_gate_h1_bite.py",
    )
    if path.is_file()
)


def load(path):
    spec = importlib.util.spec_from_file_location("run_gate_h1_bite", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


bite = load(PROGRAM)

POINTER = (
    "https://github.com/PolicyEngine/microcosm-dynamics/issues/42"
    "#issuecomment-1234567890"
)
LONG = {
    "E": ("/corr_2006_T35", "/corr_2006_1996"),
    "P": ("/corr_2022_M", "/corr_lag10"),
}
TAU = 0.0625
#: One long correlation of each arm that gates, and one that doesn't.
GATING = {"E": "E/w30_49/corr_2006_T35", "P": "P/w_divsep/corr_lag10"}
NOT_GATING = {"E": "E/w50_69/corr_2006_1996", "P": "P/w_widowed/corr_lag10"}
FILES = {
    ("epuf", "EPUF2006_ANNUAL.csv"): b"invented annual rows\n",
    ("psid", "family/2023/FAM2023ER.txt"): b"invented family rows\n",
    ("psid", "individual/IND2023ER.txt"): b"invented people\n",
    ("fill", "odd.bin"): b"invented fill\n",
    ("fill", "pre.bin"): b"another invented fill\n",
}


#: Where this environment keeps its packages.
OWN_FOLDER = Path(sysconfig.get_path("purelib")).resolve()


def digest(content):
    return hashlib.sha256(content).hexdigest()


def long_cells(arm):
    return [c for c in bite.CELLS[arm] if c.endswith(LONG[arm])]


# --------------------------------------------------------------------------
# The invented records
# --------------------------------------------------------------------------
def floor_cell(name):
    statistic = name.rpartition("/")[2]
    true, tau, limit = 0.25, 0.03125, 0.05
    if statistic.startswith("corr"):
        true, tau, limit = 0.5, TAU, 0.1
    elif statistic.startswith("PIAx"):
        true, tau, limit = 1200.0, 0.03125, 0.1
    elif statistic.startswith("M_"):
        true, tau, limit = 40000.0, 4000.0, 6000.0
    return {
        "cell": name,
        "gap": "log_ratio" if statistic.startswith("PIAx") else "difference",
        "true_value": true,
        "events": 400,
        "spread": 0.01,
        "sufficient": True,
        "tau": tau,
        "limit": limit,
        "gates": True,
        "reason": "",
        "removed_at": None,
        "smallest_error": tau * 1.25,
    }


def not_sufficient(cell):
    cell.update(sufficient=False, gates=False, reason="not sufficient")
    cell.update(tau=None, smallest_error=None, removed_at=None)


def over_its_limit(cell):
    cell.update(gates=False, reason="over its limit", smallest_error=None)
    cell.update(tau=cell["limit"] * 1.25)
    if cell["cell"].startswith("P/"):
        cell.update(removed_at=1)


def entry(source, path, /, **more):
    content = FILES[source, path]
    found = {"path": path, "bytes": len(content), "sha256": digest(content)}
    return {**found, **more}


def floor_record():
    """An invented floor record of 150 cells, a few of which don't gate."""
    cells = {name: floor_cell(name) for name in bite.ALL_CELLS}
    not_sufficient(cells["E/m30_49/Q40_share"])
    over_its_limit(cells[NOT_GATING["E"]])
    over_its_limit(cells["P/w_never/M_p50"])
    for name, cell in cells.items():
        if "_widowed/" in name:
            not_sufficient(cell)
        if name.startswith("P/m_widowed/corr"):
            small = "fewer than 10"
            cell.update(true_value=small, events=small, spread=small)
    e_cells = [cells[name] for name in bite.CELLS["E"]]
    return {
        "schema": "gate_h1_floor_record.v1",
        "commit": "f" * 40,
        "computer": digest(b"any computer"),
        "software": dict(bite.RULES.software),
        "files": [
            entry("epuf", "EPUF2006_ANNUAL.csv", source="epuf"),
            entry("psid", "family/2023/FAM2023ER.txt", source="psid"),
        ],
        "arm_e": {
            "J": sum(cell["sufficient"] for cell in e_cells),
            "z": 3.25,
            "groups": [
                {"group": group, "N": 70000, "m": 1200.5}
                for group in ("m30_49", "m50_69", "w30_49", "w50_69")
            ],
            "cells": e_cells,
        },
        "arm_p": {
            "F": 6400,
            "K": 3.5,
            "cells": [cells[name] for name in bite.CELLS["P"]],
        },
    }


def by_name(record):
    cells = record["arm_e"]["cells"] + record["arm_p"]["cells"]
    return {cell["cell"]: cell for cell in cells}


def refit_record(computer):
    fills = [entry("fill", name) for name in ("odd.bin", "pre.bin")]
    named = [{"file": f["path"], "sha256": f["sha256"]} for f in fills]
    code = (
        "src/populace_dynamics/estimates/epuf_fill.py",
        "src/populace_dynamics/harness/epuf_fill_gate.py",
        "src/populace_dynamics/harness/epuf_operator.py",
        "scripts/fit_epuf_fills.py",
    )
    return {
        "schema": "gate_h1_refit_record.v1",
        "commit": "e" * 40,
        "computer": computer,
        "software": dict(bite.RULES.software),
        "fills": {"odd_forest": named[0], "pre_donor": named[1]},
        "donor_file": {"file": "donor.npz", "sha256": digest(b"donor")},
        "donor_record": {"file": "donor.json", "sha256": digest(b"record")},
        "code_sha256": {path: digest(path.encode()) for path in code},
    }


# --------------------------------------------------------------------------
# An invented computer, with an invented scorer
# --------------------------------------------------------------------------
def scored(name, gap=0.0, people=40, true=0.5):
    """A cell with the same gap in each of its pairs."""
    pairs = 1 if name.startswith("E/") else 5
    return bite.ScoredCell(name, people, [[true + gap, true]] * pairs)


class Strawman:
    def __init__(self, world):
        self.world = world

    def files(self):
        self.world.file_calls += 1
        return self.world.opened

    def cell(self, name):
        if name == self.world.stop_at:
            raise RuntimeError(self.world.error_text)
        return self.world.scores[name]


class Result(NamedTuple):
    code: int
    out: str
    err: str
    folder: Path

    def lines(self, start):
        lines = self.out.splitlines()
        return [line for line in lines if line.startswith(start)]

    def saved(self, name="cells"):
        path = self.folder / f"gate-h1-bite-{name}.jsonl"
        lines = path.read_text().splitlines()
        found = [content(json.loads(line)) for line in lines]
        if name == "cells":
            assert found.pop(0) == {"start": self.start_id()}
        return found

    def start(self):
        path = self.folder / "gate-h1-bite-start.json"
        return content(json.loads(path.read_text()))

    def start_id(self):
        """Out of the cells file, if the start stopped before its own."""
        if (self.folder / "gate-h1-bite-start.json").exists():
            return self.start()["id"]
        path = self.folder / "gate-h1-bite-cells.jsonl"
        return content(json.loads(path.read_text().splitlines()[0]))["start"]


def content(line):
    """What a saved line holds, without its seal."""
    return line["saved"]


def seal_of(name, before, value):
    line = json.dumps([name, before, value], sort_keys=True)
    return digest(line.encode())


def save_again(result, start=None, cells=None, verdicts=None, opening=None):
    """Put other lines into a start's folder, with seals that fit.

    Another version of the program could have saved them. So these tests
    reach the checks behind the seals.
    """
    if start is None:
        start = result.start()
    if cells is None:
        cells = result.saved()
    path = result.folder / bite.VERDICT_FILE
    if verdicts is None and path.exists():
        verdicts = result.saved("verdict")
    first = seal_of(bite.START_FILE, "", start)
    if opening is None:
        opening = [{"start": start["id"]}]
    for name, before, values in (
        (bite.START_FILE, "", [start]),
        (bite.CELLS_FILE, first, opening + cells),
        (bite.VERDICT_FILE, first, verdicts),
    ):
        if values is not None:
            text = ""
            for value in values:
                before = seal_of(name, before, value)
                text += json.dumps({"seal": before, "saved": value}) + "\n"
            (result.folder / name).write_text(text)


class World:
    """Everything the program meets. A test changes a part and runs it."""

    def __init__(self, folder, pages, patch):
        self.folder, self.pages = folder, pages
        self.commit = "a" * 40
        self.computer = digest(b"this computer")
        self.versions = dict(bite.RULES.software)
        self.floor = floor_record()
        self.refit = refit_record(self.computer)
        self.list = [
            entry("psid", "family/2023/FAM2023ER.txt"),
            entry("psid", "individual/IND2023ER.txt"),
        ]
        self.dirs = {}
        for source in ("epuf", "psid", "fill"):
            self.dirs[source] = folder / source
        for (source, path), content in FILES.items():
            file = self.dirs[source] / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(content)
        self.opened = [
            bite.OpenedFile(path, source, len(content), digest(content))
            for (source, path), content in FILES.items()
        ]
        self.scores = {name: scored(name) for name in bite.ALL_CELLS}
        self.set_long("E", -0.25)
        self.set_long("P", -0.25)
        self.stop_at, self.error_text = None, "an invented error"
        self.asked = self.file_calls = self.starts = 0
        patch.setattr(bite, "clean_commit", lambda: self.commit)
        patch.setattr(bite, "installed_version", lambda n: self.versions[n])
        #: What it finds when it imports the packages.
        self.modules = {
            module: SimpleNamespace(
                __version__=self.versions[package],
                __file__=str(OWN_FOLDER / module / "__init__.py"),
            )
            for package, module in bite.MODULES.items()
        }
        patch.setattr(bite, "import_module", self.import_module)
        patch.setattr(bite, "computer_id", lambda: self.computer)
        patch.setattr(bite.os, "fsync", lambda number: None)

    def set_long(self, arm, gap):
        for name in long_cells(arm):
            self.scores[name] = scored(name, gap)

    def import_module(self, name):
        found = self.modules[name]
        if isinstance(found, Exception):
            raise found
        return found

    def make_scorer(self, options):
        self.asked += 1
        return Strawman(self)

    def page(self, value):
        """A file that holds a page, written once for all tests."""
        if not isinstance(value, bytes):
            value = json.dumps(value).encode() + b"\n"
        path = self.pages / f"{digest(value)}.json"
        if not path.exists():
            path.write_bytes(value)
        return path

    def amendment(self, reason, seen, /, may_change=(), before="none", **more):
        value = {
            "comment": POINTER,
            "reason": reason,
            "cells_seen": seen,
            "cells_may_change": list(may_change),
            "verdict_before": before,
        }
        return self.page({**value, **more})

    def command(self, *start, stop_after=None, **changes):
        """The arguments of the next start, and its output folder."""
        self.starts += 1
        self.stop_at = None
        if stop_after is not None:
            self.stop_at = bite.ALL_CELLS[stop_after]
        options = {
            "floor_record": self.page(self.floor),
            "refit_record": self.page(self.refit),
            "fill_dir": self.dirs["fill"],
            "epuf_dir": self.dirs["epuf"],
            "psid_dir": self.dirs["psid"],
            "psid_list": self.page(self.list),
            "pointer": POINTER,
            "commit": self.commit,
            "out_dir": self.folder / f"out-{self.starts}",
            **changes,
        }
        arguments = [str(part) for part in start or ["--first-start"]]
        for name, value in options.items():
            if value is not None:
                arguments += [f"--{name.replace('_', '-')}", str(value)]
        return arguments, Path(options["out_dir"] or self.folder / "none")

    def run(self, *start, stop_after=None, **changes):
        arguments, folder = self.command(
            *start, stop_after=stop_after, **changes
        )
        return Result(*self.start_here(arguments, self.make_scorer), folder)

    def start_here(self, *arguments):
        """Run the program in this process, and give both outputs back."""
        paths = [self.folder / f"output-{number}" for number in (1, 2)]
        kept, copies, hide = (os.dup(1), os.dup(2)), [], bite.hide_outputs

        def noted_hide():
            copies.extend(hide())
            return tuple(copies)

        try:
            for number, path in enumerate(paths, start=1):
                file = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
                os.dup2(file, number)
                os.close(file)
            with (
                open(1, "w", closefd=False) as out,
                open(2, "w", closefd=False) as err,
                pytest.MonkeyPatch.context() as patch,
            ):
                patch.setattr(sys, "stdout", out)
                patch.setattr(sys, "stderr", err)
                patch.setattr(bite, "hide_outputs", noted_hide)
                try:
                    code = bite.main(*arguments)
                except (KeyboardInterrupt, SystemExit):
                    # Pytest would stop at it, and no test would have a name.
                    raise AssertionError("an interrupt got out") from None
        finally:
            for number, copy in enumerate(kept, start=1):
                os.dup2(copy, number)
            for copy in (*kept, *copies):
                os.close(copy)
        return code, *(path.read_text() for path in paths)

    def refuses(self, sentence, *start, **changes):
        """Check that a start is refused before the scorer is asked."""
        asked = self.asked
        old = changes.get("out_dir")
        old = old is not None and old.exists()
        result = self.run(*start, **changes)
        assert result.code == 1
        assert result.out == ""
        assert result.err.startswith("stopped: ")
        assert result.err.count("\n") == 1
        assert sentence in result.err
        assert self.asked == asked
        assert result.folder.exists() == old
        assert not (result.folder / "gate-h1-bite-start.json").exists()


@pytest.fixture(scope="session")
def pages(tmp_path_factory):
    return tmp_path_factory.mktemp("pages")


@pytest.fixture
def world(tmp_path, pages, monkeypatch):
    return World(tmp_path, pages, monkeypatch)


@contextlib.contextmanager
def new_world(pages):
    """A world for one example of a property test."""
    with (
        tempfile.TemporaryDirectory() as folder,
        pytest.MonkeyPatch.context() as patch,
    ):
        yield World(Path(folder), pages, patch)


# --------------------------------------------------------------------------
# The verdict
# --------------------------------------------------------------------------
def test_a_miss_in_each_arm_meets_the_check(world):
    result = world.run()
    assert (result.code, result.err) == (0, "")
    assert [line["cell"] for line in result.saved()] == bite.ALL_CELLS
    assert result.lines("arm") == ["arm E: met", "arm P: met"]
    assert result.lines("check") == ["check: met"]
    assert result.out.splitlines()[-1] == "check: met"
    assert result.saved("verdict") == [
        {
            "arm": "E",
            "met": True,
            "largest_miss_in_margins": 0.25 / 0.09375,
            "small": False,
            "strawman": True,
        },
        {
            "arm": "P",
            "met": True,
            "largest_miss_in_margins": 2.0,
            "small": False,
            "strawman": True,
        },
    ]


@pytest.mark.parametrize("arm", ["E", "P"])
def test_a_miss_in_another_cell_alone_does_not_pass(world, arm):
    world.set_long(arm, 0.0)
    others = [c for c in bite.CELLS[arm] if c.endswith(("/Z_mean", "Zr_mean"))]
    for name in others:
        world.scores[name] = scored(name, -0.375)
    result = world.run()
    assert result.code == 2
    assert result.lines(f"arm {arm}")[0].startswith(f"arm {arm}: failed")
    reported = [c for c in others if by_name(world.floor)[c]["gates"]]
    for name in reported:
        line = result.lines(f"cell {name}:")[0]
        assert line.endswith("beyond the margin yes; can count no")


@pytest.mark.parametrize(("arm", "margin"), [("E", 0.09375), ("P", 0.125)])
def test_a_gap_at_the_margin_is_no_miss_and_one_just_over_is(
    world, arm, margin
):
    name = GATING[arm]
    world.set_long(arm, 0.0)
    world.scores[name] = scored(name, -margin)
    result = world.run()
    assert result.code == 2
    assert result.lines(f"arm {arm}")[0].endswith("margin 1.0")
    pairs = [[math.nextafter(0.5 - margin, 0), 0.5]] * (1 if arm == "E" else 5)
    world.scores[name] = bite.ScoredCell(name, 40, pairs)
    assert world.run().code == 0


@pytest.mark.parametrize("arm", ["E", "P"])
def test_an_undefined_value_does_not_cancel_a_miss_elsewhere(world, arm):
    first, *_, last = [c for c in long_cells(arm) if c != NOT_GATING[arm]]
    world.set_long(arm, 0.0)
    world.scores[last] = scored(last, -0.25)
    values = [list(pair) for pair in world.scores[first].values]
    values[-1][0] = float("nan")
    world.scores[first] = bite.ScoredCell(first, 40, values)
    result = world.run()
    assert result.code == 0
    line = result.lines(f"cell {first}:")[0]
    assert "gap undefined;" in line
    assert "beyond the margin undefined" in line


@pytest.mark.parametrize("arm", ["E", "P"])
@pytest.mark.parametrize(
    ("undefined", "side"),
    [(None, 0), (float("nan"), 0), (float("-inf"), 0), (None, 1)],
)
def test_an_undefined_value_in_every_long_correlation_fails(
    world, arm, undefined, side
):
    for name in long_cells(arm):
        values = [list(pair) for pair in world.scores[name].values]
        values[-1][side] = undefined
        world.scores[name] = bite.ScoredCell(name, 40, values)
    result = world.run()
    assert result.code == 2
    whose = "true or strawman's" if side else "strawman's"
    assert result.lines(f"arm {arm}") == [
        f"arm {arm}: failed; the {whose} value is undefined in every cell "
        "that counts"
    ]
    verdict = result.saved("verdict")["EP".index(arm)]
    assert verdict["largest_miss_in_margins"] is None


def test_the_report_blames_the_strawman_only_for_its_own_values():
    floor = by_name(floor_record())
    saved = {
        name: {
            "cell": name,
            "gap": "difference",
            "people": 40,
            "values": [[None, 0.5]] * 5,
        }
        for name in long_cells("P")
    }
    page = bite.rules_page(floor, bite.RULES)
    verdict = bite.judge_arm("P", saved, floor, page)
    assert "the strawman's value" in bite.verdict_text(verdict, 10)
    # In one cell the true value is undefined, and the strawman's isn't.
    saved[GATING["P"]]["values"] = [[0.5, None]] * 5
    verdict = bite.judge_arm("P", saved, floor, page)
    assert "true or strawman's" in bite.verdict_text(verdict, 10)


@pytest.mark.parametrize("arm", ["E", "P"])
def test_a_long_correlation_that_does_not_gate_cannot_pass(world, arm):
    world.set_long(arm, 0.0)
    name = NOT_GATING[arm]
    world.scores[name] = scored(name, -0.5)
    result = world.run()
    assert result.code == 2
    assert "gates no" in result.lines(f"cell {name}:")[0]
    assert result.lines(f"cell {name}:")[0].endswith("can count no")


def test_each_arm_uses_its_own_margin(world):
    # 1.75 tolerances lie between the two margins.
    world.set_long("E", -1.75 * TAU)
    world.set_long("P", -1.75 * TAU)
    result = world.run()
    assert result.code == 2
    assert result.lines("arm E") == ["arm E: met"]
    assert result.lines("arm P") == [
        "arm P: failed; largest gap over margin 0.875"
    ]


@pytest.mark.parametrize(("failing", "other"), [("E", "P"), ("P", "E")])
def test_a_miss_in_one_arm_does_not_pass_the_other(world, failing, other):
    world.set_long(failing, TAU / 2)
    result = world.run()
    assert result.code == 2
    assert result.lines(f"arm {failing}")[0].startswith(
        f"arm {failing}: failed; largest gap over margin 0."
    )
    assert result.lines(f"arm {other}") == [f"arm {other}: met"]
    assert result.lines("check") == ["check: failed"]
    assert len(result.saved()) == 150


def test_arm_p_takes_the_mean_of_five_gaps(world):
    world.set_long("P", 0.0)
    name = GATING["P"]
    # One fold misses by far. The mean of the five gaps is 0.1, no miss.
    values = [[0.0, 0.5]] + [[0.5, 0.5]] * 4
    world.scores[name] = bite.ScoredCell(name, 40, values)
    result = world.run()
    assert result.code == 2
    assert "gap -0.1;" in result.lines(f"cell {name}:")[0]


def test_the_gap_of_a_percentile_is_a_log_ratio(world):
    names = bite.CELLS["E"][:4]
    for name, pair in zip(
        names,
        ([600.0, 1200.0], [0.0, 1200.0], [5.0, 0.0], [-1.0, 5.0]),
        strict=True,
    ):
        world.scores[name] = bite.ScoredCell(name, 40, [pair])
    result = world.run()
    shown = [line.split("gap ")[1] for line in result.lines("cell")[:4]]
    assert shown[0].startswith(f"{math.log(0.5)!r}; ")
    assert shown[1].startswith("-inf; ")
    assert "beyond the margin yes" in shown[1]
    assert shown[2].startswith("undefined; ")
    assert shown[3].startswith("undefined; ")


def test_the_verdict_is_saved_and_printed_after_the_last_cell_that_counts(
    world,
):
    result = world.run()
    assert [line["arm"] for line in result.saved("verdict")] == ["E", "P"]
    out = result.out.splitlines()
    for arm, last in (
        ("E", "E/w50_69/corr_2006_T35"),
        ("P", "P/w_not_disabled/corr_lag10"),
    ):
        assert out[out.index(f"arm {arm}: met") - 1].startswith(
            f"cell {last}:"
        )


def test_a_failed_arm_e_fails_the_check_even_if_arm_p_never_runs(world):
    world.set_long("E", 0.0)
    first = world.run(stop_after=44)
    assert first.code == 1
    assert first.lines("arm")[0].startswith("arm E: failed")
    assert first.saved("verdict")[0]["met"] is False
    world.set_long("E", -0.25)
    world.refuses("has failed before", "--earlier", first.folder)


# --------------------------------------------------------------------------
# The command, and the checks before any cell
# --------------------------------------------------------------------------
PATHS = [
    "floor_record",
    "refit_record",
    "fill_dir",
    "epuf_dir",
    "psid_dir",
    "psid_list",
    "out_dir",
]


@pytest.mark.parametrize("missing", [*PATHS, "pointer", "commit"])
def test_a_run_without_one_option_refuses(world, missing):
    world.refuses("The command takes --floor-record", **{missing: None})


@pytest.mark.parametrize(
    "start",
    [
        ["--first-start", "--colour", "blue-7731"],
        ["--first-start", "--cells-lost"],
        ["--printed", "print-7731"],
        ["--first-start", "--first"],
        ["--first-start", "--help"],
    ],
)
def test_an_unknown_option_or_two_starts_refuse_without_a_value(world, start):
    world.refuses("The command takes --floor-record", *start)
    assert "7731" not in world.run(*start).err


def test_the_command_line_has_no_scorer_and_opens_nothing(world):
    arguments = ["--first-start", "--pointer", "p", "--commit", "c"]
    for name in PATHS:
        arguments += [f"--{name.replace('_', '-')}", "/nowhere/at-all"]
    code, out, err = world.start_here(arguments)
    assert (code, out) == (1, "")
    assert err == (
        "stopped: The strawman's scorer isn't built yet, so the check can't "
        "run.\n"
    )


def test_the_program_imports_only_the_standard_library_and_names_no_data():
    source = PROGRAM.read_text()
    for word in ("Path.home", "expanduser", "Users/"):
        assert word not in source
    tree = ast.parse(source)
    modules, paths = set(), set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            modules |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom):
            modules.add(node.module)
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if node.value.startswith("~") or node.value.count("/") > 1:
                paths.add(node.value.split()[0])
    roots = {name.partition(".")[0] for name in modules}
    assert roots <= sys.stdlib_module_names
    assert {path for path in paths if path.startswith(("/", "~"))} == {
        "/dev/fd",
        "/etc/machine-id",
        "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
        "/usr/sbin/ioreg",
    }


@pytest.mark.parametrize(
    "pointer",
    [
        POINTER.replace("42", "43"),
        POINTER.replace("microcosm-dynamics", "microcosm"),
        POINTER.replace("https", "http"),
        POINTER.partition("#")[0],
        POINTER + "x",
        POINTER + "\n",
        "see " + POINTER,
    ],
)
def test_a_pointer_that_is_no_comment_on_issue_42_refuses(world, pointer):
    world.refuses("The pointer isn't", pointer=pointer)


@pytest.mark.parametrize("commit", ["a" * 39, "A" * 40, "b" * 40, "HEAD"])
def test_a_commit_that_is_not_the_full_sha_of_head_refuses(world, commit):
    world.refuses("The commit isn't the full SHA", commit=commit)


def test_git_gives_the_commit_and_refuses_a_dirty_tree(tmp_path, monkeypatch):
    repository = tmp_path / "repository"
    (repository / "scripts").mkdir(parents=True)
    (repository / "page.txt").write_text("invented\n")

    def git(*arguments):
        done = subprocess.run(
            ["git", "-c", "user.name=T", "-c", "user.email=t@example.org"]
            + ["-C", str(repository), *arguments],
            env=bite.GIT_ENVIRONMENT,
            check=True,
            capture_output=True,
        )
        return done.stdout.decode().strip()

    git("init")
    git("add", "page.txt")
    git("commit", "-m", "An invented page")
    monkeypatch.setattr(bite, "REPOSITORY", repository / "scripts")
    commit = bite.clean_commit()
    assert bite.is_commit(commit)
    assert commit == git("rev-parse", "HEAD")
    # A tracked file that has changed, first as it is and then staged.
    (repository / "page.txt").write_text("another invented page\n")
    with pytest.raises(bite.Refusal, match="is not clean"):
        bite.clean_commit()
    git("add", "page.txt")
    with pytest.raises(bite.Refusal, match="is not clean"):
        bite.clean_commit()
    git("commit", "-m", "Another invented page")
    assert bite.clean_commit() == git("rev-parse", "HEAD") != commit
    (repository / "new.txt").write_text("invented\n")
    with pytest.raises(bite.Refusal, match="is not clean"):
        bite.clean_commit()
    monkeypatch.setattr(bite, "REPOSITORY", tmp_path / "nowhere")
    with pytest.raises(bite.Refusal, match="Git could not read"):
        bite.clean_commit()


@pytest.mark.parametrize("name", list(dict(bite.RULES.software)))
def test_one_wrong_version_of_the_six_refuses(world, name):
    world.versions[name] = "0.0.1"
    world.refuses("isn't in the six versions")


def test_versions_come_from_the_package_metadata():
    assert bite.installed_version("python") == platform.python_version()
    found = importlib.metadata.version("pytest")
    assert bite.installed_version("pytest") == found
    assert bite.installed_version("no-such-package-7731") == "missing"


def test_the_computers_id_is_a_hash_of_the_hardware_id(tmp_path, monkeypatch):
    salt = b"populace_dynamics.history_attachment.computer.v1|"
    file = tmp_path / "machine-id"
    file.write_text("0123456789abcdef0123456789abcdef\n")
    monkeypatch.setattr(bite, "MACHINE_ID", file)
    monkeypatch.setattr(bite.sys, "platform", "linux")
    expected = digest(salt + b"0123456789abcdef0123456789abcdef")
    assert bite.computer_id() == expected
    file.write_text("\n")
    with pytest.raises(bite.Refusal, match="id can't be read"):
        bite.computer_id()
    monkeypatch.setattr(bite, "MACHINE_ID", tmp_path / "nothing")
    with pytest.raises(bite.Refusal, match="id can't be read"):
        bite.computer_id()

    mac = "01234567-89AB-CDEF-0123-456789ABCDEF"
    listing = f'    "IOPlatformUUID" = "{mac}"\n'.encode()
    monkeypatch.setattr(bite.sys, "platform", "darwin")
    monkeypatch.setattr(
        bite.subprocess, "run", lambda *a, **k: SimpleNamespace(stdout=listing)
    )
    assert bite.computer_id() == digest(salt + mac.encode())


def test_a_computer_without_an_id_refuses(world, monkeypatch):
    def unreadable():
        raise bite.Refusal("The computer's id can't be read.")

    monkeypatch.setattr(bite, "computer_id", unreadable)
    world.refuses("id can't be read")


def test_the_output_folder_must_be_new_with_a_parent_and_outside_git(world):
    old = world.folder / "old"
    old.mkdir()
    world.refuses("already exists", out_dir=old)
    world.refuses("doesn't exist", out_dir=world.folder / "no" / "out")
    (old / ".git").mkdir()
    (old / "inner").mkdir()
    world.refuses("inside a git", out_dir=old / "out")
    world.refuses("inside a git", out_dir=old / "inner" / "out")
    # A link that leads into the work tree, and one that leads nowhere.
    (world.folder / "link").symlink_to(old / "inner")
    world.refuses("inside a git", out_dir=world.folder / "link" / "out")
    (world.folder / "dangling").symlink_to(world.folder / "nothing")
    world.refuses("already exists", out_dir=world.folder / "dangling")
    # In a linked work tree .git is a file.
    linked = world.folder / "linked"
    linked.mkdir()
    (linked / ".git").write_text("gitdir: invented\n")
    world.refuses("inside a git", out_dir=linked / "out")


def test_the_output_folder_is_never_inside_the_earlier_one(world):
    first = world.run(stop_after=3)
    out_dir = first.folder / "out"
    world.refuses(
        "inside the earlier", "--earlier", first.folder, out_dir=out_dir
    )


def change(name, **fields):
    return lambda floor: by_name(floor)[name].update(fields)


def swap(floor):
    cells = floor["arm_p"]["cells"]
    cells[0], cells[1] = cells[1], cells[0]


BROKEN_FLOORS = {
    "no field": lambda f: f.pop("commit"),
    "extra field": lambda f: f.update(note="x"),
    "schema": lambda f: f.update(schema="gate_h1_floor_record_published.v1"),
    "commit": lambda f: f.update(commit="f" * 39),
    "count": lambda f: f["arm_e"].update(J=44),
    "true is no count": lambda f: f["arm_p"].update(F=True),
    "text is no number": lambda f: f["arm_p"].update(K="3.5"),
    "groups": lambda f: f["arm_e"]["groups"].reverse(),
    "missing cell": lambda f: f["arm_p"]["cells"].pop(),
    "order": swap,
    "repeated": lambda f: f["arm_p"]["cells"].append(f["arm_p"]["cells"][0]),
    "file twice": lambda f: f["files"].append(f["files"][0]),
    "path leaves": lambda f: f["files"][0].update(path="../x.csv"),
    "cell field": lambda f: f["arm_e"]["cells"][0].pop("limit"),
    "gap kind": change("E/m30_49/PIAx_p50", gap="difference"),
    "gates, not sufficient": change("E/m30_49/PIAx_p50", sufficient=False),
    "gates over its limit": change("P/m_married/M_p50", tau=6000.5),
    "gates at zero": change("E/m30_49/Z_mean", tau=0.0),
    "gates, no true value": change("E/m30_49/Z_mean", true_value=None),
    "gates, hidden": change("P/m_married/M_p50", true_value="fewer than 10"),
    "gates, with a reason": change("E/m30_49/Z_mean", reason="over its limit"),
    "arm E within its limit": change(
        "E/m30_49/C_mean",
        gates=False,
        reason="over its limit",
        smallest_error=None,
    ),
    "removed without a round": change("P/w_never/M_p50", removed_at=None),
    "round zero": change("P/w_never/M_p50", removed_at=0),
    "round in arm E": change(NOT_GATING["E"], removed_at=1),
    "tolerance, not sufficient": change("E/m30_49/Q40_share", tau=0.01),
}


@pytest.mark.parametrize("fault", list(BROKEN_FLOORS))
def test_a_floor_record_with_a_fault_refuses(fault):
    record = floor_record()
    assert len(bite.floor_cells(record, bite.RULES)) == 150
    BROKEN_FLOORS[fault](record)
    with pytest.raises(bite.Refusal, match="the form it must have"):
        bite.floor_cells(record, bite.RULES)


def test_a_floor_record_with_a_fault_stops_the_program(world):
    BROKEN_FLOORS["count"](world.floor)
    world.refuses("The floor build's record doesn't have the form")


BROKEN_REFITS = {
    "no field": lambda r: r.pop("donor_file"),
    "extra field": lambda r: r.update(rows=12),
    "schema": lambda r: r.update(schema="gate_h1_floor_record.v1"),
    "third fill": lambda r: r["fills"].update(x=r["fills"]["pre_donor"]),
    "one fill": lambda r: r["fills"].pop("odd_forest"),
    "same file": lambda r: r["fills"]["pre_donor"].update(file="odd.bin"),
    "hash": lambda r: r["fills"]["pre_donor"].update(sha256="0" * 63),
    "a path": lambda r: r["fills"]["pre_donor"].update(file="a/pre.bin"),
    "code": lambda r: r["code_sha256"].popitem(),
}


@pytest.mark.parametrize("fault", list(BROKEN_REFITS))
def test_a_refit_record_with_a_fault_refuses(world, fault):
    BROKEN_REFITS[fault](world.refit)
    world.refuses("The refit's record")


@pytest.mark.parametrize(
    "spoil",
    [
        lambda text: text.replace(b"3.25", b"NaN"),
        lambda text: text.replace(b"3.25", b"1e999"),
        lambda text: text.replace(b'"z":', b'"J": 43, "z":'),
        lambda text: text[:-3],
        lambda text: text + b"{}",
        lambda text: b"\xff" + text,
    ],
)
def test_a_record_that_is_not_plain_json_refuses(world, spoil):
    text = json.dumps(world.floor).encode() + b"\n"
    spoiled = spoil(text)
    assert spoiled != text
    world.refuses(
        "The floor build's record can't be read",
        floor_record=world.page(spoiled),
    )
    world.refuses(
        "The floor build's record can't be read",
        floor_record=world.folder / "nothing.json",
    )


def test_both_records_have_to_name_the_six_versions(world):
    world.floor["software"]["numpy"] = "2.5.4"
    world.refuses("The floor build's record names other versions")
    world.floor["software"]["numpy"] = "2.5.5"
    world.refit["software"]["scipy"] = "1.18.0"
    world.refuses("The refit's record names other versions")


def test_the_refits_record_has_to_name_this_computer(world):
    world.computer = digest(b"another computer")
    world.refuses("names another computer")


@pytest.mark.parametrize(
    "cells",
    [
        ["E/m50_69/PIAx_p50"],
        ["E/w30_49/Z_mean"],
        ["E/w50_69/Q20_share"],
        ["E/m30_49/corr_2006_T35", "E/m30_49/corr_2006_1996"],
        ["P/w_married/M_p50"],
        ["P/m_not_disabled/Zr_mean"],
        [
            "P/m_married/corr_2022_M",
            "P/m_married/corr_lag10",
            "P/m_not_disabled/corr_2022_M",
            "P/m_not_disabled/corr_lag10",
        ],
    ],
)
def test_a_partition_that_does_not_meet_the_lock_rule_refuses(world, cells):
    for name in cells[1:]:
        over_its_limit(by_name(world.floor)[name])
    if len(cells) > 1:
        # One of them is enough.
        bite.check_partition(by_name(world.floor), bite.RULES)
    over_its_limit(by_name(world.floor)[cells[0]])
    world.refuses(f"have to gate: {' or '.join(cells)}.")


def test_every_missing_cell_is_named_before_the_psid_list_is_read(world):
    names = ["E/m50_69/PIAx_p50", "P/w_married/M_p50"]
    for name in names:
        over_its_limit(by_name(world.floor)[name])
    world.list = "not a list"
    world.refuses(f"have to gate: {'; '.join(names)}.")


def test_a_page_that_is_not_there_refuses(world):
    nothing = world.folder / "nothing.json"
    world.refuses("The refit's record can't be read", refit_record=nothing)
    world.refuses("list of the PSID's files can't be read", psid_list=nothing)
    world.refuses(
        "The amendment can't be read", "--cells-lost", amendment=nothing
    )


@pytest.mark.parametrize(
    ("source", "path", "sentence"),
    [
        ("fill", "odd.bin", "A fill isn't the one the refit names"),
        ("fill", "pre.bin", "A fill isn't the one the refit names"),
        ("psid", "individual/IND2023ER.txt", "A PSID file isn't the one"),
        ("epuf", "EPUF2006_ANNUAL.csv", "An EPUF file isn't the floor"),
    ],
)
def test_a_file_that_is_missing_or_differs_refuses(
    world, source, path, sentence
):
    file = world.dirs[source] / path
    content = file.read_bytes()
    # The same size with another byte, then another size, then no file.
    file.write_bytes(b"X" + content[1:])
    world.refuses(sentence)
    file.write_bytes(content + b"X")
    world.refuses(sentence)
    file.unlink()
    world.refuses(sentence)


def test_a_file_of_another_size_than_its_record_says_refuses(world):
    world.list[1]["bytes"] += 1
    world.refuses("A PSID file isn't the one on the list")


def test_a_refit_record_that_gives_a_fills_size_refuses(world):
    world.refit["fills"]["odd_forest"]["bytes"] = 1
    world.refuses("The refit's record can't be read or has another form")


def test_a_psid_file_of_the_floor_build_that_is_not_listed_refuses(world):
    listed = world.list.pop(0)
    world.refuses("a PSID file that isn't on the list")
    world.list.append({**listed, "sha256": digest(b"other")})
    world.refuses("a PSID file that isn't on the list")


@pytest.mark.parametrize(
    "spoil",
    [
        lambda files: files.append(files[0]),
        lambda files: files[0].update(source="psid"),
        lambda files: files[0].pop("bytes"),
        lambda files: files[0].update(path="/etc/hosts"),
        lambda files: files[0].update(path="a\nb"),
    ],
)
def test_a_list_of_psid_files_with_a_fault_refuses(world, spoil):
    spoil(world.list)
    world.refuses("list of the PSID's files can't be read")


# --------------------------------------------------------------------------
# The scorer
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    "opened",
    [
        bite.OpenedFile("family/1968/OLD.txt", "psid", 1, digest(b"x")),
        bite.OpenedFile("EPUF2006_ANNUAL.csv", "epuf", 1, digest(b"x")),
        bite.OpenedFile("EPUF2006_ANNUAL.csv", "psid", 1, digest(b"x")),
    ],
)
def test_a_file_the_program_has_not_checked_refuses(world, opened):
    world.opened = [*world.opened, opened]
    result = world.run()
    assert (result.code, result.out) == (1, "")
    assert "hasn't checked" in result.err
    assert list(result.folder.iterdir()) == []


@pytest.mark.parametrize(("arm", "saved"), [("E", 0), ("P", 44)])
def test_the_files_are_checked_again_before_each_arms_first_cell(
    world, monkeypatch, arm, saved
):
    honest = Strawman.cell

    def opens_another(self, name):
        if name == bite.CELLS[arm][0]:
            other = bite.OpenedFile("other.txt", "psid", 1, digest(b"x"))
            self.world.opened = [*self.world.opened, other]
        return honest(self, name)

    monkeypatch.setattr(Strawman, "cell", opens_another)
    result = world.run()
    assert result.code == 1
    assert "hasn't checked" in result.err
    assert len(result.lines("cell")) == saved


@pytest.mark.parametrize(("late", "saved"), [(1, 1), (45, 45), (149, 149)])
def test_a_file_opened_after_an_arms_first_cell_stops_the_run(
    world, monkeypatch, late, saved
):
    honest = Strawman.cell

    def opens_late(self, name):
        if name == bite.ALL_CELLS[late]:
            other = bite.OpenedFile("other.txt", "psid", 1, digest(b"x"))
            self.world.opened = [*self.world.opened, other]
        return honest(self, name)

    monkeypatch.setattr(Strawman, "cell", opens_late)
    result = world.run()
    assert result.code == 1
    assert "hasn't checked" in result.err
    assert len(result.lines("cell")) == len(result.saved()) == saved
    assert result.lines("check") == []


def reorder(cells):
    cells[3], cells[4] = cells[4], cells[3]


def sixth(change):
    """Change the sixth cell of a list."""
    return lambda cells: cells.insert(5, change(cells.pop(5)))


@pytest.mark.parametrize("arm", ["E", "P"])
@pytest.mark.parametrize(
    ("spoil", "saved"),
    [
        (reorder, 3),
        (lambda cells: cells.pop(5), 5),
        (lambda cells: cells.insert(5, cells[4]), 5),
        (lambda cells: cells.pop(), -1),
        (lambda cells: cells.clear(), 0),
        (sixth(lambda c: c._replace(values=[*c.values, [0.5, 0.5]])), 5),
        (sixth(lambda c: c._replace(values=c.values[1:])), 5),
        (sixth(lambda c: c._replace(values=[[0.5]] * len(c.values))), 5),
        (sixth(lambda c: c._replace(values=[["1", 1]] * len(c.values))), 5),
        (sixth(lambda c: c._replace(values=[[True, 1]] * len(c.values))), 5),
        (sixth(lambda c: c._replace(people=-1)), 5),
        (sixth(lambda c: c._replace(people=12.5)), 5),
        (sixth(lambda c: c._replace(people=True)), 5),
    ],
)
def test_cells_other_than_the_records_stop_the_run(
    world, monkeypatch, arm, spoil, saved
):
    honest = Strawman.cell
    cells = [world.scores[name] for name in bite.CELLS[arm]]
    spoil(cells)

    def spoiled(self, name):
        if name[0] == arm:
            return cells[bite.CELLS[arm].index(name)]
        return honest(self, name)

    monkeypatch.setattr(Strawman, "cell", spoiled)
    result = world.run()
    saved %= len(bite.CELLS[arm])
    saved += 44 if arm == "P" else 0
    assert result.code == 1
    assert len(result.lines("cell")) == len(result.saved()) == saved
    assert result.lines("check") == []


def test_a_cell_is_synced_before_it_is_printed(world, monkeypatch):
    events, sizes = [], {}
    say = bite.Printer.say

    def sync(number):
        # The line has to have left the program's own buffer by now.
        file = os.fstat(number)
        if stat.S_ISDIR(file.st_mode):
            return
        grown = file.st_size > sizes.get(file.st_ino, 0)
        sizes[file.st_ino] = file.st_size
        events.append("sync" if grown else "too early")

    def note(printer, line, last=False):
        events.append(line.split()[0])
        say(printer, line, last)

    monkeypatch.setattr(bite.os, "fsync", sync)
    monkeypatch.setattr(bite.Printer, "say", note)
    assert world.run().code == 0
    assert events[:4] == ["sync", "sync", "given:", "commit"]
    printed = [i for i, e in enumerate(events) if e in ("cell", "arm")]
    assert len(printed) == 152
    assert all(events[i - 1] == "sync" for i in printed)


# --------------------------------------------------------------------------
# Starting again
# --------------------------------------------------------------------------
SEEN = bite.ALL_CELLS[:3]


def move(world):
    """Another computer, where the refit has made other fills."""
    world.computer = digest(b"another computer")
    world.refit["computer"] = world.computer
    content = b"a fill of the other computer\n"
    (world.dirs["fill"] / "odd.bin").write_bytes(content)
    world.refit["fills"]["odd_forest"]["sha256"] = digest(content)
    world.opened = [f for f in world.opened if f.path != "odd.bin"]
    world.opened.append(
        bite.OpenedFile("odd.bin", "fill", len(content), digest(content))
    )


def edit_saved(result, name, values):
    """Change one saved cell's values in a start's folder."""
    lines = result.saved()
    for line in lines:
        if line["cell"] == name:
            line["values"] = values
    save_again(result, cells=lines)


def test_a_program_stopped_after_its_third_cell_starts_again(world):
    first = world.run(stop_after=3)
    assert first.code == 1
    assert len(first.saved()) == len(first.lines("cell")) == 3
    before = {p.name: p.read_bytes() for p in first.folder.iterdir()}
    second = world.run("--earlier", first.folder)
    assert second.code == 0
    assert second.lines("cell")[:3] == first.lines("cell")
    assert len(second.saved()) == 150
    assert len(second.start()["earlier"]) == 3
    assert second.start()["cells_seen"] == SEEN
    # The first start's folder is as it was.
    after = {p.name: p.read_bytes() for p in first.folder.iterdir()}
    assert after == before


# The second pair has the same gap as the cell, from other values.
@pytest.mark.parametrize("pair", [[0.5000001, 0.5], [0.25, 0.25]])
def test_one_changed_saved_value_stops_the_second_start(world, pair):
    first = world.run(stop_after=3)
    edit_saved(first, SEEN[1], [pair])
    second = world.run("--earlier", first.folder)
    assert second.code == 3
    assert second.out.splitlines()[-1] == f"differs: {SEEN[1]}"
    assert len(second.lines("cell")) == 1
    differs = second.folder / bite.DIFFERS_FILE
    assert content(json.loads(differs.read_text())) == {"cell": SEEN[1]}
    world.refuses("came out different", "--earlier", second.folder)


def test_a_difference_is_saved_before_its_cell(world, monkeypatch):
    first = world.run(stop_after=3)
    edit_saved(first, SEEN[1], [[0.25, 0.5]])
    names = []
    append = bite.append

    def note(path, value):
        names.append(path.name)
        append(path, value)

    monkeypatch.setattr(bite, "append", note)
    second = world.run("--earlier", first.folder)
    assert second.code == 3
    assert names[-2:] == [bite.DIFFERS_FILE, bite.CELLS_FILE]
    # Its mark is enough, even if the cell itself was never saved.
    save_again(second, cells=second.saved()[:-1])
    world.refuses("came out different", "--earlier", second.folder)


def test_two_undefined_values_are_the_same_on_a_second_start(world):
    name = SEEN[0]
    world.scores[name] = bite.ScoredCell(name, 40, [[float("nan"), 0.5]])
    first = world.run(stop_after=3)
    world.scores[name] = bite.ScoredCell(name, 40, [[None, 0.5]])
    assert world.run("--earlier", first.folder).code == 0
    world.scores[name] = scored(name)
    assert world.run("--earlier", first.folder).code == 3


def test_a_broken_line_refuses(world):
    first = world.run(stop_after=3)
    file = first.folder / bite.CELLS_FILE
    whole = file.read_text()
    lines = whole.splitlines(keepends=True)
    assert len(lines) == 4
    for broken in (
        whole + '{"cell": "E/m30_49/PIAx_p75", "tau"',
        whole + '{"cell"\n',
        whole + "\n",
        lines[0] + lines[1] + lines[3],
        lines[0] + lines[1] + lines[1],
        whole.replace('"difference"', '"other"').replace("log_ratio", "x"),
        whole.replace("[[0.5, 0.5]]", "[[0.5, 0.5], [0.5, 0.5]]"),
    ):
        assert broken != whole
        file.write_text(broken)
        world.refuses("was changed or lost", "--earlier", first.folder)
    file.write_text(whole)
    assert world.run("--earlier", first.folder).code == 0


def test_a_folder_without_a_whole_start_file_refuses(world):
    first = world.run(stop_after=3)
    world.refuses("was changed or lost", "--earlier", world.folder / "none")
    file = first.folder / bite.START_FILE
    file.write_text(file.read_text()[:-20])
    world.refuses("was changed or lost", "--earlier", first.folder)


def test_a_folder_that_has_lost_saved_cells_refuses(world):
    first = world.run(stop_after=50)
    file = first.folder / bite.CELLS_FILE
    # Arm E's verdict needs more cells than the ten that are left.
    lines = file.read_text().splitlines(keepends=True)
    file.write_text("".join(lines[:10]))
    world.refuses("was changed or lost", "--earlier", first.folder)
    file.unlink()
    world.refuses("was changed or lost", "--earlier", first.folder)
    world.commit = "b" * 40
    world.refuses("was changed or lost", "--earlier", first.folder)


def test_a_verdict_line_that_says_failed_is_enough(world):
    first = world.run(stop_after=44)
    verdict = first.saved("verdict")[0]
    save_again(first, verdicts=[verdict | {"met": False}])
    world.refuses("has failed before", "--earlier", first.folder)


@pytest.mark.parametrize("arm", ["E", "P"])
def test_a_check_that_failed_never_starts_again(world, arm):
    world.set_long(arm, 0.0)
    first = world.run()
    assert first.code == 2
    world.set_long(arm, -0.25)
    world.refuses("has failed before", "--earlier", first.folder)
    world.commit = "b" * 40
    world.refuses("has failed before", "--earlier", first.folder)
    move(world)
    world.refuses("has failed before", "--earlier", first.folder)


def test_cells_alone_can_show_that_an_arm_failed(world):
    world.set_long("E", 0.0)
    first = world.run(stop_after=44)
    (first.folder / bite.VERDICT_FILE).unlink()
    world.refuses("has failed before", "--earlier", first.folder)


def test_earlier_cells_are_judged_by_the_rules_they_were_scored_under(
    world, monkeypatch
):
    world.set_long("E", TAU)
    first = world.run(stop_after=44)
    (first.folder / bite.VERDICT_FILE).unlink()
    easier = dataclasses.replace(bite.RULES, margin_e=0.5)
    monkeypatch.setattr(bite, "RULES", easier)
    world.commit = "b" * 40
    world.refuses("has failed before", "--earlier", first.folder)


def test_a_check_that_was_met_has_nothing_left_to_run(world):
    first = world.run()
    world.refuses("nothing left to run", "--earlier", first.folder)


def test_a_changed_program_may_run_a_met_check_again_with_an_amendment(world):
    first = world.run()
    world.commit = "b" * 40
    reason = "program changed"
    world.refuses(f"the reason '{reason}'", "--earlier", first.folder)
    page = world.amendment(reason, bite.ALL_CELLS, before="met")
    second = world.run("--earlier", first.folder, stop_after=2, amendment=page)
    assert len(second.lines("cell")) == 2
    assert len(second.start()["earlier"]) == 150
    # It carries over 150 cells and has scored two, so it may go on.
    third = world.run("--earlier", second.folder, stop_after=3)
    assert len(third.lines("cell")) == 3


def test_a_start_that_stopped_after_both_verdicts_may_finish(world):
    first = world.run(stop_after=145)
    assert first.lines("arm") == ["arm E: met", "arm P: met"]
    assert world.run("--earlier", first.folder).code == 0


def test_another_commit_before_any_cell_needs_no_amendment(world):
    first = world.run(stop_after=0)
    assert first.lines("cell") == []
    world.commit = "b" * 40
    result = world.run("--earlier", first.folder, stop_after=4)
    assert len(result.lines("cell")) == 4


def test_a_changed_program_needs_an_amendment_that_names_the_cells(world):
    first = world.run(stop_after=3)
    world.commit = "b" * 40
    start = "--earlier", first.folder
    reason = "program changed"
    world.refuses("needs an amendment with the reason", *start)
    wrong = world.amendment("cells lost", None)
    world.refuses(f"the reason '{reason}'", *start, amendment=wrong)
    for seen in (SEEN[:2], [*SEEN, bite.ALL_CELLS[3]], [*SEEN, SEEN[0]], None):
        wrong = world.amendment(reason, seen)
        world.refuses("exactly the cells", *start, amendment=wrong)
    right = world.amendment(reason, SEEN[::-1])
    result = world.run(*start, amendment=right)
    assert result.code == 0
    assert result.start()["amendment"]["reason"] == reason


def test_after_a_change_only_a_cell_on_the_list_may_differ(world):
    first = world.run(stop_after=3)
    world.commit = "b" * 40
    page = world.amendment("program changed", SEEN, may_change=[SEEN[1]])
    start = "--earlier", first.folder
    world.scores[SEEN[1]] = scored(SEEN[1], 0.01)
    result = world.run(*start, amendment=page)
    assert result.code == 0
    assert len(result.start()["earlier"]) == 2
    world.scores[SEEN[2]] = scored(SEEN[2], 0.01)
    result = world.run(*start, amendment=page)
    assert result.code == 3
    assert result.lines("differs") == [f"differs: {SEEN[2]}"]


@pytest.mark.parametrize("stop_after", [0, 3])
def test_another_computer_needs_an_amendment_and_compares_no_cell(
    world, stop_after
):
    first = world.run(stop_after=stop_after)
    seen = bite.ALL_CELLS[:stop_after]
    move(world)
    start = "--earlier", first.folder
    world.refuses("the reason 'another computer'", *start)
    page = world.amendment("another computer", seen)
    world.scores[SEEN[0]] = scored(SEEN[0], 0.01)
    result = world.run(*start, stop_after=4, amendment=page)
    assert len(result.lines("cell")) == 4
    assert result.start()["earlier"] == []


def test_a_met_check_has_to_be_met_again_on_another_computer(world):
    first = world.run()
    move(world)
    page = world.amendment("another computer", bite.ALL_CELLS, before="met")
    world.set_long("P", 0.0)
    result = world.run("--earlier", first.folder, amendment=page)
    assert result.code == 2


def test_another_computer_and_another_commit_together(world):
    first = world.run(stop_after=3)
    world.commit = "b" * 40
    page = world.amendment("program changed", SEEN, before="failed")
    start = ["--earlier", first.folder]
    world.refuses("has failed before", *start, amendment=page)
    move(world)
    page = world.amendment("another computer", SEEN, before="failed")
    world.refuses("has failed before", *start, amendment=page)
    page = world.amendment("another computer", SEEN)
    second = world.run(*start, stop_after=1, amendment=page)
    assert len(second.lines("cell")) == 1
    # From here on it is an unchanged start on the new computer.
    third = world.run("--earlier", second.folder, stop_after=2)
    assert len(third.lines("cell")) == 2
    assert len(third.start()["earlier"]) == 1
    assert third.start()["cells_seen"] == SEEN


@pytest.mark.parametrize("moved", [False, True])
def test_other_files_refuse_on_either_computer(world, moved):
    first = world.run(stop_after=3)
    page = None
    if moved:
        move(world)
        page = world.amendment("another computer", SEEN)
    start = "--earlier", first.folder
    old_list, old_floor = list(world.list), world.floor["arm_p"]["K"]
    file = world.dirs["psid"] / "new.txt"
    file.write_bytes(b"new")
    new = {"path": "new.txt", "bytes": 3, "sha256": digest(b"new")}
    world.list = [*old_list, new]
    world.refuses("aren't the ones the earlier", *start, amendment=page)
    world.list = old_list
    world.floor["arm_p"]["K"] = 3.75
    world.refuses("aren't the ones the earlier", *start, amendment=page)
    world.floor["arm_p"]["K"] = old_floor
    result = world.run(*start, stop_after=4, amendment=page)
    assert len(result.lines("cell")) == 4


def test_another_fill_on_the_same_computer_refuses(world):
    first = world.run(stop_after=3)
    computer = world.computer
    move(world)
    world.computer = world.refit["computer"] = computer
    world.refuses("aren't the ones the earlier", "--earlier", first.folder)


def test_lost_cells_need_an_amendment(world):
    reason = "cells lost"
    world.refuses(f"the reason '{reason}'", "--cells-lost")
    page = world.amendment(reason, SEEN)
    world.refuses("exactly the cells", "--cells-lost", amendment=page)
    page = world.amendment(reason, None, before="failed")
    world.refuses("has failed before", "--cells-lost", amendment=page)
    page = world.amendment(reason, None, before="met")
    assert world.run("--cells-lost", amendment=page).code == 0


def test_an_amendment_that_no_rule_asks_for_refuses(world):
    first = world.run(stop_after=3)
    page = world.amendment("program changed", SEEN)
    for start in (["--first-start"], ["--earlier", first.folder]):
        world.refuses("No rule asks for", *start, amendment=page)


@pytest.mark.parametrize(
    "fields",
    [
        {"comment": "https://example.org/42"},
        {"reason": "a new idea"},
        {"cells_seen": ["E/m30_49/PIAx_p99"]},
        {"cells_may_change": ["P/m_married"]},
        {"cells_may_change": None},
        {"verdict_before": "unknown"},
        {"note": "one field more"},
    ],
)
def test_an_amendment_with_a_fault_refuses(world, fields):
    page = world.amendment("cells lost", None, **fields)
    world.refuses(
        "The amendment can't be read", "--cells-lost", amendment=page
    )


def test_the_last_start_is_enough_after_several(world):
    first = world.run(stop_after=50)
    second = world.run("--earlier", first.folder, stop_after=2)
    assert len(second.saved()) == 2
    assert len(second.start()["earlier"]) == 50
    name = bite.ALL_CELLS[48]
    kept = world.scores[name]
    world.scores[name] = scored(name, 0.01)
    third = world.run("--earlier", second.folder)
    assert third.code == 3
    assert third.lines("differs") == [f"differs: {name}"]
    world.scores[name] = kept
    assert world.run("--earlier", second.folder).code == 0


def test_a_second_change_names_every_cell_seen_so_far(world):
    first = world.run(stop_after=3)
    world.commit = "b" * 40
    page = world.amendment("program changed", SEEN, may_change=SEEN)
    second = world.run("--earlier", first.folder, stop_after=0, amendment=page)
    assert second.start()["earlier"] == []
    world.commit = "c" * 40
    start = "--earlier", second.folder
    world.refuses("the reason 'program changed'", *start)
    result = world.run(*start, stop_after=4, amendment=page)
    assert len(result.lines("cell")) == 4


# --------------------------------------------------------------------------
# What it prints and saves
# --------------------------------------------------------------------------
def test_it_prints_and_saves_its_commit_computer_and_files(world):
    result = world.run()
    lines = result.out.splitlines()
    assert lines[:3] == [
        "given: none",
        f"commit {world.commit}",
        f"computer {world.computer}",
    ]
    start = result.start()
    assert start["commit"] == world.commit
    assert start["computer"] == world.computer
    assert start["software"] == dict(bite.RULES.software)
    assert start["pointer"] == POINTER
    assert start["amendment"] is None
    data = {(f["source"], f["path"], f["sha256"]) for f in start["files"]}
    assert data >= {(s, p, digest(c)) for (s, p), c in FILES.items()}
    assert sum(f["source"] == "record" for f in start["files"]) == 3
    assert result.lines("file") == [
        f"file {f['source']} {f['path']} {f['sha256']}"
        for f in start["files"]
        if f["source"] != "fill"
    ]
    # The registration keeps the fills out of the print.
    for f in start["files"]:
        assert (f["sha256"] in result.out) == (f["source"] != "fill")


def test_a_printed_cell_names_its_gap_and_its_tolerance(world):
    result = world.run()
    name = GATING["P"]
    assert result.lines(f"cell {name}:") == [
        f"cell {name}: gap -0.25; tolerance 0.0625; gates yes; "
        "beyond the margin yes; can count yes"
    ]
    name = "E/m30_49/Q40_share"
    assert result.lines(f"cell {name}:") == [
        f"cell {name}: gap 0.0; tolerance none; gates no; "
        "beyond the margin undefined; can count no"
    ]
    saved = {line["cell"]: line for line in result.saved()}
    assert saved[GATING["P"]] == {
        "cell": GATING["P"],
        "tau": TAU,
        "gap": "difference",
        "people": 40,
        "values": [[0.25, 0.5]] * 5,
        "mean_gap": -0.25,
    }


@pytest.mark.parametrize("people", [1, 9, 10])
def test_a_cell_of_arm_p_with_1_to_9_people_is_not_shown(world, people):
    name = "P/m_divsep/Zr_mean"
    world.scores[name] = scored(name, -0.375, people)
    line = world.run(stop_after=80).lines(f"cell {name}:")[0]
    hidden = "gap fewer than 10;" in line
    assert hidden == ("beyond the margin fewer than 10;" in line)
    assert hidden == ("-0.375" not in line) == (people < 10)


def test_a_share_that_nobody_is_in_is_not_shown():
    # It may leave out fewer than 10, and the count of people is 0.
    saved = {
        "cell": "P/couples/share_below_half",
        "tau": 0.03125,
        "gap": "difference",
        "people": 0,
        "values": [[0.0625, 0.0]] * 5,
    }
    line = bite.cell_text(
        saved, True, False, 10, bite.measure(saved, saved["tau"], 2.0)
    )
    assert "gap fewer than 10;" in line
    assert "beyond the margin fewer than 10;" in line
    assert "0.0625" not in line
    # A cell without anyone has no gap to hide.
    saved["values"] = [[None, None]] * 5
    line = bite.cell_text(
        saved, True, False, 10, bite.measure(saved, saved["tau"], 2.0)
    )
    assert "gap undefined;" in line


def test_a_small_cell_of_arm_e_is_shown(world):
    name = "E/m30_49/Z_mean"
    world.scores[name] = scored(name, -0.375, 3)
    line = world.run(stop_after=10).lines(f"cell {name}:")[0]
    assert "gap -0.375;" in line


def test_a_failed_arms_largest_miss_from_a_small_cell_is_not_shown(world):
    world.set_long("P", -TAU)
    world.scores[GATING["P"]] = scored(GATING["P"], -1.5 * TAU, 9)
    result = world.run()
    assert result.code == 2
    assert result.lines("arm P") == [
        "arm P: failed; largest gap over margin fewer than 10"
    ]
    assert "0.75" not in result.out
    assert result.saved("verdict")[1]["largest_miss_in_margins"] == 0.75


def test_a_miss_in_a_small_cell_still_counts(world):
    world.set_long("P", 0.0)
    world.scores[GATING["P"]] = scored(GATING["P"], -0.375, 9)
    result = world.run()
    assert result.code == 0
    assert "0.375" not in result.out
    # The print shows no miss in arm P, and the saved cells do.
    drop_verdict(result, "P")
    (result.folder / bite.FINISHED_FILE).unlink()
    assert world.run("--earlier", result.folder).code == 0


def test_nothing_shown_holds_a_small_cells_a_folds_or_an_errors_value(world):
    small, wide = "P/m_divsep/corr_lag10", "P/w_divsep/corr_lag4"
    world.scores[small] = scored(small, -0.1234567, 7, true=0.7654321)
    folds = [[0.3141592, 0.2718281], [0.1618033, 0.5772156]]
    folds += [[0.1414213, 0.1732050], [0.2236067, 0.2645751], [0.5, 0.5]]
    world.scores[wide] = bite.ScoredCell(wide, 8675309, folds)
    world.error_text = "0.9999777 people 5550123"
    marks = ["1234567", "7654321", "6419754", "8675309", "9999777", "5550123"]
    marks += [f"{value!r}"[2:] for pair in folds[:4] for value in pair]
    first = world.run(stop_after=140)
    assert first.code == 1
    assert "error in the scorer" in first.err
    second = world.run("--earlier", first.folder)
    assert second.code == 0
    folds[0] = [0.3141593, 0.2718281]
    third = world.run("--earlier", first.folder)
    assert third.code == 3
    for result in (first, second, third):
        for mark in marks:
            assert mark not in result.out + result.err


@pytest.mark.parametrize("error", [RuntimeError, SystemExit, StopIteration])
def test_an_error_in_the_scorer_keeps_its_text_to_itself(world, error):
    def broken(options):
        raise error("0.9999777")

    world.make_scorer = broken
    result = world.run()
    assert (result.code, result.out) == (1, "")
    assert (
        result.err == "stopped: An error in the scorer stopped the program.\n"
    )
    with pytest.raises(bite.Refusal) as caught:
        bite.ask(broken, None)
    assert caught.value.__context__ is None


def test_the_scorer_only_receives_names_up_to_the_first_difference(
    world, monkeypatch
):
    first = world.run(stop_after=3)
    edit_saved(first, SEEN[1], [[0.25, 0.5]])
    names = []

    def one_cell(self, name):
        names.append(name)
        return self.world.scores[name]

    monkeypatch.setattr(Strawman, "cell", one_cell)
    result = world.run("--earlier", first.folder)
    assert (result.code, result.err, names) == (3, "", SEEN[:2])


def test_an_interrupt_ends_in_one_fixed_sentence(world, monkeypatch):
    def interrupted(self, name):
        if name == bite.ALL_CELLS[0]:
            return self.world.scores[name]
        raise KeyboardInterrupt

    monkeypatch.setattr(Strawman, "cell", interrupted)
    result = world.run()
    assert result.code == 1
    assert len(result.lines("cell")) == 1
    assert result.err == "stopped: An interrupt stopped the program.\n"


def test_another_error_ends_in_one_fixed_sentence(world, monkeypatch):
    def broken(path, value):
        raise OSError("0.9999777")

    monkeypatch.setattr(bite, "append", broken)
    result = world.run()
    assert (result.code, result.out) == (1, "")
    assert result.err == "stopped: An error stopped the program.\n"


# --------------------------------------------------------------------------
# Judging again, and the rules that may change
# --------------------------------------------------------------------------
def test_a_changed_constant_can_only_turn_a_met_check_into_a_failed_one(world):
    first = world.run()
    same = bite.judge_again(first.folder, world.floor, bite.RULES)
    assert same.met
    assert same.arms["P"].largest == 2.0
    stricter = dataclasses.replace(bite.RULES, margin_p=4.5)
    changed = bite.judge_again(first.folder, world.floor, stricter)
    assert not changed.met
    assert changed.arms["E"].met and not changed.arms["P"].met
    wider = floor_record()
    for name in long_cells("E"):
        by_name(wider)[name].update(tau=0.09, limit=0.1)
    over_its_limit(by_name(wider)[NOT_GATING["E"]])
    strict = dataclasses.replace(bite.RULES, margin_e=3.0)
    assert not bite.judge_again(first.folder, wider, strict).met

    world.set_long("P", -TAU)
    failed = world.run()
    assert failed.code == 2
    easier = dataclasses.replace(bite.RULES, margin_p=0.5)
    changed = bite.judge_again(failed.folder, world.floor, easier)
    assert not changed.met
    assert changed.arms["E"].met and not changed.arms["P"].met
    # The cells still show the failure but no longer suffice for a new judgment.
    (failed.folder / bite.VERDICT_FILE).unlink()
    assert "P" in bite.read_folder(failed.folder).failed
    with pytest.raises(bite.Refusal, match="saved verdict"):
        bite.judge_again(failed.folder, world.floor, easier)


def test_judging_again_refuses_a_folder_without_every_cell_that_counts(world):
    folder = world.run(stop_after=100).folder
    with pytest.raises(bite.Refusal, match="every cell that now counts"):
        bite.judge_again(folder, world.floor, bite.RULES)


def test_judging_again_uses_only_the_cells_the_start_has_scored(world):
    first = world.run(stop_after=140)
    assert bite.judge_again(first.folder, world.floor, bite.RULES).met
    second = world.run("--earlier", first.folder, stop_after=0)
    assert len(second.start()["earlier"]) == 140
    with pytest.raises(bite.Refusal, match="every cell that now counts"):
        bite.judge_again(second.folder, world.floor, bite.RULES)


def test_judging_again_refuses_a_partition_that_cannot_lock(world):
    folder = world.run().folder
    over_its_limit(by_name(world.floor)["P/m_married/M_p50"])
    with pytest.raises(bite.Refusal, match="lock rule"):
        bite.judge_again(folder, world.floor, bite.RULES)


CHANGES = {
    "margin_e": (5.0, 2, "arm E: failed"),
    "margin_p": (5.0, 2, "arm P: failed"),
    "long_e": (("Z_mean",), 2, "arm E: failed"),
    "long_p": (("M_p50",), 2, "arm P: failed"),
    "lock": ((("E/m30_49/Q40_share",),), 1, "E/m30_49/Q40_share"),
    "software": ((("python", "3.14.8"),), 1, "six versions"),
    "fewest_shown": (41, 0, "gap fewer than 41"),
}


@pytest.mark.parametrize(
    "name", [f.name for f in dataclasses.fields(bite.Rules)]
)
def test_each_rule_changes_a_verdict_a_refusal_or_the_print(
    world, monkeypatch, name
):
    value, code, text = CHANGES[name]
    changed = dataclasses.replace(bite.RULES, **{name: value})
    monkeypatch.setattr(bite, "RULES", changed)
    result = world.run()
    assert result.code == code
    assert text in result.out + result.err


def test_the_rules_are_the_registrations():
    rules = bite.RULES
    assert (rules.margin("E"), rules.margin("P")) == (1.5, 2.0)
    assert rules.long("E") == ("corr_2006_T35", "corr_2006_1996")
    assert rules.long("P") == ("corr_2022_M", "corr_lag10")
    assert [len(bite.CELLS[arm]) for arm in "EP"] == [44, 106]
    assert len(set(bite.ALL_CELLS)) == 150
    assert len(rules.lock) == 4 * 4 + 2 * 2 * 2 + 2
    assert {cell for choice in rules.lock for cell in choice} <= set(
        bite.ALL_CELLS
    )
    with pytest.raises(dataclasses.FrozenInstanceError):
        rules.margin_e = 0.0


# --------------------------------------------------------------------------
# Properties
# --------------------------------------------------------------------------
#: Gaps in 1/64, so that every sum and margin is exact in double precision.
GAPS = st.one_of(st.none(), st.integers(-12, 12).map(lambda n: n / 64))
#: The same, with a miss in about half of the draws.
WIDE_GAPS = st.one_of(GAPS, st.just(-0.25))


def slow_verdict(arm, saved, floor, margin):
    """The verdict in exact fractions, from the record's own cells."""
    misses = 0
    for name, cell in floor.items():
        if name[0] != arm or not cell["gates"] or not name.endswith(LONG[arm]):
            continue
        pairs = saved[name]["values"]
        if any(value is None for pair in pairs for value in pair):
            continue
        total = sum(Fraction(value) - Fraction(true) for value, true in pairs)
        tolerance = Fraction(margin) * Fraction(cell["tau"])
        misses += abs(total) > len(pairs) * tolerance
    return misses > 0


@settings(max_examples=200, deadline=None)
@given(data=st.data(), arm=st.sampled_from("EP"))
def test_the_verdict_equals_a_slow_one(data, arm):
    record = floor_record()
    floor = by_name(record)
    pairs = 1 if arm == "E" else 5
    saved = {}
    for name in long_cells(arm):
        gap = data.draw(GAPS)
        gaps = [gap] * pairs
        gaps[0] = data.draw(st.one_of(st.just(gap), GAPS))
        saved[name] = {
            "cell": name,
            "gap": "difference",
            "people": data.draw(st.integers(0, 20)),
            "values": [[None if g is None else 0.5 + g, 0.5] for g in gaps],
        }
        if data.draw(st.booleans()) and floor[name]["gates"]:
            over_its_limit(floor[name])
    page = bite.rules_page(floor, bite.RULES)
    verdict = bite.judge_arm(arm, saved, floor, page)
    margin = {"E": 1.5, "P": 2.0}[arm]
    assert verdict.met == slow_verdict(arm, saved, floor, margin)


@settings(
    max_examples=12,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)
@given(
    gaps=st.tuples(WIDE_GAPS, WIDE_GAPS),
    margins=st.tuples(*[st.sampled_from([0.5, 1.0, 1.5, 2.0, 4.0])] * 2),
    tau=st.sampled_from([1 / 64, 3 / 64, 1 / 16, 3 / 32]),
)
def test_judging_again_never_turns_a_failed_check_into_a_met_one(
    pages, gaps, margins, tau
):
    with new_world(pages) as world:
        for arm, gap in zip("EP", gaps, strict=True):
            world.set_long(arm, 0.0 if gap is None else gap)
        first = world.run()
        assert first.code in (0, 2)
        floor = by_name(world.floor)
        for name in (*long_cells("E"), *long_cells("P")):
            if floor[name]["gates"]:
                floor[name].update(tau=tau)
        rules = dataclasses.replace(
            bite.RULES, margin_e=margins[0], margin_p=margins[1]
        )
        saved = {line["cell"]: line for line in first.saved()}
        slow = [
            slow_verdict(arm, saved, floor, margin)
            for arm, margin in zip("EP", margins, strict=True)
        ]
        changed = bite.judge_again(first.folder, world.floor, rules)
        assert changed.met == (first.code == 0 and all(slow))


@settings(
    max_examples=15,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)
@given(
    stop_after=st.integers(0, 149),
    gaps=st.tuples(WIDE_GAPS, WIDE_GAPS),
    people=st.integers(1, 20),
)
def test_a_start_stopped_after_any_cell_ends_like_one_that_never_stopped(
    pages, stop_after, gaps, people
):
    with new_world(pages) as world:
        for arm, gap in zip("EP", gaps, strict=True):
            for name in long_cells(arm):
                cell = scored(name, gap or 0.0, people)
                if gap is None:
                    cell = cell._replace(
                        values=[[None, 0.5]] * len(cell.values)
                    )
                world.scores[name] = cell
        whole = world.run()
        first = world.run(stop_after=stop_after)
        assert first.code == 1
        failed = any("failed" in line for line in first.lines("arm"))
        if failed:
            world.refuses("has failed before", "--earlier", first.folder)
            return
        second = world.run("--earlier", first.folder)
        assert second.code == whole.code
        for start in ("cell", "arm", "check"):
            assert second.lines(start) == whole.lines(start)


@pytest.mark.parametrize(
    ("pairs", "miss"),
    [
        (
            [
                [0.05, 0.55],
                [0.55, 0.10],
                [0.10, 0.05],
                [0.75, 0.125],
                [0.50, 0.50],
            ],
            False,
        ),
        (
            [
                [0.10000000000000002, 0.2],
                [0.2, 0.1],
                [0.1, 0.1],
                [0.75, 0.125],
                [0.5, 0.5],
            ],
            True,
        ),
    ],
    ids=["tie", "just-over"],
)
def test_exact_five_fold_margin_in_every_judgment(world, pairs, miss):
    name = "P/w_divsep/corr_lag10"
    world.set_long("P", 0)
    world.scores[name] = bite.ScoredCell(name, 40, pairs)
    total = sum(Fraction(a) - Fraction(b) for a, b in pairs)
    assert total == Fraction(5, 8) + (Fraction(1, 2**56) if miss else 0)
    result = world.run()
    assert result.code == (0 if miss else 2)
    assert result.lines(f"cell {name}:") == [
        f"cell {name}: gap 0.125; tolerance 0.0625; gates yes; "
        f"beyond the margin {'yes' if miss else 'no'}; can count yes"
    ]
    assert (
        next(c for c in result.saved() if c["cell"] == name)["mean_gap"]
        == 0.125
    )
    assert bite.judge_again(result.folder, world.floor, bite.RULES).met == miss
    (result.folder / bite.VERDICT_FILE).unlink()
    assert ("P" in bite.read_folder(result.folder).failed) != miss


def test_the_product_of_margin_and_tolerance_is_exact(world):
    name = GATING["E"]
    world.set_long("E", 0)
    by_name(world.floor)[name]["tau"] = 0.1
    # The rounded product lies just above the exact product.
    world.scores[name] = scored(name, 0.15000000000000002, true=0.0)
    result = world.run()
    assert result.code == 0
    assert not bite.read_folder(result.folder).failed


def test_a_changed_count_cannot_uncover_a_saved_gap(world):
    name = "P/w_divsep/corr_lag10"
    world.scores[name] = scored(name, -0.375, people=9)
    first = world.run(stop_after=100)
    second = world.run("--earlier", first.folder, stop_after=2)
    world.scores[name] = scored(name, -0.375, people=10)
    third = world.run("--earlier", second.folder)
    assert third.code == 3
    assert third.out.splitlines()[-1] == f"differs: {name}"
    assert not third.lines(f"cell {name}:")
    assert "-0.375" not in third.out + third.err


@pytest.mark.parametrize("field", ["values", "people"])
def test_two_saved_copies_must_agree_even_without_the_marker(world, field):
    first = world.run(stop_after=3)
    name = SEEN[1]
    if field == "people":
        world.scores[name] = scored(name, people=41)
    else:
        world.scores[name] = scored(name, -0.125)
    second = world.run("--earlier", first.folder)
    assert second.code == 3
    (second.folder / bite.DIFFERS_FILE).unlink()
    world.refuses("came out different", "--earlier", second.folder)


def test_only_an_amendment_can_allow_two_different_saved_copies(world):
    first = world.run(stop_after=3)
    world.commit = "b" * 40
    amendment = world.amendment("program changed", SEEN, [SEEN[2]])
    world.scores[SEEN[2]] = scored(SEEN[2], -0.125, people=20)
    second = world.run(
        "--earlier", first.folder, amendment=amendment, stop_after=3
    )
    start = second.start()
    start["earlier"].append(first.saved()[2])
    save_again(second, start=start)
    assert world.run("--earlier", second.folder).code == 0


def test_a_carried_cell_and_a_new_one_must_agree(world):
    first = world.run(stop_after=3)
    second = world.run("--earlier", first.folder, stop_after=3)
    edit_saved(second, SEEN[0], [[0.51, 0.5]])
    world.refuses("came out different", "--earlier", second.folder)


def test_a_revised_partition_cannot_finish_an_unjudged_arm(world):
    world.set_long("P", -0.125)
    first = world.run(stop_after=139)
    assert [v["arm"] for v in first.saved("verdict")] == ["E"]
    floor = by_name(world.floor)
    for name in long_cells("P"):
        if floor[name]["gates"]:
            floor[name]["tau"] = 0.060
    over_its_limit(floor["P/w_not_disabled/corr_lag10"])
    with pytest.raises(bite.Refusal, match="saved verdict"):
        bite.judge_again(first.folder, world.floor, bite.RULES)


@pytest.mark.parametrize("method", ["__init__", "files", "cell"])
@pytest.mark.parametrize("warn", [True, False])
def test_scorer_output_stays_private_and_warnings_stop_the_run(
    world, monkeypatch, method, warn
):
    private = "people=9, first fold=[0.25, 0.5]"
    original = getattr(Strawman, method)

    def noisy(*args):
        print(private)
        print(private, file=sys.stderr)
        if warn:
            warnings.warn(private, stacklevel=1)
        return original(*args)

    monkeypatch.setattr(Strawman, method, noisy)
    result = world.run()
    assert private not in result.out + result.err
    if warn:
        assert result.code == 1
        assert (
            result.err
            == "stopped: An error in the scorer stopped the program.\n"
        )
        assert not result.lines("cell ")
    else:
        assert (result.code, result.err) == (0, "")
        assert len(result.lines("cell ")) == 150


def stop_before_last_cell(world, monkeypatch):
    say = bite.Printer.say

    def interrupt(printer, line, last=False):
        if line.startswith("cell P/couples/share_below_half:"):
            raise KeyboardInterrupt
        say(printer, line, last)

    with monkeypatch.context() as patch:
        patch.setattr(bite.Printer, "say", interrupt)
        result = world.run()
    assert result.code == 1
    assert len(result.saved()) == 150
    assert len(result.lines("cell ")) == 149
    assert not result.lines("check:")
    assert not (result.folder / "gate-h1-bite-finished.json").exists()
    return result


@pytest.mark.parametrize("failed", [False, True])
def test_a_stop_before_the_last_cell_prints_again_without_scoring(
    world, monkeypatch, failed
):
    if failed:
        world.set_long("P", 0)
        world.scores[GATING["P"]] = scored(GATING["P"], -TAU, people=9)
    whole = world.run()
    first = stop_before_last_cell(world, monkeypatch)
    world.set_long("P", -0.375)
    before = world.asked, world.file_calls
    second = world.run("--earlier", first.folder)
    assert second.code == whole.code == (2 if failed else 0)
    assert (world.asked, world.file_calls) == before
    assert second.saved() == first.saved() == whole.saved()
    assert (
        second.saved("verdict")
        == first.saved("verdict")
        == whole.saved("verdict")
    )
    for prefix in ("cell ", "arm ", "check:"):
        assert second.lines(prefix) == whole.lines(prefix)
    assert second.out.splitlines()[-1] == whole.out.splitlines()[-1]
    assert (second.folder / "gate-h1-bite-finished.json").is_file()
    assert not (first.folder / "gate-h1-bite-finished.json").exists()
    world.refuses(
        "has failed before" if failed else "nothing left to run",
        "--earlier",
        second.folder,
    )


def test_a_saved_failure_stands_when_printing_again(world, monkeypatch):
    first = stop_before_last_cell(world, monkeypatch)
    verdicts = first.saved("verdict")
    verdicts[0]["met"] = False
    save_again(first, verdicts=verdicts)
    second = world.run("--earlier", first.folder)
    assert second.code == 2
    assert second.saved("verdict")[0]["met"] is False
    assert second.lines("arm E:")[0].startswith("arm E: failed")
    assert second.lines("check:") == ["check: failed"]
    assert world.asked == 1


def test_the_finish_marker_follows_the_last_line(world, monkeypatch):
    say = bite.Printer.say

    def interrupt(printer, line, last=False):
        if line.startswith("check:"):
            raise KeyboardInterrupt
        say(printer, line, last)

    monkeypatch.setattr(bite.Printer, "say", interrupt)
    first = world.run()
    assert len(first.lines("cell ")) == 150
    assert not (first.folder / "gate-h1-bite-finished.json").exists()
    monkeypatch.setattr(bite.Printer, "say", say)
    assert world.run("--earlier", first.folder).code == 0
    assert world.asked == 1


def test_printing_again_still_checks_the_files_and_commit(world, monkeypatch):
    first = stop_before_last_cell(world, monkeypatch)
    world.commit = "b" * 40
    world.refuses("needs an amendment", "--earlier", first.folder)
    world.commit = "a" * 40
    (world.dirs["fill"] / "pre.bin").write_bytes(b"another fill")
    world.refuses("A fill isn't", "--earlier", first.folder)


@pytest.mark.parametrize(
    "missing", [{"odd.bin"}, {"pre.bin"}, {"odd.bin", "pre.bin"}]
)
def test_the_scorer_must_open_both_fills_before_any_cell(world, missing):
    world.opened = [f for f in world.opened if f.path not in missing]
    result = world.run()
    assert (result.code, result.out) == (1, "")
    assert "both fills" in result.err
    assert not list(result.folder.iterdir())


def test_given_names_and_hashes_the_source_and_amendment_separately(
    world,
):
    first = world.run()
    assert first.out.splitlines()[0] == "given: none"
    assert first.start()["given"] == {
        "name": None,
        "sha256": None,
        "starts": [],
        "amendment_sha256": None,
        "prints_only": False,
    }
    source = first.folder
    sha = digest((source / "gate-h1-bite-start.json").read_bytes())
    hashes = {p.name: digest(p.read_bytes()) for p in source.iterdir()}
    assert len(hashes) == 4
    world.commit = "b" * 40
    amendment = world.amendment(
        "program changed", bite.ALL_CELLS, before="met"
    )
    second = world.run("--earlier", source, amendment=amendment, stop_after=1)
    assert second.out.splitlines()[0] == f"given: {source.name} {sha}"
    assert str(source.parent) not in second.out
    given = second.start()["given"]
    assert given["name"] == source.name
    assert given["sha256"] == sha
    assert given["amendment_sha256"] == digest(amendment.read_bytes())
    assert [start["name"] for start in given["starts"]] == [first.folder.name]
    files = given["starts"][0]["files"]
    assert {f["file"]: f["sha256"] for f in files} == hashes
    assert first.start()["files"] == second.start()["files"]
    assert world.run("--earlier", second.folder).code == 0


@pytest.mark.parametrize("name", ["two words", "two\nlines", "a\tb"])
def test_the_given_name_must_print_as_one_word(world, name):
    first = world.run(stop_after=1)
    source = world.folder / name
    first.folder.rename(source)
    world.refuses("one word", "--earlier", source)


# --------------------------------------------------------------------------
# An earlier start that hides a failure, or doesn't fit the floor's record
# --------------------------------------------------------------------------
LONG_P = [cell for cell in long_cells("P") if cell != NOT_GATING["P"]]


def stop_before(world, start, *arguments, **changes):
    """Run it, and stop it before it prints a line that starts like this."""
    say = bite.Printer.say

    def interrupt(printer, line, last=False):
        if line.startswith(start):
            raise KeyboardInterrupt
        say(printer, line, last)

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(bite.Printer, "say", interrupt)
        result = world.run(*arguments, **changes)
    assert result.code == 1
    return result


def change_program(world, seen, before="none"):
    """Another commit, with an amendment that lets P's correlations change."""
    world.commit = "b" * 40
    for cell in LONG_P:
        world.scores[cell] = scored(cell, -0.25)
    return {
        "amendment": world.amendment(
            "program changed", seen, LONG_P, before=before
        )
    }


def edit_start(result, change):
    page = result.start()
    change(page)
    save_again(result, start=page)


def drop_verdict(result, arm):
    lines = result.saved("verdict")
    save_again(result, verdicts=[x for x in lines if x["arm"] != arm])
    assert len(result.saved("verdict")) == len(lines) - 1


# --------------------------------------------------------------------------
# The seals
# --------------------------------------------------------------------------
def edit_line(result, name, number, change):
    """Change what one saved line holds, and leave its seal as it was."""
    path = result.folder / name
    lines = path.read_text().splitlines()
    line = json.loads(lines[number])
    before = json.dumps(line)
    change(content(line))
    assert json.dumps(line) != before
    lines[number] = json.dumps(line)
    path.write_text("\n".join(lines) + "\n")


def test_the_seals_of_a_whole_run_worked_out_again(world):
    first = world.run(stop_after=60)
    second = world.run("--earlier", first.folder)
    assert second.code == 0
    for result, names in (
        (first, [bite.CELLS_FILE, bite.VERDICT_FILE]),
        (second, [bite.CELLS_FILE, bite.VERDICT_FILE, bite.FINISHED_FILE]),
    ):
        path = result.folder / bite.START_FILE
        start = json.loads(path.read_text())
        assert start.keys() == {"seal", "saved"}
        first_seal = seal_of(path.name, "", start["saved"])
        assert start["seal"] == first_seal
        for name in names:
            before, lines = first_seal, (result.folder / name).read_text()
            assert lines.endswith("\n")
            for line in map(json.loads, lines.splitlines()):
                before = seal_of(name, before, line["saved"])
                assert line == {"seal": before, "saved": line["saved"]}


#: One change to a start's folder: the file, the line and what happens to it.
#: The start had carried 60 cells, and stopped after scoring 50 of its own.
EDITS = {
    "the id": ("START", 0, lambda x: x.update(id="0" * 32)),
    "the id beside the cells": (
        "CELLS",
        0,
        lambda x: x.update(start="0" * 32),
    ),
    "a strawman's value": (
        "CELLS",
        3,
        lambda x: x.update(values=[[0.4, 0.5]]),
    ),
    "a true value": ("CELLS", 3, lambda x: x.update(values=[[0.5, 0.4]])),
    "a mean gap": ("CELLS", 3, lambda x: x.update(mean_gap=-0.4)),
    "a tolerance": ("CELLS", 3, lambda x: x.update(tau=0.01)),
    "a count of people": ("CELLS", 3, lambda x: x.update(people=9)),
    "a verdict": ("VERDICT", 0, lambda x: x.update(met=False)),
    "a verdict's gap": (
        "VERDICT",
        0,
        lambda x: x.update(largest_miss_in_margins=9.0),
    ),
    "a carried tolerance": (
        "START",
        0,
        lambda x: x["earlier"][1].update(tau=0.01),
    ),
    "a carried cell lost": ("START", 0, lambda x: x["earlier"].pop(1)),
    "a carried cell twice": (
        "START",
        0,
        lambda x: x["earlier"].append(x["earlier"][0]),
    ),
    "a seen cell lost": ("START", 0, lambda x: x["cells_seen"].pop()),
    "no cells seen": ("START", 0, lambda x: x["cells_seen"].clear()),
    "a margin": ("START", 0, lambda x: x["rules"]["margins"].update(P=0.5)),
    "a name on a list": (
        "START",
        0,
        lambda x: x["rules"]["can_count"]["P"].append("P/couples/ratio_p50"),
    ),
    "a name off a list": (
        "START",
        0,
        lambda x: x["rules"]["can_count"]["P"].pop(),
    ),
    "the software": ("START", 0, lambda x: x["software"].update(numpy="1.0")),
    "a file's size": ("START", 0, lambda x: x["files"][0].update(bytes=1)),
    "the amendment": ("START", 0, lambda x: x["amendment"].update(reason="x")),
    "an earlier start": ("START", 0, lambda x: x["given"]["starts"].pop()),
}


@pytest.fixture
def second_start(world):
    """A start of a changed program, with 60 carried cells and 50 of its own."""
    first = world.run(stop_after=60)
    options = change_program(world, bite.ALL_CELLS[:60])
    options["amendment"] = world.amendment("program changed", first_60(), [])
    world.set_long("P", -0.25)
    return world.run("--earlier", first.folder, stop_after=50, **options)


def first_60():
    return bite.ALL_CELLS[:60]


def test_that_start_goes_on_as_it_is(world, second_start):
    assert len(second_start.saved()) == 50
    assert len(second_start.start()["earlier"]) == 60
    assert world.run("--earlier", second_start.folder).code == 0


@pytest.mark.parametrize("changed", [False, True])
@pytest.mark.parametrize("edit", EDITS)
def test_a_changed_line_is_refused(world, second_start, edit, changed):
    file, number, change = EDITS[edit]
    edit_line(second_start, getattr(bite, f"{file}_FILE"), number, change)
    options = {}
    if changed:
        world.commit = "c" * 40
        page = world.amendment("program changed", first_60(), [])
        options = {"amendment": page}
    world.refuses(
        "was changed or lost", "--earlier", second_start.folder, **options
    )


@pytest.mark.parametrize(
    "order",
    [
        [0, 1, 3],
        [0, 2, 3],
        [1, 2, 3],
        [0, 2, 1, 3],
        [1, 0, 2, 3],
        [0, 0, 1, 2, 3],
        [0, 1, 2, 2, 3],
        [],
    ],
    ids=[
        "lost",
        "first cell lost",
        "id lost",
        "swapped",
        "id second",
        "id twice",
        "twice",
        "all lost",
    ],
)
def test_lines_in_another_order_are_refused(world, order):
    first = world.run(stop_after=3)
    path = first.folder / bite.CELLS_FILE
    lines = path.read_text().splitlines(keepends=True)
    path.write_text("".join(lines[number] for number in order))
    world.refuses("was changed or lost", "--earlier", first.folder)


@pytest.mark.parametrize(
    "order",
    [[1], [1, 0], [0, 0, 1], [0, 1, 1]],
    ids=["first lost", "swapped", "first twice", "twice"],
)
def test_verdicts_in_another_order_are_refused(world, order):
    first = stop_before(world, "check:")
    path = first.folder / bite.VERDICT_FILE
    lines = path.read_text().splitlines(keepends=True)
    assert len(lines) == 2
    path.write_text("".join(lines[number] for number in order))
    world.refuses("was changed or lost", "--earlier", first.folder)


@pytest.mark.parametrize("fault", ["order", "pairs"])
def test_cells_that_no_program_here_would_save_are_refused(world, fault):
    """Their seals fit, and they don't fit the record's list of cells."""
    first = world.run(stop_after=3)
    cells = first.saved()
    if fault == "order":
        del cells[1]
    else:
        cells[1]["values"] *= 2
    save_again(first, cells=cells)
    world.refuses("was changed or lost", "--earlier", first.folder)


@pytest.mark.parametrize("name", ["START", "CELLS", "VERDICT"])
def test_a_file_of_another_start_is_refused(world, second_start, name):
    file = getattr(bite, f"{name}_FILE")
    other = world.folder / "out-1" / file
    (second_start.folder / file).write_bytes(other.read_bytes())
    world.refuses("was changed or lost", "--earlier", second_start.folder)


@pytest.mark.parametrize("named", [False, True])
def test_a_last_line_without_its_line_end_counts(world, named):
    """Its cell completes the failure, which no verdict had saved yet."""
    world.set_long("P", 0.0)
    first = stop_before(world, "arm P:")
    drop_verdict(first, "P")
    seen = [line["cell"] for line in first.saved()]
    assert seen[-1] == LONG_P[-1]
    path = first.folder / bite.CELLS_FILE
    path.write_text(path.read_text().removesuffix("\n"))
    # The amendment may name the last cell or leave it out.
    options = change_program(world, seen if named else seen[:-1])
    world.refuses("has failed before", "--earlier", first.folder, **options)


@pytest.fixture
def in_memory(monkeypatch):
    """Other bytes for a file. Thousands of copies needn't reach the disk."""
    files, read_bytes = {}, bite.read_bytes

    def read(path, sentence):
        return files[path] if path in files else read_bytes(path, sentence)

    monkeypatch.setattr(bite, "read_bytes", read)
    return files


@pytest.mark.parametrize("name", ["START", "CELLS", "VERDICT"])
def test_a_last_line_that_breaks_off_anywhere_is_refused(
    world, in_memory, name
):
    first = world.run(stop_after=44)
    path = first.folder / getattr(bite, f"{name}_FILE")
    whole = path.read_bytes()
    start = whole.rfind(b"\n", 0, -1) + 1
    saved = bite.read_folder(first.folder)
    assert (len(saved.own), saved.judged) == (44, {"E": True})
    for end in range(start + 1, len(whole) - 1):
        in_memory[path] = whole[:end]
        with pytest.raises(bite.Refusal, match="was changed or lost"):
            bite.read_folder(first.folder)
    # Only its line end is missing.
    in_memory[path] = whole[:-1]
    found = bite.read_folder(first.folder)
    assert (found.own, found.judged) == (saved.own, saved.judged)


def test_a_changed_last_line_without_its_line_end_is_refused(world):
    first = world.run(stop_after=3)
    edit_line(first, bite.CELLS_FILE, -1, lambda x: x.update(people=41))
    path = first.folder / bite.CELLS_FILE
    path.write_text(path.read_text().removesuffix("\n"))
    world.refuses("was changed or lost", "--earlier", first.folder)


def test_every_start_names_the_files_of_all_before_it(world):
    starts = [world.run(stop_after=3)]
    for stop in (50, 2, 4):
        starts.append(
            world.run("--earlier", starts[-1].folder, stop_after=stop)
        )
    assert [
        {
            "name": start.folder.name,
            "files": [
                {"file": name, "sha256": digest(file.read_bytes())}
                for name in (
                    bite.START_FILE,
                    bite.CELLS_FILE,
                    bite.VERDICT_FILE,
                )
                if (file := start.folder / name).exists()
            ],
        }
        for start in starts[:-1]
    ] == starts[-1].start()["given"]["starts"]


@pytest.mark.parametrize("own", [0, 149])
def test_a_start_that_only_prints_has_every_cell(world, own):
    """It saved them before its start file, so some were lost."""
    first = stop_before(world, "check:")
    second = stop_before(world, "given:", "--earlier", first.folder)
    assert second.start()["given"]["prints_only"]
    path = second.folder / bite.CELLS_FILE
    lines = path.read_text().splitlines(keepends=True)
    assert len(lines) == 151
    path.write_text("".join(lines[: 1 + own]))
    (second.folder / bite.VERDICT_FILE).unlink()
    world.refuses("was changed or lost", "--earlier", second.folder)


def test_a_start_that_only_prints_saves_its_start_file_last(
    world, monkeypatch
):
    first = stop_before(world, "check:")
    append, names = bite.append, []

    def note(path, value):
        names.append(path.name)
        append(path, value)

    monkeypatch.setattr(bite, "append", note)
    assert world.run("--earlier", first.folder).code == 0
    assert names == [
        *[bite.CELLS_FILE] * 151,
        *[bite.VERDICT_FILE] * 2,
        bite.START_FILE,
        bite.FINISHED_FILE,
    ]


# --------------------------------------------------------------------------
# One start's files belong together
# --------------------------------------------------------------------------
def after_a_change(world, folder, changed):
    """The next start's options, for the same program or a changed one."""
    seen = [line["cell"] for line in bite_cells(folder)]
    return change_program(world, seen) if changed else {}


def bite_cells(folder):
    """The saved cells, also of a folder that the program refuses."""
    path = folder / bite.CELLS_FILE
    found = []
    for line in path.read_bytes().split(b"\n"):
        with contextlib.suppress(ValueError):
            found.append(content(json.loads(line)))
    return [value for value in found if "cell" in value]


@pytest.mark.parametrize("changed", [False, True])
@pytest.mark.parametrize("lost, put", [(1, b"X"), (2, b""), (2, b"\n")])
def test_damage_at_the_end_cannot_undo_a_failure(world, lost, put, changed):
    """The last cell that counts was saved, and nobody had printed it."""
    world.set_long("P", 0.0)
    first = stop_before(world, f"cell {LONG_P[-1]}:")
    options = after_a_change(world, first.folder, changed)
    world.refuses("has failed before", "--earlier", first.folder, **options)
    path = first.folder / bite.CELLS_FILE
    path.write_bytes(path.read_bytes()[:-lost] + put)
    # An amendment that names the cells a reader still finds.
    options = after_a_change(world, first.folder, changed)
    world.refuses("was changed or lost", "--earlier", first.folder, **options)


def two_starts_alike(world, start):
    """Two first starts with the same options. The second one is met."""
    world.set_long("P", 0.0)
    failed = stop_before(world, start)
    world.scores[LONG_P[-1]] = scored(LONG_P[-1], -0.25)
    met = stop_before(world, start)
    assert failed.out == met.out
    return failed, met


@pytest.mark.parametrize("changed", [False, True])
def test_a_line_of_a_start_with_the_same_options_is_refused(world, changed):
    failed, met = two_starts_alike(world, f"cell {LONG_P[-1]}:")
    options = after_a_change(world, failed.folder, changed)
    path = failed.folder / bite.CELLS_FILE
    lines = path.read_text().splitlines(keepends=True)
    other = (met.folder / bite.CELLS_FILE).read_text()
    lines[-1] = other.splitlines(keepends=True)[-1]
    path.write_text("".join(lines))
    world.refuses("was changed or lost", "--earlier", failed.folder, **options)


@pytest.mark.parametrize(
    "names", [["CELLS", "VERDICT"], ["CELLS"], ["VERDICT"], ["START"]]
)
def test_files_of_a_start_with_the_same_options_are_refused(world, names):
    """Both had printed every cell, and neither its last line."""
    world.set_long("P", 0.0)
    failed = stop_before(world, "check:")
    world.set_long("P", -0.25)
    met = stop_before(world, "check:")
    for name in names:
        file = getattr(bite, f"{name}_FILE")
        (failed.folder / file).write_bytes((met.folder / file).read_bytes())
    world.refuses("was changed or lost", "--earlier", failed.folder)
    with pytest.raises(bite.Refusal, match="was changed or lost"):
        bite.judge_again(failed.folder, world.floor, bite.RULES)


@pytest.mark.parametrize("changed", [False, True])
def test_another_start_file_beside_no_cells_is_refused(world, changed):
    """The second start had carried three cells and scored none."""
    first = world.run(stop_after=3)
    second = world.run("--earlier", first.folder, stop_after=0)
    assert len(second.start()["earlier"]) == 3
    assert bite_cells(second.folder) == []
    whole = (first.folder / bite.START_FILE).read_bytes()
    (second.folder / bite.START_FILE).write_bytes(whole)
    if changed:
        world.commit = "b" * 40
    world.scores[SEEN[1]] = scored(SEEN[1], -0.5)
    world.refuses("was changed or lost", "--earlier", second.folder)


def test_every_start_draws_its_own_id(world, monkeypatch):
    """Two with the same options, and one that only prints."""
    first, second = stop_before(world, "check:"), stop_before(world, "check:")
    third = stop_before(world, "check:", "--earlier", second.folder)
    assert third.start()["given"]["prints_only"]
    starts = [result.start() for result in (first, second, third)]
    ids = {start.pop("id") for start in starts}
    assert len(ids) == 3
    assert all(re.fullmatch("[0-9a-f]{32}", one) for one in ids)
    assert starts[0] == starts[1]
    drawn = []
    monkeypatch.setattr(os, "urandom", lambda size: drawn.append(size) or b"a")
    world.refuses("was changed or lost", "--earlier", world.run().folder)
    assert drawn == [16]


@pytest.mark.parametrize(
    "opening",
    [[], [{"start": "0" * 32}], [{"start": None}], [{"cell": "x"}]],
    ids=["none", "another id", "no id", "another field"],
)
def test_the_cells_file_opens_with_the_starts_id(world, opening):
    """The seals fit here, so the line itself has to be right."""
    first = world.run(stop_after=3)
    save_again(first)
    assert bite.read_folder(first.folder).start["id"] == first.start()["id"]
    save_again(first, opening=opening)
    world.refuses("was changed or lost", "--earlier", first.folder)


def test_the_id_is_saved_before_the_start_file(world, monkeypatch):
    append, names = bite.append, []

    def note(path, value):
        names.append(path.name)
        append(path, value)

    monkeypatch.setattr(bite, "append", note)
    world.run(stop_after=1)
    assert names == [bite.CELLS_FILE, bite.START_FILE, bite.CELLS_FILE]


# Every single fault in a folder, against a start with the same options.
MARKS = ["START", "CELLS", "VERDICT", "FINISHED", "DIFFERS"]


def damaged(content, other):
    """Each fault in one file: what happened to it, and what is left."""
    lines, others = (x.splitlines(keepends=True) for x in (content, other))
    for number, line in enumerate(lines):
        before, after = lines[:number], lines[number + 1 :]
        yield "dropped", before + after
        yield "doubled", [*before, line, line, *after]
        yield "swapped", [*before, *after[:1], line, *after[1:]]
        if number < len(others):
            yield "from another start", [*before, others[number], *after]
        for end in {0, 1, len(line) // 2, len(line) - 2, len(line) - 1}:
            yield "cut inside", [*before, line[:end], *after]
        for place in (0, len(line) // 2, len(line) - 2, len(line) - 1):
            byte = bytes([line[place] ^ 1])
            changed = line[:place] + byte + line[place + 1 :]
            yield "a changed byte", [*before, changed, *after]
        yield "cut off after", [*before, line]
        yield "cut off before its line end", [*before, line[:-1]]
        yield "cut off in", [*before, line[: len(line) // 2]]
    yield "empty", []
    yield "of another start", others


@pytest.mark.parametrize("stop", [f"cell {LONG_P[-1]}:", "check:"])
@pytest.mark.parametrize("name", ["START", "CELLS", "VERDICT"])
def test_no_single_fault_hides_a_failure(world, in_memory, name, stop):
    """It's refused, or the arm still fails, or whole last lines are gone."""
    world.set_long("P", 0.0)
    failed = stop_before(world, stop)
    world.set_long("P", -0.25)
    met = stop_before(world, stop)
    assert bite.read_folder(failed.folder).failed == {"P"}
    assert not bite.read_folder(met.folder).failed
    path = failed.folder / getattr(bite, f"{name}_FILE")
    whole = path.read_bytes()
    other = (met.folder / path.name).read_bytes()
    found = {}
    for fault, lines in damaged(whole, other):
        content = b"".join(lines)
        if content == whole:
            continue
        in_memory[path] = content
        try:
            still = "P" in bite.read_folder(failed.folder).failed
        except bite.Refusal:
            still = True
        if not still:
            # Only whole lines are missing, and only at the end.
            assert name == "CELLS", fault
            assert whole.startswith(content.removesuffix(b"\n") + b"\n")
        found.setdefault(fault, set()).add(still)
    hidden = {fault for fault, still in found.items() if not all(still)}
    whole_lines = {"dropped", "cut inside", "cut off after"}
    whole_lines.add("cut off before its line end")
    # A saved verdict needs its cells, so it shows even that.
    alone = name == "CELLS" and stop != "check:"
    assert hidden == (whole_lines if alone else set())


@pytest.mark.parametrize("name", MARKS)
def test_a_lost_or_added_file_hides_no_failure(world, name):
    world.set_long("P", 0.0)
    failed = stop_before(world, "check:")
    world.set_long("P", -0.25)
    met = world.run()
    assert met.code == 0
    path = failed.folder / getattr(bite, f"{name}_FILE")
    if path.exists():
        path.unlink()
        if name == "VERDICT":
            assert bite.read_folder(failed.folder).failed == {"P"}
        else:
            world.refuses("was changed or lost", "--earlier", failed.folder)
        return
    other = met.folder / path.name
    path.write_bytes(other.read_bytes() if other.exists() else b"")
    sentence = "came out different" if name == "DIFFERS" else "has failed"
    world.refuses(sentence, "--earlier", failed.folder)


def test_a_damaged_cell_that_does_not_count_is_not_judged_again(world):
    first = world.run()
    path = first.folder / bite.CELLS_FILE
    assert bite.ALL_CELLS[-1] not in LONG_P
    path.write_bytes(path.read_bytes()[:-2])
    with pytest.raises(bite.Refusal, match="was changed or lost"):
        bite.judge_again(first.folder, world.floor, bite.RULES)


# Edits that could each turn a failure into a met check without the seals.
def test_edited_values_cannot_undo_a_failure(world):
    """The saved mean gap still says zero."""
    world.set_long("P", 0.0)
    first = stop_before(world, "arm P:")
    number = bite.ALL_CELLS.index(GATING["P"])

    def edit(line):
        line["values"][0][0] = -0.5

    edit_line(first, bite.CELLS_FILE, 1 + number, edit)
    drop = first.folder / bite.VERDICT_FILE
    drop.write_text(drop.read_text().splitlines()[0] + "\n")
    seen = [line["cell"] for line in first.saved()]
    options = change_program(world, seen)
    world.refuses("was changed or lost", "--earlier", first.folder, **options)


def test_edited_values_and_verdict_cannot_undo_a_printed_failure(world):
    world.set_long("P", 0.0)
    first = stop_before(world, "check:")
    assert first.lines("arm P:")[0].startswith("arm P: failed")
    number = bite.ALL_CELLS.index(GATING["P"])

    def edit(line):
        line["values"][0][0] = -0.5

    edit_line(first, bite.CELLS_FILE, 1 + number, edit)
    edit_line(first, bite.VERDICT_FILE, 1, lambda x: x.update(met=True))
    world.refuses("was changed or lost", "--earlier", first.folder)
    with pytest.raises(bite.Refusal, match="was changed or lost"):
        bite.judge_again(first.folder, world.floor, bite.RULES)


def test_a_name_on_the_old_list_cannot_hide_a_failure(world, monkeypatch):
    """Today's margin is smaller, so today's rules see a miss."""
    world.set_long("P", -0.1)
    first = stop_before(world, "arm P:")
    edit_line(
        first,
        bite.START_FILE,
        0,
        lambda x: x["rules"]["can_count"]["P"].append("P/couples/ratio_p50"),
    )
    drop = first.folder / bite.VERDICT_FILE
    drop.write_text(drop.read_text().splitlines()[0] + "\n")
    seen = [line["cell"] for line in first.saved()]
    easier = dataclasses.replace(bite.RULES, margin_p=1.5)
    monkeypatch.setattr(bite, "RULES", easier)
    options = change_program(world, seen)
    world.refuses("was changed or lost", "--earlier", first.folder, **options)


def test_an_edited_true_value_cannot_undo_a_failure(world):
    world.set_long("E", 0.0)
    first = stop_before(world, "arm E:")
    (first.folder / bite.VERDICT_FILE).unlink()
    seen = [line["cell"] for line in first.saved()]
    edit_line(
        first,
        bite.CELLS_FILE,
        1 + bite.ALL_CELLS.index(GATING["E"]),
        lambda x: x.update(values=[[0.5, 0.75]], mean_gap=-0.25),
    )
    world.commit = "b" * 40
    world.set_long("E", -0.25)
    page = world.amendment("program changed", seen, long_cells("E"))
    world.refuses(
        "was changed or lost", "--earlier", first.folder, amendment=page
    )


def test_an_edited_tolerance_and_verdict_cannot_be_judged_again(world):
    world.set_long("P", -0.1)
    first = world.run()
    assert first.code == 2
    number = bite.ALL_CELLS.index(GATING["P"])
    edit_line(first, bite.CELLS_FILE, 1 + number, lambda x: x.update(tau=0.02))
    edit_line(first, bite.VERDICT_FILE, 1, lambda x: x.update(met=True))
    easier = dataclasses.replace(bite.RULES, margin_p=1.5)
    with pytest.raises(bite.Refusal, match="was changed or lost"):
        bite.judge_again(first.folder, world.floor, easier)


def test_a_check_counts_as_what_it_says(world):
    assert bite.judge_again(world.run().folder, world.floor, bite.RULES)
    world.set_long("P", 0.0)
    failed = world.run()
    assert not bite.judge_again(failed.folder, world.floor, bite.RULES)


@pytest.mark.parametrize("changed", [False, True])
@pytest.mark.parametrize(
    "stop", [f"cell {bite.ALL_CELLS[0]}:", f"cell {LONG_P[-1]}:", "arm P:"]
)
def test_a_start_that_only_prints_keeps_a_failure(world, stop, changed):
    """It can stop before it says that an arm has failed. Its folder knows."""
    world.set_long("P", 0.0)
    world.scores[GATING["P"]] = scored(GATING["P"], -0.05, 9)
    first = stop_before(world, "check:")
    assert first.lines("arm P:")[0].startswith("arm P: failed")
    second = stop_before(world, stop, "--earlier", first.folder)
    assert second.start()["given"]["prints_only"]
    assert not second.lines("arm P:")
    options = change_program(world, bite.ALL_CELLS) if changed else {}
    if changed:
        for start in (first, second):
            world.refuses(
                "has failed before", "--earlier", start.folder, **options
            )
    else:
        assert world.run("--earlier", second.folder).code == 2


@pytest.mark.parametrize("changed", [False, True])
@pytest.mark.parametrize("where", ["start file", "cells file"])
def test_a_damaged_record_cannot_hide_a_failure(world, where, changed):
    """One name that can't count, or one other tolerance."""
    world.set_long("P", 0.0)
    world.scores[GATING["P"]] = scored(GATING["P"], -0.1)
    first = stop_before(world, "arm P:")
    drop_verdict(first, "P")
    seen = [line["cell"] for line in first.saved()]
    extra = "P/couples/ratio_p50"
    assert extra not in seen
    if where == "start file":
        edit_start(first, lambda x: x["rules"]["can_count"]["P"].append(extra))
    else:
        lines = first.saved()
        for line in lines:
            if line["cell"] == GATING["P"]:
                assert line["tau"] == 0.0625
                line["tau"] = 0.0025
        save_again(first, cells=lines)
    options = change_program(world, seen) if changed else {}
    sentence = "fit the floor build's record"
    if changed and where != "cells file":
        sentence = "has failed before"
    world.refuses(sentence, "--earlier", first.folder, **options)


@pytest.mark.parametrize("changed", [False, True])
@pytest.mark.parametrize("carried", [False, True])
def test_every_saved_tolerance_is_the_floors(world, carried, changed):
    """In a cell that can't count as well."""
    first = world.run(stop_after=60)
    name = bite.ALL_CELLS[2]
    if carried:
        first = world.run("--earlier", first.folder, stop_after=0)
        edit_start(
            first,
            lambda page: next(
                cell for cell in page["earlier"] if cell["cell"] == name
            ).update(tau=0.0626),
        )
    else:
        lines = first.saved()
        next(line for line in lines if line["cell"] == name)["tau"] = 0.0626
        save_again(first, cells=lines)
    options = change_program(world, bite.ALL_CELLS[:60]) if changed else {}
    world.refuses(
        "fit the floor build's record", "--earlier", first.folder, **options
    )


def test_a_name_that_does_not_gate_cannot_be_on_a_list(world):
    first = world.run(stop_after=3)
    name = NOT_GATING["P"]
    edit_start(first, lambda x: x["rules"]["can_count"]["P"].append(name))
    options = change_program(world, SEEN)
    world.refuses(
        "fit the floor build's record", "--earlier", first.folder, **options
    )


@pytest.mark.parametrize("arm", ["E", "P"])
@pytest.mark.parametrize("margin", [0.0, -1.0])
def test_a_margin_is_above_zero(world, monkeypatch, arm, margin):
    """Where the rules are made, and where an older start's are read."""
    first = world.run(stop_after=3)
    edit_start(first, lambda x: x["rules"]["margins"].update({arm: margin}))
    options = change_program(world, SEEN)
    world.refuses("was changed or lost", "--earlier", first.folder, **options)
    rules = dataclasses.replace(
        bite.RULES, **{f"margin_{arm.lower()}": margin}
    )
    monkeypatch.setattr(bite, "RULES", rules)
    world.refuses("isn't above zero")


@pytest.mark.parametrize("part", ["margins", "can_count"])
def test_an_unchanged_program_has_the_same_rules(world, part):
    first = world.run(stop_after=3)

    def change(page):
        if part == "margins":
            page["rules"]["margins"]["P"] = 1.75
        else:
            page["rules"]["can_count"]["P"].pop()

    edit_start(first, change)
    world.refuses("fit the floor build's record", "--earlier", first.folder)


@pytest.mark.parametrize("met_before", [False, True])
def test_after_a_change_failing_by_either_rule_is_enough(
    world, monkeypatch, met_before
):
    """An arm that was met has to be a miss by today's margin as well."""
    world.set_long("P", -0.15 if met_before else -0.11)
    first = stop_before(world, "arm P:")
    drop_verdict(first, "P")
    seen = [line["cell"] for line in first.saved()]
    source = "--earlier", first.folder
    margin = 3.0 if met_before else 1.5
    rules = dataclasses.replace(bite.RULES, margin_p=margin)
    monkeypatch.setattr(bite, "RULES", rules)
    options = change_program(world, seen)
    world.refuses("has failed before", *source, **options)


def test_a_saved_gap_on_todays_margin_is_no_miss(world, monkeypatch):
    """It was a miss by the margin it was scored under."""
    world.set_long("P", 0.0)
    world.scores[GATING["P"]] = scored(GATING["P"], -0.1875)
    first = stop_before(world, "arm P:")
    line = first.lines(f"cell {GATING['P']}:")[0]
    assert "gap -0.1875;" in line and "margin yes" in line
    seen = [line["cell"] for line in first.saved()]
    rules = dataclasses.replace(bite.RULES, margin_p=3.0)
    monkeypatch.setattr(bite, "RULES", rules)
    drop_verdict(first, "P")
    options = change_program(world, seen)
    world.refuses("has failed before", "--earlier", first.folder, **options)


def test_after_a_change_a_small_cells_miss_still_counts(world):
    """The print hides its gap, and the folder has it."""
    world.set_long("P", 0.0)
    small = GATING["P"]
    world.scores[small] = scored(small, -0.375, 9)
    first = stop_before(world, "arm P:")
    drop_verdict(first, "P")
    seen = [line["cell"] for line in first.saved()]
    options = change_program(world, seen)
    assert world.run("--earlier", first.folder, **options).code == 0


@pytest.mark.parametrize("carried", [False, True])
def test_a_shorter_list_today_judges_the_old_cells_too(
    world, monkeypatch, carried
):
    """The old list wasn't complete when it stopped, and today's is."""
    world.set_long("P", 0.0)
    last = LONG_P[-1]
    assert last != GATING["P"]
    world.scores[GATING["P"]] = scored(GATING["P"], -0.01, 9)
    first = world.run(stop_after=bite.ALL_CELLS.index(last))
    seen = [line["cell"] for line in first.saved()]
    assert set(LONG_P) - set(seen) == {last}
    if carried:
        first = world.run("--earlier", first.folder, stop_after=0)
    rules_page = bite.rules_page

    def shorter(*arguments):
        page = rules_page(*arguments)
        page["can_count"]["P"].remove(last)
        return page

    monkeypatch.setattr(bite, "rules_page", shorter)
    options = change_program(world, seen)
    world.refuses("has failed before", "--earlier", first.folder, **options)


def test_a_saved_met_that_its_cells_contradict_is_not_believed(world):
    world.set_long("E", 0.0)
    first = stop_before(world, f"cell {bite.ALL_CELLS[-1]}:")
    verdicts = [x | {"met": True} for x in first.saved("verdict")]
    save_again(first, verdicts=verdicts)
    assert all(line["met"] for line in first.saved("verdict"))
    second = world.run("--earlier", first.folder)
    assert second.code == 2
    assert second.lines("arm E:")[0].startswith("arm E: failed")
    assert second.saved("verdict")[0]["met"] is False


@pytest.mark.parametrize("name", ["E/m30_49/C_mean", "E/m30_49/PIAx_p50"])
def test_a_saved_cell_has_its_own_kind_of_gap(world, name):
    first = world.run(stop_after=40)
    kinds = {"difference": "log_ratio", "log_ratio": "difference"}
    lines = first.saved()
    for line in lines:
        if line["cell"] == name:
            line["gap"] = kinds[line["gap"]]
    assert name in [line["cell"] for line in lines]
    save_again(first, cells=lines)
    world.refuses("was changed or lost", "--earlier", first.folder)


@pytest.mark.parametrize("name", ["my out", "out\n"])
def test_the_output_folders_name_must_print_as_one_word(world, name):
    world.refuses("one word", out_dir=world.folder / name)


def test_another_file_in_the_earlier_folder_is_left_out(world):
    first = world.run(stop_after=3)
    (first.folder / "Icon\r").write_text("not the program's")
    second = world.run("--earlier", first.folder, stop_after=5)
    files = [f["file"] for f in second.start()["given"]["starts"][0]["files"]]
    assert files == [bite.START_FILE, bite.CELLS_FILE]
    assert world.run("--earlier", second.folder).code == 0


@pytest.mark.parametrize("tau", [0.0625, 0.10, 0.0])
def test_a_removed_correlation_must_have_exceeded_its_limit(world, tau):
    name = "P/w_divsep/corr_lag10"
    world.set_long("P", 0)
    world.scores[name] = scored(name, -0.25)
    cell = by_name(world.floor)[name]
    over_its_limit(cell)
    cell.update(tau=tau, limit=0.10)
    world.refuses("floor build's record doesn't have the form")


@pytest.mark.parametrize("different", [False, True])
def test_each_new_entry_syncs_its_parent(world, monkeypatch, different):
    start = []
    if different:
        first = world.run(stop_after=3)
        world.scores[SEEN[0]] = scored(SEEN[0], -0.125)
        start = ["--earlier", first.folder]
    out = world.folder / "new"
    events = []

    def sync(fd):
        info = os.fstat(fd)
        if stat.S_ISDIR(info.st_mode):
            if os.path.samestat(info, world.folder.stat()):
                assert out.is_dir()
                events.append("parent")
            else:
                assert os.path.samestat(info, out.stat())
                events.append({p.name for p in out.iterdir()})

    monkeypatch.setattr(bite.os, "fsync", sync)
    result = world.run(*start, out_dir=out)
    assert result.code == (3 if different else 0)
    files = ["gate-h1-bite-cells.jsonl", "gate-h1-bite-start.json"]
    if different:
        files.append("gate-h1-bite-differs.json")
    else:
        files.extend(
            ["gate-h1-bite-verdict.jsonl", "gate-h1-bite-finished.json"]
        )
    assert events == [
        "parent",
        *(set(files[: i + 1]) for i in range(len(files))),
    ]


def test_the_six_registered_software_versions():
    assert dict(bite.Rules().software) == {
        "python": "3.14.7",
        "numpy": "2.5.5",
        "pandas": "3.1.1",
        "scipy": "1.18.1",
        "scikit-learn": "1.8.0",
        "quantile-forest": "1.4.2",
    }


def test_every_required_cell_and_alternative_in_the_lock():
    assert bite.Rules().lock == (
        ("E/m30_49/PIAx_p50",),
        ("E/m30_49/Z_mean",),
        ("E/m30_49/Q20_share",),
        ("E/m50_69/PIAx_p50",),
        ("E/m50_69/Z_mean",),
        ("E/m50_69/Q20_share",),
        ("E/w30_49/PIAx_p50",),
        ("E/w30_49/Z_mean",),
        ("E/w30_49/Q20_share",),
        ("E/w50_69/PIAx_p50",),
        ("E/w50_69/Z_mean",),
        ("E/w50_69/Q20_share",),
        ("E/m30_49/corr_2006_T35", "E/m30_49/corr_2006_1996"),
        ("E/m50_69/corr_2006_T35", "E/m50_69/corr_2006_1996"),
        ("E/w30_49/corr_2006_T35", "E/w30_49/corr_2006_1996"),
        ("E/w50_69/corr_2006_T35", "E/w50_69/corr_2006_1996"),
        ("P/m_married/M_p50",),
        ("P/m_married/Zr_mean",),
        ("P/m_not_disabled/M_p50",),
        ("P/m_not_disabled/Zr_mean",),
        ("P/w_married/M_p50",),
        ("P/w_married/Zr_mean",),
        ("P/w_not_disabled/M_p50",),
        ("P/w_not_disabled/Zr_mean",),
        (
            "P/m_married/corr_2022_M",
            "P/m_married/corr_lag10",
            "P/m_not_disabled/corr_2022_M",
            "P/m_not_disabled/corr_lag10",
        ),
        (
            "P/w_married/corr_2022_M",
            "P/w_married/corr_lag10",
            "P/w_not_disabled/corr_2022_M",
            "P/w_not_disabled/corr_lag10",
        ),
    )


def test_an_unchecked_fill_stops_the_run_before_a_statistic(world):
    world.opened.append(
        bite.OpenedFile("unlisted.bin", "fill", 1, digest(b"x"))
    )
    result = world.run()
    assert (result.code, result.out) == (1, "")
    assert "hasn't checked" in result.err
    assert not list(result.folder.iterdir())


@pytest.mark.parametrize("change", ["commit", "computer"])
def test_only_an_unchanged_folder_can_finish_a_failed_print(
    world, monkeypatch, change
):
    world.set_long("E", 0)
    first = stop_before_last_cell(world, monkeypatch)
    if change == "commit":
        world.commit = "b" * 40
    else:
        move(world)
    world.refuses("has failed before", "--earlier", first.folder)


# --------------------------------------------------------------------------
# A start that only prints
# --------------------------------------------------------------------------
def stop_at(world, monkeypatch, start, number):
    """Start the program and stop it before it prints this line."""
    say, lines = bite.Printer.say, []

    def interrupt(printer, line, last=False):
        lines.append(line)
        if len(lines) == number:
            raise KeyboardInterrupt
        say(printer, line, last)

    with monkeypatch.context() as patch:
        patch.setattr(bite.Printer, "say", interrupt)
        result = world.run(*start)
    assert result.code == 1
    assert len(result.out.splitlines()) == number - 1
    return result


@pytest.mark.parametrize("failed", [False, True])
def test_a_start_that_only_prints_says_so_in_its_first_line(
    world, monkeypatch, failed
):
    if failed:
        world.set_long("E", 0)
    first = stop_before_last_cell(world, monkeypatch)
    second = world.run("--earlier", first.folder)
    sha = digest((first.folder / bite.START_FILE).read_bytes())
    assert second.out.splitlines()[0] == (
        f"given: {first.folder.name} {sha}, prints only"
    )
    assert second.start()["given"]["prints_only"] is True
    assert first.start()["given"]["prints_only"] is False


@pytest.mark.parametrize("failed", [False, True])
@pytest.mark.parametrize("line", [1, 40, 120, 160])
def test_a_start_that_only_prints_may_stop_and_start_again(
    world, monkeypatch, failed, line
):
    """From its own folder, wherever it stopped, and again after that."""
    if failed:
        world.set_long("P", 0)
    whole = world.run()
    result = stop_before_last_cell(world, monkeypatch)
    for number in (line, line):
        result = stop_at(
            world, monkeypatch, ("--earlier", result.folder), number
        )
        assert result.saved() == whole.saved()
        assert result.saved("verdict") == whole.saved("verdict")
    asked = world.asked
    last = world.run("--earlier", result.folder)
    assert last.code == whole.code == (2 if failed else 0)
    assert world.asked == asked
    for prefix in ("cell ", "arm ", "check:"):
        assert last.lines(prefix) == whole.lines(prefix)


@pytest.mark.parametrize("failed", [False, True])
@pytest.mark.parametrize("arm", ["E", "P"])
def test_a_verdict_that_was_not_saved_is_worked_out_and_saved(
    world, monkeypatch, arm, failed
):
    if failed:
        world.set_long(arm, 0)
    whole = world.run()
    first = stop_before_last_cell(world, monkeypatch)
    drop_verdict(first, arm)
    second = world.run("--earlier", first.folder)
    assert second.code == whole.code == (2 if failed else 0)
    for prefix in ("cell ", "arm ", "check:"):
        assert second.lines(prefix) == whole.lines(prefix)

    def by_arm(result):
        return {line["arm"]: line for line in result.saved("verdict")}

    assert by_arm(second) == by_arm(whole)


@pytest.mark.parametrize(
    "name, times", [("CELLS", 1), ("CELLS", 5), ("START", 1)]
)
def test_a_folder_of_a_print_that_never_began_is_refused(
    world, monkeypatch, name, times
):
    """Nothing was printed then, so the folder before it is enough."""
    first = stop_before_last_cell(world, monkeypatch)
    append, done = bite.append, []

    def failing(path, value):
        if path.name == getattr(bite, f"{name}_FILE"):
            done.append(path)
            if len(done) == times:
                raise KeyboardInterrupt
        append(path, value)

    with monkeypatch.context() as patch:
        patch.setattr(bite, "append", failing)
        second = world.run("--earlier", first.folder)
    assert (second.code, second.out) == (1, "")
    world.refuses("was changed or lost", "--earlier", second.folder)
    assert world.run("--earlier", first.folder).code == 0


# --------------------------------------------------------------------------
# The packages that Python loads
# --------------------------------------------------------------------------
@pytest.mark.parametrize(
    "name", ["numpy", "pandas", "scipy", "sklearn", "quantile_forest"]
)
@pytest.mark.parametrize("fault", ["version", "no version", "folder", "none"])
def test_a_package_that_python_loads(world, name, fault):
    """The installed records are right, and what Python loads is not."""
    right = vars(world.modules[name])
    world.modules[name] = {
        "version": SimpleNamespace(**right | {"__version__": "9.9.9"}),
        "no version": SimpleNamespace(__file__=right["__file__"]),
        "folder": SimpleNamespace(
            **right | {"__file__": str(world.folder / name / "__init__.py")}
        ),
        "none": ImportError("0.9999777"),
    }[fault]
    missing = world.folder / "not there"
    world.refuses("loads another copy", floor_record=missing)


def test_the_packages_of_this_environment(monkeypatch):
    """Two real packages pass, with the versions that are installed here."""
    names = {"numpy": "numpy", "pandas": "pandas"}
    monkeypatch.setattr(bite, "MODULES", names)
    bite.check_modules(
        {name: importlib.metadata.version(name) for name in names}
    )


# --------------------------------------------------------------------------
# Every way in which text could get out, in a process of its own
# --------------------------------------------------------------------------
#: Starts the program with this file's invented world. The scorer speaks in
#: one way for each method that is called.
CHILD = """
import atexit
import ctypes
import importlib.util
import json
import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest

_, tests, program, folder, way, start = sys.argv
for stream in (sys.stdout, sys.stderr):
    logging.getLogger().addHandler(logging.StreamHandler(stream))
if "OWN_COPY" in os.environ:
    own = os.fdopen(os.dup(int(os.environ["OWN_COPY"])), "w")
    logging.getLogger().addHandler(logging.StreamHandler(own))
if "STALE" in os.environ:
    stale = open(os.environ["STALE"], "w")
    os.close(stale.fileno())
    logging.getLogger().addHandler(logging.StreamHandler(stale))
spec = importlib.util.spec_from_file_location("bite_tests", tests)
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
module.bite = module.load(Path(program))
world = module.World(Path(folder), Path(folder), pytest.MonkeyPatch())


class Loud(module.Strawman):
    def cell(self, name):
        if name == module.bite.ALL_CELLS[1]:
            exec(way)
        return super().cell(name)


arguments, _ = world.command(*json.loads(start))
sys.exit(module.bite.main(arguments, lambda options: Loud(world)))
"""
#: A program that writes to every output that it was given.
WRITER = """
import os
for output in range(1, 256):
    try:
        os.write(output, b"987654321")
    except OSError:
        pass
"""
WAYS = {
    "Python's streams": """
        for stream in (sys.stdout, sys.stderr):
            print("987654321", file=stream, flush=True)
    """,
    "original streams": """
        for stream in (sys.__stdout__, sys.__stderr__):
            print("987654321", file=stream, flush=True)
    """,
    "log handler": 'logging.getLogger().error("987654321")',
    "direct write": """
        os.write(1, b"987654321")
        os.write(2, b"987654321")
    """,
    "compiled code": """
        library = ctypes.CDLL(None)
        library.puts(b"987654321")
        library.fflush(None)
    """,
    "compiled code at the end": 'ctypes.CDLL(None).puts(b"987654321")',
    "child process": f"""
        command = [sys.executable, "-c", {WRITER!r}]
        subprocess.run(command, close_fds=False)
    """,
    "shutdown": """
        for stream in (sys.stdout, sys.stderr):
            atexit.register(print, "987654321", file=stream, flush=True)
    """,
}
HIDING = "    os.dup2(nowhere, 1)\n    os.dup2(nowhere, 2)\n"
KEEPING = "        fcntl.fcntl({0}, fcntl.F_DUPFD_CLOEXEC, 200),\n"


def changed_program(folder, changes):
    """A copy of the program with other text in the place of some."""
    source = PROGRAM.read_text()
    for removed, instead in changes.items():
        assert source.count(removed) == 1
        source = source.replace(removed, instead)
    path = folder / "changed.py"
    path.write_text(source)
    return path


def run_child(
    folder,
    way="pass",
    program=PROGRAM,
    closed="",
    start=(),
    unread="",
    own=None,
    stale=None,
    limit=None,
):
    """The exit code and both outputs, closed as the shell is told.

    The unread output, if any, is a pipe that nobody reads. A log handler may
    have its own copy of an output, or a stream of its own whose descriptor is
    closed. The limit is on the number of open files.
    """
    folder.mkdir(exist_ok=True)
    way = textwrap.dedent(way).strip()
    least = "" if limit is None else f"ulimit -n {limit}; "
    more = {"OWN_COPY": own, "STALE": stale}
    more = {name: str(value) for name, value in more.items() if value}
    command = [
        *("/bin/bash", "-c", f'{least}exec "$@" {closed}', "sh"),
        *(sys.executable, "-B", "-c", CHILD, str(Path(__file__).resolve())),
        *(str(program), str(folder), way, json.dumps(start)),
    ]
    reader, writer = os.pipe()
    os.close(reader)
    outputs = dict.fromkeys(("stdout", "stderr"), subprocess.PIPE)
    if unread:
        outputs[unread] = writer
    try:
        done = subprocess.run(
            command,
            stdin=subprocess.DEVNULL,
            text=True,
            env=os.environ | more,
            **outputs,
        )
    finally:
        os.close(writer)
    return done.returncode, done.stdout or "", done.stderr or ""


@pytest.fixture(scope="module")
def whole_print(tmp_path_factory):
    """What the invented world prints if nothing goes wrong."""
    code, out, err = run_child(tmp_path_factory.mktemp("whole") / "world")
    assert (code, err) == (0, "")
    assert out.endswith("check: met\n")
    return out


@pytest.mark.parametrize("way", WAYS)
def test_no_other_text_gets_out(tmp_path, whole_print, way):
    outcome = run_child(tmp_path / "world", WAYS[way])
    assert outcome == (0, whole_print, "")


@pytest.mark.parametrize("way", WAYS)
def test_it_would_get_out_of_a_program_that_hides_nothing(tmp_path, way):
    """So the test above can fail."""
    program = changed_program(tmp_path, {HIDING: ""})
    code, out, err = run_child(tmp_path / "world", WAYS[way], program)
    assert code == 0
    assert "987654321" in out + err


def test_a_child_process_would_write_to_the_private_copies(tmp_path):
    """If it got them. The outputs themselves are hidden here."""
    kept = {
        text: text.replace("_CLOEXEC", "")
        for text in (KEEPING.format(1), KEEPING.format(2))
    }
    program = changed_program(tmp_path, kept)
    way = WAYS["child process"]
    code, out, err = run_child(tmp_path / "world", way, program)
    assert code == 0
    assert "987654321" in out
    assert "987654321" in err


@pytest.mark.parametrize("closed", ["1>&-", "2>&-", "1>&- 2>&-"])
def test_an_output_that_is_closed_at_the_start(tmp_path, closed):
    outcome = run_child(tmp_path / "world", closed=closed)
    assert outcome == (5, "", "")
    assert not list((tmp_path / "world").glob("out-*"))


#: Ways in which something could hold an output already: its own copy, a high
#: number, descriptor 0, and the output's file opened once more by its name.
HOLDERS = {
    "copy": lambda number, path: os.dup(number),
    "high number": lambda number, path: fcntl.fcntl(
        number, fcntl.F_DUPFD_CLOEXEC, 200
    ),
    "input": lambda number, path: os.dup2(number, 0),
    "name": lambda number, path: os.open(path, os.O_RDONLY),
}


def run_after(world, first):
    """Run the program, and do this before its first step."""
    hide = bite.hide_outputs

    def late_hide():
        first()
        return hide()

    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(bite, "hide_outputs", late_hide)
        # A record that isn't there shows that nothing was read.
        return world.run(floor_record=world.folder / "not there")


@pytest.mark.parametrize("number", [1, 2])
@pytest.mark.parametrize("holder", HOLDERS)
def test_another_descriptor_that_leads_to_an_output(world, holder, number):
    path, opened = world.folder / f"output-{number}", []
    before = os.dup(0)
    try:
        result = run_after(
            world, lambda: opened.append(HOLDERS[holder](number, path))
        )
    finally:
        os.dup2(before, 0)
        for descriptor in {before, *opened} - {0}:
            os.close(descriptor)
    sentence = f"stopped: Descriptor {opened[0]} leads to an output as well.\n"
    assert (result.code, result.out, result.err) == (5, "", sentence)
    assert not result.folder.exists()


@pytest.mark.parametrize("number", [1, 2])
def test_an_output_that_is_closed_after_the_start(world, number):
    result = run_after(world, lambda: os.close(number))
    assert (result.code, result.out, result.err) == (5, "", "")


@pytest.mark.parametrize("name", ["__stdout__", "__stderr__"])
def test_a_file_that_took_the_number_of_an_output(world, monkeypatch, name):
    """Python has no stream for the output then, and the number is open."""
    monkeypatch.setattr(sys, name, None)
    result = run_after(world, lambda: None)
    assert (result.code, result.out, result.err) == (5, "", "")


@pytest.mark.parametrize("fault", ["list", "file"])
def test_descriptors_that_cannot_be_read(world, monkeypatch, fault):
    listdir, file_of = os.listdir, bite.file_of

    def failing_list(folder="."):
        if folder == "/dev/fd":
            raise PermissionError(errno.EACCES, "0.9999777")
        return listdir(folder)

    def failing_file(descriptor):
        if descriptor not in (1, 2):
            raise OSError(errno.EIO, "0.9999777")
        return file_of(descriptor)

    if fault == "list":
        monkeypatch.setattr(os, "listdir", failing_list)
    else:
        monkeypatch.setattr(bite, "file_of", failing_file)
    result = run_after(world, lambda: None)
    assert (result.code, result.out, result.err) == (5, "", "")


@pytest.mark.parametrize("number", [1, 2])
def test_a_log_handler_with_its_own_copy(tmp_path, number):
    way = WAYS["log handler"]
    code, out, err = run_child(tmp_path / "world", way, own=number)
    assert (code, out) == (5, "")
    assert re.fullmatch(
        r"stopped: Descriptor \d+ leads to an output as well\.\n", err
    )
    assert not list((tmp_path / "world").glob("out-*"))


def test_a_log_stream_whose_descriptor_is_closed(tmp_path, whole_print):
    """Its number is free, and no private copy may take it."""
    way = WAYS["log handler"]
    outcome = run_child(tmp_path / "world", way, stale=tmp_path / "log")
    assert outcome == (0, whole_print, "")


def test_that_stream_would_get_text_out(tmp_path):
    """If the copies took the lowest free numbers."""
    low = {
        text: text.replace("200", "3")
        for text in (KEEPING.format(1), KEEPING.format(2))
    }
    program = changed_program(tmp_path, low)
    code, out, _ = run_child(
        tmp_path / "world",
        WAYS["log handler"],
        program,
        stale=tmp_path / "log",
    )
    assert code == 0
    assert "987654321" in out


@pytest.mark.parametrize("limit", [150, 256])
def test_a_limit_on_open_files(tmp_path, whole_print, limit):
    """A job of launchd has 256."""
    outcome = run_child(tmp_path / "world", limit=limit)
    assert outcome == ((0, whole_print, "") if limit == 256 else (5, "", ""))


@pytest.mark.parametrize("number", [1, 2])
def test_that_handler_would_get_text_out(tmp_path, number):
    look = "            raise SharedOutput(descriptor)\n"
    program = changed_program(tmp_path, {look: "            pass\n"})
    way = WAYS["log handler"]
    outcome = run_child(tmp_path / "world", way, program, own=number)
    assert outcome[0] == 0
    assert "987654321" in outcome[number]


def test_the_refit_has_the_same_lines_for_its_outputs():
    """Word for word, once both programs are here."""
    other = PROGRAM.with_name("fit_gate_h1_fill_refit.py")
    if not other.exists():
        pytest.skip("the refit's script isn't in this checkout")
    shared = {"SharedOutput", "file_of", "hide_outputs", "write_lines"}
    found = []
    for path in (PROGRAM, other):
        source = path.read_text()
        found.append(
            {
                node.name: ast.get_source_segment(source, node)
                for node in ast.parse(source).body
                if getattr(node, "name", None) in shared
            }
        )
    assert found[0].keys() == shared
    assert found[0] == found[1]


def test_an_output_that_nobody_reads(tmp_path):
    """The first line fails, so nothing is written on either output."""
    outcome = run_child(tmp_path / "world", unread="stdout")
    assert outcome == (4, "", "")


def test_a_refusal_that_cannot_be_printed(tmp_path):
    outcome = run_child(
        tmp_path / "world", unread="stderr", start=["--no-such-option"]
    )
    assert outcome == (1, "", "")


@pytest.mark.parametrize("error", [OSError("0.9999777"), KeyboardInterrupt()])
def test_a_lost_sentence_raises_nothing(world, monkeypatch, error):
    """An error out of the program would end in the same code by accident."""

    def failing(output, content):
        raise error

    monkeypatch.setattr(bite.os, "write", failing)
    result = world.run("--no-such-option")
    assert (result.code, result.out, result.err) == (1, "", "")


# --------------------------------------------------------------------------
# Writing a line
# --------------------------------------------------------------------------
def test_an_output_that_takes_a_few_bytes_at_a_time(world, monkeypatch):
    whole = world.run()
    write = os.write
    with monkeypatch.context() as patch:
        patch.setattr(
            bite.os,
            "write",
            lambda output, content: write(output, content[:7]),
        )
        result = world.run()
    assert (result.code, result.out, result.err) == (0, whole.out, "")


@pytest.mark.parametrize(
    "answer",
    [0, OSError("0.9999777"), BlockingIOError(), KeyboardInterrupt()],
    ids=["nothing taken", "error", "full pipe", "interrupt"],
)
@pytest.mark.parametrize("line", [1, 50, 161])
def test_an_output_that_fails_in_a_line(world, monkeypatch, answer, line):
    """Nothing more is written. The next start goes on from what was saved."""
    whole = world.run()
    lines = whole.out.splitlines(keepends=True)
    write, calls = os.write, []

    def failing(output, content):
        calls.append(output)
        if len(calls) < line:
            return write(output, content)
        if len(calls) == line:
            return write(output, content[:3])
        if isinstance(answer, BaseException):
            raise answer
        return answer

    with monkeypatch.context() as patch:
        patch.setattr(bite.os, "write", failing)
        result = world.run()
    assert len(calls) == line + 1
    assert (result.code, result.err) == (4, "")
    assert result.out == "".join(lines[: line - 1]) + lines[line - 1][:3]
    second = world.run("--earlier", result.folder)
    assert second.code == 0
    assert second.lines("cell ") == whole.lines("cell ")


@pytest.mark.parametrize("failed", [False, True])
def test_a_failure_after_the_last_line_writes_nothing_more(
    world, monkeypatch, failed
):
    if failed:
        world.set_long("E", 0)
    whole, append = world.run(), bite.append

    def failing(path, value):
        if path.name == bite.FINISHED_FILE:
            raise OSError("0.9999777")
        append(path, value)

    with monkeypatch.context() as patch:
        patch.setattr(bite, "append", failing)
        result = world.run()
    assert (result.code, result.out, result.err) == (4, whole.out, "")
    # The next start only prints, and ends as this one should have.
    assert world.run("--earlier", result.folder).code == whole.code


def test_the_text_at_the_top_explains_every_exit_code():
    explained = [
        int(line[0])
        for line in bite.__doc__.splitlines()
        if line[:1].isdigit() and line[1:3] == "  "
    ]
    assert explained == [0, 1, 2, 3, bite.NOT_PRINTED, bite.NO_OUTPUTS]
