"""Plant one fault at a time in a copy and name the tests that fail."""
import os, re, shutil, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TOP = Path.cwd()
SSI = "src/populace_dynamics/income_resources/ssi/"
OPEN = "src/populace_dynamics/open_population/"
RUN = "src/populace_dynamics/aligned_run.py"
LIVE = OPEN + "live_fertility.py"
T_SSI = ["tests/income_resources/test_ssi_year_overrides.py"]
T_RUN = ["tests/test_aligned_run.py"]
T_LIVE = ["tests/open_population/test_live_fertility.py", "tests/open_population/test_later_generations.py"]
EXIT = """            cohort = result.arrivals_at_exit.get(
                (year, _KINDS[margin]), entrants.get(year)
            )
"""
SHAPE = """        if isinstance(raw, (str, Mapping)) or not (
            isinstance(raw, Sequence) or getattr(raw, "ndim", None) == 1
        ):
"""
FAULTS = [
    ("1 retagging passes", SSI + "year_overrides.py", "and values.year != year:", "and False:", T_SSI),
    ("2 equality forgets the year", SSI + "year_overrides.py", "            and self.year == other.year\n", "", T_SSI),
    ("2b marker equals an empty mapping", SSI + "records.py", "return isinstance(other, ProgramAmounts)", "return isinstance(other, Mapping) and not other", T_SSI),
    ("2c two default cases differ", SSI + "records.py", "return isinstance(other, ProgramAmounts)", "return self is other", T_SSI),
    ("2d keeps the caller's dictionary", SSI + "year_overrides.py", "self._values = dict(values)", "self._values = values", T_SSI),
    ("3 second answer on categories", RUN, "        if year in answers:\n", "        if False:\n", T_RUN),
    ("3b labels reused for other people", RUN, "            if people != previous:\n", "            if False:\n", T_RUN),
    ("4 nobody joins at 15", LIVE, "return joining & born.to_numpy(dtype=bool)", "return joining & False", T_LIVE + T_RUN),
    ("4b she joins at 16", LIVE, "joining = ages == FERTILITY_AGE_LO", "joining = ages == FERTILITY_AGE_LO + 1", T_LIVE + T_RUN),
    ("4c production isn't asked", RUN, "    if inputs.invented_sources or not isinstance(", "    if True or not isinstance(", T_RUN),
    ("4d a rehearsal is asked too", RUN, "    if inputs.invented_sources or not isinstance(", "    if not isinstance(", T_RUN),
    ("5 exits by the plan", RUN, EXIT, "            cohort = entrants.get(year)\n", T_RUN),
    ("5b departures by the plan", RUN, EXIT, EXIT + '            if margin == "emigration":\n                cohort = entrants.get(year)\n', T_RUN),
    ("5c deaths by the plan", RUN, EXIT, EXIT + '            if margin == "deaths":\n                cohort = entrants.get(year)\n', T_RUN),
    ("6 no birth year passes", LIVE, "        elif _whole(age) and age >= 0:\n            reached = int(age) + before_aging\n", "        elif True:\n            continue\n", T_LIVE),
    ("6b unknown age passes", LIVE, "            raise FertilityInputInvalid(\n                f\"marked woman", "            continue\n            raise FertilityInputInvalid(\n                f\"marked woman", T_LIVE),
    ("6c the age goes first", LIVE, "        if not pd.isna(birth_year):\n", "        if not pd.isna(birth_year) and not _whole(age):\n", T_LIVE),
    ("6d the log forgets the aging", LIVE, "before_aging=True)", "before_aging=False)", T_LIVE),
    ("6f 49 isn't fertile", LIVE, "<= reached <= FERTILITY_AGE_HI", "<= reached < FERTILITY_AGE_HI", T_LIVE),
    ("7 a target of 0 is unknown", RUN, "if target.total is not None and not held", "if target.total and not held", T_RUN),
    ("9 the last cohort isn't asked about", RUN, "for born in range(_start(inputs, request) + 1, last + 1)", "for born in range(_start(inputs, request) + 1, last)", T_RUN),
    ("12 a girl who wasn't born in the run joins", LIVE, "return joining & born.to_numpy(dtype=bool)", "return joining", T_LIVE),
    ("13 a table without her decade takes her", LIVE, "            or not self._takes(year - FERTILITY_AGE_LO)\n", "", T_LIVE),
    ("14 the birth of a girl stops nothing", LIVE, "        self._check_later_generation(result, incumbents[\"person_id\"], context)\n", "", T_LIVE + T_RUN),
    ("15 the state before the arrivals settled", "src/populace_dynamics/open_population/harness.py", "                frame.loc[arrived].copy()\n", "                entries.copy()\n", T_RUN),
    ("16 a broken birth year passes", LIVE, "            if not _whole(birth_year):\n", "            if not _whole(birth_year):\n                continue\n            if False:\n", T_LIVE),
    ("10 any order of labels passes", RUN, "            or not raw.index.equals(rows.index)\n", "", T_RUN),
    ("11 one text counts as labels", RUN, SHAPE, "        if False:\n", T_RUN),
    ("A a girl joins with children", LIVE, "            self._refuse_early_children(updated, joining)\n", "", T_LIVE),
    ("A2 one child passes", LIVE, "girls[PARITY_COLUMN].gt(0)", "girls[PARITY_COLUMN].gt(1)", T_LIVE),
    ("A3 every marked woman of 15 counts", LIVE, "girls.loc[girls[PARITY_COLUMN].gt(0)", "girls.loc[girls[PARITY_COLUMN].ge(0)", T_LIVE),
    ("C the log stops at a missing cell", LIVE, "            except ExtrapolationUndeclared:\n                continue\n        return chances", "            except ExtrapolationUndeclared:\n                raise\n        return chances", T_LIVE),
    ("C2 an unknown chance is zero", LIVE, "chances = np.full(risk.positions.size, np.nan)", "chances = np.zeros(risk.positions.size)", T_LIVE),
    ("C3 a marked leaver's chance is zero", LIVE, "np.full(risk.refused.size, np.nan)", "np.zeros(risk.refused.size)", T_LIVE),
    ("C4 a marked leaver is passed over", LIVE, "for row, birth_year, age in zip(rows, born, had, strict=True):\n", "for row, birth_year, age in zip(rows, born, had, strict=True):\n        if before_aging:\n            continue\n", T_LIVE),
    ("C5 heads instead of weight", LIVE, "float(weight[missing].sum())", "float(missing.sum())", T_LIVE),
    ("C6 births without the unknown", LIVE, "float((weight * chance).sum()) / 2.0", "float(np.nansum(weight * chance)) / 2.0", T_LIVE),
    ("C7 the unknown stays for later years", LIVE, "            unknown = 0\n            found = set()\n", "            unknown = locals().get('unknown', 0)\n            found = set()\n", T_LIVE),
    ("D the newest decade", LIVE, "indices[later] = self._decades[\n                self.decade_rule.continuation_decade\n            ]", "indices[later] = max(self._decades.values())", ["tests/open_population/test_later_generations.py"]),
    ("D2 the oldest decade", LIVE, "indices[later] = self._decades[\n                self.decade_rule.continuation_decade\n            ]", "indices[later] = 0", ["tests/open_population/test_later_generations.py"]),
    ("E continuing fills every gap", LIVE, "later = missing & (decades > max(self._decades))", "later = missing", T_LIVE),
    ("E2 a cell without a chance counts as zero", LIVE, "            if cell not in self._cells:\n", "            if False:\n", T_LIVE),
]


