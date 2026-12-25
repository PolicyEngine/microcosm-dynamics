"""Run the bite check of the H1 gate.

A method that is known to forget early earnings, the strawman, has to miss a
correlation over many years by more than a margin, in each of two arms. If it
doesn't, the gate can't tell such a method from a good one, and doesn't lock.

The command line lacks a scorer and refuses to run. With one, a start makes
every check of its inputs and prints them. Then it scores all 150 cells in
memory, also when a verdict is settled. Until it has scored the last one, no
value and no verdict goes to an output or into a file. Then it works out both
verdicts and writes one result file into the output folder, first under
another name. The file's last line says that it's complete. Once the file has
its final name, the program prints the cells, the verdicts and the file's
SHA-256. The print omits folds, counts and fill hashes. It hides gaps for
small cells in arm P.

The same program gives the same bytes on the same files and computer, so the
result file holds no time, no path of its folder and nothing else of the one
start. It holds the small counts too, so it stays on the computer that holds
the donor file. A start reads nothing that an earlier one left. It refuses a
folder with a result file under either name, whole or broken off, and never
changes, moves or deletes one. Nothing here can tell that somebody did. A
comment announces each start, and the people who start the program check the
full list of starts, and what the comments say.

Before anything but the standard library is loaded, the program points outputs
1 and 2 of the process at nothing and keeps a private copy of each for its own
lines. So nothing else gets out: no text of Python, of a log handler, of
compiled code or of a child process. A crash in compiled code leaves only its
exit code. If another descriptor of the process leads to the same file as
output 1 or 2, a log handler's own copy for example, the program stops before
it reads anything. It can't see code that opens such a file by its name later
on, a stream that still holds the number of a private copy, 200 or a little
more, though its own descriptor is closed, or text from before its own first
step. A warning in the scorer is an error. The scorer starts no copy of its
own process, because such a copy could write a line of its own on standard
error. Someone still reads both outputs before publication.

The exit code counts:

0  The check is met.
1  A refusal or an error, before the result file had its final name. A file
   may be there under the first name. One sentence on standard error, as far
   as it could be written, names the step and gives no value and no verdict.
2  The check failed.
4  A line couldn't be written, or something failed after the last line, and
   nothing more was written on either output. The first can happen before it
   scores as well, and then there's no file. Or something else failed once the
   result file had its final name, and one sentence on standard error names
   the step. Then the file is the result.
5  Output 1 or 2 was closed at the start, or couldn't be copied or pointed at
   nothing, or the list of descriptors or one of them couldn't be read. The
   program read, wrote and printed nothing. Or another descriptor led to the
   same file. Then one sentence on standard error gives its number. With this
   code either output may still be visible, so other code can print as Python
   shuts down.

A good run ends with ``check: met`` and code 0, a failed one with ``check:
failed`` and code 2. Any other pair of last line and code isn't a result, with
one exception. Once the result file has its final name, it is the result: only
the print can have stopped, or Python crashed as it shut down.
"""

import argparse
import contextlib
import errno
import fcntl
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
from dataclasses import dataclass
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

RESULT_FILE = "gate-h1-bite-result.json"
#: Its name until it is whole and on the disk.
FIRST_NAME = "gate-h1-bite-result.json.first"
#: How it ends: the line break after its JSON text, and its last line.
COMPLETE = b"\ncomplete\n"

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
    "--epuf-dir, --psid-dir, --psid-list, --pointer, --commit and --out-dir."
)


#: What Python calls each of the five packages.
MODULES = {
    "numpy": "numpy",
    "pandas": "pandas",
    "scipy": "scipy",
    "scikit-learn": "sklearn",
    "quantile-forest": "quantile_forest",
}
#: On a Mac, a plain sync may stop at the disk's own cache. This goes on.
FULL_SYNC = getattr(fcntl, "F_FULLFSYNC", None)
CLOSED = "The program can't look into the output folder or write there."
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


