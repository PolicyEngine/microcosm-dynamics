"""Plants one fault at a time and names the tests that fail for it."""
import re, subprocess, sys
from pathlib import Path
P = Path("src/populace_dynamics/projected_deaths_check.py")
D = Path("src/populace_dynamics/disabled_worker_deaths_check.py")
T = ["tests/test_projected_deaths_check.py", "tests/test_disabled_worker_deaths_check.py"]
FAULTS = [
    ("A the second path is named like the first", D, '"Tables 19 and 50 for 2023", "path_2023"', '"Tables 19 and 50 for 2023", "path_2008"'),
    ("B a year is named by its value", D, '"value_unusable", ("years", place), "not a year"', '"value_unusable", year, "not a year"'),
    ("C the labels in any order", D, "if labels != list(range(len(values))):", "if sorted(labels) != list(range(len(values))):"),
    ("D only the ages before 100 are looked at", P, "for place, row in enumerate(rows):", "for place, row in enumerate(rows[:100]):"),
    ("E the row's place is lost", P, "    except DeathCheckRefused:\n        raise\n", ""),
    ("F NumPy text is no footing", D, "if footing is not None and not isinstance(footing, str):", "if footing is not None and type(footing) is not str:"),
    ("G slices named otherwise", P, '"value_unusable", "slices"', '"value_unusable", "people"'),
    ("H the footing of 2000 is looked at first and alone", D, '                "population_footing": population_footing,\n                "footing_2000"', '                "footing_2000"'),
    ("I a missing label counts as its place", D, "labels = [_whole_number(label) for label in values.index]", "labels = [n if pd.isna(x) else _whole_number(x) for n, x in enumerate(values.index)]"),
    ("J a missing table of 2000 is no table", D, "if population_2000 is not None or any(", "if isinstance(population_2000, (list, np.ndarray)) or any("),
]
def failing():
    out = subprocess.run([sys.executable, "-m", "pytest", "-q", "--tb=no", "-p", "no:warnings", *T], capture_output=True, text=True).stdout
    return set(re.findall(r"^(?:FAILED|ERROR) \S*?::(\S+)", out, re.M)), out.strip().splitlines()[-1]
base, line = failing()
print("without a fault:", line)
for what, path, old, new in FAULTS:
    text = path.read_text()
    assert text.count(old) == 1, (what, text.count(old))
    path.write_text(text.replace(old, new))
    got, line = failing()
    path.write_text(text)
    more = sorted({n.split("[")[0] for n in got - base})
    print("CAUGHT" if more else "SURVIVES", what, "|", len(got - base), "|", ", ".join(more), "" if more else line, flush=True)
