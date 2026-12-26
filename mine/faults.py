"""Plant one fault at a time in a copy and name the tests that fail."""
import os, re, shutil, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TOP = Path.cwd()
OPEN = "src/populace_dynamics/open_population/"
RUN = "src/populace_dynamics/aligned_run.py"
LIVE = OPEN + "live_fertility.py"
T_RUN = ["tests/test_aligned_run.py"]
T_LIVE = ["tests/open_population/test_live_fertility.py", "tests/open_population/test_later_generations.py", "tests/open_population/test_marital_merge.py"]
SSI = "src/populace_dynamics/income_resources/ssi/year_overrides.py"
T_SSI = ["tests/income_resources/test_ssi_year_overrides.py"]
FAULTS = [
    ("every marker goes when one girl joins", LIVE, "np.flatnonzero(joining), updated", "np.flatnonzero(candidate & marked), updated", T_LIVE),
    ("the unknown gets another's weight", LIVE, 'rows["weight"].iloc[counted]', 'rows["weight"].iloc[np.sort(counted)]', T_LIVE),
    ("the probe writes the log", RUN, '        object.__setattr__(probe, "entry_year_log", None)\n', "", T_RUN),
    ("the labels of the first year stay", RUN, "        if year in answers:\n", "        year = min(answers, default=year)\n        if year in answers:\n", T_RUN),
    ("one child at 15 passes", LIVE, "updated[PARITY_COLUMN].gt(0)", "updated[PARITY_COLUMN].gt(1)", T_LIVE),
    ("a leaving girl with children stops the log", LIVE, "if early.any() and not left:", "if early.any():", T_LIVE),
    ("a leaving girl with children has a known chance", LIVE, "        joining &= ~early\n", "", T_LIVE),
    ("the log forgets the year's aging", LIVE, "candidate & marked, year, left)", "candidate & marked, year, False)", T_LIVE),
    ("only a later year refuses", SSI, "values.year != year", "values.year > year", T_SSI),
    ("deaths keep the scheduled row", OPEN + "harness.py", "                frame.loc[arrived].copy()\n", "                entries.copy()\n", T_RUN),
    ("other people get the old answer", RUN, "            if people != previous:\n", "            if False:\n", T_RUN),
    ("a target of 0 needs no cell", RUN, "if target.total is not None and not held", "if target.total and not held", T_RUN),
]


def fault(item):
    number, (name, path, before, after, files) = item
    at = TOP.parent / "faults" / f"f{number}"
    at.mkdir(parents=True)
    for part in TOP.iterdir():
        if part.name in ("src", "tests"):
            shutil.copytree(part, at / part.name)
        elif part.name not in ("mine", "old", "logs"):
            (at / part.name).symlink_to(part)
    text = (at / path).read_text()
    if text.count(before) != 1:
        return f"{name}: NOT PLANTED, {text.count(before)} places"
    (at / path).write_text(text.replace(before, after))
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", *files],
        cwd=at, env=os.environ | {"PYTHONPATH": f"{at}/src:{at}"}, capture_output=True, text=True,
    ).stdout
    failed = re.findall(r"^(?:FAILED|ERROR) (?:\S*::)?(.+?)(?: - .*)?$", done, re.M)
    shutil.rmtree(at)
    return f"{name}: {len(failed)} fail: " + "; ".join(failed[:3]) if failed else f"{name}: SURVIVES, {done.strip().splitlines()[-1]}"


with ThreadPoolExecutor(4) as pool:
    for line in pool.map(fault, enumerate(FAULTS)):
        print(line, flush=True)
