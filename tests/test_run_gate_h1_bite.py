"""Tests of the H1 gate's bite check, on invented numbers only."""

import ast
import contextlib
import dataclasses
import datetime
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
import resource
import stat
import struct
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
RESULT = "gate-h1-bite-result.json"
FIRST = "gate-h1-bite-result.json.first"
END = b"\ncomplete\n"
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
        "spread_m": 0.02 if statistic.startswith("PIAx") else None,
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
        "first_computer": None,
        "software": dict(bite.RULES.software),
        "files": [
            entry("epuf", "EPUF2006_ANNUAL.csv", source="epuf"),
            entry("psid", "family/2023/FAM2023ER.txt", source="psid"),
        ],
        "replicates": {
            "file": "gate-h1-floor-replicates.npz",
            "sha256": digest(b"replicates"),
        },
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
            "draws_factor": 1.1,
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
        return self.world.opened

    def cell(self, name):
        if name == self.world.stop_at:
            raise RuntimeError(self.world.error_text)
        return self.world.scores[name]


def page_of(content):
    """What a result file holds before the line that says it's complete."""
    assert content.endswith(END)
    return json.loads(content.removesuffix(END))


class Result(NamedTuple):
    code: int
    out: str
    err: str
    folder: Path

    def lines(self, start):
        lines = self.out.splitlines()
        return [line for line in lines if line.startswith(start)]

    def page(self):
        return page_of((self.folder / RESULT).read_bytes())

    def saved(self, part="cells"):
        return self.page()[part]


class World:
    """Everything the program meets. A test changes a part and runs it."""

    def __init__(self, folder, pages, patch):
        self.folder, self.pages = folder, pages
        self.commit = "a" * 40
        self.computer = digest(b"this computer")
        self.versions = dict(bite.RULES.software)
        self.floor = floor_record()
        (pages / "gate-h1-floor-replicates.npz").write_bytes(b"replicates")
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
        self.asked = self.starts = 0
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
        patch.setattr(bite, "FULL_SYNC", None, raising=False)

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

    def floor_bytes(self):
        return self.page(self.floor).read_bytes()

    def command(self, *start, stop_after=None, **changes):
        """The arguments of the next start, with any more, and its folder."""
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
        arguments = [str(part) for part in start]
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
        asked, out = self.asked, changes.get("out_dir")

        def names():
            is_folder = out is not None and out.is_dir()
            return sorted(out.iterdir()) if is_folder else out and out.exists()

        before = names()
        result = self.run(*start, **changes)
        assert result.code == 1
        assert result.out == ""
        assert result.err.startswith("stopped: ")
        assert result.err.count("\n") == 1
        assert sentence in result.err
        assert self.asked == asked
        assert names() == before
        if out is None:
            assert not result.folder.exists()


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
    assert result.saved("verdicts") == [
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
    saved = result.saved()[bite.ALL_CELLS.index(first)]
    assert (saved["values"][-1][0], saved["mean_gap"]) == (None, None)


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
    verdict = result.saved("verdicts")["EP".index(arm)]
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


def test_the_verdict_is_printed_after_the_last_cell_that_counts(
    world,
):
    result = world.run()
    assert [line["arm"] for line in result.saved("verdicts")] == ["E", "P"]
    out = result.out.splitlines()
    for arm, last in (
        ("E", "E/w50_69/corr_2006_T35"),
        ("P", "P/w_not_disabled/corr_lag10"),
    ):
        assert out[out.index(f"arm {arm}: met") - 1].startswith(
            f"cell {last}:"
        )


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
        ["--colour", "blue-7731"],
        ["--first-start"],
        ["--earlier", "folder-7731"],
        ["--amendment", "page-7731"],
        ["--point", "blue-7731"],
        ["--help"],
    ],
)
def test_an_unknown_option_refuses_without_a_value(world, start):
    world.refuses("The command takes --floor-record", *start)
    assert "7731" not in world.run(*start).err


def test_the_command_line_has_no_scorer_and_opens_nothing(world):
    arguments = ["--pointer", "p", "--commit", "c"]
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


def test_the_output_folder_has_a_parent_and_lies_outside_git(world):
    old = world.folder / "old"
    old.mkdir()
    world.refuses("doesn't exist", out_dir=world.folder / "no" / "out")
    (old / ".git").mkdir()
    (old / "inner").mkdir()
    # The top of a work tree itself, a folder in it, and a new one.
    world.refuses("inside a git", out_dir=old)
    world.refuses("inside a git", out_dir=old / "inner")
    world.refuses("inside a git", out_dir=old / "out")
    world.refuses("inside a git", out_dir=old / "inner" / "out")
    # A link that leads into the work tree, and one that leads nowhere.
    (world.folder / "link").symlink_to(old / "inner")
    world.refuses("inside a git", out_dir=world.folder / "link")
    world.refuses("inside a git", out_dir=world.folder / "link" / "out")
    (world.folder / "dangling").symlink_to(world.folder / "nothing")
    world.refuses("isn't a folder", out_dir=world.folder / "dangling")
    (world.folder / "file").write_text("invented")
    world.refuses("isn't a folder", out_dir=world.folder / "file")
    # In a linked work tree .git is a file.
    linked = world.folder / "linked"
    linked.mkdir()
    (linked / ".git").write_text("gitdir: invented\n")
    world.refuses("inside a git", out_dir=linked / "out")


def test_a_relative_output_folder_stays_where_it_was(world, monkeypatch):
    """Even if the very first check of the run changes the current folder."""
    elsewhere = world.folder / "elsewhere"
    for folder in (world.folder, elsewhere):
        (folder / "out").mkdir(parents=True)
    monkeypatch.chdir(world.folder)

    def moving():
        os.chdir(elsewhere)
        return world.commit

    monkeypatch.setattr(bite, "clean_commit", moving)
    result = world.run(out_dir="out")
    assert (result.code, result.err) == (0, "")
    assert [p.name for p in (world.folder / "out").iterdir()] == [RESULT]
    assert list((elsewhere / "out").iterdir()) == []


@pytest.mark.parametrize("held", [None, RESULT])
def test_a_relative_output_folder_that_is_new_or_holds_a_result(
    world, monkeypatch, held
):
    out, elsewhere = world.folder / "out", world.folder / "elsewhere"
    elsewhere.mkdir()
    if held:
        out.mkdir()
        (out / held).write_text("earlier")
    monkeypatch.chdir(world.folder)
    monkeypatch.setattr(
        bite, "clean_commit", lambda: (os.chdir(elsewhere), world.commit)[1]
    )
    result = world.run(out_dir="out")
    assert (result.code, world.asked) == ((1, 0) if held else (0, 1))
    assert [p.name for p in out.iterdir()] == [RESULT]
    assert list(elsewhere.iterdir()) == []


@pytest.mark.parametrize("held", [RESULT, FIRST, "notes.txt"])
@pytest.mark.parametrize("mode", [0o000, 0o444, 0o333, 0o555])
def test_a_folder_it_cannot_look_into_or_write_to(world, mode, held):
    """It is refused before the first cell, and nothing in it changes."""
    out = world.folder / "closed"
    out.mkdir()
    (out / held).write_text("anything")
    out.chmod(mode)
    try:
        result = world.run(out_dir=out)
    finally:
        out.chmod(0o755)
    sentence = "The program can't look into the output folder or write there."
    if mode in (0o333, 0o555) and held != "notes.txt":
        sentence = "The output folder "
    assert (result.code, result.out, world.asked) == (1, "", 0)
    assert result.err.startswith(f"stopped: {sentence}")
    assert [(p.name, p.read_text()) for p in out.iterdir()] == [
        (held, "anything")
    ]


def test_an_output_folder_it_cannot_tell_about(world, monkeypatch):
    out, look = world.folder / "kept", os.lstat
    out.mkdir()
    (out / RESULT).write_text("earlier")

    def broken(path, **options):
        if path == out / RESULT:
            raise OSError(errno.EIO, "invented")
        return look(path, **options)

    monkeypatch.setattr(os, "lstat", broken)
    world.refuses("can't look into", out_dir=out)


def test_an_output_folder_inside_one_it_cannot_look_into(world):
    above = world.folder / "above"
    (above / "out").mkdir(parents=True)
    above.chmod(0o000)
    try:
        world.refuses("can't look into", out_dir=above / "new")
        result = world.run(out_dir=above / "out")
    finally:
        above.chmod(0o755)
    assert (result.code, world.asked) == (1, 0)
    assert "can't look into" in result.err


def change(name, **fields):
    return lambda floor: by_name(floor)[name].update(fields)


def swap(floor):
    cells = floor["arm_p"]["cells"]
    cells[0], cells[1] = cells[1], cells[0]


