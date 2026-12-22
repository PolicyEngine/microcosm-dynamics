"""Interrupt the donor-file script at each of its lines, in a child process.

A child counts the lines of the script as Python reaches them. At the line it
was told, it sends itself a real SIGINT, which Python turns into an interrupt
right there, before the line runs. It can send a second and a third one a given
number of lines later. The parent compares the exit code, the printed text and
the output folder with the specification:

- before the script begins to give the files their final names, the run removes
  what it made, names what it couldn't remove, prints one fixed sentence with
  the right ending on both streams, and exits non-zero;
- after that, every file stays as it is, and the run says that the files had
  begun to get their final names;
- once the record has its name, the run may also ignore the interrupt and end
  well.

The right ending is that rows had been read from the moment the script comes to
ask a file for its first line after the header.

An interrupt before the run has begun, in ``main``, in the first lines of
``run`` or as ``one_interrupt`` begins, ends in a traceback. So does a lack of
memory at ``return 0``. These differences are known and accepted. ``KNOWN``
lists their places. The exit code is 0 if every difference is at one of them
and the controls are caught, and 1 if not.

Python itself looks for a signal at calls and loops, not at each line. So a
place given here can be one line early or late.

The parts: ``one`` interrupts once, at the first and last time each line runs
and at every line from the first write to the end. ``two`` interrupts, or has
the memory run out, and then interrupts at every later line. ``three`` draws
the places of two more interrupts. ``memory`` has the memory run out once.
"""

from __future__ import annotations

import argparse
import collections
import json
import os
import random
import signal
import sys
import types
from concurrent.futures import ThreadPoolExecutor

import fails_common as common

#: Lines of the script, by function, at which a first failure comes.
STARTS = {
    "while a file is checked": ("check_pinned_file", "digest.update(block)"),
    "in the people's rows": ("read_people", "if not enters(person):"),
    "in the earnings rows": ("read_earnings", "years.append(year)"),
    "before a file is synced": ("write_partial", "os.fsync("),
    "between two renames": ("publish", "os.replace("),
    "once the record has its name": ("publish", "return ["),
    "as the result is printed": ("run", "sys.stdout.flush()"),
}
#: Which time that line is reached, where it isn't the first. The first sync
#: is that of the small file that tries the folder.
TIMES = {"between two renames": 2, "before a file is synced": 4}

#: The places of the known differences, by kind of failure and by function.
#: Each is the text of a line. A text that stands here twice is known for the
#: first two times that the function comes to a line with that text, be it one
#: line or two. A later time isn't known. Only a traceback is known there: any
#: other fault at these places counts as another difference.
KNOWN = {
    "interrupt": {
        "main": [
            "parser = Parser(",
            'description="Write the donor file of the H1 gate.", '
            "allow_abbrev=False",
            "parser = Parser(",
            'parser.add_argument("--epuf-dir", type=Path, required=True)',
            'parser.add_argument("--out-dir", type=Path, required=True)',
            "try:",
            "options = parser.parse_args(arguments)",
            "return run(options.epuf_dir, options.out_dir)",
        ],
        "run": [
            "progress = Progress()",
            "with one_interrupt(progress):",
            "try:",
            "try:",
        ],
        "one_interrupt": [
            "def handler(*_: object) -> None:",
            "try:",
            "if signal.getsignal(signal.SIGINT) is "
            "signal.default_int_handler:",
            "with contextlib.suppress(ValueError):",
            "signal.signal(signal.SIGINT, handler)",
            "with contextlib.suppress(ValueError):",
            "yield",
        ],
    },
    "memory": {"run": ["return 0"]},
}


# --------------------------------------------------------------------------
# The child
# --------------------------------------------------------------------------
def code_objects(module) -> list[types.CodeType]:
    """The code of every function of the script, nested ones included."""
    found = []
    waiting = []
    for value in vars(module).values():
        value = getattr(value, "__wrapped__", value)
        members = vars(value).values() if isinstance(value, type) else [value]
        waiting += [
            member.__code__
            for member in members
            if isinstance(member, types.FunctionType)
        ]
    while waiting:
        code = waiting.pop()
        if code.co_filename != str(common.SCRIPT) or code in found:
            continue
        found.append(code)
        waiting += [
            part for part in code.co_consts if isinstance(part, types.CodeType)
        ]
    return found


