"""Run the bite check of the H1 gate.

A method that is known to forget early earnings, the strawman, has to miss a
correlation over many years by more than a margin, in each of two arms. If it
doesn't, the gate can't tell such a method from a good one, and doesn't lock.

The command line lacks a scorer and refuses to run. Each start writes a new
folder outside Git. It saves the start, cells and verdicts there. It marks a
difference before saving that cell and completion after printing the last line.
The folder stays on the computer that holds the donor file. The print omits
folds, counts and fill hashes. It hides gaps for small cells in arm P.

The program checks only the earlier start it receives, so the people who
start it check the full history.
They also check what the comment says and whether a move has approval.

Before anything but the standard library is loaded, the program points outputs
1 and 2 of the process at nothing and keeps a private copy of each for its own
lines. So nothing else gets out: no text of Python, of a log handler, of
compiled code or of a child process. A crash in compiled code leaves only its
exit code. A warning in the scorer is an error. Someone still reads both
outputs before publication.

A start that finds all 150 cells saved, but no mark that the last line was
printed, only prints. It scores nothing, and saves every cell and verdict again
before its first line, which says so. A failure stays a failure. The next
start may take its folder, or the folder before it, but not its print.

An earlier start's folder or print has to fit the floor build's record. If the
program has changed since, the arm also has to pass by today's rules. Failing
by the old rules or by today's is enough to refuse.

The exit code counts:

0  The check is met.
1  A refusal or an error. Its one sentence is on standard error, if it could
   be written.
2  The check failed.
3  A cell came out different from an earlier start's.
4  A line couldn't be written, or something failed after the last line. Nothing
   more was written, on either output. What was saved counts.
5  Output 1 or 2 was closed at the start, or couldn't be copied. Nothing was
   read, saved or printed.

A good run ends with ``check: met`` and code 0, a failed one with ``check:
failed`` and code 2. Any other pair of last line and code isn't a result, with
one exception. Once the finished file is there, the saved verdicts count: only
a crash as Python shut down can have changed the code.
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
import sysconfig
import warnings
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from fractions import Fraction
from importlib import import_module
from pathlib import Path, PurePosixPath
from typing import Any, NamedTuple, NoReturn, Protocol

E_GROUPS = ("m30_49", "m50_69", "w30_49", "w50_69")


# The rules that may change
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


# The cells, in the record's order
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
FINISHED_FILE = "gate-h1-bite-finished.json"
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


#: What Python calls each of the five packages.
MODULES = {
    "numpy": "numpy",
    "pandas": "pandas",
    "scipy": "scipy",
    "scikit-learn": "sklearn",
    "quantile-forest": "quantile_forest",
}
NOT_PRINTED = 4
NO_OUTPUTS = 5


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

    def cell(self, name: str) -> ScoredCell: ...


class Refusal(ValueError):
    """A rule that failed, as one fixed sentence without any value."""


def require(holds: object, sentence: str) -> None:
    if not holds:
        raise Refusal(sentence)


# The form of a JSON page
def fits(value: Any, form: Any) -> bool:
    """Check exact fields, lists, alternatives, literals, types or predicates."""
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
    if isinstance(form, type):
        return isinstance(value, form)
    return form(value)


def is_number(value: Any) -> bool:
    """Accept finite JSON numbers and exclude booleans."""
    return type(value) in (int, float) and abs(value) <= sys.float_info.max


def is_whole(value: Any) -> bool:
    return type(value) is int and value >= 0


def is_hash(value: Any) -> bool:
    return isinstance(value, str) and bool(re.fullmatch("[0-9a-f]{64}", value))


def is_commit(value: Any) -> bool:
    return isinstance(value, str) and bool(re.fullmatch("[0-9a-f]{40}", value))


def is_path(value: Any) -> bool:
    """A plain path inside a folder, which prints on one line."""
    return (
        isinstance(value, str)
        and value.isprintable()
        and str(PurePosixPath(value)) == value
        and not value.startswith("/")
        and ".." not in PurePosixPath(value).parts
    )


def is_name(value: Any) -> bool:
    return is_path(value) and "/" not in value


def is_pointer(value: Any) -> bool:
    """A comment on this repository's issue 42, by its form alone."""
    return isinstance(value, str) and bool(
        re.fullmatch(
            r"https://github\.com/PolicyEngine/microcosm-dynamics/issues/42"
            r"#issuecomment-[0-9]+",
            value,
        )
    )


