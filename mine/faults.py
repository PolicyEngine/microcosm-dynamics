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
    ("6e the log passes over her", LIVE, "                self._refuse_marked(risk, last)\n", "", T_LIVE),
    ("6f 49 isn't fertile", LIVE, "<= reached <= FERTILITY_AGE_HI", "<= reached < FERTILITY_AGE_HI", T_LIVE),
    ("7 a target of 0 is unknown", RUN, "if target.total is not None and not held", "if target.total and not held", T_RUN),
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
