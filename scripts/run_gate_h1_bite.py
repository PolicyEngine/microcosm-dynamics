"""Run the bite check of the H1 gate.

A method that is known to forget early earnings, the strawman, has to miss a
correlation over many years by more than a margin, in each of two arms. If it
doesn't, the gate can't tell such a method from a good one, and doesn't lock.

The strawman's values come from a ``Scorer``. It isn't built yet, so the
command line refuses to run. Everything around it is here: the checks before
the first cell, the rules for starting again, the saved cells and the verdict.

Each start writes a new folder outside git:

- ``gate-h1-bite-start.json``, before any cell is scored;
- ``gate-h1-bite-cells.jsonl``, one line for each cell, synced before the cell
  is printed;
- ``gate-h1-bite-verdict.jsonl``, one line for each arm;
- ``gate-h1-bite-differs.json``, only if a cell came out different from the
  one an earlier start had saved or printed.

The folder stays on the computer that holds the donor file. What the program
prints may be published. It holds no fold's values, no count of people, and
"fewer than 10" for a cell of arm P that rests on so few. It leaves out the
hashes of the fills: the refit's record names them, and its hash is printed.
The program can read its own print back if the folder is lost.

Exit codes: 0 the check is met, 2 it has failed, 3 a cell came out different,
1 every refusal and every error.
"""

import argparse
import contextlib
import hashlib
import importlib.metadata
import json
import math
import numbers
import os
import platform
import re
import subprocess
import sys
from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, NamedTuple, NoReturn, Protocol

E_GROUPS = ("m30_49", "m50_69", "w30_49", "w50_69")


# --------------------------------------------------------------------------
# The rules that may change
# --------------------------------------------------------------------------
@dataclass(frozen=True)
class Rules:
    """Every constant of the check that a later decision may change."""

    #: How many tolerances a miss has to exceed, in each arm.
    margin_e: float = 1.5
    margin_p: float = 2.0
    #: The correlations over many years. Only a miss in one of them counts.
    long_e: tuple[str, ...] = ("corr_2006_T35", "corr_2006_1996")
    long_p: tuple[str, ...] = ("corr_2022_M", "corr_lag10")
    #: What has to gate for a lock: at least one cell of each entry.
    lock: tuple[tuple[str, ...], ...] = (
        *(
            (f"E/{group}/{statistic}",)
            for group in E_GROUPS
            for statistic in ("PIAx_p50", "Z_mean", "Q20_share")
        ),
        *(
            (f"E/{group}/corr_2006_T35", f"E/{group}/corr_2006_1996")
            for group in E_GROUPS
        ),
        *(
            (f"P/{sex}_{status}/{statistic}",)
            for sex in "mw"
            for status in ("married", "not_disabled")
            for statistic in ("M_p50", "Zr_mean")
        ),
        *(
            (
                f"P/{sex}_married/corr_2022_M",
                f"P/{sex}_married/corr_lag10",
                f"P/{sex}_not_disabled/corr_2022_M",
                f"P/{sex}_not_disabled/corr_lag10",
            )
            for sex in "mw"
        ),
    )
    software: tuple[tuple[str, str], ...] = (
        ("python", "3.14.7"),
        ("numpy", "2.5.5"),
        ("pandas", "3.1.1"),
        ("scipy", "1.18.1"),
        ("scikit-learn", "1.8.0"),
        ("quantile-forest", "1.4.2"),
    )
    #: The smallest number of people in arm P that a printed gap may rest on.
    fewest_shown: int = 10

    def margin(self, arm: str) -> float:
        return self.margin_e if arm == "E" else self.margin_p

    def long(self, arm: str) -> tuple[str, ...]:
        return self.long_e if arm == "E" else self.long_p


RULES = Rules()


# --------------------------------------------------------------------------
# The cells, in the record's order
# --------------------------------------------------------------------------
E_STATISTICS = (
    "PIAx_p10 PIAx_p25 PIAx_p50 PIAx_p75 PIAx_p90 Z_mean C_mean Q40_share "
    "Q20_share corr_2006_T35 corr_2006_1996"
).split()
P_STATISTICS = (
    "M_p25 M_p50 M_p75 Zr_mean corr_2022_M corr_lag2 corr_lag4 corr_lag10"
).split()
P_STATUSES = "married widowed divsep never disabled not_disabled".split()
CELLS = {
    "E": [f"E/{g}/{s}" for g in E_GROUPS for s in E_STATISTICS],
    "P": [
        *(
            f"P/{sex}_{status}/{s}"
            for status in P_STATUSES
            for sex in "mw"
            for s in P_STATISTICS
        ),
        *(
            f"P/{sex}_no_earnings/{s}"
            for sex in "mw"
            for s in P_STATISTICS[:4]
        ),
        "P/couples/ratio_p50",
        "P/couples/share_below_half",
    ],
}
ALL_CELLS = CELLS["E"] + CELLS["P"]
#: How many pairs of values a cell has. Arm P has one for each fold.
PAIRS = {"E": 1, "P": 5}

START_FILE = "gate-h1-bite-start.json"
CELLS_FILE = "gate-h1-bite-cells.jsonl"
VERDICT_FILE = "gate-h1-bite-verdict.jsonl"
DIFFERS_FILE = "gate-h1-bite-differs.json"

#: How the files list names the three pages the program reads, whatever the
#: command calls them.
FLOOR_NAME = "gate-h1-floor-record.json"
REFIT_NAME = "gate-h1-refit-record.json"
LIST_NAME = "psid-files.json"

REPOSITORY = Path(__file__).resolve().parent
MACHINE_ID = Path("/etc/machine-id")
COMPUTER_SALT = "populace_dynamics.history_attachment.computer.v1|"
#: What the floor build's record holds in place of a small cell's numbers.
SMALL = "fewer than 10"