def is_cell(value: Any) -> bool:
    return isinstance(value, str) and value in ALL_CELLS


def plain_name(value: Any) -> bool:
    return is_name(value) and " " not in value


SOFTWARE_FORM = {name: str for name, _ in RULES.software}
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
    "cell": str,
    "gap": ("log_ratio", "difference"),
    "true_value": (None, SMALL, is_number),
    "events": (SMALL, is_number),
    "spread": (None, SMALL, is_number),
    "sufficient": bool,
    "tau": (None, SMALL, is_number),
    "limit": (None, SMALL, is_number),
    "gates": bool,
    "reason": str,
    "removed_at": (None, lambda n: is_whole(n) and n > 0),
    "smallest_error": (None, is_number),
}
FLOOR_FORM = {
    "schema": "gate_h1_floor_record.v1",
    **BOTH_RECORDS,
    "files": [FILE_FORM],
    "arm_e": {
        "J": is_whole,
        "z": is_number,
        "groups": [{"group": str, "N": is_whole, "m": is_number}],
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
    "mean_gap": (None, is_number),
    "values": [[(None, is_number)]],
}
VERDICT_FORM = {
    "arm": ("E", "P"),
    "met": bool,
    "largest_miss_in_margins": (None, is_number),
    "small": bool,
    "strawman": bool,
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
        "lock": [[str]],
        "fewest_shown": is_whole,
    },
    "amendment": (None, AMENDMENT_FORM),
    "given": {
        "name": (None, plain_name),
        "sha256": (None, is_hash),
        "folder_files": [NAMED_FILE_FORM],
        "amendment_sha256": (None, is_hash),
        "prints_only": bool,
    },
    "earlier": [(SAVED_CELL_FORM, str)],
    "cells_seen": [is_cell],
}


def read_bytes(path: Path, sentence: str) -> bytes:
    try:
        return path.read_bytes()
    except OSError:
        pass
    raise Refusal(sentence)


