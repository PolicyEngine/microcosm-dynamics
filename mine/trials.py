"""Put one change into the code, run named checks, take the change out again.

Faults have to make their checks fail. Trial repairs, which are only good
enough for the case at hand, have to make their checks pass.
"""

import json
import re
import subprocess
import sys
import time
from pathlib import Path

SRC = Path("src/populace_dynamics")
FOLDER = "tests/known_answers"
TESTS = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]

HALF_YEAR = """        later = np.full(len(frame), np.nan)
        for label in SEXES:
            rows = sex == label
            after = np.minimum(age + 1, MAX_AGE)
            later[rows] = by_sex[label][after[rows]]
        chances = np.where(
            out >= 1, 1.0, 1 - (1 - out) * (1 - later / 2) / (1 - out / 2)
        )
        return np.minimum(chances, 1.0)

    def __call__("""
HALF = (
    "baselines/base.py",
    "        return out\n\n    def __call__(",
    HALF_YEAR,
)

FAULTS = {
    "a widow stays married": (
        [
            (
                "cola_track_a/adapters.py",
                'state.loc[widowed, "marital_status"] = "widowed"',
                'state.loc[widowed, "marital_status"] = "married"',
            )
        ],
        "1.1a 1.3a",
    ),
    "claims wait a year longer than the plan": (
        [
            (
                "engine/claiming.py",
                "plan_reached[assigned] = age[assigned] >= out.loc[",
                "plan_reached[assigned] = age[assigned] > out.loc[",
            )
        ],
        "2.1a 2.6a 2.8a 2.10a",
    ),
    "a newborn gets weight 1": (
        [
            (
                "open_population/newborn.py",
                "            packet[carried] = maternal[carried]\n",
                "            packet[carried] = maternal[carried]\n"
                '    packet["weight"] = 1.0\n',
            ),
            (
                "open_population/live_fertility.py",
                'for name in ("weight", "household_id", "start_weight"):',
                'for name in ("household_id", "start_weight"):',
            ),
        ],
        "5.1a",
    ),
    "half of the chance to die": (
        [
            (
                "engine/di_entitlement.py",
                "    death = uniform < q\n",
                "    death = uniform < q / 2\n",
            )
        ],
        "1.1a 1.3a 1.4a 1.4b 1.5a 1.6a 1.9a 1.9d 6.9a",
    ),
    "the whole table's chance for people who aren't disabled": (
        [
            (
                "engine/di_entitlement.py",
                "q_population[other] * factor[cell_id[other]], 0.0, 1.0",
                "q_population[other], 0.0, 1.0",
            )
        ],
        "1.4a 1.4b",
    ),
    "shares by head count": (
        [
            (
                "engine/di_entitlement.py",
                "            _row_weights(ordered, weight_column),\n",
                "            np.ones(len(ordered)),\n",
            )
        ],
        "1.4b",
    ),
    "too many deaths aren't reported": (
        [
            (
                "engine/di_entitlement.py",
                "        if len(infeasible):\n",
                "        if False:\n",
            )
        ],
        "1.4c",
    ),
    "claimed people claim again": (
        [
            (
                "engine/claiming.py",
                "new_claim = out["
                '"claimed"].to_numpy(dtype=bool) & ~previously_claimed',
                'new_claim = out["claimed"].to_numpy(dtype=bool)',
            )
        ],
        "2.8a 6.8b 2.2b",
    ),
    "a saved plan is drawn again": (
        [
            (
                "engine/claiming.py",
                '        out["claim_age"].isna().to_numpy()\n'
                "        & (age >= 50)\n",
                "        (age >= 50)\n",
            )
        ],
        "2.6a",
    ),
    "disabled workers claim at 62": (
        [
            (
                "cola_track_a/adapters.py",
                '    entitled = frame["di_entitled"].to_numpy(dtype=bool)\n',
                "    entitled = np.zeros(len(frame), dtype=bool)\n",
            )
        ],
        "2.8a 2.9a",
    ),
    "conversions stay in the published row": (
        [
            (
                "baselines/claim_tables.py",
                '        66: float(categories["age66"]),\n',
                '        66: float(categories["age66"])\n'
                '        + float(categories.get("disability_conversion", 0)),'
                "\n",
            )
        ],
        "2.9a",
    ),
    "ten random numbers for everybody": (
        [
            (
                "open_population/streams.py",
                "            self._sequence(period, module, child_index)\n",
                "            self._sequence(period, module, child_index % 10)"
                "\n",
            )
        ],
        "3.6a",
    ),
    "half of the births": (
        [
            (
                "open_population/live_fertility.py",
                "born = self._uniforms(ids[positions], context)"
                " < probabilities\n",
                "born = self._uniforms(ids[positions], context)"
                " < probabilities / 2\n",
            )
        ],
        "5.1a 5.3a 5.4b 5.4d 5.5a 5.2a",
    ),
    "births at an age one year too low": (
        [
            (
                "open_population/live_fertility.py",
                "            ages = context.year - birth_years\n",
                "            ages = context.year - birth_years - 1\n",
            )
        ],
        "5.4b",
    ),
    "nobody dies before the first birthday": (
        [
            (
                "baselines/base.py",
                "        index = np.minimum(age, MAX_AGE)\n",
                "        index = np.clip(age, 1, MAX_AGE)\n",
            )
        ],
        "5.5a",
    ),
    "the half year of fault 2 at age 0 too": ([HALF], "5.5a"),
    "an arrival loses the spouse": (
        [
            (
                "open_population/schedule.py",
                "        copied = frame.copy(deep=True)\n",
                "        copied = frame.copy(deep=True)\n"
                '        copied["spouse_person_id"] = pd.array(\n'
                '            [pd.NA] * len(copied), dtype="Int64"\n'
                "        )\n",
            )
        ],
        "5.1a 5.6a",
    ),
    "a control in hundreds": (
        [
            (
                "engine/entrant_schedule.py",
                "_THOUSANDS = 1000.0",
                "_THOUSANDS = 100.0",
            )
        ],
        "5.7a",
    ),
    "half of the total leaves": (
        [
            (
                "open_population/exit_law.py",
                "target = 1000 * math.fsum(",
                "target = 500 * math.fsum(",
            )
        ],
        "5.8a",
    ),
    "half of the chance to leave": (
        [
            (
                "open_population/exits.py",
                "        emigration = uniforms < probabilities\n",
                "        emigration = uniforms < probabilities / 2\n",
            )
        ],
        "5.1a 5.8b",
    ),
}

