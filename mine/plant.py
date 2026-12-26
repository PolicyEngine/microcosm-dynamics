"""Plant one fault after another in memory, and name the tests that fail.

plant.py PIECE 3,4,5: these faults of the piece's list.
W's files are read and never written.
"""
import contextlib
import importlib
import io
import sys
import types
from pathlib import Path

import pytest

ROOT = Path.cwd()
PACKAGE = "populace_dynamics"
M708, T708 = "two_ratio_mortality_check", "tests/test_two_ratio_mortality_check.py"
SURVEY, BANDED = "survey_exposure", "banded_mortality"
TS, TB = "tests/test_survey_exposure.py", "tests/test_banded_mortality.py"

FAULTS = {
    "708": [
        ("the oldest group begins after 65", M708, T708, "", "    old = _AGES >= _OLD_AGE_GROUP_START\n", "    old = _AGES > _OLD_AGE_GROUP_START\n"),
        ("the cohort doesn't grow older", M708, T708, "", "                    age = start_age + k\n", "                    age = start_age\n"),
        ("a probability above one passes", M708, T708, "", "    bad = ~((array > 0) & (array <= 1))\n", "    bad = ~(array > 0)\n"),
        ("a repeated age passes", M708, T708, "", '        ("age_repeated", ages[ages.duplicated()].tolist(), "two rows for"),\n', ""),
        ("the tables take the years as they come", M708, T708, "", "    years = sorted(set(_whole_years(years)))\n", "    years = list(dict.fromkeys(_whole_years(years)))\n"),
        ("a missing sex in one year passes", M708, T708, "", "            if (year, sex) not in tables:\n", "            if False:\n"),
        ("the mask of a number is dropped", M708, T708, "", "    if isinstance(values, np.ma.MaskedArray):\n", "    if False:\n"),
        ("the cap has the other sign", M708, T708, "", "np.log(np.minimum(1.0, b * r) / (b * r))", "np.log((b * r) / np.minimum(1.0, b * r))"),
        ("the message keeps one base year", M708, T708, "", "its ratios start from {method.base_year}", "its ratios start elsewhere"),
        ("the method's base year is compared as it comes", M708, T708, "", "    if _whole(method.base_year) != _METHOD_TABLE_YEAR:\n", "    if method.base_year != _METHOD_TABLE_YEAR:\n"),
        ("the realized base year isn't asked", M708, T708, "", "    if _whole(realized.base_year) != _METHOD_TABLE_YEAR:\n", "    if False:\n"),
        ("lengths of time are probabilities", M708, T708, "", '    if array.dtype.kind in "mM":\n', "    if False:\n"),
    ],
    "759": [
        ("the range ends with the stretch", SURVEY, TS, "", "    reaching = _new_year(_year_of(end - 1) + 1)\n", "    reaching = end\n"),
        ("an overlap passes", SURVEY, TS, "", '    if (rows["end"] > later).any():\n', "    if False:\n"),
        ("a death in the interview year is refused", SURVEY, TS, "", '    if (rows["last_year"] < rows["start"].dt.year).any():\n', '    if (rows["last_year"] <= rows["start"].dt.year).any():\n'),
        ("the death counts at the first piece", SURVEY, TS, "", '        at_risk["dies"] & at_risk["last"], at_risk["piece_weight"], 0.0\n', '        at_risk["dies"] & at_risk["first"], at_risk["piece_weight"], 0.0\n'),
        ("survivors keep the whole weight", SURVEY, TS, "", '    living = rows["weight"] - dying\n', '    living = rows["weight"] + 0 * dying\n'),
        ("a part of a year is an age of a cell", SURVEY, TS, "", "    known = (age >= 0) & (age == np.floor(age)) & np.isfinite(age)\n", "    known = (age >= 0) & np.isfinite(age)\n"),
        ("an age below zero is one of a cell", SURVEY, TS, "", "    known = (age >= 0) & (age == np.floor(age)) & np.isfinite(age)\n", "    known = (age == np.floor(age)) & np.isfinite(age)\n"),
        ("the known age isn't compared", SURVEY, TS, "", '        if not np.array_equal(_numbers(interviews["age"]), age):\n', '        if not np.isfinite(_numbers(interviews["age"])).all():\n'),
        ("years run backwards", SURVEY, TS, "", '    if (rows["first_year"] > rows["last_year"]).any():\n', "    if False:\n"),
        ("a band ends at 120 for everybody", SURVEY, TS, "", "top = math.inf if upper == previous and upper >= 120 else upper\n", "top = upper\n"),
        ("the wrapper refuses texts", BANDED, TB, "", '    if (\n        kind in "mMc"\n', '    if (\n        kind in "mMcO"\n'),
        ("a missing age is only NaN", BANDED, TB, "", "    if pd.isna(values).any():\n", "    if any(isinstance(v, float) and v != v for v in values):\n"),
    ],
}


class Failed:
    def __init__(self):
        self.names, self.passed = [], 0

    def pytest_runtest_logreport(self, report):
        if report.failed:
            self.names.append(report.nodeid.split("::")[-1])
        elif report.when == "call" and report.passed:
            self.passed += 1


def run(name, module, tests, chosen, old, new):
    path = ROOT / "src" / PACKAGE / f"{module}.py"
    text = path.read_text(encoding="utf-8")
    assert text.count(old) == 1, (name, text.count(old))
    if name == "nothing":
        new = old
    full = f"{PACKAGE}.{module}"
    made = types.ModuleType(full)
    made.__file__ = str(path)
    made.__package__ = PACKAGE
    sys.modules[full] = made
    exec(compile(text.replace(old, new), str(path), "exec"), made.__dict__)
    setattr(importlib.import_module(PACKAGE), module, made)
    for loaded in list(sys.modules):
        if loaded.split(".")[-1] == Path(tests).stem:
            del sys.modules[loaded]
    seen = Failed()
    log = io.StringIO()
    with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
        code = pytest.main(
            ["-q", "-p", "no:cacheprovider", "-p", "no:xdist", "-p", "no:warnings",
             "--assert=plain", "--tb=no", "--maxfail=1", tests],
            plugins=[seen],
        )
    verdict = "CAUGHT" if seen.names else "SURVIVED"
    if not seen.names and not seen.passed:
        verdict = f"NO TEST RAN ({code}) {log.getvalue()[-300:]}"
    print(f"{verdict} | {name} | {seen.names[:2]} | passed before {seen.passed}", flush=True)


piece, chosen = sys.argv[1], [int(number) for number in sys.argv[2].split(",")]
for number, fault in enumerate(FAULTS[piece]):
    if number in chosen:
        print(f"{number:2} ", end="")
        run(*fault)