def parse(content: bytes, form: Any, sentence: str) -> Any:
    """Reject repeated fields. Keep parser errors out of the refusal."""

    def fields(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        page = dict(pairs)
        if len(page) != len(pairs):
            raise ValueError
        return page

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


# The two records
def gap_kind(cell: str) -> str:
    return "log_ratio" if "/PIAx_" in cell else "difference"


def is_sound(cell: dict[str, Any], arm: str) -> bool:
    """Whether the fields of one cell of the floor build's record agree."""
    sufficient, gates = cell["sufficient"], cell["gates"]
    tau, limit = cell["tau"], cell["limit"]
    numeric = is_number(tau) and is_number(limit)
    within = numeric and 0 < tau <= limit
    removed = arm == "P" and sufficient and not gates
    reason = "over its limit" if sufficient else "not sufficient"
    return (
        cell["gap"] == gap_kind(cell["cell"])
        and (cell["tau"] is not None) == sufficient
        and (not gates or (within and is_number(cell["true_value"])))
        and (gates or not within or removed)
        and (not removed or not numeric or tau > limit)
        and (cell["removed_at"] is not None) == removed
        and cell["reason"] == ("" if gates else reason)
        and (gates or cell["smallest_error"] is None)
    )


def floor_cells(record: Any, rules: Rules) -> dict[str, dict]:
    """Check the form of the record and its fields against each other."""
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


# Gaps, misses and the verdict
def measure(
    saved: dict, tau: Any, margin: float
) -> tuple[float | None, bool | None]:
    """Decide a miss before rounding the mean difference for display."""
    pairs = saved["values"]
    if any(None in pair for pair in pairs):
        return None, None
    if saved["gap"] == "log_ratio":
        value, true = pairs[0]
        if true <= 0 or value < 0:
            return None, None
        ratio = value / true
        gap = math.log(ratio) if ratio else -math.inf
        return gap, abs(gap) > margin * tau if is_number(tau) else None
    total = sum(Fraction(value) - Fraction(true) for value, true in pairs)
    beyond = None
    if is_number(tau):
        beyond = abs(total) > Fraction(margin) * Fraction(tau) * len(pairs)
    return float(total / len(pairs)), beyond


def is_small(saved: dict, gap: float | None, fewest: int) -> bool:
    """A share with nobody on one side may hide a small count on the other."""
    people = saved["people"]
    return (
        saved["cell"][0] == "P"
        and people < fewest
        and (people > 0 or gap is not None)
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
    failed: Iterable[str] = (),
) -> ArmVerdict:
    """Judge one arm from its saved cells. One that had failed stays failed."""
    met, largest, small, strawman = False, None, False, True
    margin = rules.margin(arm)
    for cell in can_count(floor, arm, rules):
        tau = floor[cell]["tau"]
        gap, beyond = measure(saved[cell], tau, margin)
        if gap is None:
            pairs = saved[cell]["values"]
            strawman = strawman and any(pair[0] is None for pair in pairs)
            continue
        met = met or bool(beyond)
        size = abs(gap) / (margin * tau)
        if largest is None or size > largest:
            largest, small = size, is_small(
                saved[cell], gap, rules.fewest_shown
            )
    met = met and arm not in failed
    return ArmVerdict(arm, met, largest, small, strawman)


def judge_again(folder: Path, floor_record: Any, rules: Rules) -> Check:
    """Rejudge only this start's cells. The caller keeps any later failures."""
    floor = floor_cells(floor_record, rules)
    check_partition(floor, rules)
    past = read_folder(Path(folder))
    needed = {n for arm in "EP" for n in can_count(floor, arm, rules)}
    require(
        needed <= past.own.keys(),
        "The folder doesn't hold every cell that now counts.",
    )
    require(
        past.judged.keys() == {"E", "P"},
        "The folder lacks a saved verdict for each arm.",
    )
    arms = {
        arm: judge_arm(arm, past.own, floor, rules, past.failed)
        for arm in "EP"
    }
    return Check(all(verdict.met for verdict in arms.values()), arms)


# What it prints, and reading that back
#: A number as ``repr`` writes it.
NUMBER = r"-?(?:inf|\d+(?:\.\d+)?(?:e[+-]\d+)?)"
CELL_LINE = re.compile(
    rf"cell (\S+): gap ({NUMBER}|undefined|fewer than \d+); "
    rf"tolerance ({NUMBER}|none|fewer than \d+); gates (yes|no); "
    r"beyond the margin (yes|no|undefined|fewer than \d+); "
    r"can count (yes|no)"
)
FIRST_LINE = re.compile(
    r"given: (?:none|(\S+) ([0-9a-f]{64})" r"(, prints only)?)"
)
FILE_LINE = re.compile(r"file (epuf|psid|record) (.+) ([0-9a-f]{64})")
RULE_LINE = re.compile(rf"rule ([EP]): margin ({NUMBER}); can count (.+)")
ARM_LINE = re.compile(r"arm ([EP]): (met|failed; .+)")


def yes_or_no(flag: bool | None) -> str:
    return "undefined" if flag is None else "yes" if flag else "no"


def tolerance_text(tau: Any) -> str:
    return "none" if tau is None else str(tau)


def cell_text(
    saved: dict, gates: bool, counts: bool, fewest: int, result: tuple
) -> str:
    """Show the gap and decision together, or hide both."""
    gap, miss = result
    shown = "undefined" if gap is None else repr(gap)
    beyond = yes_or_no(miss)
    if is_small(saved, gap, fewest):
        beyond = shown = f"fewer than {fewest}"
    return (
        f"cell {saved['cell']}: gap {shown}; "
        f"tolerance {tolerance_text(saved['tau'])}; "
        f"gates {yes_or_no(gates)}; beyond the margin {beyond}; "
        f"can count {yes_or_no(counts)}"
    )


class PrintedCell(NamedTuple):
    name: str
    gap: str
    tau: str
    gates: str
    beyond: str
    counts: str

    def agrees(self, counts: bool, margin: float) -> bool:
        if self.counts != yes_or_no(counts) or (counts and self.gates == "no"):
            return False
        if self.gap.startswith("fewer"):
            return self.beyond == self.gap
        if self.gap == "undefined" or self.tau.startswith(("none", "fewer")):
            return self.beyond == "undefined"
        gap, limit = abs(float(self.gap)), margin * float(self.tau)
        # Rounding the mean can put either decision exactly on the line.
        if gap == limit:
            return self.beyond in ("yes", "no")
        return self.beyond == yes_or_no(gap > limit)


def read_cell_line(line: str) -> PrintedCell | None:
    found = CELL_LINE.fullmatch(line)
    if found and is_cell(found[1]):
        return PrintedCell(*found.groups())
    return None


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


def hide_outputs() -> tuple[int, int]:
    """Point outputs 1 and 2 at nothing, and return a private copy of each."""
    # Python has no stream for an output that was closed when it started. A
    # file opened since then may have taken its number.
    if sys.__stdout__ is None or sys.__stderr__ is None:
        raise OSError
    copies = os.dup(1), os.dup(2)
    for copy in copies:
        # A program that this process starts doesn't get it.
        os.set_inheritable(copy, False)
    nowhere = os.open(os.devnull, os.O_WRONLY)
    os.dup2(nowhere, 1)
    os.dup2(nowhere, 2)
    os.close(nowhere)
    return copies


def write_lines(output: int, lines: list[str]) -> None:
    """Write these lines to a private copy, whole, or raise an error."""
    rest = "".join(f"{line}\n" for line in lines).encode()
    while rest:
        # Python itself tries again after a signal.
        written = os.write(output, rest)
        if not written:
            raise OSError
        rest = rest[written:]


class Printer:
    """The program's own lines, one at a time, on its copy of output 1."""

    def __init__(self, output: int) -> None:
        self.output = output
        #: Whether nothing more may be written: a line is being written, or
        #: couldn't be, or was the last.
        self.over = False

    def say(self, line: str, last: bool = False) -> None:
        self.over = True
        write_lines(self.output, [line])
        self.over = last


# What an earlier start left behind
def has_missed(entry: Any, margin: float, scored: float) -> bool | None:
    """Whether a cell scored under one margin is a miss under another.

    ``None`` if its print hides that.
    """
    if isinstance(entry, dict):
        return bool(measure(entry, entry["tau"], margin)[1])
    line = read_cell_line(entry)
    if line.beyond.startswith("fewer"):
        return None
    if line.beyond == "undefined":
        return False
    gap, limit = abs(float(line.gap)), margin * float(line.tau)
    if gap == limit:
        # The print rounds the gap, and says what it was under its own margin.
        return margin == scored and line.beyond == "yes"
    return gap > limit


@dataclass
class Past:
    """The evidence from one folder or print."""

    commit: str
    computer: str
    files: set[tuple[str, str, str]]
    seen: set[str]
    given: dict
    margins: dict[str, float]
    counts: dict[str, list[str]]
    #: The arms it gave a verdict for, and whether each was met.
    judged: dict[str, bool] = field(default_factory=dict)
    #: The last record of each cell, and those of the start's own cells.
    cells: dict[str, Any] = field(default_factory=dict)
    own: dict[str, Any] = field(default_factory=dict)
    failed: set[str] = field(default_factory=set)
    finished: bool = False

    def recover(
        self,
        earlier: list,
        own: list,
        broken: str,
        fewest: int = 0,
        allowed: Iterable[str] = (),
    ) -> None:
        """Check each record, and compare it with an earlier one if any."""
        for i, entry in enumerate(earlier + own):
            text = entry
            if isinstance(entry, str):
                line = read_cell_line(entry)
                require(line, broken)
                name, arm = line.name, line.name[0]
                counts = name in self.counts[arm]
                require(line.agrees(counts, self.margins[arm]), broken)
            else:
                name, arm = entry["cell"], entry["cell"][0]
                require(has_its_pairs(name, entry["values"]), broken)
                require(entry["gap"] == gap_kind(name), broken)
            old = self.cells.get(name)
            if i < len(earlier):
                require(old is None and name in self.seen, broken)
            else:
                if isinstance(old, str) and isinstance(entry, dict):
                    text = cell_text(
                        entry,
                        read_cell_line(old).gates == "yes",
                        name in self.counts[arm],
                        fewest,
                        measure(entry, entry["tau"], self.margins[arm]),
                    )
                if old is not None and name not in allowed:
                    require(is_same(old, entry, text), DIFFERED_BEFORE)
                require(name not in self.own, broken)
                self.own[name] = entry
            self.cells[name] = entry
        require([*self.own] == ALL_CELLS[: len(self.own)], broken)
        self.seen.update(self.cells)
        self.failed |= {arm for arm, met in self.judged.items() if not met}
        self.failed |= self.failures(self.counts, self.margins, self.own)

    def failures(self, counts: dict, margins: dict, held: dict) -> set[str]:
        """The arms whose cells that count are all there without a miss.

        A hidden gap in ``held`` is no miss unless a verdict says so.
        """
        failed = set()
        for arm, group in counts.items():
            if not group or not set(group) <= self.cells.keys():
                continue
            missed = [
                has_missed(self.cells[n], margins[arm], self.margins[arm])
                for n in group
            ]
            unknown = None in missed and (
                arm in self.judged or not set(group) <= held.keys()
            )
            if not any(missed) and not unknown:
                failed.add(arm)
        return failed

    def compare(self, floor: dict, rules: Rules, same_program: bool) -> None:
        """Hold it to the floor build's record, which both starts read."""
        broken = "The earlier start doesn't fit the floor build's record."
        for name, entry in self.cells.items():
            tau, gates = floor[name]["tau"], floor[name]["gates"]
            if isinstance(entry, str):
                line = read_cell_line(entry)
                require(line.tau == tolerance_text(tau), broken)
                require(line.gates == yes_or_no(gates), broken)
            else:
                require(entry["tau"] == tau, broken)
        listed = self.counts["E"] + self.counts["P"]
        require(all(floor[name]["gates"] for name in listed), broken)
        margins = {arm: rules.margin(arm) for arm in "EP"}
        counts = {arm: can_count(floor, arm, rules) for arm in "EP"}
        if same_program:
            same = self.margins == margins and self.counts == counts
            require(same, broken)
        else:
            self.failed |= self.failures(counts, margins, self.cells)


def digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def read_folder(folder: Path) -> Past:
    """Use the same bytes for recovery and for each hash."""
    broken = "The earlier start's folder can't be read."
    require(not os.path.lexists(folder / DIFFERS_FILE), DIFFERED_BEFORE)
    files = {
        name: read_bytes(folder / name, broken)
        for name in (START_FILE, CELLS_FILE, VERDICT_FILE, FINISHED_FILE)
        if name in (START_FILE, CELLS_FILE) or os.path.lexists(folder / name)
    }
    start = parse(files[START_FILE], START_FORM, broken)

    def lines(name: str, form: Any) -> list[dict]:
        # A torn last line never made it to the print.
        rows = files.get(name, b"").split(b"\n")[:-1]
        return [parse(row, form, broken) for row in rows]

    hashes = {name: digest(content) for name, content in files.items()}
    given = {
        "name": folder.name,
        "sha256": hashes[START_FILE],
        "folder_files": [{"file": k, "sha256": v} for k, v in hashes.items()],
    }
    past = Past(
        start["commit"],
        start["computer"],
        file_keys(start["files"], fills=False),
        set(start["cells_seen"]),
        given,
        start["rules"]["margins"],
        start["rules"]["can_count"],
        finished=FINISHED_FILE in files,
    )
    for verdict in lines(VERDICT_FILE, VERDICT_FORM):
        arm = verdict["arm"]
        require(arm not in past.judged, broken)
        past.judged[arm] = verdict["met"]
    past.recover(
        start["earlier"],
        lines(CELLS_FILE, SAVED_CELL_FORM),
        broken,
        start["rules"]["fewest_shown"],
        (start["amendment"] or {}).get("cells_may_change", []),
    )
    for arm in past.judged:
        require(set(past.counts[arm]) <= past.own.keys(), broken)
    return past


def read_print(path: Path) -> Past:
    """Read what an earlier start printed, its header included."""
    broken = "The printed file isn't a whole print of this program."
    once, margins, judged = {}, {}, {}
    files, failed = set(), set()
    own, earlier = [], []
    data = read_bytes(path, broken)
    text = data.decode("utf-8", "replace").removesuffix("\n")
    first, *lines = text.split("\n")
    given = FIRST_LINE.fullmatch(first)
    require(given and (given[1] is None or plain_name(given[1])), broken)
    # It may stop before it prints a failure that its folder holds.
    require(
        not given[3],
        "That start only printed. Give its folder, or the one before it.",
    )

    for line in lines:
        word, _, rest = line.partition(" ")
        if word in ("commit", "computer", "seen:", "earlier:"):
            require(word not in once, broken)
            once[word] = rest
        elif found := RULE_LINE.fullmatch(line):
            require(found[1] not in once, broken)
            margins[found[1]], once[found[1]] = float(found[2]), found[3]
        elif found := FILE_LINE.fullmatch(line):
            files.add(found.groups())
        elif word == "earlier":
            earlier.append(rest)
        elif word == "cell":
            own.append(line)
        elif found := ARM_LINE.fullmatch(line):
            require(found[1] not in judged, broken)
            judged[found[1]] = found[2] == "met"
        elif line == "check: failed":
            failed.add("check")
        elif word == "differs:":
            raise Refusal(DIFFERED_BEFORE)
        else:
            require(line == "check: met" or word == "stopped:", broken)
    require(
        once.keys() == {"commit", "computer", "E", "P", "seen:", "earlier:"},
        broken,
    )
    require(is_commit(once["commit"]) and is_hash(once["computer"]), broken)
    require(once["earlier:"] == str(len(earlier)), broken)
    counts = {
        k: [] if once[k] == "none" else once[k].split(" ")
        for k in ("seen:", "E", "P")
    }
    seen = set(counts.pop("seen:"))
    require(all(is_cell(n) for n in seen), broken)
    require(all(n in CELLS[a] for a in counts for n in counts[a]), broken)
    past = Past(
        once["commit"],
        once["computer"],
        files,
        seen,
        {"name": path.name, "sha256": digest(data), "folder_files": []},
        margins,
        counts,
        judged,
        failed=failed,
    )
    past.recover(earlier, own, broken)
    return past


def has_its_pairs(cell: str, values: list) -> bool:
    return [len(pair) for pair in values] == [2] * PAIRS[cell[0]]


def file_keys(
    files: list[dict], fills: bool = True
) -> set[tuple[str, str, str]]:
    return {
        (f["source"], f["path"], f["sha256"])
        for f in files
        if fills or f["source"] != "fill"
    }


def is_same(entry: Any, saved: dict[str, Any], text: str) -> bool:
    """Compare like records. Two undefined values agree."""
    if isinstance(entry, str):
        return entry == text
    return (
        entry["people"] == saved["people"]
        and entry["values"] == saved["values"]
    )


# Which starts are allowed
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
    computer: str,
    files: list[dict],
    floor: dict[str, dict],
    rules: Rules,
) -> tuple[dict, list[str], dict, Past | None]:
    """Return the comparisons, names seen, sources and any print to finish."""
    if options.first_start or options.cells_lost:
        check_amendment(
            amendment, "cells lost" if options.cells_lost else None
        )
        return {}, [], {"name": None, "sha256": None, "folder_files": []}, None
    source = options.earlier or options.printed
    require(plain_name(source.name), "The name must print as one word.")
    past = read_folder(source) if options.earlier else read_print(source)
    moved = computer != past.computer
    # On another computer the refit has run again, so its record differs.
    changed = file_keys(files, fills=False) ^ past.files
    require(
        all(moved and f[:2] == ("record", REFIT_NAME) for f in changed),
        "The files aren't the ones the earlier start read.",
    )
    past.compare(floor, rules, options.commit == past.commit)
    unchanged = not moved and options.commit == past.commit
    replay = (
        unchanged
        and options.earlier
        and not past.finished
        and len(past.own) == len(ALL_CELLS)
    )
    require(replay or not past.failed, FAILED_BEFORE)
    require(
        not unchanged or not past.finished,
        "The check was met on this computer, so there is nothing left to run.",
    )
    seen = [cell for cell in ALL_CELLS if cell in past.seen]
    if moved:
        check_amendment(amendment, "another computer", seen)
        return {}, seen, past.given, None
    if unchanged or not seen:
        check_amendment(amendment, None)
        return past.cells, seen, past.given, past if replay else None
    check_amendment(amendment, "program changed", seen)
    allowed = amendment["cells_may_change"]
    kept = {n: c for n, c in past.cells.items() if n not in allowed}
    return kept, seen, past.given, None


