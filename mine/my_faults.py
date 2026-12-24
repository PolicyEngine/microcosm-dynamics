"""Plant five faults, one at a time, and list the tests that fail.

python my_faults.py MODULE TESTS [all]
"""

import subprocess
import sys
from pathlib import Path

FAULTS = {
    "1 the cells of one family only": (
        "_critical(int(gated.sum()), ",
        '_critical(int(table["family"][gated].value_counts().max()), ',
    ),
    "2 a value of 0 stops a difference too": (
        "no_log_ratio = log & ((reference == 0)",
        "no_log_ratio = ((reference == 0)",
    ),
    "3 a bound on the tolerance is inside": (
        "(lower > -tolerance) & (upper < tolerance)",
        "(lower >= -tolerance) & (upper <= tolerance)",
    ),
    "4 one degree too many for the seeds": (
        "_estimate_ratios(rng, seed_repeats, shape)",
        "_estimate_ratios(rng, seed_repeats + 1, shape)",
    ),
    "5 simulation error tried first": (
        "            design_variance == 0,\n"
        "            simulation_error >= tolerance / SIMULATION_DIVISOR,\n",
        "            (simulation_error < tolerance / SIMULATION_DIVISOR)\n"
        "            & (design_variance == 0),\n"
        "            simulation_error >= tolerance / SIMULATION_DIVISOR,\n",
    ),
}
MORE = {
    "6 both bounds on the limit aren't outside": (
        "(lower >= tolerance) | (upper <= -tolerance)",
        "(lower > tolerance) | (upper < -tolerance)",
    ),
    "7 a tolerance on the ceiling isn't gated": (
        "tolerances[line.cell] > rules[line.measure].ceiling",
        "tolerances[line.cell] >= rules[line.measure].ceiling",
    ),
    "8 a negative difference refused": (
        "negative = log & ((reference < 0)",
        "negative = ((reference < 0)",
    ),
    "9 the design's count for the degrees": (
        "_critical(int(gated.sum()), float(degrees))",
        "_critical(int(gated.sum()), float(design.count))",
    ),
    "10 more seeds than planned ignored": (
        'count = 1 + drawn["seed"].shape[1]',
        "count = 1 + plan.minimum_seeds",
    ),
    "11 a known amount of 0 is missing": (
        "            if math.isnan(amount):\n",
        "            if not amount > 0:\n",
    ),
}


def failed(tests, more):
    done = subprocess.run(
        [sys.executable, "-B", "-m", "pytest", "-q"]
        + ["-p", "no:cacheprovider", "-p", "no:warnings", "--tb=no"]
        + [tests, *more],
        capture_output=True,
        text=True,
    )
    lines = done.stdout.splitlines()
    names = {
        x.split("::")[1].split(" ")[0].split("[")[0]
        for x in lines
        if x.startswith("FAILED")
    }
    return done.returncode, sorted(names), (lines or ["no output"])[-1]


def main():
    module, tests, *rest = sys.argv[1:]
    pick = [x for x in rest if x.isdigit()]
    more = [x for x in rest if not x.isdigit() and x != "all"]
    path = Path(module)
    text = path.read_text()
    caught = 0
    for what, (old, new) in (FAULTS | MORE).items():
        if pick and what.split()[0] not in pick:
            continue
        assert text.count(old) == 1, (what, text.count(old))
        path.write_text(text.replace(old, new))
        try:
            code, names, last = failed(tests, more)
        finally:
            path.write_text(text)
        assert code in (0, 1), (what, code, last)
        caught += code == 1 and what in FAULTS
        word = "caught" if code else "MISSED"
        print(f"{word} | {what} | {last} | {names[:4]}", flush=True)
    print("caught of my five:", caught)


main()
