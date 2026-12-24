"""Put one fault at a time into the module, and list the tests that fail."""

import re
import subprocess
import sys
from pathlib import Path

SOURCE = Path("src/populace_dynamics/income_resources/rank_ageing.py")
FAULTS = {
    "all zeros use the first amount's draws": (
        'start[amount.draw][zero], "DRAW_INVALID"',
        'start[amounts[0].draw][zero], "DRAW_INVALID"',
    ),
    "the fewest number is compared with the weight": (
        '        units = rows.loc[rows["known"], "group"].value_counts()\n',
        '        units = rows[rows["known"]].groupby("group")["weight"].sum()\n',
    ),
    "a total's states are counted without weights": (
        "        counts += _count(name, state, TOTAL_STATES, weight)\n",
        "        ones = np.ones(len(weight))\n"
        "        counts += _count(name, state, TOTAL_STATES, ones)\n",
    ),
    "the result's weights are all 1": (
        '    aged["weight"] = weight\n',
        '    aged["weight"] = 1.0\n',
    ),
    "gone leaves out units with an unknown amount": (
        "        gone = ~np.isin(np.arange(len(rows)), position)\n",
        "        gone = ~np.isin(np.arange(len(rows)), position)\n"
        '        gone &= rows["known"].to_numpy()\n',
    ),
}


def failed_tests(tests, extra=tuple(sys.argv[2:])):
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
        + ["--tb=line", "-rfE", tests, *extra],
        capture_output=True,
        text=True,
    )
    names = re.findall(r"^(?:FAILED|ERROR) \S+?::(\w+)", done.stdout, re.M)
    return names, done.stdout.strip().splitlines()[-1]


def main(tests, only=None):
    clean = SOURCE.read_text()
    names, last = failed_tests(tests)
    print("without a fault:", last)
    bad = bool(names)
    for number, (fault, (old, new)) in enumerate(FAULTS.items(), 1):
        if only and number not in only:
            continue
        assert clean.count(old) == 1, (fault, clean.count(old))
        SOURCE.write_text(clean.replace(old, new))
        names, last = failed_tests(tests)
        SOURCE.write_text(clean)
        bad |= not names
        print("caught" if names else "MISSED", number, fault, "|", last)
        print("    ", ", ".join(sorted(set(names))))
    names, last = failed_tests(tests)
    print("the faults taken out again:", last)
    return bad or bool(names)


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