def lines_with(source: list[str], text: str) -> list[int]:
    """The numbers of the lines that hold this text and no more."""
    return [
        spot for spot, line in enumerate(source, 1) if line.strip() == text
    ]


def child(plan: dict) -> None:
    donor, arguments = common.start_child(plan)
    if plan.get("fault") == "no removal":
        donor.remove_output = lambda out_dir: ""
    elif plan.get("fault") == "wrong ending":
        donor.ROWS_READ = donor.NO_ROW_READ
    elif plan.get("fault") == "names forgotten":
        donor.Progress.names_begun = property(
            lambda self: False, lambda self, value: None
        )
    source = common.SCRIPT.read_text(encoding="utf-8").splitlines()
    # The script asks for a file's lines here, and names the files after this.
    (ask_line,) = lines_with(source, "for line in lines:")
    (name_line,) = lines_with(source, "progress.names_begun = True")
    state = {"count": 0, "row": False, "opened": False, "renames": None}
    replace = os.replace

    def counted_replace(old, new) -> None:
        replace(old, new)
        if os.path.basename(new) in common.NAMES:
            state["renames"] = (state["renames"] or 0) + 1

    os.replace = counted_replace
    log: list[tuple[str, int]] = []
    kinds = list(plan["kinds"])
    targets = list(plan["targets"])
    next_target = [targets.pop(0)] if targets else [None]

    def watch(event: str, details: tuple) -> None:
        if event == "open" and str(details[0]).startswith(plan["inputs"]):
            state["opened"] = True

    def on_line(code: types.CodeType, line: int) -> None:
        state["count"] += 1
        if line == ask_line:
            state["row"] = True
        if code.co_name == "publish" and line > name_line:
            state["renames"] = state["renames"] or 0
        if plan["log"]:
            log.append((code.co_name, line))
        if state["count"] != next_target[0]:
            return
        # The next target counts from here.
        later = targets.pop(0) if targets else None
        next_target[0] = later and state["count"] + later
        kind = kinds.pop(0)
        done = os.path.lexists(os.path.join(plan["out_dir"], common.RECORD))
        late = done and kind == "interrupt"
        common.note(plan, at=[code.co_name, line], late=late, **state)
        if kind == "memory":
            raise MemoryError
        os.kill(os.getpid(), signal.SIGINT)

    sys.addaudithook(watch)
    monitoring = sys.monitoring
    monitoring.use_tool_id(3, "line counter")
    monitoring.register_callback(3, monitoring.events.LINE, on_line)
    for code in code_objects(donor):
        monitoring.set_local_events(3, code, monitoring.events.LINE)
    try:
        code = donor.main(arguments)
    finally:
        for each in code_objects(donor):
            monitoring.set_local_events(3, each, 0)
        common.note(plan, total=state["count"], log=log)
    sys.exit(code)


# --------------------------------------------------------------------------
# The parent
# --------------------------------------------------------------------------
class Runs:
    """Runs children, a few at a time, and gathers what they do."""

    def __init__(self, bench: common.Bench, workers: int) -> None:
        self.bench = bench
        self.pool = ThreadPoolExecutor(workers)
        self.source = common.SCRIPT.read_text(encoding="utf-8").splitlines()
        #: The lines that an undisturbed run reaches, each with its function.
        self.log: list[list] = []
        #: The differences at known places and at others, over all parts.
        self.known = self.others = 0

    def one(self, targets, kinds, fault: str = "", log: bool = False):
        plan = self.bench.plan(
            targets=targets, kinds=kinds, fault=fault, log=log
        )
        return common.run_child(__file__, plan)

    def many(self, cases: list[tuple[list[int], list[str]]], fault: str = ""):
        plans = [
            self.bench.plan(targets=t, kinds=k, fault=fault, log=False)
            for t, k in cases
        ]
        return self.pool.map(
            lambda plan: common.run_child(__file__, plan), plans
        )

    def where(self, outcome: common.Outcome) -> str:
        """The lines at which the child was stopped."""
        return ", then ".join(
            f"{at['at'][1]} in {at['at'][0]}"
            for at in outcome.notes
            if "at" in at
        )

    def place(self, outcome: common.Outcome) -> tuple[str, str, int]:
        """Where the child was first stopped, without a line number.

        That is the function, the text of the line, and how many times the
        function had come to a line with that text by then.
        """
        stop = outcome.notes[0]
        function, line = stop["at"]
        text = self.source[line - 1].strip()
        time = sum(
            name == function and self.source[number - 1].strip() == text
            for name, number in self.log[: stop["count"]]
        )
        return function, text, time

    def judge(self, outcome: common.Outcome, sentences: set[str]):
        stops = [line for line in outcome.notes if "at" in line]
        return common.judge(
            self.bench,
            outcome,
            sentences,
            # Whether a file was open is settled at the last stop.
            opened=any(stop["opened"] for stop in stops),
            row=any(stop["row"] for stop in stops),
            renames=stops[-1]["renames"],
            late=all(stop["late"] for stop in stops),
        )