REPAIRS = {
    "5: the birth step takes over the marital state": (
        [
            (
                "baselines/fertility.py",
                "        current = frame\n",
                "        from populace_dynamics.cola_track_a import adapters\n"
                "\n        current = adapters.adopt_marital_state(\n"
                "            frame, context, marital, rng\n        )\n",
            )
        ],
        "1.1b 1.3b",
    ),
    "5: the same in the open run": (
        [
            (
                "open_population/relational.py",
                "            result = step(self._updated(frame, context), "
                "context, marital, rng)\n",
                "            from populace_dynamics.cola_track_a import "
                "adapters\n\n"
                "            frame = adapters.adopt_marital_state(\n"
                "                self._updated(frame, context), context,"
                " marital, rng\n            )\n"
                "            result = step(frame, context, marital, rng)\n",
            )
        ],
        "5.1a 5.1b",
    ),
    "10: spouses who arrived count too": (
        [
            (
                "cola_track_a/adapters.py",
                "    linked = spouse.notna().to_numpy() & "
                "spouse.isin(roster_ids).to_numpy(\n"
                "        dtype=bool\n    )\n",
                "    linked = spouse.notna().to_numpy()\n",
            )
        ],
        "1.1c",
    ),
    "2: half a year at each of two ages": (
        [HALF],
        "1.1a 1.2a 1.5a 1.5b 1.6a 1.9a 1.9b 1.9d",
    ),
    "54: ages past the last band": (
        [
            (
                "engine/steps.py",
                '        age = frame["age"].to_numpy(dtype=np.int64)\n'
                '        sex = frame["sex"].astype(str).to_numpy()\n',
                '        age = frame["age"].to_numpy(dtype=np.int64)\n'
                "        age = np.minimum(age, 120)\n"
                '        sex = frame["sex"].astype(str).to_numpy()\n',
            )
        ],
        "1.9e",
    ),
    "a person's draws go by the calendar year": (
        [
            (
                "engine/loop.py",
                "        return self.rng_registry.person_generator(\n"
                "            self.period_index, module, ordinal\n        )\n",
                "        name = ProjectionModule(module).value\n"
                "        return np.random.default_rng(\n"
                "            [self.draw_index, self.year, len(name),"
                " int(person_id)]\n        )\n",
            )
        ],
        "2.6c",
    ),
    "b isn't insured": (
        [
            (
                "engine/claiming.py",
                "        & ~previously_claimed\n    )\n    sex_labels",
                "        & ~previously_claimed\n"
                '        & ~out["person_id"].between(11, 20).to_numpy()\n'
                "    )\n    sex_labels",
            )
        ],
        "2.8a 2.8b",
    ),
    "a restart goes on with new numbers": (
        [
            (
                "open_population/schedule.py",
                "    cursor = max([*known, *reserved], default=0) + 1\n",
                "    cursor = max([*known, *reserved], default=0) + 1\n"
                "    if len(initial_slice):\n"
                '        start = int(initial_slice["year"].iloc[0])\n'
                "        cursor += 1000 * (start - 2025)\n",
            )
        ],
        "5.1a 5.1c",
    ),
    "11: the donors' links": (
        [
            (
                "engine/entrant_schedule.py",
                "        if roster_columns is not None:\n",
                "        number = dict(\n"
                '            zip(donor["person_id"], person_id, strict=True)\n'
                "        )\n"
                "        for column in (\n"
                '            "spouse_person_id",\n'
                '            "parent_person_id",\n'
                '            "second_parent_person_id",\n'
                "        ):\n"
                "            row[column] = pd.array(\n"
                "                [\n"
                "                    pd.NA if pd.isna(x) else number.get(x,"
                " pd.NA)\n"
                "                    for x in donor[column]\n"
                "                ],\n"
                '                dtype="Int64",\n'
                "            )\n"
                "        for column in (\n"
                '            "household_id",\n'
                '            "marital_status",\n'
                '            "married_since",\n'
                "        ):\n"
                "            row[column] = donor[column].array\n"
                "        if roster_columns is not None:\n",
            )
        ],
        "5.1d 5.6b",
    ),
    "37: half a year of births for arrivals": (
        [
            (
                "open_population/live_fertility.py",
                "            probabilities = self._probabilities("
                "ages, parity, decades)\n",
                "            probabilities = self._probabilities("
                "ages, parity, decades)\n"
                '            if "entry_year" in frame:\n'
                '                came = frame["entry_year"].iloc[positions]\n'
                "                came = came.eq(context.year).fillna(False)\n"
                "                probabilities = probabilities * np.where("
                "came, 0.5, 1)\n",
            )
        ],
        "5.4a 5.4d",
    ),
    "leavers give birth in half of the year": (
        [
            (
                "open_population/exits.py",
                "        return survivors.loc[~emigration].copy()\n",
                "        gone = survivors.loc[emigration]\n"
                '        women = (gone["sex"] == "female").sum()\n'
                "        luck = np.random.default_rng(0).random(women)\n"
                "        born = context.synthetic_id_allocator.allocate(\n"
                "            int((luck < 0.25).sum())\n        )\n"
                '        rows = pd.DataFrame({"person_id": born,'
                ' "weight": 1.0})\n'
                "        self.ledger.record(\n"
                "            rows,\n"
                "            year=context.year,\n"
                "            kind=PopulationEventKind.BIRTH,\n"
                '            entry_kind="maternal_birth",\n'
                "        )\n"
                "        self.ledger.record(\n"
                "            rows, year=context.year,"
                " kind=PopulationEventKind.EMIGRATION\n        )\n"
                "        return survivors.loc[~emigration].copy()\n",
            )
        ],
        "5.4c 5.4d",
    ),
    "the birth step takes the mean of two ages": (
        [
            (
                "baselines/fertility.py",
                "        rates = self.asfr(int(context.year))\n",
                "        rates = self.asfr(int(context.year))\n"
                "        rates = {\n"
                "            age: (rates.get(age - 1, 0) + rates.get(age, 0))"
                " / 2\n"
                "            for age in range(14, 51)\n        }\n",
            )
        ],
        "5.4b.b",
    ),
    "1: the share of those who haven't claimed yet": (
        [
            (
                "engine/claiming.py",
                "                    ).choice(ages, p=probability)\n",
                "                    ).choice(\n"
                "                        ages[ages >= min(age[index],"
                " ages.max())],\n"
                "                        p=(lambda left: left / left.sum())(\n"
                "                            probability[\n"
                "                                ages >= min(age[index],"
                " ages.max())\n"
                "                            ]\n"
                "                        ),\n"
                "                    )\n",
            )
        ],
        "2.1a 2.6b 6.8a 2.1b 2.9b 2.2a",
    ),
    "7: girls born in the run have children": (
        [
            (
                "open_population/newborn.py",
                '                column: pd.array([True] * count, dtype="boolean")'
                "\n",
                "                column: pd.array(\n"
                '                    [column != "out_of_domain_fertility"]'
                ' * count, dtype="boolean"\n                )\n',
            )
        ],
        "5.3a 5.3b 5.2a 5.2b",
    ),
}


