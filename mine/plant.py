"""Plant one change in a copy of the whole tree and run the checks there."""

import json
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TOP = Path.cwd()
FOLDER = Path("tests/known_answers")
S = "src/populace_dynamics/"
RUNS = ("claims", "deaths", "start_and_books")
OPEN = ("comings_and_goings", "deaths")

FAULTS = {
    "a new claim is dated a year late": (
        [
            (
                "engine/claiming.py",
                'out.loc[new_claim, "claim_year"] = context.year\n',
                'out.loc[new_claim, "claim_year"] = context.year + 1\n',
            )
        ],
        RUNS,
    ),
    "a widow loses the link to her late husband": (
        [
            (
                "cola_track_a/adapters.py",
                '        state.loc[widowed, "late_spouse_person_id"]'
                " = spouse[widowed]\n",
                "",
            )
        ],
        ("deaths", "comings_and_goings"),
    ),
    "credits go on after 70": (
        [
            (
                "ss/benefits.py",
                "    window = min(params.max_delayed_months,"
                " _AGE_70_MONTHS - fra)\n",
                "    window = 10**6\n",
            ),
            (
                "claiming.py",
                "    capped = min(int(claim_age_months), _AGE_70_MONTHS)\n",
                "    capped = int(claim_age_months)\n",
            ),
        ],
        ("claims", "families", "pay"),
    ),
    "men claim by the women's shares": (
        [
            (
                "engine/claiming.py",
                "schedule.distribution(sex, context.year)\n",
                "schedule.distribution(\n"
                '            {"male": "female", "female": "male"}[sex],'
                " context.year\n        )\n",
            )
        ],
        RUNS,
    ),
    "deaths by the table of the year before": (
        [
            (
                "baselines/base.py",
                "            by_sex = self.qx_by_year[int(year)]\n",
                "            by_sex = self.qx_by_year[\n"
                "                max(int(year) - 1, min(self.qx_by_year))\n"
                "            ]\n",
            )
        ],
        (*RUNS, "comings_and_goings"),
    ),
    "men die by the women's table": (
        [
            (
                "baselines/base.py",
                "            out[rows] = by_sex[label][index[rows]]\n",
                '            other = {"male": "female"}.get(label, "male")\n'
                "            out[rows] = by_sex[other][index[rows]]\n",
            )
        ],
        (*RUNS, "comings_and_goings"),
    ),
    "a newborn has no father": (
        [
            (
                "open_population/newborn.py",
                "SECOND_PARENT_COLUMN: [parents[m][0] for m in mothers],\n",
                "SECOND_PARENT_COLUMN: [pd.NA for m in mothers],\n",
            )
        ],
        ("comings_and_goings",),
    ),
    "the yearly benefit grows from the claim, not from 62": (
        [
            (
                "cola_track_a/benefits.py",
                "                claim_age_factor=record.claim_age_factor,\n"
                "                eligibility_year=record.eligibility_year,\n",
                "                claim_age_factor=record.claim_age_factor,\n"
                "                eligibility_year=record.entitlement_year,\n",
            )
        ],
        ("claims", "families", "pay"),
    ),
    "a wife's part from what he gets, not from his PIA": (
        [
            (
                "cola_track_a/benefits.py",
                "        worker_pia = self._pia_paths(worker, worker_start)\n",
                "        worker_pia = self._worker_paths(worker, worker_start)"
                "\n",
            )
        ],
        ("claims", "families", "pay"),
    ),
    "a conversion is dated a year late": (
        [
            (
                "engine/di_entitlement.py",
                "    conversion_year[convert] = year\n",
                "    conversion_year[convert] = year + 1\n",
            )
        ],
        RUNS,
    ),
}