#: The whole environment git runs in, so that no variable and no personal
#: setting changes its answer, and it never goes to the network.
GIT_ENVIRONMENT = {
    "PATH": "/usr/bin:/bin:/usr/local/bin:/opt/homebrew/bin",
    "GIT_CONFIG_GLOBAL": os.devnull,
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_NO_LAZY_FETCH": "1",
    "GIT_OPTIONAL_LOCKS": "0",
}

COMMAND = (
    "The command takes --floor-record, --refit-record, --fill-dir, "
    "--epuf-dir, --psid-dir, --psid-list, --pointer, --commit, --out-dir, "
    "exactly one of --first-start, --earlier, --printed and --cells-lost, "
    "and --amendment where a rule asks for one."
)
FAILED_BEFORE = "The check has failed before, so it never starts again."
DIFFERED_BEFORE = "A cell came out different before, so no start may follow."


class OpenedFile(NamedTuple):
    """A data file the scorer has opened. ``path`` is inside its folder."""

    path: str
    source: str
    bytes: int
    sha256: str


class ScoredCell(NamedTuple):
    """One cell: its people, and a pair ``[strawman, true]`` for each fold."""

    cell: str
    people: int
    values: list[list[float | None]]


class Scorer(Protocol):
    """Where the strawman's values come from."""

    def files(self) -> list[OpenedFile]: ...

    def cells(self, arm: str) -> Iterator[ScoredCell]: ...


class Refusal(ValueError):
    """A rule that failed, as one fixed sentence without any value."""


def require(holds: object, sentence: str) -> None:
    if not holds:
        raise Refusal(sentence)


# --------------------------------------------------------------------------
# The form of a JSON page
# --------------------------------------------------------------------------
def fits(value: Any, form: Any) -> bool:
    """Whether a JSON value has a form.

    A dict lists the exact fields, a list holds the form of every item, a
    tuple holds alternatives, a function decides, and text or ``None`` is
    itself.
    """
    if isinstance(form, dict):
        return (
            isinstance(value, dict)
            and value.keys() == form.keys()
            and all(fits(value[name], form[name]) for name in form)
        )
    if isinstance(form, list):
        return isinstance(value, list) and all(
            fits(item, form[0]) for item in value
        )
    if isinstance(form, tuple):
        return any(fits(value, choice) for choice in form)
    if form is None or isinstance(form, str):
        return value == form
    return form(value)


def is_text(value: Any) -> bool:
    return isinstance(value, str)


def is_flag(value: Any) -> bool:
    return isinstance(value, bool)


def is_number(value: Any) -> bool:
    """A finite number. ``True`` is none, and neither is 1e999."""
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and abs(value) <= sys.float_info.max
    )


def is_whole(value: Any) -> bool:
    return isinstance(value, int) and not is_flag(value) and value >= 0


def is_round(value: Any) -> bool:
    return is_whole(value) and value > 0


def is_hash(value: Any) -> bool:
    return is_text(value) and bool(re.fullmatch("[0-9a-f]{64}", value))


def is_commit(value: Any) -> bool:
    return is_text(value) and bool(re.fullmatch("[0-9a-f]{40}", value))


def is_path(value: Any) -> bool:
    """A plain path inside a folder, which prints on one line."""
    return (
        is_text(value)
        and value.isprintable()
        and str(PurePosixPath(value)) == value
        and not value.startswith("/")
        and ".." not in PurePosixPath(value).parts
    )


def is_name(value: Any) -> bool:
    return is_path(value) and "/" not in value


def is_pointer(value: Any) -> bool:
    """A comment on this repository's issue 42, by its form alone."""
    return is_text(value) and bool(
        re.fullmatch(
            r"https://github\.com/PolicyEngine/microcosm-dynamics/issues/42"
            r"#issuecomment-[0-9]+",
            value,
        )
    )


def is_cell(value: Any) -> bool:
    return is_text(value) and value in ALL_CELLS


def is_cell_line(value: Any) -> bool:
    return is_text(value) and read_cell_line(value) is not None


