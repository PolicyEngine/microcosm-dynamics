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
    ("9 the last cohort isn't asked about", RUN, "for born in range(_start(inputs, request) + 1, last + 1)", "for born in range(_start(inputs, request) + 1, last)", T_RUN),
    ("10 any order of labels passes", RUN, "            or not raw.index.equals(rows.index)\n", "", T_RUN),
    ("11 an undeclared label passes the wrapper", RUN, "label not in rule.components_by_category for label in labels", "False for label in labels", T_RUN),
    ("12 a girl who wasn't born in the run joins", LIVE, "return joining & born.to_numpy(dtype=bool)", "return joining", T_LIVE),
    ("13 a table without her decade takes her", LIVE, "            or not self._takes(year - FERTILITY_AGE_LO)\n", "", T_LIVE),
    ("14 the birth of a girl stops nothing", LIVE, "        self._check_later_generation(result, incumbents[\"person_id\"], context)\n", "", T_LIVE + T_RUN),
    ("15 the state before the arrivals settled", "src/populace_dynamics/open_population/harness.py", "                frame.loc[arrived].copy()\n", "                entries.copy()\n", T_RUN),
    ("16 a broken birth year passes", LIVE, "            if not _whole(birth_year):\n", "            if not _whole(birth_year):\n                continue\n            if False:\n", T_LIVE),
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
    """The files that failed before, with the code as it was."""
    at = tree("old")
    for path in sorted((TOP / "old").rglob("*.py")):
        to = at / path.relative_to(TOP / "old")
        to.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, to)
    for name in sys.argv[2:]:
        failed, _, last = test(at, [name], False)
        print("old", name, last, *failed)
    shutil.rmtree(at)


if sys.argv[1:2] == ["old"]:
    old()
else:
    with ThreadPoolExecutor(4) as pool:
        for line in pool.map(fault, enumerate(FAULTS)):
            print(line, flush=True)