HALF = (
    "baselines/base.py",
    "        return out\n\n    def __call__(",
    "        later = np.full(len(frame), np.nan)\n"
    "        for label in SEXES:\n"
    "            rows = sex == label\n"
    "            after = np.minimum(age + 1, MAX_AGE)\n"
    "            later[rows] = by_sex[label][after[rows]]\n"
    "        half = 1 - (1 - out) * (1 - later / 2) / (1 - out / 2)\n"
    "        return np.where((out >= 1) | (age == 0), out, half)\n\n"
    "    def __call__(",
)
MAXIMUM = (
    "ss/params.py",
    "        applicable = [y for y in self.wage_base if y <= year]",
    "        if year > 2026:\n"
    "            grown = 60_600 * self.nawi[year - 2] / self.nawi[1992]\n"
    "            return 300.0 * int(grown / 300 + 0.5)\n"
    "        applicable = [y for y in self.wage_base if y <= year]",
)
REPAIRS = {
    "2, half a year at each age": (HALF, "1.2a 1.5b 1.6b 1.8a 1.9b"),
    "4, the maximum follows the index": (
        MAXIMUM,
        "3.1a 3.1b 3.2b 3.3a 3.6b 3.7b",
    ),
}
TODAY = {
    check["id"]: check["today"]
    for path in (FOLDER / "cases").glob("*.json")
    for case in json.loads(path.read_text())["cases"]
    for check in case["checks"]
}


def tree(number, edits):
    """A copy of everything, by links, with the edits put in."""
    top = TOP.parent / f"copy-{number}"
    subprocess.run(["cp", "-al", str(TOP), str(top)], check=True)
    for file, old, new in edits:
        path = top / S / file
        text = path.read_text()
        assert text.count(old) == 1, (file, text.count(old), old)
        path.unlink()
        path.write_text(text.replace(old, new))
    return top


def run(top, modules, *options):
    names = [str(FOLDER / f"test_{name}.py") for name in modules]
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--tb=no", "-rfpXx"]
        + ["-p", "no:cacheprovider", *options, *names],
        cwd=top,
        env=os.environ | {"PYTHONPATH": str(top / "src")},
        capture_output=True,
        text=True,
    )
    said = done.stdout + done.stderr
    out = {}
    for word, check, rest in re.findall(
        r"^(PASSED|FAILED|XFAIL|XPASS|ERROR) \S+?\[([^\]]+)\](.*)$", said, re.M
    ):
        out[check] = (word, rest)
    if not out:
        print("NOTHING RAN:", said[-600:])
    return out


def plant(job):
    number, (name, (edits, modules)) = job
    skip = [] if "comings_and_goings" not in modules else ["-k", "not 5.2"]
    after = run(tree(number, edits), modules, "--runxfail", *skip)
    was = {check: TODAY.get(check) for check in after}
    caught = [c for c in after if was[c] == "pass" and after[c][0] != "PASSED"]
    lucky = [c for c in after if was[c] == "fail" and after[c][0] == "PASSED"]
    word = "caught " if caught else "MISSED "
    return (
        f"{word}{name}: {' '.join(caught) or '-'}"
        f" | expected failures that pass: {' '.join(lucky) or '-'}"
    )


def repair(job):
    number, (name, (edit, checks)) = job
    checks = checks.split()
    modules = ("deaths", "comings_and_goings", "claims", "pay")
    modules += ("start_and_books", "families")
    top = tree(number, [edit])
    lines = []
    for turn in ("marks left on", "'pass' written into the JSON"):
        after = run(top, modules, "-k", "not 5.2 and not 2.2")
        red = {c: rest for c, (word, rest) in after.items() if word == "FAILED"}
        strict = sorted(c for c in red if "XPASS(strict)" in red[c])
        others = sorted(set(red) - set(strict))
        good = strict == (sorted(checks) if turn == "marks left on" else [])
        lines.append(
            f"{'ok ' if good and not others else 'BAD'} repair {name}, {turn}:"
            f" red by strict: {' '.join(strict) or '-'}; other red:"
            f" {' '.join(others) or '-'};"
            f" still expected: {sum(w == 'XFAIL' for w, _ in after.values())}"
        )
        for path in (top / FOLDER / "cases").glob("*.json"):
            content = json.loads(path.read_text())
            for case in content["cases"]:
                for check in case["checks"]:
                    if check["id"] in checks:
                        check |= {"today": "pass", "fault": [], "new": []}
            path.unlink()
            path.write_text(json.dumps(content))
    return "\n".join(lines)


def main():
    jobs = [(plant, job) for job in enumerate(FAULTS.items())]
    jobs += [(repair, job) for job in enumerate(REPAIRS.items(), 50)]
    with ThreadPoolExecutor(int(sys.argv[1])) as pool:
        for text in pool.map(lambda pair: pair[0](pair[1]), jobs):
            print(text, flush=True)


if __name__ == "__main__":
    main()