class ScorerError(Exception):
    """An error in the scorer. This holds nothing of the scorer's own."""


@dataclass
class Progress:
    """How far a start has come, for the sentence and code of an error."""

    step: str = "reading the command"
    #: The file's final name, its identity once whole, and if it's renamed.
    final: Path | None = None
    about: os.stat_result | None = None
    renamed: bool = False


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


def is_positive(value: Any) -> bool:
    return is_number(value) and value > 0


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
    "spread_m": (None, is_number),
    "sufficient": bool,
    "tau": (None, SMALL, is_number),
    "limit": (None, SMALL, is_number),
    "gates": bool,
    "reason": str,
    "removed_at": (None, lambda n: is_whole(n) and n > 0),
    "smallest_error": (None, is_number),
}
NAMED_FILE_FORM = {"file": is_name, "sha256": is_hash}
FLOOR_FORM = {
    "schema": "gate_h1_floor_record.v1",
    **BOTH_RECORDS,
    "first_computer": (None, is_hash),
    "files": [FILE_FORM],
    "replicates": NAMED_FILE_FORM,
    "arm_e": {
        "J": is_whole,
        "z": is_number,
        "groups": [{"group": str, "N": is_whole, "m": is_number}],
        "cells": [FLOOR_CELL_FORM],
    },
    "arm_p": {
        "F": is_whole,
        "draws_factor": is_positive,
        "K": is_number,
        "cells": [FLOOR_CELL_FORM],
    },
}
#: What another constant may change in that record: its own fields, each arm's
#: and each cell's. Any other field has to be as ``follow`` leaves it.
DECIDED = {
    "record": {"commit"},
    "arm_e": {"J", "z"},
    "arm_p": {"draws_factor", "K"},
    "cell": {
        "sufficient",
        "tau",
        "limit",
        "gates",
        "reason",
        "removed_at",
        "smallest_error",
    },
}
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
RESULT_FORM = {
    "schema": "gate_h1_bite_result.v1",
    **BOTH_RECORDS,
    "files": [
        (
            {**FILE_FORM, "source": ("epuf", "psid", "record")},
            {"path": is_path, "source": "fill", "sha256": is_hash},
        )
    ],
    "rules": {
        "margins": {"E": is_positive, "P": is_positive},
        "can_count": {"E": [is_cell], "P": [is_cell]},
        "lock": [[str]],
        "fewest_shown": is_whole,
    },
    "cells": [SAVED_CELL_FORM],
    "verdicts": [VERDICT_FORM],
    "met": bool,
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
    tau, limit, spread = cell["tau"], cell["limit"], cell["spread"]
    numeric = is_number(tau) and is_number(limit)
    within = numeric and 0 < tau <= limit
    removed = arm == "P" and sufficient and not gates
    reason = "over its limit" if sufficient else "not sufficient"
    # The spread among as many people as the PSID has donors.
    donors, log = cell["spread_m"], cell["gap"] == "log_ratio"
    return (
        cell["gap"] == gap_kind(cell["cell"])
        and (cell["tau"] is not None) == sufficient
        and (not gates or (within and is_number(cell["true_value"])))
        and (gates or not within or removed)
        and (not removed or not numeric or tau > limit)
        and (cell["removed_at"] is not None) == removed
        and cell["reason"] == ("" if gates else reason)
        and (gates or cell["smallest_error"] is None)
        and not (spread == 0 and sufficient)
        and not (is_number(spread) and spread < 0)
        and (donors is None or (log and donors >= 0))
        and (is_positive(donors) or not (log and sufficient))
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


def undecided(record: dict[str, Any]) -> dict[str, Any]:
    """The floor build's record without what a constant decides."""

    def rest(part: dict[str, Any], kind: str) -> dict[str, Any]:
        return {k: v for k, v in part.items() if k not in DECIDED[kind]}

    left = rest(record, "record")
    for arm in ("arm_e", "arm_p"):
        cells = [rest(cell, "cell") for cell in record[arm]["cells"]]
        left[arm] = {**rest(record[arm], arm), "cells": cells}
    return left


def follow(before: dict[str, Any], record: dict[str, Any]) -> None:
    """Change the first record as a new computer and ``draws_factor`` do."""
    firsts = {r["first_computer"] or r["computer"] for r in (before, record)}
    if before["computer"] != record["computer"] and len(firsts) == 1:
        before |= {n: record[n] for n in ("computer", "first_computer")}
    old, new = before["arm_p"], record["arm_p"]
    change = math.sqrt(new["draws_factor"] / old["draws_factor"])
    for cell, other in zip(old["cells"], new["cells"], strict=False):
        first, now = cell["spread"], other["spread"]
        if is_number(first) and is_number(now):
            close = math.isclose(first * change, now, rel_tol=1e-9)
            cell["spread"] = now if close else None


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


def rules_page(floor: dict[str, dict], rules: Rules) -> dict[str, Any]:
    """The rules as the result file holds them, with the cells that count."""
    require(
        is_positive(rules.margin_e) and is_positive(rules.margin_p),
        "A margin of the rules isn't a number above zero.",
    )
    can_count = {
        arm: [
            cell
            for cell in CELLS[arm]
            if cell.rpartition("/")[2] in rules.long(arm)
            and floor[cell]["gates"]
        ]
        for arm in "EP"
    }
    taus = [(arm, floor[c]["tau"]) for arm in "EP" for c in can_count[arm]]
    require(
        all(is_positive(rules.margin(arm) * tau) for arm, tau in taus),
        "A margin times a tolerance isn't a finite number above zero.",
    )
    return {
        "margins": {arm: rules.margin(arm) for arm in "EP"},
        "can_count": can_count,
        "lock": [list(choice) for choice in rules.lock],
        "fewest_shown": rules.fewest_shown,
    }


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
    try:
        return float(total / len(pairs)), beyond
    except OverflowError:
        return math.inf if total > 0 else -math.inf, beyond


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

    def __bool__(self) -> bool:
        return self.met


def judge_arm(
    arm: str,
    saved: dict[str, dict],
    floor: dict[str, dict],
    page: dict[str, Any],
    failed: Iterable[str] = (),
) -> ArmVerdict:
    """Judge one arm from its saved cells. One that had failed stays failed."""
    met, largest, small, strawman = False, None, False, True
    margin = page["margins"][arm]
    for cell in page["can_count"][arm]:
        tau = floor[cell]["tau"]
        gap, beyond = measure(saved[cell], tau, margin)
        if gap is None:
            pairs = saved[cell]["values"]
            strawman = strawman and any(pair[0] is None for pair in pairs)
            continue
        met = met or bool(beyond)
        size = abs(gap) / (margin * tau)
        if largest is None or size > largest:
            largest = size
            small = is_small(saved[cell], gap, page["fewest_shown"])
    met = met and arm not in failed
    return ArmVerdict(arm, met, largest, small, strawman)


def judge_again(
    content: bytes,
    sha256: str,
    floor_read: bytes,
    floor_now: bytes,
    rules: Rules,
) -> Check:
    """Judge a result file's cells by the rules and the floor record of now.

    The check read the first record. The second may be the same, or one with
    other constants or another computer. An arm that failed in the file stays
    failed. The caller keeps every verdict, because this function keeps none.
    """
    require(
        digest(content) == sha256,
        "The result file doesn't have the SHA-256 that was posted.",
    )
    require(
        content.endswith(COMPLETE),
        "The result file's last line doesn't say that it is complete.",
    )
    sentence = "The result file has another form than the program gives it."
    result = parse(content.removesuffix(COMPLETE), RESULT_FORM, sentence)
    cells, verdicts = result["cells"], result["verdicts"]
    require([cell["cell"] for cell in cells] == ALL_CELLS, sentence)
    require(all(is_whole_cell(cell) for cell in cells), sentence)
    require([verdict["arm"] for verdict in verdicts] == ["E", "P"], sentence)
    failed = {verdict["arm"] for verdict in verdicts if not verdict["met"]}
    require(result["met"] == (not failed), sentence)

    sentence = "The floor build's record has another form."
    before = parse(floor_read, FLOOR_FORM, sentence)
    record = parse(floor_now, FLOOR_FORM, sentence)
    old_cells = before["arm_e"]["cells"] + before["arm_p"]["cells"]
    require(
        ("record", FLOOR_NAME, digest(floor_read))
        in file_keys(result["files"])
        and [(cell["cell"], cell["tau"]) for cell in cells]
        == [(cell["cell"], cell["tau"]) for cell in old_cells],
        "The result file doesn't fit the floor build's record from the time "
        "of the check.",
    )
    follow(before, record)
    require(
        undecided(before) == undecided(record),
        "The floor build's record of now differs in more than a constant "
        "decides.",
    )
    floor = floor_cells(record, rules)
    check_partition(floor, rules)
    page = rules_page(floor, rules)
    saved = {cell["cell"]: cell for cell in cells}
    arms = {arm: judge_arm(arm, saved, floor, page, failed) for arm in "EP"}
    return Check(all(verdict.met for verdict in arms.values()), arms)


# What it prints
def yes_or_no(flag: bool | None) -> str:
    return "undefined" if flag is None else "yes" if flag else "no"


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
        f"tolerance {'none' if saved['tau'] is None else saved['tau']}; "
        f"gates {yes_or_no(gates)}; beyond the margin {beyond}; "
        f"can count {yes_or_no(counts)}"
    )


def verdict_text(verdict: ArmVerdict, fewest: int) -> str:
    if verdict.met:
        return f"arm {verdict.arm}: met"
    if verdict.largest is None:
        whose = "strawman's" if verdict.strawman else "true or strawman's"
        why = f"the {whose} value is undefined in every cell that counts"
    elif verdict.small:
        why = f"largest gap over margin fewer than {fewest}"
    else:
        why = f"largest gap over margin {verdict.largest!r}"
    return f"arm {verdict.arm}: failed; {why}"


class SharedOutput(OSError):
    """Another descriptor leads to an output. This holds its number."""


def file_of(descriptor: int) -> tuple[int, int]:
    """The device and number of the file, the same however it was opened."""
    about = os.fstat(descriptor)
    return about.st_dev, about.st_ino


def hide_outputs() -> tuple[int, int]:
    """Point outputs 1 and 2 at nothing, and return a private copy of each."""
    # Python has no stream for an output that was closed when it started. A
    # file opened since then may have taken its number.
    if sys.__stdout__ is None or sys.__stderr__ is None:
        raise OSError
    outputs = file_of(1), file_of(2)
    for descriptor in map(int, os.listdir("/dev/fd")):
        try:
            shared = (
                descriptor not in (1, 2) and file_of(descriptor) in outputs
            )
        except OSError as error:
            if error.errno != errno.EBADF:
                raise
            # The list itself was read through this one, which is closed now.
            continue
        if shared:
            raise SharedOutput(descriptor)
    # A program that this process starts doesn't get the copies. A low number
    # may belong to an old stream whose descriptor was closed behind its back,
    # and that stream would then write into the copy.
    copies = (
        fcntl.fcntl(1, fcntl.F_DUPFD_CLOEXEC, 200),
        fcntl.fcntl(2, fcntl.F_DUPFD_CLOEXEC, 200),
    )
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


def digest(content: bytes) -> str:
    return hashlib.sha256(content).hexdigest()


def has_its_pairs(cell: str, values: list) -> bool:
    return [len(pair) for pair in values] == [2] * PAIRS[cell[0]]


def is_whole_cell(cell: dict[str, Any]) -> bool:
    name = cell["cell"]
    return has_its_pairs(name, cell["values"]) and cell["gap"] == gap_kind(
        name
    )


def file_keys(files: list[dict]) -> set[tuple[str, str, str]]:
    return {(f["source"], f["path"], f["sha256"]) for f in files}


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


def is_there(path: Path) -> bool:
    """Whether anything has this name. Refuse if that can't be told."""
    try:
        os.lstat(path)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        raise Refusal(CLOSED) from None
    return True


def check_names(out_dir: Path) -> None:
    """Refuse a folder that holds a result file under either name."""
    require(
        not is_there(out_dir / RESULT_FILE),
        "The output folder already holds a result file.",
    )
    require(
        not is_there(out_dir / FIRST_NAME),
        "The output folder holds a result file under its first name, so "
        "someone has to move it away and keep it.",
    )


def check_output_folder(out_dir: Path) -> None:
    """Check that the output folder is outside git and holds no result."""
    check_names(out_dir)
    require(
        out_dir.is_dir() or not os.path.lexists(out_dir),
        "The output folder isn't a folder.",
    )
    may = os.R_OK | os.W_OK
    require(not out_dir.is_dir() or os.access(out_dir, may), CLOSED)
    require(
        out_dir.parent.is_dir(),
        "The folder that would hold the output doesn't exist.",
    )
    folder = out_dir.resolve()
    require(
        not any(
            os.path.lexists(above / ".git")
            for above in (folder, *folder.parents)
        ),
        "The output folder lies inside a git work tree.",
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
    raise ScorerError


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
    """A verdict as the result file holds it."""
    line = verdict._asdict()
    line["largest_miss_in_margins"] = plain(line.pop("largest"))
    return line


def sync_folder(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def to_disk(descriptor: int) -> None:
    """Put what a file holds on the disk itself."""
    os.fsync(descriptor)
    if FULL_SYNC is not None:
        fcntl.fcntl(descriptor, FULL_SYNC)


def write_result(out: Path, content: bytes, progress: Progress) -> None:
    """Write the result file whole under its first name, then rename it."""
    progress.step = "writing the result file"
    check_names(out)
    first, progress.final = out / FIRST_NAME, out / RESULT_FILE
    with first.open("xb") as file:
        # From here on, no other start can give a file the final name.
        require(
            not is_there(progress.final),
            "Another result file has the final name by now, so someone has to "
            "move away the empty one under the first name.",
        )
        file.write(content)
        file.flush()
        to_disk(file.fileno())
        progress.about = os.fstat(file.fileno())
    progress.step = "renaming the result file"
    os.rename(first, progress.final)
    progress.renamed = True
    sync_folder(out)


def run(
    options: argparse.Namespace,
    make_scorer: Callable[[argparse.Namespace], Scorer],
    rules: Rules,
    printer: Printer,
    progress: Progress,
) -> int:
    """Make every check, score the strawman and return the exit code."""
    say = printer.say
    progress.step = "checking its inputs"
    out = options.out_dir.absolute()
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
    check_output_folder(out)

    floor_record, floor_bytes = read_page(
        options.floor_record,
        FLOOR_FORM,
        "The floor build's record can't be read or has another form.",
    )
    floor = floor_cells(floor_record, rules)
    kept = floor_record["replicates"]
    wrong = "The replicates' file isn't the one the floor build names."
    replicates = read_bytes(options.floor_record.parent / kept["file"], wrong)
    require(digest(replicates) == kept["sha256"], wrong)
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
        (kept["file"], replicates),
    ):
        entry = {
            "path": name,
            "bytes": len(content),
            "sha256": digest(content),
        }
        files.append({**entry, "source": "record"})
    page = rules_page(floor, rules)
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

    if not out.is_dir():
        progress.step = "making the output folder"
        out.mkdir()
        sync_folder(out.parent)
    progress.step = "opening the scorer's files"
    scorer = ask(make_scorer, options)
    check_opened(scorer, files)

    progress.step = "printing its inputs"
    counts = page["can_count"]
    say(f"announcement {options.pointer}")
    say(f"commit {options.commit}")
    say(f"computer {computer}")
    for entry in files:
        if entry["source"] != "fill":
            say(f"file {entry['source']} {entry['path']} {entry['sha256']}")
    for arm in "EP":
        margin, names = page["margins"][arm], " ".join(counts[arm]) or "none"
        say(f"rule {arm}: margin {margin!r}; can count {names}")

    saved = {}
    for name in ALL_CELLS:
        progress.step = f"scoring {name}"
        found, people, values = ask(plain_cell, scorer, name)
        require(
            found == name and has_its_pairs(name, values),
            "The scorer's cells aren't the record's cells in its order: "
            f"{name}.",
        )
        check_opened(scorer, files)
        saved[name] = {
            "cell": name,
            "tau": floor[name]["tau"],
            "gap": floor[name]["gap"],
            "people": people,
            "values": values,
        }

    progress.step = "working out the verdicts"
    results = {}
    for name, cell in saved.items():
        margin = page["margins"][name[0]]
        results[name] = measure(cell, cell["tau"], margin)
        cell["mean_gap"] = plain(results[name][0])
    verdicts = {arm: judge_arm(arm, saved, floor, page) for arm in "EP"}
    met = all(verdict.met for verdict in verdicts.values())
    result = {
        "schema": "gate_h1_bite_result.v1",
        "commit": options.commit,
        "computer": computer,
        "software": software,
        "files": files,
        "rules": page,
        "cells": list(saved.values()),
        "verdicts": [verdict_entry(verdicts[arm]) for arm in "EP"],
        "met": met,
    }
    text = json.dumps(result, allow_nan=False, sort_keys=True)
    content = text.encode() + COMPLETE
    write_result(out, content, progress)

    progress.step = "printing the result"
    for name, cell in saved.items():
        arm = name[0]
        gates, can_count = floor[name]["gates"], name in counts[arm]
        fewest = page["fewest_shown"]
        say(cell_text(cell, gates, can_count, fewest, results[name]))
        if name == (counts[arm] or CELLS[arm])[-1]:
            say(verdict_text(verdicts[arm], fewest))
    say(f"result {RESULT_FILE} {digest(content)}")
    say(f"check: {'met' if met else 'failed'}", last=True)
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
    return parser.parse_args(arguments)


def main(
    arguments: list[str] | None = None,
    make_scorer: Callable[[argparse.Namespace], Scorer] | None = None,
) -> int:
    """Run the command line, which has no scorer to pass yet."""
    try:
        output, errors = hide_outputs()
    except SharedOutput as shared:
        with contextlib.suppress(BaseException):
            sentence = f"Descriptor {shared} leads to an output as well."
            write_lines(2, [f"stopped: {sentence}"])
        return NO_OUTPUTS
    except OSError:
        return NO_OUTPUTS
    printer, progress = Printer(output), Progress()
    try:
        options = read_command(arguments)
        require(
            make_scorer is not None,
            "The strawman's scorer isn't built yet, so the check can't run.",
        )
        return run(options, make_scorer, RULES, printer, progress)
    except Refusal as refusal:
        sentence = str(refusal)
    except BaseException as error:
        what = "An error"
        if isinstance(error, ScorerError):
            what = "An error in the scorer"
        elif isinstance(error, KeyboardInterrupt):
            what = "An interrupt"
        sentence = f"{what} stopped the program while {progress.step}."
    if printer.over:
        return NOT_PRINTED
    with contextlib.suppress(BaseException):
        write_lines(errors, [f"stopped: {sentence}"])
    if progress.about and not progress.renamed:
        # An interrupt may have come just after the rename.
        with contextlib.suppress(OSError):
            now = os.lstat(progress.final)
            progress.renamed = os.path.samestat(now, progress.about)
    return NOT_PRINTED if progress.renamed else 1


if __name__ == "__main__":
    sys.exit(main())
