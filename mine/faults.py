"""Plant one fault at a time, run the tests, and put the file back."""

import re
import subprocess
import sys
from pathlib import Path

HERE = "src/populace_dynamics/income_resources/"
TESTS = (
    "tests/income_resources/test_income_concepts.py",
    "tests/income_resources/test_poverty_status.py",
)
FAULTS = [
    (
        "the rates take the first row's words for the whole year",
        "poverty_status.py",
        "            if word != first:\n",
        "            if False:\n",
    ),
    (
        "only the rule is held against the first row's",
        "poverty_status.py",
        "            if word != first:\n",
        '            if word != first and name == "rule":\n',
    ),
    (
        "two years share one row's words",
        "poverty_status.py",
        "made_by: dict[int, dict[str, Any]] = {year: {} for year in groups}",
        "made_by: dict[int, dict[str, Any]] = dict.fromkeys(groups, {})",
    ),
    (
        "the reading leaves the choice out",
        "income_concepts.py",
        'reading = f"annuity; co-residents: {co_resident_assets}"',
        'reading = "annuity; co-residents: annuity"',
    ),
    (
        "the source is always the published one",
        "poverty_status.py",
        "                thresholds.source, index=who.index, dtype=object\n",
        "                load_thresholds().source,\n"
        "                index=who.index,\n"
        "                dtype=object,\n",
    ),
]


def failing():
    done = subprocess.run(
        [
            *(sys.executable, "-m", "pytest", "-q", "-rfE", "--tb=no"),
            *("-p", "no:cacheprovider", *TESTS),
        ],
        capture_output=True,
        text=True,
    )
    names = re.findall(r"^(?:FAILED|ERROR) \S+?::(.+?)(?: - .*)?$", done.stdout, re.M)
    return names, done.stdout.strip().splitlines()[-1]


names, last = failing()
print("no fault:", names, last, flush=True)
for name, file, old, new in FAULTS:
    path = Path(HERE + file)
    good = path.read_text(encoding="utf-8")
    assert good.count(old) == 1, name
    path.write_text(good.replace(old, new), encoding="utf-8")
    names, last = failing()
    print(f"FAULT {name}\n  caught by {names}\n  {last}", flush=True)
    path.write_text(good, encoding="utf-8")