SOFTWARE_FORM = {name: is_text for name, _ in RULES.software}
BOTH_RECORDS = {
    "commit": is_commit,
    "computer": is_hash,
    "software": SOFTWARE_FORM,
}
FILE_FORM = {
    "path": is_path,
    "source": ("epuf", "psid"),
    "bytes": is_whole,
    "sha256": is_hash,
}
FLOOR_CELL_FORM = {
    "cell": is_text,
    "gap": ("log_ratio", "difference"),
    "true_value": (None, SMALL, is_number),
    "events": (SMALL, is_number),
    "spread": (None, SMALL, is_number),
    "sufficient": is_flag,
    "tau": (None, SMALL, is_number),
    "limit": (None, SMALL, is_number),
    "gates": is_flag,
    "reason": is_text,
    "removed_at": (None, is_round),
    "smallest_error": (None, is_number),
}
FLOOR_FORM = {
    "schema": "gate_h1_floor_record.v1",
    **BOTH_RECORDS,
    "files": [FILE_FORM],
    "arm_e": {
        "J": is_whole,
        "z": is_number,
        "groups": [{"group": is_text, "N": is_whole, "m": is_number}],
        "cells": [FLOOR_CELL_FORM],
    },
    "arm_p": {"F": is_whole, "K": is_number, "cells": [FLOOR_CELL_FORM]},
}
NAMED_FILE_FORM = {"file": is_name, "sha256": is_hash}
REFIT_FORM = {
    "schema": "gate_h1_refit_record.v1",
    **BOTH_RECORDS,
    "fills": {"odd_forest": NAMED_FILE_FORM, "pre_donor": NAMED_FILE_FORM},
    "donor_file": NAMED_FILE_FORM,
    "donor_record": NAMED_FILE_FORM,
    "code_sha256": {
        "src/populace_dynamics/estimates/epuf_fill.py": is_hash,
        "src/populace_dynamics/harness/epuf_fill_gate.py": is_hash,
        "src/populace_dynamics/harness/epuf_operator.py": is_hash,
        "scripts/fit_epuf_fills.py": is_hash,
    },
}
LIST_FORM = [{"path": is_path, "bytes": is_whole, "sha256": is_hash}]
AMENDMENT_FORM = {
    "comment": is_pointer,
    "reason": ("program changed", "another computer", "cells lost"),
    "cells_seen": (None, [is_cell]),
    "cells_may_change": [is_cell],
    "verdict_before": ("none", "met", "failed"),
}
SAVED_CELL_FORM = {
    "cell": is_cell,
    "tau": (None, SMALL, is_number),
    "gap": ("log_ratio", "difference"),
    "people": is_whole,
    "values": [[(None, is_number)]],
}
VERDICT_FORM = {
    "arm": ("E", "P"),
    "met": is_flag,
    "largest_miss_in_margins": (None, is_number),
}
START_FORM = {
    "schema": "gate_h1_bite_start.v1",
    **BOTH_RECORDS,
    "pointer": is_pointer,
    "files": [
        (
            {**FILE_FORM, "source": ("epuf", "psid", "record")},
            {"path": is_path, "source": "fill", "sha256": is_hash},
        )
    ],
    "rules": {
        "margins": {"E": is_number, "P": is_number},
        "can_count": {"E": [is_cell], "P": [is_cell]},
        "lock": [[is_text]],
        "fewest_shown": is_whole,
    },
    "amendment": (None, AMENDMENT_FORM),
    "earlier": [(SAVED_CELL_FORM, is_cell_line)],
    "cells_seen": [is_cell],
}


def read_bytes(path: Path, sentence: str) -> bytes:
    try:
        return path.read_bytes()
    except OSError:
        pass
    raise Refusal(sentence)


def parse(content: bytes, form: Any, sentence: str) -> Any:
    """The JSON value in ``content``, if it has the form.

    A field given twice and a number that isn't finite are refused. The
    refusal is raised outside the ``except`` block, here and below, so that it
    doesn't carry the other error and its text along.
    """

    def fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        if len(dict(pairs)) != len(pairs):
            raise ValueError
        return dict(pairs)

    def not_finite(_: str) -> NoReturn:
        raise ValueError

    try:
        value = json.loads(
            content.decode("utf-8"),
            object_pairs_hook=fields,
            parse_constant=not_finite,
        )
        if fits(value, form):
            return value
    except (ValueError, RecursionError):
        pass
    raise Refusal(sentence)


def read_page(path: Path, form: Any, sentence: str) -> tuple[Any, bytes]:
    """A JSON file's value and its bytes."""
    content = read_bytes(path, sentence)
    return parse(content, form, sentence), content


# --------------------------------------------------------------------------
# The two records
# --------------------------------------------------------------------------
def gap_kind(cell: str) -> str:
    return "log_ratio" if "/PIAx_" in cell else "difference"


def is_sound(cell: dict[str, Any], arm: str) -> bool:
    """Whether the fields of one cell of the floor build's record agree."""
    sufficient, gates = cell["sufficient"], cell["gates"]
    within = (
        sufficient
        and is_number(cell["tau"])
        and is_number(cell["limit"])
        and 0 < cell["tau"] <= cell["limit"]
    )
    removed = arm == "P" and sufficient and not gates
    if gates:
        reason = ""
    else:
        reason = "over its limit" if sufficient else "not sufficient"
    return (
        cell["gap"] == gap_kind(cell["cell"])
        and (cell["tau"] is not None) == sufficient
        and (not gates or (within and is_number(cell["true_value"])))
        and (gates or not within or removed)
        and (cell["removed_at"] is not None) == removed
        and cell["reason"] == reason
        and (gates or cell["smallest_error"] is None)
    )


def check_floor_record(record: Any, rules: Rules) -> dict[str, dict]:
    """Check the floor build's record, and give its cells by name."""
    sentence = "The floor build's record doesn't have the form it must have."
    require(fits(record, FLOOR_FORM), sentence)
    cells = {"E": record["arm_e"]["cells"], "P": record["arm_p"]["cells"]}
    for arm in "EP":
        require([c["cell"] for c in cells[arm]] == CELLS[arm], sentence)
        require(all(is_sound(c, arm) for c in cells[arm]), sentence)
    groups = [group["group"] for group in record["arm_e"]["groups"]]
    require(groups == list(E_GROUPS), sentence)
    enough = sum(cell["sufficient"] for cell in cells["E"])
    require(record["arm_e"]["J"] == enough, sentence)
    require(no_repeats(record["files"], "source", "path"), sentence)
    require(
        record["software"] == dict(rules.software),
        "The floor build's record names other versions of the software.",
    )
    return {cell["cell"]: cell for cell in cells["E"] + cells["P"]}


def no_repeats(items: list[dict], *names: str) -> bool:
    return len({tuple(i[n] for n in names) for i in items}) == len(items)


def check_partition(floor: dict[str, dict], rules: Rules) -> None:
    """Refuse a partition the gate couldn't lock with."""
    missing = [
        " or ".join(choice)
        for choice in rules.lock
        if not any(c in floor and floor[c]["gates"] for c in choice)
    ]
    require(
        not missing,
        "The partition doesn't meet the lock rule. These cells have to gate: "
        + "; ".join(missing)
        + ".",
    )


def can_count(floor: dict[str, dict], arm: str, rules: Rules) -> list[str]:
    """The arm's correlations over many years that gate."""
    return [
        cell
        for cell in CELLS[arm]
        if cell.rpartition("/")[2] in rules.long(arm) and floor[cell]["gates"]
    ]


