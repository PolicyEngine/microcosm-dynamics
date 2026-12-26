"""Plants one fault at a time and names the tests that fail for it."""
import re, subprocess, sys
from pathlib import Path
P = Path("src/populace_dynamics/projected_deaths_check.py")
D = Path("src/populace_dynamics/disabled_worker_deaths_check.py")
T = ["tests/test_projected_deaths_check.py", "tests/test_disabled_worker_deaths_check.py"]
FAULTS = [
    ("1 footings compared as a pair, as before", D, "        if footing is not None and not isinstance(footing, str):", "        if False:"),
    ("1b arrays that equal None pass", D, "        footing is not None for footing in footings.values()", "        bool(footing != None) for footing in footings.values()"),
    ("1c only the first footing is looked at", D, "    for name, footing in footings.items():", "    for name, footing in list(footings.items())[:1]:"),
    ("1d a table of 2000 alone passes", D, "    if population_2000 is not None or any(", "    if any("),
    ("1e an unknown name alone passes", D, "        footing is not None for footing in footings.values()", "        footing in FOOTINGS for footing in footings.values()"),
    ("2 labels compared as before", D, "labels = [_whole_number(label) for label in values.index]", "labels = list(values.index)"),
    ("2b missing labels left out", D, "labels = [_whole_number(label) for label in values.index]", "labels = [i if pd.isna(x) else x for i, x in enumerate(values.index)]"),
    ("2c labels rounded", D, "labels = [_whole_number(label) for label in values.index]", "labels = [_number(label) for label in values.index]"),
    ("2d only the last label", D, "        if labels != list(range(len(values))):", "        if labels[-1:] != list(range(len(values)))[-1:]:"),
    ("3 ages looked up as before", P, '            if type(row["age"]) is not int:', "            if False:"),
    ("3b true is an age", P, '            if type(row["age"]) is not int:', '            if not isinstance(row["age"], int):'),
    ("3c a whole float is an age", P, '            if type(row["age"]) is not int:', '            if type(row["age"]) not in (int, float) or row["age"] % 1:'),
    ("3d only ages that are looked up", P, '            if type(row["age"]) is not int:', '            if type(row["age"]) is not int and row["age"] != 0:'),
    ("3e places counted from 1", P, "        for place, row in enumerate(rows):", "        for place, row in enumerate(rows, 1):"),
    ("3f the year as a float", P, "type(vintage) is not int or vintage != year", "vintage != year"),
    ("3g any year", P, "type(vintage) is not int or vintage != year", "type(vintage) is not int"),
    ("4 an array of no dimension", P, ' and getattr(value, "ndim", 1) != 0', ""),
    ("4b rolls with other deaths", D, '    for name in ("people", "deaths"):', '    for name in ("people",):'),
    ("4c text is no path", D, "isinstance(path, (str, os.PathLike))", "isinstance(path, os.PathLike)"),
    ("4d any record", P, "    if not isinstance(check, ProjectedDeathsCheck):", "    if check is None:"),
]
def failing():
    out = subprocess.run([sys.executable, "-m", "pytest", "-q", "--tb=no", "-p", "no:warnings", *T], capture_output=True, text=True).stdout
    names = [m for m in re.findall(r"^(?:FAILED|ERROR) \S*?::(\S+)", out, re.M)]
    return set(names), out.strip().splitlines()[-1]
base, line = failing()
print("without a fault:", line)
for n in sorted(base): print("  ", n)
assert len(base) == 10
for what, path, old, new in FAULTS:
    text = path.read_text()
    assert text.count(old) == 1, (what, text.count(old))
    path.write_text(text.replace(old, new))
    got, line = failing()
    path.write_text(text)
    more = sorted({n.split("[")[0] for n in got - base})
    print("CAUGHT" if more else "SURVIVES", what, "|", len(got - base), "|", ", ".join(more), "" if more else line, flush=True)