# Checks of the place it runs in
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


def check_modules(software: dict[str, str]) -> None:
    """Check the packages that Python loads, and not their records alone."""
    own_folders = {
        Path(sysconfig.get_path(kind)).resolve()
        for kind in ("purelib", "platlib")
    }
    for name, module_name in MODULES.items():
        sound = False
        with contextlib.suppress(Exception):
            module = import_module(module_name)
            above = Path(module.__file__).resolve().parents
            sound = module.__version__ == software[name]
            sound = sound and not own_folders.isdisjoint(above)
        require(sound, "Python loads another copy of one of the packages.")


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
    return digest((COMPUTER_SALT + hardware).encode())


def check_output_folder(options: argparse.Namespace) -> None:
    """Check that the output folder is new, outside git and apart."""
    out_dir = options.out_dir
    require(plain_name(out_dir.name), "The name must print as one word.")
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


# The run
def ask(call: Callable, *arguments: Any) -> Any:
    """Call the scorer, and keep its own error's text out of everything."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error")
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

    opened, checked = ask(keys), file_keys(files)
    require(
        opened <= checked,
        "The scorer opened a file that the program hasn't checked.",
    )
    require(
        all(f in opened for f in checked if f[0] == "fill"),
        "The scorer hasn't opened both fills the refit names.",
    )


def plain(value: Any) -> float | None:
    """A value as JSON holds it. One that isn't finite is undefined."""
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, numbers.Real):
        raise TypeError
    return float(value) if math.isfinite(value) else None