# --------------------------------------------------------------------------
# Gaps, misses and the verdict
# --------------------------------------------------------------------------
def pair_gap(strawman: float | None, true: float | None, kind: str) -> Any:
    """How far one strawman value lies from the true one, or ``None``."""
    if strawman is None or true is None:
        return None
    if kind == "difference":
        return strawman - true
    if true <= 0 or strawman < 0:
        return None
    ratio = strawman / true
    return math.log(ratio) if ratio else -math.inf


def cell_gap(saved: dict[str, Any]) -> float | None:
    """The cell's gap: in arm P, the mean over the five folds."""
    gaps = [pair_gap(*pair, saved["gap"]) for pair in saved["values"]]
    if None in gaps:
        return None
    return math.fsum(gaps) / len(gaps)


def is_beyond(gap: float | None, tau: Any, margin: float) -> bool | None:
    """Whether a gap exceeds the margin. ``None`` if there is none to judge."""
    if gap is None or not is_number(tau):
        return None
    return abs(gap) > margin * tau


def is_small(saved: dict[str, Any], rules: Rules) -> bool:
    """Whether the cell rests on too few people of arm P to be shown.

    A share that nobody is in has 0 people and still a gap. It may leave out
    fewer than 10, which ``people`` can't say, so it isn't shown either.
    """
    if saved["cell"].startswith("E/"):
        return False
    people = saved["people"]
    return people < rules.fewest_shown and (
        people > 0 or cell_gap(saved) is not None
    )


class ArmVerdict(NamedTuple):
    """Whether an arm is met, and its largest gap over the margin."""

    arm: str
    met: bool
    #: ``None`` if no cell that counts has a gap.
    largest: float | None
    #: Whether the largest comes from a cell too small to be shown.
    small: bool
    #: Whether every cell without a gap has an undefined strawman's value.
    strawman: bool


class Check(NamedTuple):
    met: bool
    arms: dict[str, ArmVerdict]


def judge_arm(
    arm: str,
    saved: dict[str, dict],
    floor: dict[str, dict],
    rules: Rules,
) -> ArmVerdict:
    """Judge one arm from its saved cells and the record's tolerances."""
    met, largest, small, strawman = False, None, False, True
    margin = rules.margin(arm)
    for cell in can_count(floor, arm, rules):
        gap, tau = cell_gap(saved[cell]), floor[cell]["tau"]
        if gap is None:
            pairs = saved[cell]["values"]
            strawman = strawman and any(pair[0] is None for pair in pairs)
            continue
        met = met or bool(is_beyond(gap, tau, margin))
        size = abs(gap) / (margin * tau)
        if largest is None or size > largest:
            largest, small = size, is_small(saved[cell], rules)
    return ArmVerdict(arm, met, largest, small, strawman)


def judge_again(folder: Path, floor_record: Any, rules: Rules) -> Check:
    """Judge a finished start again, with other tolerances or other rules.

    It takes the floor build's record as a JSON value, reads the cells that
    the start itself has saved, scores nothing and writes nothing. An arm that
    failed in that start stays failed. It can't know of a verdict that an
    earlier call gave: the caller has to keep a failure.
    """
    floor = check_floor_record(floor_record, rules)
    check_partition(floor, rules)
    past = read_folder(Path(folder))
    saved = past.own
    arms = {}
    for arm in "EP":
        require(
            all(cell in saved for cell in can_count(floor, arm, rules)),
            "The folder doesn't hold every cell that now counts.",
        )
        verdict = judge_arm(arm, saved, floor, rules)
        met = verdict.met and arm not in past.failed
        arms[arm] = verdict._replace(met=met)
    return Check(all(verdict.met for verdict in arms.values()), arms)


# --------------------------------------------------------------------------
# What it prints, and reading that back
# --------------------------------------------------------------------------
#: A number as ``repr`` writes it.
NUMBER = r"-?(?:inf|\d+(?:\.\d+)?(?:e[+-]\d+)?)"
CELL_LINE = re.compile(
    rf"cell (\S+): gap (?:{NUMBER}|undefined|fewer than \d+); "
    rf"tolerance (?:{NUMBER}|none|fewer than \d+); gates (?:yes|no); "
    r"beyond the margin (yes|no|undefined|fewer than \d+); "
    r"can count (?:yes|no)"
)
FILE_LINE = re.compile(r"file (epuf|psid|record) (.+) ([0-9a-f]{64})")
RULE_LINE = re.compile(rf"rule ([EP]): margin {NUMBER}; can count (.+)")
ARM_LINE = re.compile(r"arm ([EP]): (met|failed; .+)")


def yes_or_no(flag: bool | None) -> str:
    return "undefined" if flag is None else "yes" if flag else "no"


def cell_text(
    saved: dict[str, Any], floor: dict[str, dict], rules: Rules
) -> str:
    """The line the program prints for a cell."""
    name, tau = saved["cell"], saved["tau"]
    arm = name[0]
    gap = cell_gap(saved)
    beyond = yes_or_no(is_beyond(gap, tau, rules.margin(arm)))
    shown = "undefined" if gap is None else repr(gap)
    if is_small(saved, rules):
        beyond = shown = f"fewer than {rules.fewest_shown}"
    tolerance = "none" if tau is None else tau if tau == SMALL else repr(tau)
    counts = yes_or_no(name in can_count(floor, arm, rules))
    return (
        f"cell {name}: gap {shown}; tolerance {tolerance}; "
        f"gates {yes_or_no(floor[name]['gates'])}; "
        f"beyond the margin {beyond}; can count {counts}"
    )


