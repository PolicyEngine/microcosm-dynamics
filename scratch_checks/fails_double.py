"""Interrupt the donor-file script twice, as an impatient person would.

A child reads large invented files. Once it is among the earnings rows, the
parent sends it a real SIGINT and, after a drawn pause, a second one. The
specification says that a run that fails before the record has its name removes
what it made and prints one fixed sentence, on standard error and on standard
output. The parent counts how often that holds, by the length of the pause.

Python frees the objects of a failed run, millions of ids among them, before
the script's clean-up starts. The pauses are drawn to fall before, during and
after that.
"""

from __future__ import annotations

import argparse
import collections
import hashlib
import json
import os
import random
import select
import signal
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import fails_common as common
from fails_common import ANNUAL, DEMOGRAPHIC, HEADERS, INTERRUPTED, ROWS_READ

#: The pauses, in milliseconds: from, to, and the share of the draws.
BANDS = ((0, 5, 2), (5, 25, 2), (25, 100, 3), (100, 400, 3), (400, 1000, 1))
#: The earnings row after which the child says that it is ready.
READY_AFTER = 1_000


def child(plan: dict) -> None:
    donor, arguments = common.start_child(plan)
    read = donor.read_earnings

    def marked(rows):
        for spot, row in enumerate(rows):
            if spot == READY_AFTER:
                os.write(plan["ready"], b"x")
            yield row

    donor.read_earnings = lambda rows, *people: read(marked(rows), *people)
    if plan.get("fault") == "no removal":
        donor.remove_output = lambda out_dir: ""
    sys.exit(donor.main(arguments))


def write_large(bench: common.Bench, people: int) -> dict:
    """Two files of so many people, with one earnings row for each."""
    folder = bench.top / "large"
    folder.mkdir()
    sha256 = {}
    lines = {
        DEMOGRAPHIC: (f"{who},1950,1,39,8,4\n" for who in range(people)),
        ANNUAL: (f"{who},1970,5000,4\n" for who in range(people)),
    }
    for name, body in lines.items():
        digest = hashlib.sha256()
        with open(folder / name, "wb") as handle:
            for line in (HEADERS[name] + "\n", *body):
                handle.write(line.encode())
                digest.update(line.encode())
        sha256[name] = digest.hexdigest()
    rows = {name: people for name in lines}
    return {"inputs": str(folder), "sha256": sha256, "rows": rows}


def trial(plan: dict, first: float, pause: float | None) -> common.Outcome:
    """Send one interrupt, or two so many seconds apart."""
    reader, writer = os.pipe()
    command = [sys.executable, "-B", __file__, "--child"]
    process = subprocess.Popen(
        [*command, json.dumps(plan | {"ready": writer})],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        pass_fds=(writer,),
        cwd=common.ROOT,
    )
    os.close(writer)
    try:
        ready, _, _ = select.select([reader], [], [], 300)
        if not ready or not os.read(reader, 1):
            process.kill()
            out, err = process.communicate()
            raise SystemExit(f"A child never got to the rows: {err!r}")
        time.sleep(first)
        process.send_signal(signal.SIGINT)
        if pause is not None:
            time.sleep(pause)
            # A child that has already ended gets nothing.
            process.send_signal(signal.SIGINT)
        out, err = process.communicate(timeout=300)
    finally:
        os.close(reader)
    return common.finish(plan, process.returncode, out, err)


def faults(outcome: common.Outcome) -> list[str]:
    found = []
    said = f"{INTERRUPTED} {ROWS_READ}\n"
    if outcome.err != said:
        traceback = "Traceback" in outcome.err
        found.append("a traceback" if traceback else "another sentence")
    if outcome.out != said:
        found.append("something else on standard output")
    if outcome.files is not None:
        found.append("the output folder is left")
    if outcome.code != 1:
        # Interrupts are ignored until the process has gone.
        found.append(f"exit code {outcome.code}")
    return found


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=3)
    parser.add_argument("--people", type=int, default=1_500_000)
    parser.add_argument("--trials", type=int, default=165)
    parser.add_argument("--workers", type=int, default=3)
    parser.add_argument(
        "--smoke",
        action="store_true",
        help="start one child alone, without git, to see that this runs",
    )
    options = parser.parse_args()
    common.print_versions()
    bench = common.Bench(options.seed, stub_git=options.smoke)
    try:
        people = 20_000 if options.smoke else options.people
        large = write_large(bench, people)
        print(f"seed {options.seed}, {people} people and as many rows")
        if options.smoke:
            outcome = trial(bench.plan(**large), 0.0, 0.002)
            print(outcome.code, common.short(outcome.err), outcome.disk())
            return 0
        rng = random.Random(options.seed)
        bands = rng.choices(
            BANDS, [share for *_, share in BANDS], k=options.trials
        )
        cases = [
            (
                bench.plan(**large),
                rng.uniform(0, 0.5),
                rng.uniform(low, high) / 1000,
            )
            for low, high, _ in bands
        ]
        with ThreadPoolExecutor(options.workers) as pool:
            alone = list(
                pool.map(
                    lambda plan: trial(plan, 0.1, None),
                    [bench.plan(**large) for _ in range(5)],
                )
            )
            outcomes = list(pool.map(lambda case: trial(*case), cases))
        report = common.Report()
        for outcome in alone:
            report.add(faults(outcome), "one interrupt alone")
        codes = [outcome.code for outcome in alone]
        print(f"one interrupt alone: {len(alone)} runs, exits {codes}")
        table = collections.defaultdict(collections.Counter)
        for (_, _, pause), (low, high, _), outcome in zip(
            cases, bands, outcomes, strict=True
        ):
            found = faults(outcome)
            table[low, high][", ".join(found) or "agrees"] += 1
            report.add(
                found,
                f"second after {pause * 1000:.1f} ms: exit {outcome.code}, "
                f"{outcome.disk()}, printed {common.short(outcome.err)}",
            )
        print(f"two interrupts: {len(outcomes)} runs, by the pause")
        for (low, high), counts in sorted(table.items()):
            print(f"  {low} to {high} ms: {dict(counts)}")
        planted = trial(bench.plan(**large, fault="no removal"), 0.1, None)
        caught = "the output folder is left" in faults(planted)
        print(
            f"control, nothing is removed: {'caught' if caught else 'MISSED'}"
        )
        return int(bool(report.print() or not caught))
    finally:
        bench.close()


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        child(json.loads(sys.argv[2]))
    sys.exit(main())