def donors_spread_in_a_small_cell(record, donors):
    """The count of sufficient cells follows, so that alone is no fault."""
    cell = by_name(record)["E/m30_49/PIAx_p10"]
    not_sufficient(cell)
    cell.update(spread_m=donors)
    record["arm_e"]["J"] -= 1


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
    "no donors' spread": change("E/m30_49/PIAx_p50", spread_m=None),
    "donors' spread zero": change("E/m30_49/PIAx_p50", spread_m=0),
    "over its limit, no donors' spread": lambda f: (
        over_its_limit(by_name(f)["E/m30_49/PIAx_p10"]),
        by_name(f)["E/m30_49/PIAx_p10"].update(spread_m=None),
    ),
    "donors' spread below zero": lambda f: donors_spread_in_a_small_cell(
        f, -0.01
    ),
    "donors' spread hidden": change(
        "E/m30_49/PIAx_p50", spread_m="fewer than 10"
    ),
    "donors' spread of a mean": change("E/m30_49/Z_mean", spread_m=0.01),
    "donors' spread in arm P": change("P/m_never/M_p50", spread_m=0.01),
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
    "sufficient without a spread": change("E/m30_49/C_mean", spread=0.0),
    "removed without a spread": change("P/w_never/M_p50", spread=0),
    "spread below zero": change("E/m30_49/Q40_share", spread=-0.01),
    "first computer": lambda f: f.update(first_computer="another"),
    "no replicates": lambda f: f.pop("replicates"),
    "replicates elsewhere": lambda f: f["replicates"].update(file="../x"),
    "replicates in a folder": lambda f: f["replicates"].update(file="a/x"),
    "replicates' hash": lambda f: f["replicates"].update(sha256="x"),
    "factor below zero": lambda f: f["arm_p"].update(draws_factor=-1),
    "sufficient below zero": change("E/m30_49/C_mean", spread=-0.01),
    "arm P below zero": change("P/w_widowed/M_p25", spread=-0.01),
    "no factor for the draws": lambda f: f["arm_p"].update(draws_factor=0),
}


@pytest.mark.parametrize("fault", list(BROKEN_FLOORS))
def test_a_floor_record_with_a_fault_refuses(fault):
    record = floor_record()
    assert len(bite.floor_cells(record, bite.RULES)) == 150
    BROKEN_FLOORS[fault](record)
    with pytest.raises(bite.Refusal, match="the form it must have"):
        bite.floor_cells(record, bite.RULES)


def test_a_donors_spread_of_zero_or_none_is_fine_in_a_cell_with_too_few():
    for donors in (0, None):
        record = floor_record()
        donors_spread_in_a_small_cell(record, donors)
        assert len(bite.floor_cells(record, bite.RULES)) == 150


def test_a_spread_of_zero_is_fine_where_it_gates_nothing_or_is_hidden():
    record = floor_record()
    by_name(record)["E/m30_49/Q40_share"].update(spread=0)
    by_name(record)["P/m_never/corr_lag2"].update(spread="fewer than 10")
    assert len(bite.floor_cells(record, bite.RULES)) == 150


def test_a_floor_record_with_a_fault_stops_the_program(world):
    BROKEN_FLOORS["count"](world.floor)
    world.refuses("The floor build's record doesn't have the form")


@pytest.mark.parametrize("content", [None, b"other"])
def test_a_floor_record_whose_replicates_are_missing_or_others(world, content):
    folder = world.folder / "floor"
    folder.mkdir()
    record = folder / "gate-h1-floor-record.json"
    record.write_bytes(world.floor_bytes())
    if content is not None:
        (folder / "gate-h1-floor-replicates.npz").write_bytes(content)
    world.refuses("The replicates' file isn't the one", floor_record=record)


def test_the_replicates_are_the_file_that_the_record_names(world):
    world.floor["replicates"]["file"] = "other.npz"
    world.refuses("The replicates' file isn't the one")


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


@pytest.mark.parametrize("late", [0, 1, 44, 45, 149])
def test_a_file_opened_while_a_cell_is_scored_stops_the_run(
    world, monkeypatch, late
):
    honest, names = Strawman.cell, []

    def opens_late(self, name):
        names.append(name)
        if name == bite.ALL_CELLS[late]:
            other = bite.OpenedFile("other.txt", "psid", 1, digest(b"x"))
            self.world.opened = [*self.world.opened, other]
        return honest(self, name)

    monkeypatch.setattr(Strawman, "cell", opens_late)
    result = world.run()
    assert result.code == 1
    assert "hasn't checked" in result.err
    assert names == bite.ALL_CELLS[: late + 1]
    assert_nothing_shown(result)


def assert_nothing_shown(result):
    for start in ("cell", "arm", "result", "check"):
        assert result.lines(start) == []
    assert list(result.folder.iterdir()) == []


def reorder(cells):
    cells[3], cells[4] = cells[4], cells[3]


def sixth(change):
    """Change the sixth cell of a list."""
    return lambda cells: cells.insert(5, change(cells.pop(5)))


@pytest.mark.parametrize("arm", ["E", "P"])
@pytest.mark.parametrize(
    ("spoil", "scored"),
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
    world, monkeypatch, arm, spoil, scored
):
    honest, names = Strawman.cell, []
    cells = [world.scores[name] for name in bite.CELLS[arm]]
    spoil(cells)

    def spoiled(self, name):
        names.append(name)
        if name[0] == arm:
            return cells[bite.CELLS[arm].index(name)]
        return honest(self, name)

    monkeypatch.setattr(Strawman, "cell", spoiled)
    result = world.run()
    scored %= len(bite.CELLS[arm])
    assert result.code == 1
    # The wrong one is the last it asks for.
    assert names[-1] == bite.CELLS[arm][scored]
    assert result.err.endswith(f" {names[-1]}.\n")
    assert_nothing_shown(result)


# --------------------------------------------------------------------------
# Nothing before the last cell, and one file after it
# --------------------------------------------------------------------------
#: Every file that Python opens for writing, while a test listens.
HEARD, LISTENING = [], []


def hear(event, arguments):
    if LISTENING and event == "open":
        path, _, flags = arguments
        if flags & (os.O_WRONLY | os.O_RDWR) and not isinstance(path, int):
            HEARD.append(Path(os.fsdecode(path)))


sys.addaudithook(hear)


def recognizable(world):
    """Give every cell numbers of its own. Return every trace of them.

    Both arms are met. A trace is the text of a value, a count or a gap, or
    the eight bytes of a value.
    """
    traces = []
    for index, name in enumerate(bite.ALL_CELLS):
        pairs = [
            [
                float(f"0.3{index:03}{fold}271"),
                float(f"0.7{2 * index:03}{fold}828"),
            ]
            for fold in range(1 if name[0] == "E" else 5)
        ]
        people = 31000000 + index
        world.scores[name] = bite.ScoredCell(name, people, pairs)
        kind = "log_ratio" if "/PIAx_" in name else "difference"
        gap, _ = bite.measure({"gap": kind, "values": pairs}, TAU, 1.0)
        traces += [str(people), repr(abs(gap))[2:12]]
        traces += [repr(value)[2:] for pair in pairs for value in pair]
        traces += [struct.pack("<d", v) for pair in pairs for v in pair]
    traces = [t if isinstance(t, bytes) else t.encode() for t in traces]
    assert len(set(traces)) == len(traces) == 2 * 150 + 4 * (44 + 5 * 106)
    return traces


def shows(content, traces):
    """Whether something holds a cell's number, a cell's line or a verdict."""
    return bool(re.search(rb"\b(met|failed|cell|arm|gap)\b", content)) or any(
        trace in content for trace in traces
    )