def read_cell_line(line: str) -> tuple[str, bool | None] | None:
    """The cell's name, and whether it went beyond, or ``None`` if hidden.

    The whole is ``None`` if the line isn't one that the program prints. An
    undefined gap is no miss.
    """
    found = CELL_LINE.fullmatch(line)
    if not found or not is_cell(found[1]):
        return None
    beyond = {"yes": True, "no": False, "undefined": False}
    return found[1], beyond.get(found[2])


def verdict_text(verdict: ArmVerdict, rules: Rules) -> str:
    if verdict.met:
        return f"arm {verdict.arm}: met"
    if verdict.largest is None:
        whose = "strawman's" if verdict.strawman else "true or strawman's"
        why = f"the {whose} value is undefined in every cell that counts"
    elif verdict.small:
        why = f"largest gap over margin fewer than {rules.fewest_shown}"
    else:
        why = f"largest gap over margin {verdict.largest!r}"
    return f"arm {verdict.arm}: failed; {why}"


def names_text(names: Iterable[str]) -> str:
    return " ".join(names) or "none"


def say(line: str) -> None:
    print(line, flush=True)


# --------------------------------------------------------------------------
# What an earlier start left behind
# --------------------------------------------------------------------------
class Past(NamedTuple):
    """An earlier start, from its folder or from what it printed."""

    commit: str
    computer: str
    #: Source, path and hash of every file but the fills. The refit's record,
    #: which is one of them, names the fills.
    files: set[tuple[str, str, str]]
    #: Each cell that has to come out the same: as saved, or as printed.
    cells: dict[str, Any]
    #: The cells its own folder has saved. A print has none.
    own: dict[str, dict]
    #: The name of every cell that any start so far has scored.
    seen: set[str]
    #: The arms that have failed.
    failed: set[str]


def failed_arms(counts: dict[str, list], beyond: dict[str, Any]) -> set[str]:
    """The arms in which every cell that can count is known to be no miss."""
    return {
        arm
        for arm, cells in counts.items()
        if cells and all(beyond.get(cell) is False for cell in cells)
    }


def read_lines(path: Path, form: Any, sentence: str) -> list[Any]:
    """The whole lines of a file of JSON lines.

    A line is printed only once it is whole on the disk. So a torn last line
    was never printed, and doesn't count.
    """
    lines = read_bytes(path, sentence).split(b"\n")[:-1]
    return [parse(line, form, sentence) for line in lines]


def read_folder(folder: Path) -> Past:
    """Read the folder of an earlier start."""
    broken = "The earlier start's folder can't be read."
    require(not os.path.lexists(folder / DIFFERS_FILE), DIFFERED_BEFORE)
    start, _ = read_page(folder / START_FILE, START_FORM, broken)
    own = read_lines(folder / CELLS_FILE, SAVED_CELL_FORM, broken)
    names = [entry["cell"] for entry in own]
    require(names == ALL_CELLS[: len(own)], broken)
    verdicts = []
    if os.path.lexists(folder / VERDICT_FILE):
        verdicts = read_lines(folder / VERDICT_FILE, VERDICT_FORM, broken)
    # A verdict comes after its cells, so without them some were lost.
    counts = start["rules"]["can_count"]
    require(all(set(counts[v["arm"]]) <= set(names) for v in verdicts), broken)
    cells, beyond = {}, {}
    for entry in start["earlier"] + own:
        if isinstance(entry, str):
            name, beyond[name] = read_cell_line(entry)
        else:
            name = entry["cell"]
            require(has_its_pairs(name, entry["values"]), broken)
            require(entry["gap"] == gap_kind(name), broken)
            margin = start["rules"]["margins"][name[0]]
            gap = cell_gap(entry)
            beyond[name] = bool(is_beyond(gap, entry["tau"], margin))
        cells[name] = entry
    failed = failed_arms(counts, beyond)
    return Past(
        commit=start["commit"],
        computer=start["computer"],
        files=files_to_compare(start["files"]),
        cells=cells,
        own=dict(zip(names, own, strict=True)),
        seen={*start["cells_seen"], *cells},
        failed=failed | {v["arm"] for v in verdicts if not v["met"]},
    )


def read_print(path: Path) -> Past:
    """Read what an earlier start printed, its header included."""
    broken = "The printed file isn't a whole print of this program."
    once: dict[str, str] = {}
    files, own, earlier, met, failed = set(), [], [], set(), set()
    text = read_bytes(path, broken).decode("utf-8", "replace")
    for line in text.removesuffix("\n").split("\n"):
        word, _, rest = line.partition(" ")
        if word in ("commit", "computer", "seen:", "earlier:"):
            require(word not in once, broken)
            once[word] = rest
        elif found := RULE_LINE.fullmatch(line):
            require(found[1] not in once, broken)
            once[found[1]] = found[2]
        elif found := FILE_LINE.fullmatch(line):
            files.add((found[1], found[2], found[3]))
        elif word == "earlier" and is_cell_line(rest):
            earlier.append(rest)
        elif is_cell_line(line):
            own.append(line)
        elif found := ARM_LINE.fullmatch(line):
            (met if found[2] == "met" else failed).add(found[1])
        elif line == "check: failed":
            failed.add("check")
        elif word == "differs:":
            raise Refusal(DIFFERED_BEFORE)
        else:
            require(line == "check: met" or word == "stopped:", broken)
    header = {"commit", "computer", "E", "P", "seen:", "earlier:"}
    require(once.keys() == header, broken)
    require(is_commit(once["commit"]), broken)
    require(is_hash(once["computer"]), broken)
    # The header's last line counts the earlier cells, so a cut one shows.
    require(once["earlier:"] == str(len(earlier)), broken)
    names = {
        key: [] if once[key] == "none" else once[key].split(" ")
        for key in ("seen:", "E", "P")
    }
    require(all(is_cell(n) for part in names.values() for n in part), broken)
    beyond = dict(read_cell_line(line) for line in earlier + own)
    cells = {read_cell_line(line)[0]: line for line in earlier + own}
    printed = [read_cell_line(line)[0] for line in own]
    require(printed == ALL_CELLS[: len(own)], broken)
    counts = {"E": names["E"], "P": names["P"]}
    # The registration calls an arm failed once all its cells that count are
    # printed and none shows a miss. A hidden cell shows none, so only the
    # arm's own line can say that it was met.
    for arm in {"E", "P"} - met:
        if counts[arm] and set(counts[arm]) <= set(printed):
            if not any(beyond[cell] for cell in counts[arm]):
                failed.add(arm)
    return Past(
        commit=once["commit"],
        computer=once["computer"],
        files=files,
        cells=cells,
        own={},
        seen={*names["seen:"], *cells},
        failed=failed | failed_arms(counts, beyond),
    )