def known_places(kind: str) -> set[tuple[str, str, int]]:
    """The known places for one kind of failure, as :meth:`Runs.place` says."""
    return {
        (function, text, time)
        for function, texts in KNOWN[kind].items()
        for text, times in collections.Counter(texts).items()
        for time in range(1, times + 1)
    }


def report_part(
    title: str,
    runs: Runs,
    outcomes,
    sentences: set[str],
    known: set[tuple[str, str, int]] = frozenset(),
) -> int:
    """Print each kind of ending with its places, then the differences.

    ``known`` holds places at which one failure alone may differ. Returns how
    many runs differ at any other place.
    """
    print(f"\n=== {title}")
    shapes = collections.defaultdict(list)
    report = common.Report()
    seen = set()
    count = unreached = others = 0
    for outcome in outcomes:
        where = runs.where(outcome)
        if not where:
            unreached += 1
            continue
        count += 1
        kinds = runs.judge(outcome, sentences)
        shape = (
            f"exit {outcome.code}; printed: {common.short(outcome.err)}; "
            f"lines on standard output: {len(outcome.out.splitlines())}; "
            f"on disk: {outcome.disk()}"
        )
        shapes[shape, "agrees" if not kinds else ", ".join(kinds)].append(
            where
        )
        if (
            kinds == ["a traceback"]
            and known
            and runs.place(outcome) in known
        ):
            seen.add(runs.place(outcome))
            continue
        others += bool(kinds)
        report.add(kinds, f"stopped at {where}: {shape}")
    print(f"{count} runs were stopped, {unreached} ended before the place.")
    for (shape, verdict), places in sorted(
        shapes.items(), key=lambda item: -len(item[1])
    ):
        print(f"\n  {len(places)} runs [{verdict}]\n    {shape}")
        print(f"    such as: {'; '.join(places[:6])}")
    print(f"\nRuns that differ at a known place: {len(seen)}, not shown below")
    print(f"Runs that differ at another place: {others}")
    for function, text, time in sorted(known - seen):
        print(f"  known, but no longer here: {text!r} in {function}, {time}")
    runs.known += len(seen)
    runs.others += others
    report.print()
    return others


def controls(runs: Runs, log: list[list]) -> int:
    """Three planted faults that the comparison must find."""
    print("\n=== Controls: a fault planted in the script")
    names = [entry[0] for entry in log]
    missed = 0
    for fault, place, kind in (
        (
            "no removal",
            find(runs, log, *STARTS["before a file is synced"], 2),
            "something left and not named",
        ),
        ("wrong ending", names.index("in_order") + 2, "a wrong ending"),
        (
            "names forgotten",
            find(runs, log, *STARTS["between two renames"], 2),
            "not every file stayed as it was",
        ),
    ):
        outcome = runs.one([place], ["interrupt"], fault=fault)
        found = runs.judge(outcome, {common.INTERRUPTED})
        caught = kind in found
        missed += not caught
        print(f"  {fault}: {'caught' if caught else 'MISSED'} ({found})")
    return missed


