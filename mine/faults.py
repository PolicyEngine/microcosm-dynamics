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
FAULTS = [
    ("every marker goes when one girl joins", LIVE, "np.flatnonzero(joining), updated", "np.flatnonzero(candidate & marked), updated", T_LIVE),
    ("the unknown gets another's weight", LIVE, 'rows["weight"].iloc[counted]', 'rows["weight"].iloc[np.sort(counted)]', T_LIVE),
    ("the probe writes the log", RUN, '        object.__setattr__(probe, "entry_year_log", None)\n', "", T_RUN),
    ("departures keep the scheduled row", OPEN + "harness.py", "PopulationEventKind.EMIGRATION] = arrived.copy()", "PopulationEventKind.EMIGRATION] = cohorts[year].copy()", T_RUN),
    ("continuing reaches earlier decades", LIVE, "            and decade > max(self._decades)\n", "", T_LIVE),
    ("the hazard's labels follow the plan of the first year", RUN, "        if year in answers:\n", "        year = min(answers, default=year)\n        if year in answers:\n", T_RUN),
    ("the unknown isn't among the women", LIVE, "women += float(weight.sum())", "women += float(weight[~missing].sum())", T_LIVE),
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