def has_its_pairs(cell: str, values: list) -> bool:
    return [len(pair) for pair in values] == [2] * PAIRS[cell[0]]


def files_to_compare(files: list[dict]) -> set[tuple[str, str, str]]:
    return {f for f in file_keys(files) if f[0] != "fill"}


def file_keys(files: list[dict]) -> set[tuple[str, str, str]]:
    return {(f["source"], f["path"], f["sha256"]) for f in files}


def is_same(entry: Any, saved: dict[str, Any], text: str) -> bool:
    """Whether a cell came out as an earlier start saved or printed it.

    Undefined values are ``None`` here, so two of them are equal.
    """
    if isinstance(entry, str):
        return entry == text
    return entry["values"] == saved["values"]


# --------------------------------------------------------------------------
# Which starts are allowed
# --------------------------------------------------------------------------
def check_amendment(
    amendment: dict[str, Any] | None,
    reason: str | None,
    seen: Iterable[str] | None = None,
) -> None:
    """Refuse a missing amendment, a wrong one and one nobody asked for."""
    if reason is None:
        require(amendment is None, "No rule asks for an amendment here.")
        return
    require(
        amendment is not None and amendment["reason"] == reason,
        f"This start needs an amendment with the reason '{reason}'.",
    )
    require(amendment["verdict_before"] != "failed", FAILED_BEFORE)
    named = amendment["cells_seen"]
    require(
        (named and sorted(named)) == (seen and sorted(seen)),
        "The amendment doesn't name exactly the cells that were seen.",
    )


def check_start(
    options: argparse.Namespace,
    amendment: dict[str, Any] | None,
    commit: str,
    computer: str,
    files: list[dict],
) -> tuple[dict[str, Any], list[str]]:
    """Refuse a start that no rule allows.

    It returns the cells that have to come out the same, and the names of all
    cells that any start so far has scored.
    """
    if options.first_start:
        check_amendment(amendment, None)
        return {}, []
    if options.cells_lost:
        check_amendment(amendment, "cells lost")
        return {}, []
    if options.earlier is not None:
        past = read_folder(options.earlier)
    else:
        past = read_print(options.printed)
    require(not past.failed, FAILED_BEFORE)
    moved = computer != past.computer
    # A met check may run again if its saved cells are lost, and a changed
    # program may with an amendment.
    done = len(past.own) == len(ALL_CELLS)
    require(
        moved or commit != past.commit or not done,
        "The check was met on this computer, so there is nothing left to run.",
    )
    # On another computer the refit has run again, so its record differs.
    changed = files_to_compare(files) ^ past.files
    require(
        all(moved and f[:2] == ("record", REFIT_NAME) for f in changed),
        "The files aren't the ones the earlier start read.",
    )
    seen = [cell for cell in ALL_CELLS if cell in past.seen]
    if moved:
        check_amendment(amendment, "another computer", seen)
        return {}, seen
    if commit == past.commit or not seen:
        check_amendment(amendment, None)
        return past.cells, seen
    check_amendment(amendment, "program changed", seen)
    may_change = amendment["cells_may_change"]
    kept = {n: c for n, c in past.cells.items() if n not in may_change}
    return kept, seen


# --------------------------------------------------------------------------
# Checks of the place it runs in
# --------------------------------------------------------------------------
def git(*arguments: str) -> str:
    """What one git command prints about the program's repository."""
    try:
        done = subprocess.run(
            ["git", "-C", str(REPOSITORY), *arguments],
            env=GIT_ENVIRONMENT,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            check=False,
        )
        if done.returncode == 0:
            return done.stdout.decode("utf-8", "replace")
    except OSError:
        pass
    raise Refusal("Git could not read the program's repository.")


def clean_commit() -> str:
    """The full SHA of HEAD, if the repository has no change of any kind."""
    changes = git("status", "--porcelain", "--untracked-files=normal")
    require(not changes, "The program's repository is not clean.")
    return git("rev-parse", "HEAD").strip()


def installed_version(name: str) -> str:
    """The version of Python or of a package, which isn't imported."""
    if name == "python":
        return platform.python_version()
    try:
        return importlib.metadata.version(name)
    except importlib.metadata.PackageNotFoundError:
        return "missing"


def computer_id() -> str:
    """The hash that names this computer in public."""
    hardware = ""
    try:
        if sys.platform == "darwin":
            listing = subprocess.run(
                ["/usr/sbin/ioreg", "-rd1", "-c", "IOPlatformExpertDevice"],
                stdin=subprocess.DEVNULL,
                capture_output=True,
                check=False,
            ).stdout.decode("utf-8", "replace")
            found = re.search(r'"IOPlatformUUID" = "([^"]*)"', listing)
            hardware = found[1] if found else ""
        else:
            hardware = MACHINE_ID.read_bytes().decode("utf-8", "replace")
    except OSError:
        pass
    hardware = hardware.strip()
    require(
        re.fullmatch("[0-9A-Fa-f-]{32,36}", hardware),
        "The computer's id can't be read.",
    )
    return hashlib.sha256((COMPUTER_SALT + hardware).encode()).hexdigest()


