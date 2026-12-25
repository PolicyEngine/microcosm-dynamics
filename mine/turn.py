"""Each expected failure under a trial repair, on the final files."""

import json
import re
import runpy
import subprocess
import sys
import time
from pathlib import Path

SRC = Path("src/populace_dynamics")
FOLDER = Path("tests/known_answers")
OLD = (
    "        return self.rng_registry.person_generator(\n"
    "            self.period_index, module, ordinal\n        )\n"
)
NEW = (
    "        name = ProjectionModule(module).value\n"
    "        return np.random.default_rng(\n"
    "            [self.draw_index, self.year, len(name), int({key})]\n"
    "        )\n"
)
#: What only one half of the cause explains, and what both explain.
RESTART = {
    "draws by the calendar year and the place in the list": ("ordinal", 0),
    "draws by the calendar year and the person's number": ("person_id", 1),
}


def tests(*arguments):
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
        + list(arguments),
        capture_output=True,
        text=True,
    )
    return done.stdout + done.stderr


def main():
    today = {
        check["id"]: check["today"]
        for path in (FOLDER / "cases").glob("*.json")
        for case in json.loads(path.read_text())["cases"]
        for check in case["checks"]
    }
    ids = {
        found[1]: found[0]
        for found in re.findall(
            r"^(\S+::(?!test_the_rest)\S+\[(\d+\.[^\]]+)\])$",
            tests("--collect-only", str(FOLDER)),
            re.M,
        )
    }
    jobs = []
    for file in ("trials_1", "trials_2"):
        found = runpy.run_path(f"mine/{file}.py", run_name="x")["REPAIRS"]
        for name, (edits, checks) in found.items():
            checks = checks.split() if isinstance(checks, str) else checks
            jobs.append((name, edits, checks, True))
    for name, (key, right) in RESTART.items():
        edit = ("engine/loop.py", OLD, NEW.format(key=key))
        jobs.append((name, [edit], ["2.6c"], bool(right)))
    bad, turned = 0, set()
    for name, edits, checks, right in jobs:
        kept, missing, began = {}, 0, time.time()
        try:
            for file, old, new in edits:
                path = SRC / file
                text = path.read_text()
                kept.setdefault(path, text)
                missing += text.count(old) != 1
                path.write_text(text.replace(old, new))
            said = tests(
                "--runxfail", "--tb=line", "-rpfE", *[ids[c] for c in checks]
            )
        finally:
            for path, text in kept.items():
                path.write_text(text)
        after = dict(
            (check, word)
            for word, check in re.findall(
                r"^(PASSED|FAILED|ERROR) \S+\[([^\]]+)\]", said, re.M
            )
        )
        red = [check for check in checks if after.get(check) != "PASSED"]
        good = not missing and bool(red) != right
        bad += not good
        if right:
            turned |= {c for c in checks if today[c] == "fail"} - set(red)
        print(
            "ok " if good else "BAD",
            name[:60],
            "| green:",
            *[c for c in checks if c not in red],
            "| red:",
            *red,
            f"| {time.time() - began:.0f} s",
            flush=True,
        )
        if red:
            for line in re.findall(r"^FAILED .*$", said, re.M)[:2]:
                print("      ", line[-150:])
    fails = {check for check, word in today.items() if word == "fail"}
    print("bad:", bad, "| turned:", len(turned), "of", len(fails))
    print("not turned:", sorted(fails - turned))


if __name__ == "__main__":
    main()