def find(runs: Runs, log, function: str, text: str, time: int) -> int:
    """The count at which a line of a function is reached for a given time."""
    for spot, (name, line) in enumerate(log):
        if name == function and text in runs.source[line - 1]:
            time -= 1
            if not time:
                return spot + 1
    raise SystemExit(f"The script has no line {text!r} in {function}.")


def single_places(log: list[list]) -> list[int]:
    """The first and last time of each line, and every line of the ending."""
    first, last = {}, {}
    for spot, entry in enumerate(log):
        first.setdefault(tuple(entry), spot + 1)
        last[tuple(entry)] = spot + 1
    start = next(i for i, entry in enumerate(log) if entry[0] == "publish")
    return sorted(
        {*first.values(), *last.values(), *range(start + 1, len(log) + 1)}
    )


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--workers", type=int, default=6)
    parser.add_argument("--draws", type=int, default=300)
    parser.add_argument("--part", default="one,two,three,memory")
    parser.add_argument(
        "--smoke",
        action="store_true",
        help="start one child alone, without git, to see that this runs",
    )
    options = parser.parse_args()
    common.print_versions()
    print(f"seed {options.seed}")
    bench = common.Bench(options.seed, stub_git=options.smoke)
    runs = Runs(bench, options.workers)
    try:
        if options.smoke:
            outcome = runs.one([400, 3], ["interrupt", "interrupt"], log=True)
            print(runs.where(outcome), outcome.code, common.short(outcome.err))
            print(outcome.disk(), len(outcome.notes[-1]["log"]))
            print(runs.judge(outcome, {common.INTERRUPTED}))
            return 0
        whole = runs.one([], [], log=True)
        log = whole.notes[-1]["log"]
        if whole.code or whole.files != bench.reference.files:
            raise SystemExit("A child that nothing stops doesn't succeed.")
        runs.log = log
        print(f"an undisturbed run reaches {len(log)} lines")
        failed = 0
        parts = options.part.split(",")
        if "one" in parts:
            cases = [([place], ["interrupt"]) for place in single_places(log)]
            failed += report_part(
                "One interrupt",
                runs,
                runs.many(cases),
                {common.INTERRUPTED},
                known_places("interrupt"),
            )
        if "memory" in parts:
            start = find(runs, log, *STARTS["before a file is synced"], 2)
            end = find(runs, log, "run", "return 0", 1)
            cases = [([place], ["memory"]) for place in range(start, end + 1)]
            failed += report_part(
                "No memory, once",
                runs,
                runs.many(cases),
                {common.NO_MEMORY},
                known_places("memory"),
            )
        lengths = {}
        for start, (function, text) in STARTS.items():
            for kind, sentence in (
                ("interrupt", common.INTERRUPTED),
                ("memory", common.NO_MEMORY),
            ):
                place = find(runs, log, function, text, TIMES.get(start, 1))
                alone = runs.one([place], [kind])
                length = alone.notes[-1]["total"] - alone.notes[0]["count"]
                lengths[place, kind] = length
                if "two" not in parts:
                    continue
                cases = [
                    ([place, later], [kind, "interrupt"])
                    for later in range(1, length + 1)
                ]
                failed += report_part(
                    f"First {kind} {start}, then an interrupt at each line",
                    runs,
                    runs.many(cases),
                    {sentence, common.INTERRUPTED},
                )
        if "three" in parts:
            rng = random.Random(options.seed)
            cases = []
            for _ in range(options.draws):
                (place, kind), length = rng.choice(sorted(lengths.items()))
                later = [rng.randint(1, length), rng.randint(1, length)]
                cases.append(([place, *later], [kind] + ["interrupt"] * 2))
            failed += report_part(
                "One failure, then two interrupts at drawn places",
                runs,
                runs.many(cases),
                {common.INTERRUPTED, common.NO_MEMORY},
            )
        failed += controls(runs, log)
        print(f"\nin all, runs that differ at a known place: {runs.known}")
        print(f"in all, runs that differ at another place: {runs.others}")
        return int(bool(failed))
    finally:
        runs.pool.shutdown()
        bench.close()


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        child(json.loads(sys.argv[2]))
    sys.exit(main())