class Half:
    """A file that takes half of what it is given, and stops."""

    def __init__(self, file, error):
        self.file, self.error = file, error

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.file.close()

    def write(self, content):
        self.file.write(content[: len(content) // 2])
        raise self.error


#: Where a start can stop: its exit code, the file it leaves, the number of
#: cells it has printed, and what it was doing.
STAGES = {
    "before the first cell": (1, None, 0, "scoring E/m30_49/PIAx_p10"),
    "after the first cell": (1, None, 0, "scoring E/m30_49/PIAx_p10"),
    "in the middle": (1, None, 0, f"scoring {bite.ALL_CELLS[75]}"),
    "at the last cell": (1, None, 0, "scoring P/couples/share_below_half"),
    "after the last cell": (1, None, 0, "scoring P/couples/share_below_half"),
    "before the verdicts": (1, None, 0, "working out the verdicts"),
    "before the file": (1, None, 0, "writing the result file"),
    "halfway through the file": (1, FIRST, 0, "writing the result file"),
    "before the rename": (1, FIRST, 0, "renaming the result file"),
    "after the rename": (4, RESULT, 0, "renaming the result file"),
    "before the first line": (4, RESULT, 0, "printing the result"),
    "in the middle of the print": (4, RESULT, 75, "printing the result"),
}
SCORING = list(STAGES)[:5]


def stop_there(patch, stage, error):
    """Make every start raise this error at one stage."""
    cell, files, opener = Strawman.cell, Strawman.files, Path.open
    rename, say, judge = os.rename, bite.Printer.say, bite.judge_arm
    middle, asked = bite.ALL_CELLS[75], []

    def now(*moments):
        if stage in moments:
            raise error

    def stopping_cell(self, name):
        asked.append(name)
        if len(asked) == 1:
            now("before the first cell")
        if name == middle:
            now("in the middle")
        if len(asked) == 150:
            now("at the last cell")
        return cell(self, name)

    def stopping_files(self):
        if len(asked) == 1:
            now("after the first cell")
        if len(asked) == 150:
            now("after the last cell")
        return files(self)

    def stopping_judge(*arguments):
        now("before the verdicts")
        return judge(*arguments)

    def stopping_open(self, mode="r", *arguments, **options):
        ours = self.name == FIRST and mode != "rb"
        if ours:
            now("before the file")
        file = opener(self, mode, *arguments, **options)
        half = ours and stage == "halfway through the file"
        return Half(file, error) if half else file

    def stopping_rename(*arguments):
        now("before the rename")
        rename(*arguments)
        now("after the rename")

    def stopping_say(printer, line, last=False):
        if line.startswith(f"cell {bite.ALL_CELLS[0]}:"):
            now("before the first line")
        if line.startswith(f"cell {middle}:"):
            now("in the middle of the print")
        say(printer, line, last)

    patch.setattr(Strawman, "cell", stopping_cell)
    patch.setattr(Strawman, "files", stopping_files)
    patch.setattr(bite, "judge_arm", stopping_judge)
    patch.setattr(Path, "open", stopping_open)
    patch.setattr(os, "rename", stopping_rename)
    patch.setattr(bite.Printer, "say", stopping_say)


def everything_left(world, patch, *start, **changes):
    """Run a start. Return it with each file that it made or changed."""
    temporary = world.folder / "temporary"
    temporary.mkdir(exist_ok=True)
    patch.setattr(tempfile, "tempdir", str(temporary))
    patch.setenv("TMPDIR", str(temporary))
    arguments, folder = world.command(*start, **changes)

    def contents(more=()):
        paths = {*world.folder.rglob("*"), *more}
        return {p: p.read_bytes() for p in paths if p.is_file()}

    before = contents()
    HEARD.clear()
    LISTENING.append(True)
    try:
        outcome = world.start_here(arguments, world.make_scorer)
    finally:
        LISTENING.clear()
    after = contents(HEARD)
    left = {p: c for p, c in after.items() if before.get(p) != c}
    return Result(*outcome, folder), left


@pytest.mark.parametrize("error", [KeyboardInterrupt, RuntimeError])
@pytest.mark.parametrize("stage", STAGES)
def test_a_stop_at_any_stage_shows_nothing_too_early(
    world, monkeypatch, stage, error
):
    traces = recognizable(world)
    whole = world.run()
    assert whole.code == 0
    code, name, printed, step = STAGES[stage]
    with monkeypatch.context() as patch:
        stop_there(patch, stage, error("0.9999777"))
        result, left = everything_left(world, patch)
    streams = {world.folder / "output-1", world.folder / "output-2"}
    assert {path for path in left if path not in streams} == (
        {result.folder / name} if name else set()
    )
    if name is None:
        # Not even an empty file.
        assert {path.name for path in HEARD} == {
            *("null", "output-1", "output-2")
        }
        for path, content in left.items():
            assert not shows(content, traces), path
    who = "An interrupt" if error is KeyboardInterrupt else "An error"
    if error is RuntimeError and stage in SCORING:
        who = "An error in the scorer"
    assert result.err == f"stopped: {who} stopped the program while {step}.\n"
    assert result.code == code
    assert len(result.lines("cell ")) == printed
    if not printed:
        assert not shows(result.out.encode(), traces)
    # What a file under either name holds, if there is one.
    final = (whole.folder / RESULT).read_bytes()
    if name:
        size = len(final) // 2 if "halfway" in stage else len(final)
        assert (result.folder / name).read_bytes() == final[:size]


@pytest.mark.parametrize("stage", STAGES)
def test_a_start_after_a_stop(world, monkeypatch, stage):
    """In a new folder, and in the same one once the leftover is moved."""
    recognizable(world)
    whole = world.run()
    final = (whole.folder / RESULT).read_bytes()
    with monkeypatch.context() as patch:
        stop_there(patch, stage, KeyboardInterrupt())
        stopped = world.run()
    left = STAGES[stage][1]
    if left:
        before = (stopped.folder / left).read_bytes()
        world.refuses("The output folder", out_dir=stopped.folder)
        assert (stopped.folder / left).read_bytes() == before
        (stopped.folder / left).rename(world.folder / "kept")
    for again in (world.run(), world.run(out_dir=stopped.folder)):
        assert (again.code, again.out, again.err) == (0, whole.out, "")
        assert (again.folder / RESULT).read_bytes() == final
    if left:
        assert (world.folder / "kept").read_bytes() == before


@pytest.mark.parametrize("stage", ["scoring", "before", "after"])
def test_a_start_that_is_killed(tmp_path, stage):
    """The system ends the process, so none of its own code runs."""
    kill = "os.kill(os.getpid(), 9)"
    rename = f"""
        def killed(*arguments, rename=os.rename):
            {"rename(*arguments)" if stage == "after" else "pass"}
            {kill}
        os.rename = killed
    """
    way = kill if stage == "scoring" else rename
    code, out, err = run_child(tmp_path / "world", way)
    assert (code, err) == (-9, "")
    assert out.startswith("announcement ")
    assert not shows(out.encode(), [])
    (folder,) = (tmp_path / "world").glob("out-*")
    name = {"scoring": [], "before": [FIRST], "after": [RESULT]}[stage]
    assert [path.name for path in folder.iterdir()] == name
    if name:
        whole = tmp_path / "whole"
        assert run_child(whole)[0] == 0
        (other,) = whole.glob(f"out-*/{RESULT}")
        assert (folder / name[0]).read_bytes() == other.read_bytes()


OTHER_POINTER = POINTER[:-3] + "777"


def test_two_starts_give_the_same_bytes(world):
    recognizable(world)
    first = world.run()
    second = world.run(pointer=OTHER_POINTER, out_dir=world.folder / "b c")
    assert (first.code, second.code) == (0, 0)
    content = (first.folder / RESULT).read_bytes()
    assert (second.folder / RESULT).read_bytes() == content
    assert first.out.replace(POINTER, OTHER_POINTER) == second.out
    assert first.lines("announcement") == [f"announcement {POINTER}"]


def test_two_processes_give_the_same_bytes(tmp_path, monkeypatch):
    """Each has its own folder and its own order of sets."""
    found, order = set(), "print(list(map(str, set('abcdefghij'))))"
    orders = set()
    for seed in ("1", "2"):
        monkeypatch.setenv("PYTHONHASHSEED", seed)
        command = [sys.executable, "-c", order]
        orders.add(subprocess.run(command, capture_output=True).stdout)
        folder = tmp_path / seed
        code, out, _ = run_child(folder)
        assert code == 0
        (path,) = folder.glob(f"out-*/{RESULT}")
        found.add((out, path.read_bytes()))
    assert (len(orders), len(found)) == (2, 1)


def test_the_result_file_holds_nothing_that_may_differ(world):
    result = world.run()
    content = (result.folder / RESULT).read_text()
    now = datetime.datetime.now(datetime.UTC)
    for text in (
        POINTER,
        POINTER.rpartition("-")[2],
        "issuecomment",
        str(world.folder),
        str(result.folder),
        result.folder.name,
        *(now.strftime(f) for f in ("%Y-%m-%d", "%Y%m%d", "%d.%m.%Y")),
        str(int(now.timestamp()))[:7],
        platform.node(),
    ):
        assert text not in content
    assert not re.search(r"\b\d\d:\d\d\b", content)


@pytest.mark.parametrize("gap", [0.0, -0.25])
@pytest.mark.parametrize("arm", ["E", "P"])
def test_every_cell_is_scored_when_a_verdict_is_settled(
    world, monkeypatch, arm, gap
):
    """The first cell that counts settles it, or none can any more."""
    world.set_long(arm, 0.0)
    world.scores[long_cells(arm)[0]] = scored(long_cells(arm)[0], gap)
    names, cell = [], Strawman.cell

    def note(self, name):
        names.append(name)
        return cell(self, name)

    monkeypatch.setattr(Strawman, "cell", note)
    result = world.run()
    assert names == bite.ALL_CELLS
    assert result.code == (0 if gap else 2)
    assert len(result.lines("cell ")) == 150
    page = result.page()
    assert [line["cell"] for line in page["cells"]] == bite.ALL_CELLS
    assert [line["arm"] for line in page["verdicts"]] == ["E", "P"]


def test_the_file_is_synced_renamed_and_synced_before_a_cell_is_printed(
    world, monkeypatch
):
    out, events = world.folder / "new", []
    rename, say, cell = os.rename, bite.Printer.say, Strawman.cell

    def sync(number):
        about = os.fstat(number)
        if stat.S_ISREG(about.st_mode):
            assert os.path.samestat(about, (out / FIRST).stat())
            events.append(("file", about.st_size))
        elif os.path.samestat(about, out.stat()):
            events.append(("folder", [p.name for p in out.iterdir()]))
        else:
            assert os.path.samestat(about, world.folder.stat())
            events.append(("parent", out.is_dir()))

    def note_rename(old, new):
        assert (Path(old), Path(new)) == (out / FIRST, out / RESULT)
        # Nothing in this process still has the file open.
        about = os.stat(old)
        for number in map(int, os.listdir("/dev/fd")):
            with contextlib.suppress(OSError):
                assert not os.path.samestat(os.fstat(number), about)
        events.append(("rename", about.st_size))
        rename(old, new)

    def note_say(printer, line, last=False):
        events.append(("line", line.split()[0]))
        say(printer, line, last)

    def note_cell(self, name):
        events.append(("score", name))
        return cell(self, name)

    monkeypatch.setattr(bite.os, "fsync", sync)
    monkeypatch.setattr(os, "rename", note_rename)
    monkeypatch.setattr(bite.Printer, "say", note_say)
    monkeypatch.setattr(Strawman, "cell", note_cell)
    assert world.run(out_dir=out).code == 0
    size = (out / RESULT).stat().st_size
    before = ["announcement", "commit", "computer", *["file"] * 7]
    before += ["rule"] * 2
    assert events[:163] == [
        ("parent", True),
        *(("line", word) for word in before),
        *(("score", name) for name in bite.ALL_CELLS),
    ]
    assert events[163:166] == [
        ("file", size),
        ("rename", size),
        ("folder", [RESULT]),
    ]
    after = [word for _, word in events[166:]]
    assert after[-2:] == ["result", "check:"]
    assert sorted(after[:-2]) == ["arm"] * 2 + ["cell"] * 150


@pytest.mark.parametrize(
    ("name", "sentence"),
    [
        (RESULT, "The output folder already holds a result file."),
        (FIRST, "The output folder holds a result file under its first name"),
    ],
)
def test_a_folder_that_holds_a_result_file_is_refused(world, name, sentence):
    out = world.folder / "kept"
    out.mkdir()
    # Anything under the name counts: a broken file, and a link to nothing.
    (out / name).write_text("anything")
    world.refuses(sentence, out_dir=out)
    assert (out / name).read_text() == "anything"
    (out / name).unlink()
    (out / name).symlink_to(world.folder / "nothing")
    world.refuses(sentence, out_dir=out)
    assert os.readlink(out / name) == str(world.folder / "nothing")


@pytest.mark.parametrize("whole", [RESULT, FIRST])
def test_a_folder_with_both_files_is_refused(world, whole):
    """One is whole, the other broken off, and both keep their bytes."""
    first = world.run()
    content = (first.folder / RESULT).read_bytes()
    before = {RESULT: content[:5000], FIRST: content[:5000], whole: content}
    for name in before:
        (first.folder / name).write_bytes(before[name])
    world.refuses("already holds a result file", out_dir=first.folder)
    (first.folder / RESULT).rename(world.folder / "kept")
    world.refuses("under its first name", out_dir=first.folder)
    assert (world.folder / "kept").read_bytes() == before[RESULT]
    assert (first.folder / FIRST).read_bytes() == before[FIRST]


@pytest.mark.parametrize("name", [RESULT, FIRST])
def test_a_result_file_that_appears_while_it_scores(world, monkeypatch, name):
    out, cell = world.folder / "shared", Strawman.cell

    def another_start(self, asked):
        if asked == bite.ALL_CELLS[75]:
            (out / name).write_text("another start's")
        return cell(self, asked)

    monkeypatch.setattr(Strawman, "cell", another_start)
    result = world.run(out_dir=out)
    assert result.code == 1
    assert result.err.startswith("stopped: The output folder ")
    assert not result.lines("cell ")
    assert [path.name for path in out.iterdir()] == [name]
    assert (out / name).read_text() == "another start's"


def test_another_starts_rename_between_the_two_looks(world, monkeypatch):
    """It has the first name while the program looks for the final one."""
    out, look, cell = world.folder / "shared", os.lstat, Strawman.cell
    others = []

    def another_start(self, asked):
        if asked == bite.ALL_CELLS[-1]:
            (out / FIRST).write_text("another start's")
            others.append(out / FIRST)
        return cell(self, asked)

    def slow_look(path, **options):
        try:
            return look(path, **options)
        finally:
            if path == out / RESULT and others:
                others.pop().rename(out / RESULT)

    monkeypatch.setattr(Strawman, "cell", another_start)
    monkeypatch.setattr(os, "lstat", slow_look)
    result = world.run(out_dir=out)
    assert (out / RESULT).read_text() == "another start's"
    assert (out / FIRST).read_bytes() == b""
    assert result.code == 1
    assert not result.lines("cell ")
    assert result.err == (
        "stopped: Another result file has the final name by now, so someone "
        "has to move away the empty one under the first name.\n"
    )


def test_a_first_file_that_appears_after_the_looks_stays(world, monkeypatch):
    out, look = world.folder / "shared", bite.check_names

    def look_too_early(folder):
        look(folder)
        if world.asked:
            (out / FIRST).write_text("another start's")

    monkeypatch.setattr(bite, "check_names", look_too_early)
    result = world.run(out_dir=out)
    assert result.code == 1
    assert result.err.endswith(" while writing the result file.\n")
    assert [path.name for path in out.iterdir()] == [FIRST]
    assert (out / FIRST).read_text() == "another start's"


@pytest.mark.parametrize("thing", ["folder", "file", "nothing"])
def test_only_the_programs_own_file_counts_as_renamed(
    world, monkeypatch, thing
):
    """Something else has the final name, and the rename fails."""
    out, rename = world.folder / "here", os.rename

    def failing(old, new):
        if thing == "folder":
            new.mkdir()
            rename(old, new)
        elif thing == "file":
            new.write_text("another's")
        else:
            rename(old, world.folder / "kept")
        raise OSError

    monkeypatch.setattr(os, "rename", failing)
    result = world.run(out_dir=out)
    assert result.code == 1
    assert result.err == (
        "stopped: An error stopped the program while renaming the result "
        "file.\n"
    )
    whole = world.folder / "kept" if thing == "nothing" else out / FIRST
    assert whole.read_bytes().endswith(END)


def test_a_folder_that_closes_after_the_rename(world, monkeypatch):
    out, rename = world.folder / "here", os.rename

    def closing(old, new):
        rename(old, new)
        out.chmod(0o000)

    monkeypatch.setattr(os, "rename", closing)
    try:
        result = world.run(out_dir=out)
    finally:
        out.chmod(0o755)
    assert result.code == 4
    assert result.err.endswith(" while renaming the result file.\n")
    assert [path.name for path in out.iterdir()] == [RESULT]


def test_an_existing_folder_with_other_files_is_fine(world):
    out = world.folder / "used"
    out.mkdir()
    (out / "notes.txt").write_text("not the program's")
    assert world.run(out_dir=out).code == 0
    assert {path.name for path in out.iterdir()} == {"notes.txt", RESULT}
    assert (out / "notes.txt").read_text() == "not the program's"


def raising(name):
    raise ValueError("0.9999777")


#: What a scorer may answer in the place of a cell, and the sentence.
ANSWERS = {
    "an error": (raising, "An error in the scorer stopped the program while"),
    "another cell": (
        lambda name: scored(bite.ALL_CELLS[0], 0.9999777),
        "The scorer's cells aren't the record's cells in its order:",
    ),
    "a pair more": (
        lambda name: bite.ScoredCell(name, 40, [[0.9999777, 0.5]] * 6),
        "The scorer's cells aren't the record's cells in its order:",
    ),
    "a single number": (
        lambda name: bite.ScoredCell(name, 40, 0.9999777),
        "An error in the scorer stopped the program while",
    ),
    "no number of people": (
        lambda name: scored(name, 0.9999777, float("nan")),
        "An error in the scorer stopped the program while",
    ),
    "text": (
        lambda name: bite.ScoredCell(name, 40, [["0.9999777", 0.5]]),
        "An error in the scorer stopped the program while",
    ),
}


@pytest.mark.parametrize("answer", ANSWERS)
@pytest.mark.parametrize("number", [2, 100])
def test_a_wrong_answer_names_the_cell_and_no_value(
    world, monkeypatch, answer, number
):
    traces, asked = recognizable(world), bite.ALL_CELLS[number]
    give, sentence = ANSWERS[answer]
    cell = Strawman.cell
    monkeypatch.setattr(
        Strawman,
        "cell",
        lambda self, name: give(name) if name == asked else cell(self, name),
    )
    result, left = everything_left(world, monkeypatch)
    assert result.code == 1
    assert result.err.startswith(f"stopped: {sentence} ")
    assert result.err.endswith(f" {asked}.\n")
    assert result.err.count("\n") == 1
    for content in left.values():
        assert not shows(content, [*traces, b"9999777"])
    assert list(result.folder.iterdir()) == []


def test_a_disk_that_takes_only_a_part(world):
    """The system itself refuses the rest of the file."""
    traces = recognizable(world)
    limits = resource.getrlimit(resource.RLIMIT_FSIZE)
    arguments, folder = world.command()
    try:
        resource.setrlimit(resource.RLIMIT_FSIZE, (5000, limits[1]))
        outcome = world.start_here(arguments, world.make_scorer)
    finally:
        resource.setrlimit(resource.RLIMIT_FSIZE, limits)
    code, out, err = outcome
    assert code == 1
    assert err == (
        "stopped: An error stopped the program while writing the result "
        "file.\n"
    )
    assert not shows(out.encode(), traces)
    assert [(p.name, p.stat().st_size) for p in folder.iterdir()] == [
        (FIRST, 5000)
    ]


@pytest.mark.parametrize("sync", ["file", "folder"])
def test_a_full_disk(world, monkeypatch, sync):
    """The file isn't whole for sure, or its name isn't."""
    traces = recognizable(world)

    def full(number):
        is_file = stat.S_ISREG(os.fstat(number).st_mode)
        if is_file == (sync == "file"):
            raise OSError(errno.ENOSPC, "0.9999777")

    out = world.folder / "here"
    out.mkdir()
    monkeypatch.setattr(bite.os, "fsync", full)
    result = world.run(out_dir=out)
    step = "writing the result file"
    if sync == "folder":
        step = "renaming the result file"
    assert (
        result.err == f"stopped: An error stopped the program while {step}.\n"
    )
    assert result.code == (1 if sync == "file" else 4)
    left = FIRST if sync == "file" else RESULT
    assert [path.name for path in out.iterdir()] == [left]
    assert not shows(result.out.encode(), traces)


@pytest.mark.parametrize("failing", [None, "E", "P"])
def test_judging_a_result_file_again_agrees_with_the_run(world, failing):
    if failing:
        world.set_long(failing, 0.0)
    result = world.run()
    content = (result.folder / RESULT).read_bytes()
    (line,) = result.lines("result ")
    assert line == f"result {RESULT} {digest(content)}"
    floor = world.floor_bytes()
    check = bite.judge_again(
        content, line.split()[2], floor, floor, bite.RULES
    )
    assert check.met == (result.code == 0)
    assert [bite.verdict_text(v, 10) for v in check.arms.values()] == (
        result.lines("arm ")
    )


def test_judging_again_refuses_another_file_or_first_floor_record(world):
    content = (world.run().folder / RESULT).read_bytes()
    posted, floor = digest(content), world.floor_bytes()
    assert bite.judge_again(content, posted, floor, floor, bite.RULES).met
    for place in range(0, len(content), 997):
        changed = bytearray(content)
        changed[place] ^= 1
        with pytest.raises(bite.Refusal, match="the SHA-256 that was posted"):
            bite.judge_again(bytes(changed), posted, floor, floor, bite.RULES)
    for other in (digest(b"x"), posted.upper(), "", None):
        with pytest.raises(bite.Refusal, match="the SHA-256 that was posted"):
            bite.judge_again(content, other, floor, floor, bite.RULES)
    # One field that no verdict needs, and then only a space more. The record
    # that the check read is the first one, whatever the second is.
    world.floor["arm_p"]["K"] = 3.75
    for other in (world.floor_bytes(), floor + b" "):
        assert other != floor
        for now in (floor, other):
            with pytest.raises(bite.Refusal, match="fit the floor build's"):
                bite.judge_again(content, posted, other, now, bite.RULES)
        # As the second record, neither changes a thing.
        assert bite.judge_again(content, posted, floor, other, bite.RULES).met


def swap_two(items):
    items[0], items[1] = items[1], items[0]


#: Faults in a result file whose SHA-256 is right all the same.
MISSHAPEN = {
    "no field": lambda page: page.pop("computer"),
    "a field more": lambda page: page.update(note="x"),
    "schema": lambda page: page.update(schema="gate_h1_bite_result.v2"),
    "a cell lost": lambda page: page["cells"].pop(),
    "cells swapped": lambda page: swap_two(page["cells"]),
    "a pair more": lambda page: page["cells"][0]["values"].append([0.5, 0.5]),
    "kind of gap": lambda page: page["cells"][0].update(gap="difference"),
    "a verdict lost": lambda page: page["verdicts"].pop(),
    "verdicts swapped": lambda page: swap_two(page["verdicts"]),
    "a verdict twice": lambda page: page["verdicts"].append(
        page["verdicts"][1]
    ),
    "met, with an arm that isn't": lambda page: page["verdicts"][0].update(
        met=False
    ),
    "margin of arm E": lambda page: page["rules"]["margins"].update(E=0.0),
    "margin of arm P": lambda page: page["rules"]["margins"].update(P=0.0),
}


@pytest.mark.parametrize("fault", [*MISSHAPEN, "cut", "twice", "empty"])
def test_judging_again_refuses_a_file_of_another_form(world, fault):
    content = (world.run().folder / RESULT).read_bytes()
    page = page_of(content)
    if fault in MISSHAPEN:
        MISSHAPEN[fault](page)
        content = json.dumps(page).encode() + END
    else:
        text = content.removesuffix(END)
        cuts = {"cut": text[:-1], "twice": content + text, "empty": b""}
        content = cuts[fault] + END
    floor = world.floor_bytes()
    with pytest.raises(bite.Refusal, match="result file has another form"):
        bite.judge_again(content, digest(content), floor, floor, bite.RULES)


def test_judging_again_refuses_a_file_that_breaks_off_anywhere(world):
    content, floor = (world.run().folder / RESULT).read_bytes(), b""
    broken = [content[:end] for end in range(len(content))]
    broken += [content + b"\n", content + b"complete", content[:-1] + b" \n"]
    broken += [content.replace(END, end) for end in (b"\n", b"complete\n")]
    for other in broken:
        with pytest.raises(bite.Refusal, match="say that it is complete"):
            bite.judge_again(other, digest(other), floor, floor, bite.RULES)


def test_judging_again_refuses_a_tolerance_that_is_not_the_floors(world):
    """In a cell that can't count as well."""
    page = world.run().page()
    page["cells"][2]["tau"] = 0.0626
    content = json.dumps(page).encode() + END
    floor = world.floor_bytes()
    with pytest.raises(bite.Refusal, match="fit the floor build's record"):
        bite.judge_again(content, digest(content), floor, floor, bite.RULES)


# --------------------------------------------------------------------------
# What it prints and saves
# --------------------------------------------------------------------------
def test_it_prints_and_saves_its_commit_computer_and_files(world):
    result = world.run()
    lines = result.out.splitlines()
    assert lines[:3] == [
        f"announcement {POINTER}",
        f"commit {world.commit}",
        f"computer {world.computer}",
    ]
    page = result.page()
    # One line, with the fields of every object in alphabetical order, and
    # then the line that says it's complete.
    text = json.dumps(page, sort_keys=True) + "\ncomplete\n"
    assert (result.folder / RESULT).read_text() == text
    assert page["schema"] == "gate_h1_bite_result.v1"
    assert page["commit"] == world.commit
    assert page["computer"] == world.computer
    assert page["software"] == dict(bite.RULES.software)
    assert page["rules"] == bite.rules_page(by_name(world.floor), bite.RULES)
    assert page["met"] is True
    data = {(f["source"], f["path"], f["sha256"]) for f in page["files"]}
    assert data >= {(s, p, digest(c)) for (s, p), c in FILES.items()}
    assert sum(f["source"] == "record" for f in page["files"]) == 4
    assert result.lines("file") == [
        f"file {f['source']} {f['path']} {f['sha256']}"
        for f in page["files"]
        if f["source"] != "fill"
    ]
    # The registration keeps the fills out of the print.
    for f in page["files"]:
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


def test_the_file_holds_each_count_and_the_size_of_each_record(world):
    names = ["E/m30_49/Z_mean", "P/m_divsep/Zr_mean", "P/couples/ratio_p50"]
    counts = [0, 9, 1234567]
    for name, people in zip(names, counts, strict=True):
        world.scores[name] = scored(name, 0.0, people)
    result = world.run()
    saved = {line["cell"]: line["people"] for line in result.saved()}
    assert [saved[name] for name in names] == counts
    records = [
        (path, page.stat().st_size, digest(page.read_bytes()))
        for path, page in (
            ("gate-h1-floor-record.json", world.page(world.floor)),
            ("gate-h1-refit-record.json", world.page(world.refit)),
            ("psid-files.json", world.page(world.list)),
            (
                "gate-h1-floor-replicates.npz",
                world.pages / "gate-h1-floor-replicates.npz",
            ),
        )
    ]
    assert records == [
        (f["path"], f["bytes"], f["sha256"])
        for f in result.saved("files")
        if f["source"] == "record"
    ]


def test_the_file_says_whose_value_is_undefined_and_if_a_miss_is_small(world):
    for name in long_cells("E"):
        world.scores[name] = bite.ScoredCell(name, 40, [[0.5, None]])
    world.scores[GATING["P"]] = scored(GATING["P"], -0.375, 9)
    verdicts = world.run().saved("verdicts")
    assert [(v["small"], v["strawman"]) for v in verdicts] == [
        (False, False),
        (True, True),
    ]


@pytest.mark.parametrize("sign", [1, -1])
@pytest.mark.parametrize("name", ["P/m_divsep/M_p50", GATING["P"]])
def test_a_difference_too_large_for_a_float(world, name, sign):
    """No float holds the gap, but the exact comparison stands."""
    world.set_long("P", 0.0)
    pair = [sign * 1.7e308, sign * -1.7e308]
    world.scores[name] = bite.ScoredCell(name, 40, [pair] * 5)
    result = world.run()
    counts = name == GATING["P"]
    assert (result.code, result.err) == (0 if counts else 2, "")
    (line,) = [c for c in result.saved() if c["cell"] == name]
    assert (line["mean_gap"], line["values"]) == (None, [pair] * 5)
    (shown,) = result.lines(f"cell {name}:")
    assert f": gap {sign * math.inf}; " in shown
    assert "beyond the margin yes" in shown
    largest = result.saved("verdicts")[1]["largest_miss_in_margins"]
    assert largest == (None if counts else 0.0)
    assert judge_again(world, result).met == counts


@pytest.mark.parametrize("people", [1, 9, 10])
def test_a_cell_of_arm_p_with_1_to_9_people_is_not_shown(world, people):
    name = "P/m_divsep/Zr_mean"
    world.scores[name] = scored(name, -0.375, people)
    line = world.run().lines(f"cell {name}:")[0]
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
    line = world.run().lines(f"cell {name}:")[0]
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
    verdict = result.saved("verdicts")[1]
    assert (verdict["largest_miss_in_margins"], verdict["small"]) == (
        0.75,
        True,
    )


def test_a_miss_in_a_small_cell_still_counts(world):
    world.set_long("P", 0.0)
    world.scores[GATING["P"]] = scored(GATING["P"], -0.375, 9)
    result = world.run()
    assert result.code == 0
    assert "0.375" not in result.out


def test_nothing_shown_holds_a_small_cells_a_folds_or_an_errors_value(world):
    small, wide = "P/m_divsep/corr_lag10", "P/w_divsep/corr_lag4"
    world.scores[small] = scored(small, -0.1237654, 7, true=0.7654321)
    folds = [[0.3141592, 0.2718281], [0.1618033, 0.5772156]]
    folds += [[0.1414213, 0.1732050], [0.2236067, 0.2645751], [0.5, 0.5]]
    world.scores[wide] = bite.ScoredCell(wide, 8675309, folds)
    world.error_text = "0.9999777 people 5550123"
    marks = ["1237654", "7654321", "6416667", "8675309", "9999777", "5550123"]
    marks += [f"{value!r}"[2:] for pair in folds[:4] for value in pair]
    first = world.run(stop_after=140)
    assert first.code == 1
    assert "error in the scorer" in first.err
    second = world.run()
    assert second.code == 0
    for result in (first, second):
        for mark in marks:
            assert mark not in result.out + result.err


@pytest.mark.parametrize("error", [RuntimeError, SystemExit, StopIteration])
def test_an_error_in_the_scorer_keeps_its_text_to_itself(world, error):
    def broken(options):
        raise error("0.9999777")

    world.make_scorer = broken
    result = world.run()
    assert (result.code, result.out) == (1, "")
    assert result.err == (
        "stopped: An error in the scorer stopped the program while opening "
        "the scorer's files.\n"
    )
    with pytest.raises(bite.ScorerError) as caught:
        bite.ask(broken, None)
    assert caught.value.args == ()
    assert caught.value.__context__ is None


@pytest.mark.parametrize(
    ("name", "step"),
    [
        ("check_modules", "checking its inputs"),
        ("sync_folder", "making the output folder"),
    ],
)
@pytest.mark.parametrize("error", [OSError, KeyboardInterrupt])
def test_an_error_before_the_scorer_names_its_step(
    world, monkeypatch, name, step, error
):
    def broken(*arguments):
        raise error("0.9999777")

    monkeypatch.setattr(bite, name, broken)
    result = world.run()
    who = "An error" if error is OSError else "An interrupt"
    assert (result.code, result.out) == (1, "")
    assert result.err == f"stopped: {who} stopped the program while {step}.\n"
    assert world.asked == 0


# --------------------------------------------------------------------------
# Judging again, and the rules that may change
# --------------------------------------------------------------------------
def judge_again(world, result, rules=None, read=None):
    """Judge a start's result file by the floor record of the world.

    The start may have read another record, and the rules may have changed.
    """
    content = (result.folder / RESULT).read_bytes()
    now = world.floor_bytes()
    return bite.judge_again(
        content, digest(content), read or now, now, rules or bite.RULES
    )


def test_a_changed_constant_can_only_turn_a_met_check_into_a_failed_one(world):
    first = world.run()
    same = judge_again(world, first)
    assert same.met
    assert same.arms["P"].largest == 2.0
    stricter = dataclasses.replace(bite.RULES, margin_p=4.5)
    changed = judge_again(world, first, stricter)
    assert not changed.met
    assert changed.arms["E"].met and not changed.arms["P"].met

    world.set_long("P", -TAU)
    failed = world.run()
    assert failed.code == 2
    easier = dataclasses.replace(bite.RULES, margin_p=0.5)
    changed = judge_again(world, failed, easier)
    assert not changed.met
    assert changed.arms["E"].met and not changed.arms["P"].met


def test_judging_again_refuses_a_partition_that_cannot_lock(world):
    result = world.run()
    lock = (("E/m30_49/Q40_share",),)
    rules = dataclasses.replace(bite.RULES, lock=lock)
    with pytest.raises(bite.Refusal, match="lock rule"):
        judge_again(world, result, rules)


def tolerances(floor, factor, arms="EP"):
    """Other constants, which make each tolerance wider or narrower."""
    floor["commit"] = "9" * 40
    floor["arm_e"]["z"] *= factor
    floor["arm_p"]["K"] *= factor
    for name, cell in by_name(floor).items():
        if name[0] in arms and cell["gates"]:
            for field in ("tau", "limit", "smallest_error"):
                cell[field] *= factor


@pytest.mark.parametrize(
    ("factor", "met"), [(1.25, True), (2.0, False), (0.5, True)]
)
def test_judging_again_uses_the_tolerances_of_the_second_record(
    world, factor, met
):
    first, read = world.run(), world.floor_bytes()
    assert first.code == 0
    tolerances(world.floor, factor)
    # One cell fewer has enough events, and one more is over its limit.
    not_sufficient(by_name(world.floor)["E/m30_49/C_mean"])
    world.floor["arm_e"]["J"] -= 1
    over_its_limit(by_name(world.floor)["P/w_divsep/corr_lag2"])
    changed = judge_again(world, first, read=read)
    # A start with the second record comes to the same.
    second = world.run()
    assert changed.met == met == (second.code == 0)
    assert [bite.verdict_text(v, 10) for v in changed.arms.values()] == (
        second.lines("arm ")
    )
    assert changed.arms["P"].largest == 2.0 / factor


def new_draws_factor(floor, value):
    """Another factor for arm P's draws. Return the change of its spreads."""
    arm = floor["arm_p"]
    change = math.sqrt(value / arm["draws_factor"])
    arm["draws_factor"] = value
    for cell in arm["cells"]:
        if bite.is_number(cell["spread"]):
            cell["spread"] *= change
    return change


@pytest.mark.parametrize(("value", "met"), [(1.5, True), (4.5, False)])
@pytest.mark.parametrize("off", [0.0, 5e-10, -5e-10])
def test_judging_again_follows_another_factor_of_the_draws(
    world, value, met, off
):
    by_name(world.floor)["P/w_widowed/M_p25"].update(spread=None)
    first, read = world.run(), world.floor_bytes()
    change = new_draws_factor(world.floor, value)
    by_name(world.floor)[GATING["P"]]["spread"] *= 1 + off
    # The spreads alone decide nothing. The tolerances do.
    assert judge_again(world, first, read=read).met
    tolerances(world.floor, change, "P")
    changed = judge_again(world, first, read=read)
    assert (changed.arms["E"].met, changed.arms["P"].met) == (True, met)
    second = world.run()
    assert [bite.verdict_text(v, 10) for v in changed.arms.values()] == (
        second.lines("arm ")
    )


#: Second records whose spreads don't follow the factor of the draws.
STRAY = {
    "one off by a millionth": lambda floor, change: by_name(floor)[
        "P/m_married/M_p50"
    ].update(spread=0.01 * change * (1 + 1e-6)),
    "one off by two parts in 10^9": lambda floor, change: by_name(floor)[
        "P/couples/share_below_half"
    ].update(spread=0.01 * change * (1 - 2e-9)),
    "a small one off by two parts in 10^9": lambda floor, change: by_name(
        floor
    )["P/w_widowed/M_p75"].update(spread=1e-5 * change * (1 + 2e-9)),
    "one of arm E as well": lambda floor, change: by_name(floor)[
        "E/m30_49/Z_mean"
    ].update(spread=0.01 * change),
    "one of arm E by a little": lambda floor, change: by_name(floor)[
        "E/m30_49/Z_mean"
    ].update(spread=0.01 * (1 + 1e-10)),
    "one hidden now": lambda floor, change: by_name(floor)[
        "P/m_never/M_p50"
    ].update(spread="fewer than 10"),
    "one shown now": lambda floor, change: by_name(floor)[
        "P/m_widowed/corr_lag10"
    ].update(spread=0.01 * change),
    "one undefined now": lambda floor, change: by_name(floor)[
        "P/w_widowed/M_p25"
    ].update(spread=None),
    "an undefined one shown now": lambda floor, change: by_name(floor)[
        "P/w_widowed/M_p50"
    ].update(spread=0.01),
    "an undefined one hidden now": lambda floor, change: by_name(floor)[
        "P/w_widowed/M_p50"
    ].update(spread="fewer than 10"),
    "the factor alone": lambda floor, change: [
        # As the first record holds them, to the last bit.
        cell.update(spread=1e-5 if cell["spread"] < 0.001 else 0.01)
        for cell in floor["arm_p"]["cells"]
        if bite.is_number(cell["spread"])
    ],
    "the spreads alone": lambda floor, change: floor["arm_p"].update(
        draws_factor=1.1
    ),
}


@pytest.mark.parametrize("fault", STRAY)
def test_a_spread_that_does_not_follow_the_factor_is_refused(world, fault):
    by_name(world.floor)["P/w_widowed/M_p50"].update(spread=None)
    by_name(world.floor)["P/w_widowed/M_p75"].update(spread=1e-5)
    first, read = world.run(), world.floor_bytes()
    change = new_draws_factor(world.floor, 1.5)
    STRAY[fault](world.floor, change)
    with pytest.raises(bite.Refusal, match="in more than a constant decides"):
        judge_again(world, first, read=read)


@pytest.mark.parametrize(
    ("old", "new", "fits"),
    [
        ("A ", "BA", True),
        ("A ", "B ", False),
        ("A ", "BC", False),
        # A second move.
        ("BA", "CA", True),
        ("BA", "A ", True),
        ("BA", "CB", False),
        ("BA", "C ", False),
        # The same computer, with another first one.
        ("A ", "AB", False),
        ("A ", "AA", False),
        ("BA", "BC", False),
        ("BA", "B ", False),
    ],
)
def test_a_record_that_was_worked_out_again_on_another_computer(
    world, old, new, fits
):
    """The letters are the record's computer and the first one it names."""

    def on(letters):
        ids = [x.strip() and digest(x.encode()) or None for x in letters]
        world.floor.update(computer=ids[0], first_computer=ids[1])

    on(old)
    first, read = world.run(), world.floor_bytes()
    assert first.code == 0
    on(new)
    tolerances(world.floor, 1.25)
    if fits:
        assert judge_again(world, first, read=read).met
    # Nothing else may change with the computer, the replicates included.
    others = {"file": "other.npz", "sha256": digest(b"other replicates")}
    kept = world.floor["replicates"]
    for replicates in [
        *([] if fits else [kept]),
        *({**kept, field: other} for field, other in others.items()),
    ]:
        world.floor["replicates"] = replicates
        with pytest.raises(bite.Refusal, match="more than a constant decides"):
            judge_again(world, first, read=read)


@pytest.mark.parametrize("arm", ["E", "P"])
def test_judging_again_counts_only_cells_that_gate_now(world, arm):
    world.set_long(arm, 0.0)
    world.scores[GATING[arm]] = scored(GATING[arm], -0.25)
    first, read = world.run(), world.floor_bytes()
    assert first.code == 0
    over_its_limit(by_name(world.floor)[GATING[arm]])
    changed = judge_again(world, first, read=read)
    assert [a for a in "EP" if not changed.arms[a].met] == [arm]


@pytest.mark.parametrize("arm", ["E", "P"])
def test_an_arm_that_failed_stays_failed_by_other_constants(world, arm):
    world.set_long(arm, -TAU)
    first, read = world.run(), world.floor_bytes()
    assert first.code == 2
    tolerances(world.floor, 0.25)
    # Scored afresh, it would be met now.
    assert world.run().code == 0
    changed = judge_again(world, first, read=read)
    assert not changed.met
    assert [a for a in "EP" if not changed.arms[a].met] == [arm]


#: What another constant may change in the floor build's record.
MAY_DIFFER = {
    *("commit", "arm_e.J", "arm_e.z", "arm_p.K", "arm_p.draws_factor")
} | {
    f"{arm}.cells.{field}"
    for arm in ("arm_e", "arm_p")
    for field in (
        *("sufficient", "tau", "limit", "gates", "reason", "removed_at"),
        "smallest_error",
    )
}


def places(form, above=""):
    """Every field of a form, with a dot between an object and its field."""
    if isinstance(form, list):
        return places(form[0], above)
    if not isinstance(form, dict):
        return [above]
    dot = above and above + "."
    return [x for name in form for x in places(form[name], dot + name)]


def other_value(value):
    """Another value of the same kind."""
    pairs = {"log_ratio": "difference", "epuf": "psid", "psid": "epuf"}
    pairs |= {"difference": "log_ratio"}
    if value is None:
        return digest(b"another first computer")
    if isinstance(value, str):
        if bite.is_hash(value):
            return digest(value.encode())
        return pairs.get(value, value + "x")
    return value + 1


def with_another(record, place, number):
    """A copy of a record with one other value, in one entry of a list."""
    record = json.loads(json.dumps(record))
    *above, name = place.split(".")
    part = record
    for step in above:
        part = part[step]
        part = part[number] if isinstance(part, list) else part
    part[name] = other_value(part[name])
    return record


HAS_TO_AGREE = [x for x in places(bite.FLOOR_FORM) if x not in MAY_DIFFER]


#: Only a percentile of arm E holds one, so the last cell and arm P's may not.
NOT_IN_EVERY_CELL = {
    ("arm_e.cells.spread_m", -1),
    ("arm_p.cells.spread_m", 0),
    ("arm_p.cells.spread_m", -1),
}


@pytest.mark.parametrize("number", [0, -1])
@pytest.mark.parametrize("place", HAS_TO_AGREE)
def test_a_field_that_no_constant_decides_has_to_agree(world, place, number):
    first, read = world.run(), world.floor_bytes()
    world.floor = with_another(world.floor, place, number)
    sentence = "differs in more than a constant decides"
    if place == "schema" or (place, number) in NOT_IN_EVERY_CELL:
        sentence = "The floor build's record has another form"
    with pytest.raises(bite.Refusal, match=sentence):
        judge_again(world, first, read=read)


def test_the_fields_of_the_floor_record_that_have_to_agree():
    """So a field that somebody adds to the form shows up here."""
    assert MAY_DIFFER <= set(places(bite.FLOOR_FORM))
    cells = {"cell", "gap", "true_value", "events", "spread", "spread_m"}
    assert set(HAS_TO_AGREE) == {
        *("schema", "computer", "first_computer", "arm_p.F"),
        *("replicates.file", "replicates.sha256"),
        *(f"software.{name}" for name in dict(bite.RULES.software)),
        *(f"files.{name}" for name in ("path", "source", "bytes", "sha256")),
        *(f"arm_e.groups.{name}" for name in ("group", "N", "m")),
        *(f"arm_{arm}.cells.{name}" for arm in "ep" for name in cells),
    }


@pytest.mark.parametrize("where", ["record", "arm_e", "arm_p", "cell"])
def test_a_field_added_later_has_to_agree(world, monkeypatch, where):
    """Until somebody says that a constant decides it."""
    forms = {"record": bite.FLOOR_FORM, "cell": bite.FLOOR_CELL_FORM}
    form = forms.get(where) or bite.FLOOR_FORM[where]
    monkeypatch.setitem(form, "new", str)

    def give(value):
        cells = by_name(world.floor).values()
        parts = {"record": [world.floor], "cell": cells}
        for part in parts.get(where) or [world.floor[where]]:
            part["new"] = value

    give("a")
    first, read = world.run(), world.floor_bytes()
    assert first.code == 0
    tolerances(world.floor, 1.25)
    assert judge_again(world, first, read=read).met
    give("b")
    with pytest.raises(bite.Refusal, match="in more than a constant decides"):
        judge_again(world, first, read=read)


@pytest.mark.parametrize("fault", ["file more", "cell lost", "group lost"])
def test_a_list_of_another_length_has_to_agree(world, fault):
    first, read = world.run(), world.floor_bytes()
    if fault == "file more":
        world.floor["files"].append(
            entry("psid", "individual/IND2023ER.txt", source="psid")
        )
    elif fault == "cell lost":
        world.floor["arm_p"]["cells"].pop()
    else:
        world.floor["arm_e"]["groups"].pop()
    with pytest.raises(bite.Refusal, match="in more than a constant decides"):
        judge_again(world, first, read=read)


def test_the_second_record_has_to_be_sound_and_to_lock(world):
    first, read = world.run(), world.floor_bytes()
    world.floor["arm_e"]["J"] -= 1
    with pytest.raises(bite.Refusal, match="the form it must have"):
        judge_again(world, first, read=read)
    world.floor["arm_e"]["J"] += 1
    over_its_limit(by_name(world.floor)["P/m_married/M_p50"])
    with pytest.raises(bite.Refusal, match="lock rule"):
        judge_again(world, first, read=read)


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
        first, read = world.run(), world.floor_bytes()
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
        changed = judge_again(world, first, rules, read)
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
def test_a_start_after_a_stop_at_any_cell_ends_like_one_without_it(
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
        assert_nothing_shown(first)
        second = world.run(out_dir=first.folder)
        assert (second.code, second.out) == (whole.code, whole.out)
        for result in (whole, second):
            check = judge_again(world, result)
            assert check.met == (whole.code == 0)
        assert second.page() == whole.page()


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
    assert judge_again(world, result).met == miss


def test_the_product_of_margin_and_tolerance_is_exact(world):
    name = GATING["E"]
    world.set_long("E", 0)
    by_name(world.floor)[name]["tau"] = 0.1
    # The rounded product lies just above the exact product.
    world.scores[name] = scored(name, 0.15000000000000002, true=0.0)
    result = world.run()
    assert result.code == 0
    assert judge_again(world, result).met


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
        step = "opening the scorer's files"
        if method == "cell":
            step = f"scoring {bite.ALL_CELLS[0]}"
        assert (
            result.err
            == "stopped: An error in the scorer stopped the program while "
            f"{step}.\n"
        )
        assert_nothing_shown(result)
    else:
        assert (result.code, result.err) == (0, "")
        assert len(result.lines("cell ")) == 150


@pytest.mark.parametrize(
    "missing", [{"odd.bin"}, {"pre.bin"}, {"odd.bin", "pre.bin"}]
)
def test_the_scorer_must_open_both_fills_before_any_cell(world, missing):
    world.opened = [f for f in world.opened if f.path not in missing]
    result = world.run()
    assert (result.code, result.out) == (1, "")
    assert "both fills" in result.err
    assert not list(result.folder.iterdir())


def test_a_mac_empties_the_disks_own_cache_before_the_rename(
    tmp_path, monkeypatch
):
    events = []
    rename = os.rename

    def note_rename(old, new):
        events.append("rename")
        rename(old, new)

    def control(number, command):
        events.append((command, os.fstat(number).st_size))

    monkeypatch.setattr(bite.os, "fsync", lambda number: events.append("sync"))
    monkeypatch.setattr(bite.os, "rename", note_rename)
    monkeypatch.setattr(bite, "FULL_SYNC", 51, raising=False)
    monkeypatch.setattr(bite.fcntl, "fcntl", control)
    bite.write_result(tmp_path, b"four", bite.Progress())
    assert events == ["sync", (51, 4), "rename", "sync"]


def test_the_full_sync_is_the_systems_own(monkeypatch):
    fresh = load(PROGRAM)
    monkeypatch.setitem(sys.modules, "run_gate_h1_bite", bite)
    assert fresh.FULL_SYNC == getattr(fcntl, "F_FULLFSYNC", None)
    assert (fresh.FULL_SYNC is None) == (sys.platform != "darwin")


def test_a_check_counts_as_what_it_says(world):
    assert judge_again(world, world.run())
    world.set_long("P", 0.0)
    assert not judge_again(world, world.run())


@pytest.mark.parametrize("arm", ["E", "P"])
@pytest.mark.parametrize("margin", [0.0, -1.0, math.inf, math.nan])
def test_a_margin_is_a_number_above_zero(world, monkeypatch, arm, margin):
    rules = dataclasses.replace(
        bite.RULES, **{f"margin_{arm.lower()}": margin}
    )
    monkeypatch.setattr(bite, "RULES", rules)
    world.refuses("isn't a number above zero")


@pytest.mark.parametrize("arm", ["E", "P"])
def test_a_margin_times_a_tolerance_has_to_stay_above_zero(
    world, monkeypatch, arm
):
    result = world.run()
    rules = dataclasses.replace(
        bite.RULES, **{f"margin_{arm.lower()}": 5e-324}
    )
    with pytest.raises(bite.Refusal, match="a finite number above zero"):
        judge_again(world, result, rules)
    monkeypatch.setattr(bite, "RULES", rules)
    world.asked = 0
    world.refuses("tolerance isn't a finite number above zero.")


def test_a_margin_times_a_tolerance_has_to_be_finite(world):
    cell = by_name(world.floor)["E/w30_49/corr_2006_T35"]
    cell.update(tau=1.5e308, limit=1.6e308)
    world.refuses("tolerance isn't a finite number above zero.")


@pytest.mark.parametrize("tau", [0.0625, 0.10, 0.0])
def test_a_removed_correlation_must_have_exceeded_its_limit(world, tau):
    name = "P/w_divsep/corr_lag10"
    world.set_long("P", 0)
    world.scores[name] = scored(name, -0.25)
    cell = by_name(world.floor)[name]
    over_its_limit(cell)
    cell.update(tau=tau, limit=0.10)
    world.refuses("floor build's record doesn't have the form")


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
    assert not list((tmp_path / "world").glob("out-*/*"))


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
@pytest.mark.parametrize("line", [1, 13, 63, 166])
def test_an_output_that_fails_in_a_line(world, monkeypatch, answer, line):
    """Nothing more is written. The result file stays, if it was there."""
    whole = world.run()
    lines = whole.out.splitlines(keepends=True)
    assert (len(lines), lines[12][:5]) == (166, "cell ")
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
    if line == 1:
        assert list(result.folder.iterdir()) == []
    else:
        assert [path.name for path in result.folder.iterdir()] == [RESULT]
        assert result.page() == whole.page()


@pytest.mark.parametrize("failed", [False, True])
def test_a_failure_after_the_last_line_writes_nothing_more(
    world, monkeypatch, failed
):
    if failed:
        world.set_long("E", 0)
    whole, say = world.run(), bite.Printer.say

    def failing(printer, line, last=False):
        say(printer, line, last)
        if last:
            raise OSError("0.9999777")

    monkeypatch.setattr(bite.Printer, "say", failing)
    result = world.run()
    assert (result.code, result.out, result.err) == (4, whole.out, "")
    assert result.page() == whole.page()


def test_the_text_at_the_top_explains_every_exit_code():
    explained = [
        int(line[0])
        for line in bite.__doc__.splitlines()
        if line[:1].isdigit() and line[1:3] == "  "
    ]
    assert explained == [0, 1, 2, bite.NOT_PRINTED, bite.NO_OUTPUTS]


@pytest.mark.parametrize(
    "words",
    [
        "A file may be there under the first name.",
        "as far as it could be written",
        "or something failed after the last line",
        "then there's no file",
        "The scorer starts no copy of its own process",
    ],
)
def test_the_text_at_the_top_follows_the_page(words):
    assert words in " ".join(bite.__doc__.split())
