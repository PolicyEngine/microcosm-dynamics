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
        ("nothing", M708, T708, "ratio_of_each_age_group or order_of_the_rows", "np.log(b / n)", ""),
        ("ages keep their category", M708, T708, "order_of_categories",
         "        age=[math.nan if age is None else age for age in ages],\n", "        age=cells['age'],\n"),
        ("ages are used by their row, not sorted", M708, T708, "order_of_the_rows",
         '    return rows.sort_values("age")\n', "    return rows\n"),
        ("rows without a year are dropped", M708, T708, "row_without_a_year",
         "    years = [_whole(year) for year in cells[\"year\"].tolist()]\n",
         "    cells = cells[[_whole(year) is not None for year in cells['year'].tolist()]]\n    years = [_whole(year) for year in cells[\"year\"].tolist()]\n"),
        ("rows without a sex are dropped", M708, T708, "row_without_a_known_sex",
         "    years = [_whole(year) for year in cells[\"year\"].tolist()]\n",
         "    cells = cells[[isinstance(s, str) and s in _SEXES for s in cells['sex'].tolist()]]\n    years = [_whole(year) for year in cells[\"year\"].tolist()]\n"),
        ("2012.5 is read as 2012", M708, T708, "row_without_a_year",
         "    return int(number) if number.is_integer() else None\n", "    return int(number) if math.isfinite(number) else None\n"),
        ("true counts as one", M708, T708, "row_without_a_year or not_a_whole_number or unusable_realized",
         "_NO_NUMBER = (str, bytes, bool, np.bool_)\n", "_NO_NUMBER = (str, bytes)\n"),
        ("a text counts as a number", M708, T708, "unusable_realized or masked_and_missing",
         "_NO_NUMBER = (str, bytes, bool, np.bool_)\n", "_NO_NUMBER = (bool, np.bool_)\n"),
        ("only words refuse a source", M708, T708, "not_listed_as_realized",
         "    if listed not in _REALIZED_SOURCES[kind]:\n", "    if 'projected' in str(source):\n"),
        ("one list for both kinds of number", M708, T708, "not_listed_as_realized",
         "    if listed not in _REALIZED_SOURCES[kind]:\n", "    if listed not in sum(_REALIZED_SOURCES.values(), ()):\n"),
        ("a name only has to begin right", M708, T708, "not_listed_as_realized",
         "    if listed not in _REALIZED_SOURCES[kind]:\n", "    if not str(listed).startswith(_REALIZED_SOURCES[kind]):\n"),
        ("2025's provisional rate is listed", M708, T708, "not_listed_as and provisional",
         '"tr2026_v_a1_preliminary"),\n', '"tr2026_v_a1_preliminary", "tr2026_v_a1_provisional"),\n'),
        ("2023's preliminary rate isn't listed", M708, T708, "every_source_of_the_loader or listed_sources",
         '"tr2026_v_a1_preliminary"),\n', "),\n"),
        ("a projection has the reason of an unknown name", M708, T708, "projected_probabilities or not_listed_as",
         "    if listed in _PROJECTED_SOURCES[kind]:\n", "    if False:\n"),
        ("a missing line beside named ones passes", M708, T708, "beside_named",
         "            _check_source(sources.get(f\"{year} {name}\"), kind, year, name)\n",
         "            if f'{year} {name}' in sources:\n                _check_source(sources[f\"{year} {name}\"], kind, year, name)\n"),
        ("the loader doesn't check the rates' names", M708, T708, "name_that_is_new",
         '        _check_source(origin.source, "rate", year, group)\n', ""),
        ("the base year's sources aren't checked", M708, T708, "not_listed_as_realized or beside_named",
         "    for year in (base_year, *years):\n", "    for year in years:\n"),
        ("ratios from any base year pass", M708, T708, "another_base_year or base_year_is",
         "    if _whole(method.base_year) != _METHOD_TABLE_YEAR:\n", "    if False:\n"),
        ("a pair can have three values", M708, T708, "have_to_be_a_pair or first_and_a_last",
         "    return found if len(found) == 2 else None\n", "    return found[:2] if len(found) >= 2 else None\n"),
        ("a text of two digits is a pair", M708, T708, "have_to_be_a_pair",
         "    if isinstance(values, (str, bytes, Mapping, Set)):\n", "    if isinstance(values, (str, Mapping, Set)):\n"),
        ("a list with a text becomes a list of texts", M708, T708, "masked_and_missing",
         "dtype=None if is_array else object)", "dtype=None)"),
        ("an empty table passes", M708, T708, "without_rows",
         "    if cells.empty:\n", "    if False:\n"),
        ("bands weigh by the method's survivors", M708, T708, "band_weighs",
         "period_life_table(q, f0=0.0)", "period_life_table(p, f0=0.0)"),
        ("the cohort's difference is reversed", M708, T708, "cohort_grows",
         '"difference": shares[0] - shares[1]', '"difference": shares[1] - shares[0]'),
        ("the age pattern has the method's ratio", M708, T708, "ratio_of_each_age_group",
         'np.log(n * realized_ratio / q)', 'np.log(n * r / q)'),
        ("the old group begins at 66", M708, T708, "ratio_of_each_age_group",
         "    old = _AGES >= _OLD_AGE_GROUP_START\n", "    old = _AGES > _OLD_AGE_GROUP_START\n"),
        ("the base table's logarithm is reversed", M708, T708, "ratio_of_each_age_group",
         'np.log(b / n)', 'np.log(n / b)'),
        ("numpy's times count as numbers", M708, T708, "row_without_a_year or years_to_compare",
         "_NO_NUMBER += (np.datetime64, np.timedelta64, np.complexfloating)\n", "_NO_NUMBER += (np.complexfloating,)\n"),
        ("repeats are asked before unknown ages", M708, T708, "extra_rows_without_an_age",
         '        ("age_unknown", ages[~ages.isin(_AGES)].tolist(), "a row for"),\n        ("age_repeated", ages[ages.duplicated()].tolist(), "two rows for"),\n',
         '        ("age_repeated", ages[ages.duplicated()].tolist(), "two rows for"),\n        ("age_unknown", ages[~ages.isin(_AGES)].tolist(), "a row for"),\n'),
        ("numpy's complex numbers count as numbers", M708, T708, "row_without_a_year or years_to_compare",
         "_NO_NUMBER += (np.datetime64, np.timedelta64, np.complexfloating)\n", "_NO_NUMBER += (np.datetime64, np.timedelta64)\n"),
    ],
    "759": [
        ("death years are converted by pandas", SURVEY, TS, "half_a_range or two_missing",
         "        values = _numbers(deaths[column])\n",
         "        values = pd.to_numeric(deaths[column], errors='coerce').to_numpy(dtype=np.float64, na_value=np.nan)\n"),
        ("missing is asked after the conversion", SURVEY, TS, "half_a_range or two_missing",
         "        deaths[column].isna().to_numpy()\n",
         "        np.isnan(pd.to_numeric(deaths[column], errors='coerce').to_numpy(dtype=np.float64, na_value=np.nan))\n"),
        ("half a range passes", SURVEY, TS, "half_a_range",
         "    if (first != last).any():\n", "    if False:\n"),
        ("infinity is a year", SURVEY, TS, "year_of_death_is",
         "        whole = np.isfinite(values) & (values == np.floor(values))\n", "        whole = values == np.floor(values)\n"),
        ("true is a number", SURVEY, TS, "year_of_death_is or weight_is",
         "    no_number = (bool, np.bool_)\n", "    no_number = ()\n"),
        ("ages are compared as they come", SURVEY, TS, "missing_age",
         '_numbers(interviews["age"])', 'interviews["age"].to_numpy()'),
        ("a missing age passes", SURVEY, TS, "missing_age",
         "        if not np.array_equal(_numbers(interviews[\"age\"]), age):\n",
         "        given = _numbers(interviews[\"age\"])\n        if (np.isfinite(given) & (given != age)).any():\n"),
        ("years are sorted before the check", SURVEY, TS, "years_of_the_table",
         "    years = list(years)\n", "    years = sorted(set(years))\n"),
        ("chances compare ages as they come", SURVEY, TS, "chances_read",
         "            band = band & (age >= lower) & (age <= top)\n",
         "            band = band & cells['age'].between(lower, min(top, 120)).to_numpy()\n"),
        ("chances drop a cell without a key", SURVEY, TS, "no_band_would",
         "    if not (known & cells[\"sex\"].isin(table.sexes).to_numpy()).all():\n", "    if False:\n"),
        ("chances let an unknown sex go", SURVEY, TS, "no_band_would and sex and male",
         "    if not (known & cells[\"sex\"].isin(table.sexes).to_numpy()).all():\n", "    if not known.all():\n"),
        ("a range counts its days before the interview", SURVEY, TS, "begins_before_the_interview",
         "    rows.loc[dated.index, \"share\"] = share / (after - first)\n",
         "    rows.loc[dated.index, \"share\"] = share / (after - _new_year(dated['first_year'].to_numpy()))\n"),
        ("the wrapper limits ages as they come", BANDED, TB, "its_number_in_every_form",
         'np.minimum(_ages(frame["age"]), top)', 'frame["age"].clip(upper=top)'),
        ("the wrapper reads a missing age as 0", BANDED, TB, "missing_age",
         "    if pd.isna(values).any():\n        raise ValueError(\"an age is missing\")\n",
         "    values = np.where(pd.isna(values), 0, values)\n"),
        ("the wrapper takes infinity and dates", BANDED, TB, "not_an_age",
         "        raise ValueError(refusal)\n    try", "        pass\n    try"),
        ("the wrapper stops a year above the last band", BANDED, TB, "above_the_last or last_band_is",
         "            top = self.model.bands[-1][1]\n", "            top = self.model.bands[-1][1] + 1\n"),
        ("the wrapper stops at the first band", BANDED, TB, "above_the_last or up_to_the_last",
         "            top = self.model.bands[-1][1]\n", "            top = self.model.bands[0][1]\n"),
        ("numpy's times are numbers", SURVEY, TS, "year_of_death_is or weight_is or age_that_fits",
         "    no_number += (np.datetime64, np.timedelta64, np.complexfloating)\n", "    no_number += (np.complexfloating,)\n"),
        ("the wrapper takes numpy's times", BANDED, TB, "not_an_age",
         '        or (kind == "O" and any(isinstance(age, no_age) for age in values))\n', ""),
        ("numpy's complex numbers are numbers", SURVEY, TS, "year_of_death_is",
         "    no_number += (np.datetime64, np.timedelta64, np.complexfloating)\n", "    no_number += (np.datetime64, np.timedelta64)\n"),
        ("a weight's complex number is one", SURVEY, TS, "weight_is",
         "    no_number += (np.datetime64, np.timedelta64, np.complexfloating)\n", "    no_number += (np.datetime64, np.timedelta64)\n"),
        ("the wrapper takes numpy's complex numbers", BANDED, TB, "not_an_age",
         "    no_age = (np.datetime64, np.timedelta64, np.complexfloating)\n", "    no_age = (np.datetime64, np.timedelta64)\n"),
        ("the wrapper rounds a part of a year up", BANDED, TB, "part_of_a_year",
         "        return values.astype(np.int64)\n", "        return np.ceil(values.astype(np.float64)).astype(np.int64)\n"),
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
             "--assert=plain", "--tb=no", "--maxfail=1", "-k", chosen, tests],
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
