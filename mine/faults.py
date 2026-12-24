"""Put faults into the module one at a time and see which tests fail."""
import re, subprocess, sys, time
from pathlib import Path
MODULE = Path("src/populace_dynamics/open_population/population_gate_cells.py")
TESTS = "tests/open_population/test_population_gate_cells.py"
CLEAN = MODULE.read_text()
START = time.time()

FAULTS = [
    ("December read as April", "    if (day.month, day.day) == rule.slice_day:", "    if True:", "test_census_day_by_hand"),
    ("the short stay lost", "    if passing is not None:", "    if False:", "test_somebody_who_came_and_left_counts"),
    ("natives and newborns with an entry year counted", "    people = people[people[FOREIGN_BORN_COLUMN]]",
     "    people = people[people[FOREIGN_BORN_COLUMN] | people['entry_year'].notna()]", "test_entry_year_makes_nobody_an_immigrant"),
    ("unknown entry year in the first period", "np.isnan(entry_year), len(lasts),", "np.isnan(entry_year), 0,", "test_unknown_entry_year_keeps_its_line"),
    ("institutions left out", "    return pd.concat(parts).sort_index()", "    return pd.concat(parts).sort_index().query('stratum != 1')", "test_institutions_stay_in_their_cell"),
]
MORE = [
    ("leap year forgotten", "366 if isleap(day.year) else 365", "365"),
    ("every year a leap year", "366 if isleap(day.year) else 365", "366"),
    ("day not yet over", "day.timetuple().tm_yday /", "(day.timetuple().tm_yday - 1) /"),
    ("short stay once", "both=2 * gone * (1 - gone)", "both=gone * (1 - gone)"),
    ("short stay a quarter of the year", "both=1 / 3", "both=1 / 4"),
    ("leavers counted all year", "came=1 / 2, left=1 / 2", "came=1 / 2, left=1"),
    ("came and left swapped", "people, came=gone, left=1 - gone,", "people, came=1 - gone, left=gone,"),
    ("least counts leavers", "came=0, left=0, both=0", "came=0, left=1, both=0"),
    ("least counts arrivals", "came=0, left=0, both=0", "came=1, left=0, both=0"),
    ("most is the value", '"most": total(weight)', '"most": total(weight * counted)'),
    ("arrivals a year too old", "after[\"age\"] = ages - ~born", "after[\"age\"] = np.where(after.index.isin(before.index), ages - 1, ages)"),
    ("nobody has a birthday", "_age_sex_cell(sex, age + 1, top_age),", "_age_sex_cell(sex, age, top_age),"),
    ("gaps in numbers pass", "    if values.isna().any():\n        raise refusal", "    if False:\n        raise refusal"),
    ("a person twice", 'if frame["person_id"].duplicated().any():', "if False:"),
    ("foreign_born gaps pass", "    if values.isna().any():\n        raise InvalidRunRows", "    if False:\n        raise InvalidRunRows"),
    ("an empty table", "    if not len(age):", "    if False:"),
    ("minus records", "if not _is_integer(min_records) or min_records < 0:", "if False:"),
    ("float years in a period", "or not (first is None or _is_integer(first))", "or False"),
    ("a period backwards", "or (first is not None and last < first)", "or False"),
    ("everybody young until December", "for share in (1 - gone, gone)", "for share in (1, 0)"),
    ("birthday shares swapped", "for share in (1 - gone, gone)", "for share in (gone, 1 - gone)"),
    ("no kind check", 'if kind != "gate":', "if False:"),
    ("no entrant weight check", 'if read["weight"].tolist() != [entered[person] for person in read.index]:', "if False:"),
    ("missing short stays ignored", "if len(read) != len(stays):", "if False:"),
    ("no check of stayers", "if not before[kept].equals(after[already]):", "if False:"),
    ("a newborn of any age", "if ages[born].any() or", "if"),
    ("age 0 arrivals pass", 'or (after["age"] < 0).any():', "or False:"),
    ("gaps between periods pass", "first != start\n", "False\n"),
    ("any last period", "if start != year + 1:", "if False:"),
    ("entry after the year passes", "if (entry_year > lasts[-1]).any():", "if False:"),
    ("few records count", "elif records.sum() < min_records:", "elif False:"),
    ("one record too strict", "elif records.sum() < min_records:", "elif records.sum() <= min_records:"),
    ("eligible zero passes", "if compared and not value > 0:", "if False:"),
    ("unit ignored", "_UNITS[unit] * np.bincount", "np.bincount"),
    ("open group above the table", "if top_age > age.max():", "if False:"),
    ("unknown cells set aside", "    if unknown:\n", "    if False:\n"),
    ("blank reasons", "if not all(\n        type(reason) is str and reason.strip()", "if not all(\n        True or reason.strip()"),
    ("a clock on the day", "if type(day) is not date:", "if False:"),
    ("unknown stratum is a household", 'unknown = STRATA.index("unknown")', "unknown = 0"),
    ("missing stratum value is a household", 'values.where(values.notna(), "unknown")', 'values.where(values.notna(), "household")'),
    ("half ages pass", "if (numbers != np.floor(numbers)).any():", "if False:"),
    ("negative numbers pass", "or (numbers < 0).any():", "or False:"),
    ("text and booleans pass", 'if values.dtype.kind not in "iuf" and not all(', "if False and not all("),
    ("variance dropped", "variance.append(spread)", "variance.append(0.0)"),
    ("every cell a log ratio", '"log_ratio" if compared else "difference"', '"log_ratio"'),
    ("another slice day", "or self.slice_day != SLICE_DAY:", "or False:"),
    ("any universe", "if universe is not ControlUniverse.RESIDENT_ROSTER:", "if False:"),
    ("any repeat", "if not _is_integer(repeat) or repeat < 0:", "if False:"),
    ("any source", "if source not in VALUE_SOURCES:", "if False:"),
    ("booleans not needed", 'if values.dtype.kind != "b" and not all(', "if False and not all("),
    ("ages repeat", "if not np.array_equal(ages, np.arange(len(age) / 2)):", "if False:"),
]


def run(*args):
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=line", *args], capture_output=True, text=True)
    failed = sorted(set(re.findall(r"^FAILED \S+::(\w+)", done.stdout, re.M)))
    return done.returncode, failed, done.stdout.strip().splitlines()[-1]


code, failed, last = run(TESTS)
print("clean:", code, failed, last)
if code:
    sys.exit("the clean file fails, so no fault proves anything")
for name, old, new, test in FAULTS:
    if CLEAN.count(old) != 1:
        print("NOT PLACED", name, CLEAN.count(old)); continue
    MODULE.write_text(CLEAN.replace(old, new))
    code, failed, last = run(TESTS)
    MODULE.write_text(CLEAN)
    print("CAUGHT" if code == 1 and test in failed else "MISSED", "|", name, "|", test, "| all:", ", ".join(failed), "|", last)
print("--- more faults, whole file, first failure")
for name, old, new in MORE:
    if time.time() - START > 700:
        print("no time for", name); continue
    if CLEAN.count(old) != 1:
        print("NOT PLACED", name, CLEAN.count(old)); continue
    MODULE.write_text(CLEAN.replace(old, new))
    code, failed, last = run("-x", TESTS)
    MODULE.write_text(CLEAN)
    print("caught" if code == 1 and failed else "SURVIVED", "|", name, "|", code, ", ".join(failed))
again = run(TESTS)
print("clean again:", again[0], again[2])
