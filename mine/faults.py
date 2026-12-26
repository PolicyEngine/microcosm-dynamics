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
    ("3 second answer on categories", RUN, "        if year in answers:\n", "        if False:\n", T_RUN),
    ("3b labels reused for other people", RUN, "            if people != previous:\n", "            if False:\n", T_RUN),
    ("10 any order of labels passes", RUN, "            or not raw.index.equals(rows.index)\n", "", T_RUN),
    ("11 one text counts as labels", RUN, SHAPE, "        if False:\n", T_RUN),
    ("7 a target of 0 is unknown", RUN, "if target.total is not None and not held", "if target.total and not held", T_RUN),
    ("6 no birth year passes", LIVE, "        elif _whole(age) and age >= 0:\n            reached = int(age) + before_aging\n", "        elif True:\n            continue\n", T_LIVE),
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