def plain_cell(scorer: Scorer, name: str) -> tuple[str, int, list]:
    """The scorer's cell, with plain numbers."""
    scored = scorer.cell(name)
    people = scored.people
    if isinstance(people, bool) or not isinstance(people, numbers.Integral):
        raise TypeError
    if people < 0:
        raise ValueError
    values = [[plain(value) for value in pair] for pair in scored.values]
    return str(scored.cell), int(people), values


def verdict_entry(verdict: ArmVerdict) -> dict[str, Any]:
    """A verdict's line in its file."""
    line = verdict._asdict()
    line["largest_miss_in_margins"] = plain(line.pop("largest"))
    return line


def sync_folder(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def append(path: Path, value: Any) -> None:
    """Add one JSON line to a file and wait until the disk has it."""
    line = json.dumps(value, allow_nan=False) + "\n"
    new = not path.exists()
    with path.open("ab") as file:
        file.write(line.encode("utf-8"))
        file.flush()
        os.fsync(file.fileno())
    if new:
        sync_folder(path.parent)


def run(
    options: argparse.Namespace,
    make_scorer: Callable[[argparse.Namespace], Scorer],
    rules: Rules,
    printer: Printer,
) -> int:
    """Make every check, score the strawman and return the exit code."""
    say = printer.say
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
    check_modules(software)
    computer = computer_id()
    check_output_folder(options)

    floor_record, floor_bytes = read_page(
        options.floor_record,
        FLOOR_FORM,
        "The floor build's record can't be read or has another form.",
    )
    floor = floor_cells(floor_record, rules)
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
        entry = {
            "path": name,
            "bytes": len(content),
            "sha256": digest(content),
        }
        files.append({**entry, "source": "record"})
    amendment = amendment_hash = None
    if options.amendment is not None:
        amendment, data = read_page(
            options.amendment,
            AMENDMENT_FORM,
            "The amendment can't be read or has another form.",
        )
        amendment_hash = digest(data)
    earlier, seen, given, replay = check_start(
        options, amendment, computer, files, floor, rules
    )
    given["amendment_sha256"] = amendment_hash
    given["prints_only"] = bool(replay)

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

    out = options.out_dir
    out.mkdir()
    sync_folder(out.parent)
    if not replay:
        scorer = ask(make_scorer, options)
        check_opened(scorer, files)
    counts = {arm: can_count(floor, arm, rules) for arm in "EP"}
    verdicts = {}
    if replay:
        for arm in "EP":
            verdicts[arm] = judge_arm(
                arm, replay.own, floor, rules, replay.failed
            )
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
        "given": given,
        "amendment": amendment,
        "earlier": list(earlier.values()),
        "cells_seen": seen,
    }
    # The cells file comes first: a folder without one has lost it. A start
    # that only prints saves all it was given before its start file, so its
    # own folder is enough for the next start, wherever it stops.
    (out / CELLS_FILE).touch()
    sync_folder(out)
    if replay:
        for name in ALL_CELLS:
            append(out / CELLS_FILE, replay.own[name])
        for verdict in verdicts.values():
            append(out / VERDICT_FILE, verdict_entry(verdict))
    append(out / START_FILE, start)

    source = f"{given['name']} {given['sha256']}" if given["name"] else "none"
    if replay:
        source += ", prints only"
    say(f"given: {source}")
    say(f"commit {options.commit}")
    say(f"computer {computer}")
    for entry in files:
        if entry["source"] != "fill":
            say(f"file {entry['source']} {entry['path']} {entry['sha256']}")
    for arm in "EP":
        named = names_text(counts[arm])
        say(f"rule {arm}: margin {rules.margin(arm)!r}; can count {named}")
    say(f"seen: {names_text(seen)}")

    def show(name: str, entry: dict | str) -> str:
        if isinstance(entry, str):
            return entry
        arm = name[0]
        result = measure(entry, entry["tau"], rules.margin(arm))
        if "mean_gap" not in entry:
            entry["mean_gap"] = plain(result[0])
        gates, counts_here = floor[name]["gates"], name in counts[arm]
        return cell_text(entry, gates, counts_here, rules.fewest_shown, result)

    for name, entry in earlier.items():
        say(f"earlier {show(name, entry)}")
    say(f"earlier: {len(earlier)}")

    saved = {}
    for name in ALL_CELLS:
        arm = name[0]
        if replay:
            cell = replay.own[name]
        else:
            found, people, values = ask(plain_cell, scorer, name)
            require(
                found == name and has_its_pairs(name, values),
                "The scorer's cells aren't the record's cells in its order.",
            )
            check_opened(scorer, files)
            cell = {
                "cell": name,
                "tau": floor[name]["tau"],
                "gap": floor[name]["gap"],
                "people": people,
                "values": values,
            }
        saved[name] = cell
        text = show(name, cell)
        same = name not in earlier or is_same(earlier[name], cell, text)
        if not same:
            append(out / DIFFERS_FILE, {"cell": name})
        if not replay:
            append(out / CELLS_FILE, cell)
        if not same:
            say(f"differs: {name}", last=True)
            return 3
        say(text)
        if name == (counts[arm] or CELLS[arm])[-1]:
            if arm not in verdicts:
                verdicts[arm] = judge_arm(arm, saved, floor, rules)
                append(out / VERDICT_FILE, verdict_entry(verdicts[arm]))
            say(verdict_text(verdicts[arm], rules))
    met = all(verdict.met for verdict in verdicts.values())
    say(f"check: {'met' if met else 'failed'}", last=True)
    append(out / FINISHED_FILE, {"finished": True})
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
        output, errors = hide_outputs()
    except OSError:
        return NO_OUTPUTS
    printer = Printer(output)
    try:
        options = read_command(arguments)
        require(
            make_scorer is not None,
            "The strawman's scorer isn't built yet, so the check can't run.",
        )
        return run(options, make_scorer, RULES, printer)
    except Refusal as refusal:
        sentence = str(refusal)
    except KeyboardInterrupt:
        sentence = "An interrupt stopped the program."
    except BaseException:
        sentence = "An error stopped the program."
    if printer.over:
        return NOT_PRINTED
    with contextlib.suppress(BaseException):
        write_lines(errors, [f"stopped: {sentence}"])
    return 1


if __name__ == "__main__":
    sys.exit(main())
