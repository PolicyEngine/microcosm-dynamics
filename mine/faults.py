"""Plant one fault at a time and name the tests that fail."""
import re, subprocess, sys
from pathlib import Path

S = "src/populace_dynamics/engine/"
DI, ED = S + "di_entitlement.py", S + "entrant_domains.py"
T = "tests/test_di_entitlement_domains.py"
FAULTS = [
 ("draw by number alone", DI, "out[np.argsort(newcomer, kind=\"stable\")] = rng.random(len(person_ids))", "out[:] = rng.random(len(person_ids))"),
 ("newcomers draw first", DI, "out[np.argsort(newcomer, kind=\"stable\")]", "out[np.argsort(~newcomer, kind=\"stable\")]"),
 ("only the synthetic flag makes a newcomer", DI, "            .isin((ENTRY_KIND_IMMIGRANT, ENTRY_KIND_BIRTH))\n", "            .isin(())\n"),
 ("mortality forgets who joined", DI, "        _newcomers(ordered),\n        np.ones(", "        np.zeros(len(ordered), dtype=bool),\n        np.ones("),
 ("one admission lets everybody in", ED, "    return marked | (newcomer & ~_let_in(frame, process, newcomer, marked))", "    return marked | (newcomer & ~_let_in(frame, process, newcomer, marked).any())"),
 ("the same without kinds", ED, "        return marked | (synthetic & ~let_in)", "        return marked | (synthetic & ~let_in.any())"),
 ("held-out values aren't checked", ED, "                    _refuse_brought_in(entrants[column], column, boolean)\n", ""),
 ("held-out values are erased", ED, "                    _refuse_brought_in(entrants[column], column, boolean)\n", "                    entrants[column] = pd.NA\n"),
 ("false is a value too", ED, "        not (booleans and isinstance(value, (bool, np.bool_)) and not value)\n", "        True\n"),
 ("zero passes for false", ED, "        not (booleans and isinstance(value, (bool, np.bool_)) and not value)\n", "        not (booleans and not value)\n"),
 ("booleans read by type alone", ED, "    for column in columns:\n        values = column.dropna()", "    for column in ():\n        values = column.dropna()"),
 ("a new type is a new value", ED, "not _same_values(old[column], new[column])", "not new[column].equals(old[column])"),
 ("lost people pass if nobody is held out", ED, "            _check_same_people(frame, advanced)\n", ""),
 ("added people pass", ED, "    if given != returned:", "    if given - returned:"),
 ("lost people pass", ED, "    if given != returned:", "    if returned - given:"),
 ("error keeps one argument", DI, "        super().__init__(code, detail)", "        super().__init__(f\"{code}: {detail}\")"),
 ("missing entitlement never asked", DI, "    if guessed.any():", "    if False:"),
 ("births asked too", DI, "    if ENTRY_KIND_COLUMN in frame:\n        guessed", "    if False:\n        guessed"),
 ("the log is written before the checks", DI, "    left_out = _outside_rows(ordered, outside, start_age, year, outside_log)\n", "    left_out = _outside_rows(ordered, outside, start_age, year, outside_log)\n    if outside_log is not None:\n        _add_to_log(outside_log, year, left_out)\n        outside_log = None\n"),
 ("the cell log is written before the warning", DI, "        infeasible = cells.loc", "        if cell_log is not None:\n            cell_log[year] = cells\n        infeasible = cells.loc"),
 ("the schedule keeps the birth year", DI, "    fra_months = _fra_months(births, fra_schedule)\n    return", "    fra_months = _fra_months(_whole_array(birth_year, \"birth_year\"), fra_schedule)\n    return"),
 ("the month before January stays in the year", DI, "        births = births - (first & (month == 1))\n", ""),
 ("the 2nd counts too", DI, "        first = (days == 1)", "        first = (days <= 2)"),
 ("a missing day passes", DI, "        if unsaid and birth_month is not None:", "        if False:"),
 ("a missing day beside no month is refused", DI, "        if unsaid and birth_month is not None:", "        if unsaid:"),
 ("the step forgets the day", DI, "        birth_day=_birth_days(ordered),\n", ""),
 ("the opening forgets the day", DI, "        birth_day=_birth_days(out),\n", ""),
 ("the opening check forgets the day", DI, "            earliest_fra_year = fra_year\n", "            pass\n"),
 ("day 32 passes", DI, "(days > 31)", "(days > 32)"),
]
for name, path, old, new in FAULTS:
    text = Path(path).read_text()
    if text.count(old) != 1:
        print("NOT PLANTED", name, text.count(old)); continue
    Path(path).write_text(text.replace(old, new))
    try:
        done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", T], capture_output=True, text=True, timeout=120)
        failed = sorted(set(re.findall(r"^FAILED \S+?::(\w+)", done.stdout, re.M)))
        print(name, "->", ", ".join(failed[:2]) or "SURVIVES " + done.stdout.strip().splitlines()[-1], f"({len(failed)})")
    except subprocess.TimeoutExpired:
        print(name, "-> TIMEOUT")
    finally:
        Path(path).write_text(text)