def tree(name):
    at = TOP.parent / "faults" / name
    at.mkdir(parents=True)
    for part in TOP.iterdir():
        if part.name in ("src", "tests"):
            shutil.copytree(part, at / part.name)
        elif part.name not in ("mine", "old", "logs"):
            (at / part.name).symlink_to(part)
    return at


def test(at, files, stop):
    path = f"{at}/src:{at}"
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", "--durations=0", *(["-x"] if stop else []), *files],
        cwd=at, env=os.environ | {"PYTHONPATH": path}, capture_output=True, text=True,
    ).stdout
    failed = re.findall(r"^(?:FAILED|ERROR) (?:\S*::)?(.+?)(?: - .*)?$", done, re.M)
    slow = {m[1]: m[0] for m in re.findall(r"^([\d.]+)s call\s+\S*::(.+)$", done, re.M)}
    return failed, slow, done.strip().splitlines()[-1]


def fault(item):
    number, (name, path, before, after, files) = item
    at = tree(f"f{number}")
    text = (at / path).read_text()
    if text.count(before) != 1:
        return f"{name}: NOT PLANTED, {text.count(before)} places"
    (at / path).write_text(text.replace(before, after))
    failed, slow, last = test(at, files, False)
    shutil.rmtree(at)
    names = [f"{n} ({slow.get(n, '?')}s)" for n in failed[:3]]
    return f"{name}: {len(failed)} fail: " + "; ".join(names) if failed else f"{name}: SURVIVES, {last}"


def old():
    at = tree("old")
    for path in sorted((TOP / "old/src").rglob("*.py")):
        shutil.copyfile(path, at / path.relative_to(TOP / "old"))
    for files in (T_SSI, T_RUN, T_LIVE, ["tests/open_population/test_alignment.py"]):
        failed, _, last = test(at, files, False)
        print(*files, last)
        for name in failed[:45]:
            print("   ", name[:110])
    shutil.rmtree(at)


if sys.argv[1:] == ["old"]:
    old()
else:
    with ThreadPoolExecutor(4) as pool:
        for line in pool.map(fault, enumerate(FAULTS)):
            print(line, flush=True)