def check_output_folder(options: argparse.Namespace) -> None:
    """Check that the output folder is new, outside git and apart."""
    out_dir = options.out_dir
    require(not os.path.lexists(out_dir), "The output folder already exists.")
    require(
        out_dir.parent.is_dir(),
        "The folder that would hold the output doesn't exist.",
    )
    above = out_dir.resolve().parents
    require(
        not any(os.path.lexists(folder / ".git") for folder in above),
        "The output folder lies inside a git work tree.",
    )
    earlier = options.earlier and options.earlier.resolve()
    require(
        earlier not in above,
        "The output folder lies inside the earlier start's folder.",
    )


def is_file(path: Path, entry: dict[str, Any]) -> bool:
    """Whether a file has the hash of its entry, and the size if it has one."""
    digest = hashlib.sha256()
    try:
        if "bytes" in entry and path.stat().st_size != entry["bytes"]:
            return False
        with path.open("rb") as file:
            while block := file.read(1 << 20):
                digest.update(block)
    except OSError:
        return False
    return digest.hexdigest() == entry["sha256"]


# --------------------------------------------------------------------------
# The run
# --------------------------------------------------------------------------
def ask(call: Callable, *arguments: Any) -> Any:
    """Call the scorer, and keep its own error's text out of everything."""
    try:
        return call(*arguments)
    except KeyboardInterrupt:
        raise
    except BaseException:
        pass
    raise Refusal("An error in the scorer stopped the program.")


def check_opened(scorer: Scorer, files: list[dict]) -> None:
    """Refuse a file that the scorer opened and the program hasn't checked."""

    def keys() -> set:
        return {(f.source, f.path, f.sha256) for f in scorer.files()}

    require(
        ask(keys) <= file_keys(files),
        "The scorer opened a file that the program hasn't checked.",
    )


def plain(value: Any) -> float | None:
    """A value as JSON holds it. One that isn't finite is undefined."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise TypeError
    return float(value) if math.isfinite(value) else None


def plain_cell(scored: ScoredCell) -> tuple[str, int, list]:
    """The scorer's cell, with plain numbers."""
    people = scored.people
    if isinstance(people, bool) or not isinstance(people, numbers.Integral):
        raise TypeError
    if people < 0:
        raise ValueError
    values = [[plain(value) for value in pair] for pair in scored.values]
    return str(scored.cell), int(people), values


def append(path: Path, value: Any) -> None:
    """Add one JSON line to a file and wait until the disk has it."""
    line = json.dumps(value, allow_nan=False) + "\n"
    with path.open("ab") as file:
        file.write(line.encode("utf-8"))
        file.flush()
        os.fsync(file.fileno())


def score_arm(
    arm: str,
    cells: Iterator[ScoredCell],
    scorer: Scorer,
    files: list[dict],
    floor: dict[str, dict],
    earlier: dict[str, Any],
    out_dir: Path,
    rules: Rules,
) -> ArmVerdict | None:
    """Score, save, compare and print an arm's cells, then judge it.

    It returns ``None`` if a cell came out different, and scores no more.
    """
    wrong = "The scorer's cells aren't the record's cells in its order."
    counting = can_count(floor, arm, rules) or CELLS[arm]
    saved: dict[str, dict] = {}
    for name in CELLS[arm]:
        scored = ask(next, cells, None)
        require(scored is not None, wrong)
        given, people, values = ask(plain_cell, scored)
        require(given == name and has_its_pairs(name, values), wrong)
        if name == CELLS[arm][-1]:
            # Before the last cell is saved, so that the check isn't finished.
            require(ask(next, cells, None) is None, wrong)
        check_opened(scorer, files)
        saved[name] = {
            "cell": name,
            "tau": floor[name]["tau"],
            "gap": floor[name]["gap"],
            "people": people,
            "values": values,
        }
        text = cell_text(saved[name], floor, rules)
        same = name not in earlier or is_same(earlier[name], saved[name], text)
        if not same:
            # This comes before the cell, so that no crash can hide it.
            append(out_dir / DIFFERS_FILE, {"cell": name})
        append(out_dir / CELLS_FILE, saved[name])
        if not same:
            say(f"differs: {name}")
            return None
        say(text)
        if name == counting[-1]:
            verdict = judge_arm(arm, saved, floor, rules)
            largest = verdict.largest
            line = {
                "arm": arm,
                "met": verdict.met,
                "largest_miss_in_margins": plain(largest),
            }
            append(out_dir / VERDICT_FILE, line)
            say(verdict_text(verdict, rules))
    return verdict


