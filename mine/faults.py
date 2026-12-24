"""Put faults into the module one at a time; run the tests as they were (before) and as they are (after)."""
import re, subprocess, sys, time
from pathlib import Path
MODULE = Path("src/populace_dynamics/open_population/population_gate_cells.py")
AFTER = "tests/open_population/test_population_gate_cells.py"
BEFORE = "mine/before.py"
CLEAN = MODULE.read_text()
START = time.time()
EDGE = "np.searchsorted(lasts, entry_year)"
FIVE = [  # the checker's five planted faults
    ("the census reference's sexes swapped", "_age_sex_cell(sex, age, top_age)[order], weights=count[order]", "_age_sex_cell(1 - sex, age, top_age)[order], weights=count[order]", "test_census_counts_stay_with_their_age_and_sex"),
    ("census counts beside the wrong rows", "weights=count[order]", "weights=count", "test_census_counts_stay_with_their_age_and_sex"),
    ("a period's last year in the next period", EDGE, "np.searchsorted(lasts[:-1], entry_year, side='right')", "test_a_period_holds_its_first_and_its_last_year"),
    ("natives who came and left as immigrants", "rows = rows.assign(entry_year=year)", "rows = rows.assign(entry_year=year, foreign_born=True)", "test_natives_who_come_are_no_immigrants"),
    ("entrants without person_id not refused by name", 'if "person_id" not in cohort:', "if False:", "test_needed_columns_stop_a_census_day"),
]
BRIEF = [  # the brief's five, by its named tests
    ("December read as April", "    if (day.month, day.day) == rule.slice_day:", "    if day:", "test_census_day_by_hand"),
    ("the short stay lost", "    if passing is not None:", "    if passing is None:", "test_somebody_who_came_and_left_counts"),
    ("an entry year makes an immigrant", "    people = people[people[FOREIGN_BORN_COLUMN]]", "    people = people[people['entry_year'].notna() | people[FOREIGN_BORN_COLUMN]]", "test_entry_year_makes_nobody_an_immigrant"),
    ("no entry year is the first period", "np.isnan(entry_year), len(lasts),", "np.isnan(entry_year), 0,", "test_unknown_entry_year_keeps_its_line"),
    ("institutions left out", "    return pd.concat(parts).sort_index()", "    return pd.concat(parts).sort_index().query('stratum != 1')", "test_institutions_stay_in_their_cell"),
]
MORE = [
    ("nullable booleans refused", 'if values.dtype.kind != "b" and not all(', "if not values.dtype == bool and not all(type(v) is str for v in values) and not all("),
    ("nullable booleans refused outright", "    if values.isna().any():\n        raise InvalidRunRows", "    if values.isna().any() or str(values.dtype) == 'boolean':\n        raise InvalidRunRows"),
    ("nullable ages refused", "    if values.isna().any():\n        raise refusal", "    if values.isna().any() or str(values.dtype) == 'Int64' and what == 'an age':\n        raise refusal"),
    ("IDs kept in their own type", 'pd.Index(frame["person_id"].to_numpy(), name="person_id")', 'pd.Index(frame["person_id"], name="person_id")'),
    ("leavers of any year", "        elif event.year == year:\n", "        elif event.kind not in ADDITION_KINDS:\n"),
    ("arrivals of any year", "if event.year == year and event.kind in ADDITION_KINDS:", "if event.kind in ADDITION_KINDS:"),
    ("a period's first year in the one before", EDGE, "np.searchsorted([x + 1 for x in lasts[:-1]], entry_year)"),
    ("births of any year", "if event.year == year and event.kind is PopulationEventKind.BIRTH", "if event.kind is PopulationEventKind.BIRTH"),
    ("the census's last age lost", "ages = age[order][sex[order] == place]", "ages = age[order][sex[order] == place]; count[age == age.max()] = 0"),
    ("the short stay's entry year a year early", "rows = rows.assign(entry_year=year)", "rows = rows.assign(entry_year=year - 1)"),
    ("the last slice for a year before the start", "if not 0 <= place < len(slices):", "if not place < len(slices):"),
]


def run(tests):
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=line", tests], capture_output=True, text=True)
    return done.returncode, sorted(set(re.findall(r"^FAILED \S+::(\w+)", done.stdout, re.M))), done.stdout.strip().splitlines()[-1]


bad = 0
for tests in (BEFORE, AFTER):
    code, failed, last = run(tests)
    print("clean", tests, code, last)
    bad |= code != 0
if bad:
    sys.exit("a clean run fails, so no fault proves anything")
counts = {"before": 0, "after": 0}
for label, faults in (("FIVE", FIVE), ("BRIEF", BRIEF), ("more", [(*f, None) for f in MORE])):
    for name, old, new, test in faults:
        if time.time() - START > 700:
            print("NO TIME", name); bad = 1; continue
        if CLEAN.count(old) != 1:
            print("NOT PLACED", name, CLEAN.count(old)); bad = 1; continue
        MODULE.write_text(CLEAN.replace(old, new))
        try:
            b, a = run(BEFORE), run(AFTER)
        finally:
            MODULE.write_text(CLEAN)
        if label == "FIVE":
            counts["before"] += b[0] == 1; counts["after"] += a[0] == 1 and test in a[1]
            bad |= not (a[0] == 1 and test in a[1])
        if label == "BRIEF":
            bad |= not (a[0] == 1 and test in a[1])
        print(f"{label} | {name} | before: {'caught by ' + ', '.join(b[1][:3]) if b[0] == 1 else 'SURVIVED' if b[0] == 0 else b} | after: {'caught by ' + ', '.join(a[1][:6]) if a[0] == 1 else 'SURVIVED' if a[0] == 0 else a}")
print("the checker's five:", counts)
code, failed, last = run(AFTER)
print("clean again", code, last)
sys.exit(int(bool(bad or code)))
