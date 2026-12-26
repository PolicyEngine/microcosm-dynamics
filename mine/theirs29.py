"""Plant one fault after another, run the named test, and take it out."""
import subprocess, sys
from pathlib import Path
import os
W = Path(os.environ.get("KIT", Path.cwd()))
SRC = W / "src/populace_dynamics/open_population/origins.py"
P = "test_the_child_of_2026"
FAULTS = {
 "unknown_as_0": ('            (n for n, share in left[children] if share > number), children\n', '            (n for n in (0,)), children\n', "test_births_so_far and 12"),
 "middle": ("first + (number * years >> 64)", "first + years // 2", "test_the_year_of_entry"),
 "not_cut": ("first, last = max(span[0], birth), min(span[1], _START)", "first, last = span[0], min(span[1], _START)", "test_the_year_of_entry"),
 "stepchild": ("if parent is not None and (child, parent) not in step\n", "if parent is not None\n", "test_births_so_far and 14"),
 "all_shares": ("left[children] = _running(rule.shares, children)", "left[children] = _running(rule.shares, 0)", "test_births_so_far and 13"),
 "survey_entry": ("    new = {name: column for name, column in cells.items() if name not in there}\n    return _with(cohort, new), births.counts", "    new = {name: column for name, column in cells.items() if name not in there}\n    new[\"entry_year\"] = [2010] * count\n    return _with(cohort, new), births.counts", "test_the_arrival_of_2027"),
 "month_here": ('"birth_month": [month % 12 + 1 for month in months],', '"birth_month": [1 + (word(seed, "birth_month", child) * 12 >> 64) for child in children],', P),
 "household": ('            for name in ("race_hispanic_origin", "stratum")\n        },\n', '            for name in ("race_hispanic_origin", "stratum")\n        },\n        "stratum": [_HOUSEHOLD] * count,\n', P),
 "claimed_missing": ("            for name, cell in FIRST_CELLS[group].items()\n        },\n    }\n    out =", "            for name, cell in FIRST_CELLS[group].items()\n            if name != \"claimed\"\n        },\n    }\n    out =", P),
 "markers_false": ("            for name, cell in FIRST_CELLS[group].items()\n        },\n    }\n    out =", "            for name, cell in FIRST_CELLS[group].items()\n        },\n        **({n: [False] * count for n in _MARKERS} if \"admitted\" in others else {}),\n    }\n    out =", "test_the_childs_markers"),
 "by_place": ('number = word(seed, "births_so_far", person, draw=draw)', 'number = word(seed, "births_so_far", place, draw=draw)', "test_drawn_rosters and 0"),
 "own_dead_father": ("            if second[place] is None:\n                second[place] = dead\n", "", "test_a_father_who_dies"),
 "own_50_too": ("or age > _LAST_BIRTH:", "or age > _LAST_BIRTH + 1:", "test_the_edges_of_the_ages"),
 "own_share_edge": ("if n >= least and share]", "if n > least and share]", "test_births_so_far or test_a_share_of_zero"),
 "own_new_as_married": ('"spouse_absent" if status == "married" and not link else None', '"spouse_absent" if not link else None', "test_the_family_that_arrives or test_mia"),
 "own_possible_ignored": ("found = \"drawn_possible_child\" if possible else \"counted\"", "found = \"counted\"", "test_births_so_far or test_who_was_counted"),
 "own_leap_day": ("days = (date(year + 1, 1, 1) - first).days", "days = 31", "test_birth_dates_of_arrivals"),
 "bare_array_child": ('return values.astype("object" if text else kind)\n', 'return values.astype("object" if text else kind).array\n', P + " or test_a_year_without_a_child"),
 "bare_array_new": ("            name: _column(name, column, table.index)\n", "            name: _column(name, column, table.index).array\n", "test_new_columns_have_the_types"),
 "own_draw_births": ('word(seed, "births_so_far", person, draw=draw)', 'word(seed, "births_so_far", person)', "test_each_draw_and_each_seed"),
 "own_draw_day": ('word(seed, "birth_day", child, draw=draw)', 'word(seed, "birth_day", child)', "test_each_draw_and_each_seed"),
 "own_draw_date": ('word(seed, "birth_date", person, draw=draw)', 'word(seed, "birth_date", person)', "test_each_draw_and_each_seed"),
 "own_end_of_span": ("min(span[1], _START)", "span[1]", "test_a_span_ends_with_the_start or test_more_years"),
 "own_step_possible": ("                and (child, person) not in step\n", "", "test_whose_the_child"),
 "own_known_again": ("if parity[place] is not None or sex", "if sex", "test_what_is_known_already"),
 "own_school_age": ("age < education_from", "age <= education_from", "test_the_facts_of_the_start"),
 "own_two_cohorts": ("        _persons(pd.concat(everybody, ignore_index=True))\n", "        pass\n", "test_what_arrival_facts_refuses"),
 "own_mother_by_place": ("mothers = [row_of.get(one) for one in _people(born[\"parent_person_id\"])]", "mothers = sorted(row_of.get(one) for one in _people(born[\"parent_person_id\"]))", "test_births_in_any_order"),
 "own_fifteen": ("_FIRST_BIRTH <= age - younger <= _LAST_BIRTH", "_FIRST_BIRTH < age - younger <= _LAST_BIRTH", "test_whose_the_child"),
}
names = sys.argv[1:] or list(FAULTS)
for name in names:
    old, new, test = FAULTS[name]
    whole = SRC.read_text()
    if whole.count(old) != 1: print(name, "NOT PLANTED:", whole.count(old)); continue
    try:
        SRC.write_text(whole.replace(old, new))
        run = subprocess.run(([sys.executable, "-B"] if os.environ.get("DIRECT") else [str(W / "scratch/run.sh"), "fault"]) + ["-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:xdist", "-p", "no:warnings", "--tb=line", "-k", test, "tests/open_population/test_origins.py"], capture_output=True, text=True)
    finally:
        SRC.write_text(whole)
    out = (run.stdout + run.stderr).strip().splitlines()
    failed = [l.split("::")[-1][:90] for l in out if l.startswith("FAILED")]
    print(f"{name}: exit {run.returncode}; {out[-1][:120] if out else ''}; {failed[:3]}", flush=True)