def run(
    options: argparse.Namespace,
    make_scorer: Callable[[argparse.Namespace], Scorer],
    rules: Rules,
) -> int:
    """Make every check, score the strawman and return the exit code."""
    require(
        is_pointer(options.pointer),
        "The pointer isn't a comment on this repository's issue 42.",
    )
    require(
        is_commit(options.commit) and clean_commit() == options.commit,
        "The commit isn't the full SHA of the repository's HEAD.",
    )
    software = {name: installed_version(name) for name, _ in rules.software}
    require(
        software == dict(rules.software),
        "The software isn't in the six versions the check needs.",
    )
    computer = computer_id()
    check_output_folder(options)

    floor_record, floor_bytes = read_page(
        options.floor_record,
        FLOOR_FORM,
        "The floor build's record can't be read or has another form.",
    )
    floor = check_floor_record(floor_record, rules)
    refit, refit_bytes = read_page(
        options.refit_record,
        REFIT_FORM,
        "The refit's record can't be read or has another form.",
    )
    fills = [
        {"path": f["file"], "sha256": f["sha256"]}
        for f in refit["fills"].values()
    ]
    bad_refit = "The refit's record names one file for both fills."
    require(no_repeats(fills, "path"), bad_refit)
    require(
        refit["software"] == dict(rules.software),
        "The refit's record names other versions of the software.",
    )
    require(
        refit["computer"] == computer,
        "The refit's record names another computer.",
    )
    check_partition(floor, rules)
    unreadable = "The list of the PSID's files can't be read."
    psid, list_bytes = read_page(options.psid_list, LIST_FORM, unreadable)
    require(no_repeats(psid, "path"), unreadable)

    files = [f for f in floor_record["files"] if f["source"] == "epuf"]
    files += [{**entry, "source": "psid"} for entry in psid]
    files += [{**entry, "source": "fill"} for entry in fills]
    for name, content in (
        (FLOOR_NAME, floor_bytes),
        (REFIT_NAME, refit_bytes),
        (LIST_NAME, list_bytes),
    ):
        sha256 = hashlib.sha256(content).hexdigest()
        entry = {"path": name, "bytes": len(content), "sha256": sha256}
        files.append({**entry, "source": "record"})
    amendment = None
    if options.amendment is not None:
        amendment, _ = read_page(
            options.amendment,
            AMENDMENT_FORM,
            "The amendment can't be read or has another form.",
        )
    earlier, seen = check_start(
        options, amendment, options.commit, computer, files
    )

    require(
        all(entry in files for entry in floor_record["files"]),
        "The floor build read a PSID file that isn't on the list.",
    )
    for source, folder, sentence in (
        ("fill", options.fill_dir, "A fill isn't the one the refit names."),
        ("psid", options.psid_dir, "A PSID file isn't the one on the list."),
        ("epuf", options.epuf_dir, "An EPUF file isn't the floor build's."),
    ):
        listed = [entry for entry in files if entry["source"] == source]
        for entry in listed:
            require(is_file(folder / entry["path"], entry), sentence)

    options.out_dir.mkdir()
    scorer = ask(make_scorer, options)
    check_opened(scorer, files)
    counts = {arm: can_count(floor, arm, rules) for arm in "EP"}
    start = {
        "schema": "gate_h1_bite_start.v1",
        "commit": options.commit,
        "computer": computer,
        "software": software,
        "pointer": options.pointer,
        "files": files,
        "rules": {
            "margins": {arm: rules.margin(arm) for arm in "EP"},
            "can_count": counts,
            "lock": rules.lock,
            "fewest_shown": rules.fewest_shown,
        },
        "amendment": amendment,
        "earlier": list(earlier.values()),
        "cells_seen": seen,
    }
    # The empty cells file comes first: a folder without one has lost it.
    (options.out_dir / CELLS_FILE).touch()
    append(options.out_dir / START_FILE, start)

    say(f"commit {options.commit}")
    say(f"computer {computer}")
    for entry in files:
        if entry["source"] != "fill":
            say(f"file {entry['source']} {entry['path']} {entry['sha256']}")
    for arm in "EP":
        named = names_text(counts[arm])
        say(f"rule {arm}: margin {rules.margin(arm)!r}; can count {named}")
    say(f"seen: {names_text(seen)}")
    for entry in earlier.values():
        printed = isinstance(entry, str)
        text = entry if printed else cell_text(entry, floor, rules)
        say(f"earlier {text}")
    say(f"earlier: {len(earlier)}")

    met = True
    for arm in "EP":
        cells = ask(iter, ask(scorer.cells, arm))
        try:
            verdict = score_arm(
                arm,
                cells,
                scorer,
                files,
                floor,
                earlier,
                options.out_dir,
                rules,
            )
        finally:
            # Python would print an error in the generator's own cleanup.
            with contextlib.suppress(Exception, SystemExit):
                cells.close()
        if verdict is None:
            return 3
        met = met and verdict.met
    say(f"check: {'met' if met else 'failed'}")
    return 0 if met else 2


class Parser(argparse.ArgumentParser):
    """A parser that refuses a wrong command in one fixed sentence."""

    def error(self, message: str) -> NoReturn:
        raise Refusal(COMMAND)


def read_command(arguments: list[str] | None) -> argparse.Namespace:
    parser = Parser(allow_abbrev=False, add_help=False)
    for name in (
        "--floor-record",
        "--refit-record",
        "--fill-dir",
        "--epuf-dir",
        "--psid-dir",
        "--psid-list",
        "--out-dir",
    ):
        parser.add_argument(name, type=Path, required=True)
    parser.add_argument("--pointer", required=True)
    parser.add_argument("--commit", required=True)
    parser.add_argument("--amendment", type=Path)
    start = parser.add_mutually_exclusive_group(required=True)
    start.add_argument("--first-start", action="store_true")
    start.add_argument("--earlier", type=Path)
    start.add_argument("--printed", type=Path)
    start.add_argument("--cells-lost", action="store_true")
    return parser.parse_args(arguments)


def main(
    arguments: list[str] | None = None,
    make_scorer: Callable[[argparse.Namespace], Scorer] | None = None,
) -> int:
    """Run the command line, which has no scorer to pass yet."""
    try:
        options = read_command(arguments)
        require(
            make_scorer is not None,
            "The strawman's scorer isn't built yet, so the check can't run.",
        )
        return run(options, make_scorer, RULES)
    except Refusal as refusal:
        sentence = str(refusal)
    except KeyboardInterrupt:
        sentence = "An interrupt stopped the program."
    except Exception:
        sentence = "An error stopped the program."
    print(f"stopped: {sentence}", file=sys.stderr, flush=True)
    return 1


if __name__ == "__main__":
    sys.exit(main())