def run(*arguments):
    done = subprocess.run(
        [*TESTS, *arguments], capture_output=True, text=True
    )
    return done.stdout + done.stderr


def main():
    before = json.loads(Path("mine/before.json").read_text())
    wanted = sys.argv[1:]
    listed = run("--collect-only", FOLDER)
    ids = {
        found[1]: found[0]
        for found in re.findall(
            r"^(\S+::(?!test_the_rest)\S+\[(\d+\.[^\]]+)\])$", listed, re.M
        )
    }
    bad, touched, tried = 0, set(), set()
    for group, changes, was, word in (
        ("fault", FAULTS, "pass", "FAILED"),
        ("repair", REPAIRS, "fail", "PASSED"),
    ):
        for name, (edits, checks) in changes.items():
            checks, began = checks.split(), time.time()
            if wanted and not any(part in name for part in wanted):
                continue
            kept, missing = {}, 0
            try:
                for file, old, new in edits:
                    path = SRC / file
                    text = path.read_text()
                    kept.setdefault(path, text)
                    missing += text.count(old) != 1
                    path.write_text(text.replace(old, new))
                said = run(
                    "--runxfail",
                    "--tb=line",
                    "-rpfE",
                    *[ids[check] for check in checks],
                )
            finally:
                for path, text in kept.items():
                    path.write_text(text)
            after = {
                check: outcome
                for outcome, check in re.findall(
                    r"^(PASSED|FAILED|ERROR) \S+\[([^\]]+)\]", said, re.M
                )
            }
            states = [before.get(check) for check in checks]
            good = all(s == was for s in states) if was == "pass" else True
            good = good and (was == "pass" or was in states)
            good = good and not missing
            good = good and all(after.get(check) == word for check in checks)
            bad += not good
            (touched if group == "fault" else tried).update(checks)
            took = round(time.time() - began)
            print("ok " if good else "BAD", group, name, *checks, took, "s")
            if group == "fault":
                other = re.findall(r"^FAILED \S+\[(\S+)\] - (?!Assert)(.*)$", said, re.M)
                for check, text in other:
                    print("     ", check, "stops with", text[:160])
            if not good:
                print("    text not found:", missing, after, states)
                lines = re.findall(r"^FAILED .*$|^E  .*$", said, re.M)
                print(*(x[:330] for x in lines[:5]), sep="\n    ")
    steps = {}
    for path in Path(FOLDER, "cases").glob("*.json"):
        for case in json.loads(path.read_text())["cases"]:
            for check in case["checks"]:
                steps[check["id"]] = check["step"]
    later = [check for check in before if steps[check] != 1]
    passing = {check for check in later if before[check] == "pass"}
    print("checks without a planted fault:", sorted(passing - touched))
    failing = {check for check in later if before[check] == "fail"}
    print("failures without a trial repair:", sorted(failing - tried))
    print("bad:", bad)
    return bad


if __name__ == "__main__":
    sys.exit(main())
