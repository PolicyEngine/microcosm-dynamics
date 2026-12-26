"""Plant one fault at a time and name the tests that fail."""
import re, subprocess, sys
from pathlib import Path

S = "src/populace_dynamics/engine/"
DI, ED = S + "di_entitlement.py", S + "entrant_domains.py"
T = "tests/test_di_entitlement_domains.py"
FAULTS = [
 ("months read before the shift of the year", DI, "    births = _whole_array(birth_year, \"birth_year\")\n    if birth_month is None:", "    births = _whole_array(birth_year, \"birth_year\")\n    early = _fra_months(births, fra_schedule)\n    if birth_month is None:", "    fra_months = _fra_months(births, fra_schedule)\n    return births", "    fra_months = early\n    return births"),
 ("January does not wrap", DI, "np.where(first, (month - 2) % 12 + 1, month)", "np.where(first, np.maximum(month - 1, 1), month)"),
 ("the opening trusts a day without a month", DI, "if months is not None and _birth_days(out) is not None:", "if _birth_days(out) is not None:"),
 ("the opening ignores a known day", DI, "if months is not None and _birth_days(out) is not None:", "if False:"),
 ("award age from the shifted year", DI, "award_age[award] = year - birth_year[award]", "award_age[award] = year - (birth_year[award] - (ordered.get(\"birth_day\", pd.Series(2, index=ordered.index)).eq(1) & ordered.get(\"birth_month\", pd.Series(7, index=ordered.index)).eq(1)).to_numpy()[award])"),
 ("a filled gap is no write", ED, "    if (there != new.notna().to_numpy()).any():\n        return False\n", "    there = there & new.notna().to_numpy()\n"),
 ("held-out count says one", ED, "    kept = sum(\n", "    kept = any(\n", "entrants)", "entrants)"),
 ("entitlement count says one", DI, "f\"{int(inside.sum())} newcomer(s) inside", "f\"{int(inside.any())} newcomer(s) inside"),
 ("a birth is asked beside an immigrant", DI, ".isin((ENTRY_KIND_BIRTH,))", ".isin(())"),
 ("newcomers in reverse", DI, "np.argsort(newcomer, kind=\"stable\")", "np.argsort(~newcomer, kind=\"stable\")"),
 ("residents draw a number each only if needed", DI, "        out[np.argsort(newcomer, kind=\"stable\")] = rng.random(len(person_ids))", "        order = np.argsort(newcomer, kind=\"stable\")\n        order = order[needed[order]]\n        out[order] = rng.random(len(order))"),
 ("the log counts children", DI, "left_out = _outside_rows(ordered, outside,", "left_out = _outside_rows(ordered, outside_process(ordered, \"disability\") & ~entitled,"),
 ("the log is replaced by a second call", DI, "    if earlier is not None and len(earlier):", "    if False:"),
 ("any boolean makes a boolean column", ED, "return all(isinstance(value, (bool, np.bool_)) for value in values)", "return any(isinstance(value, (bool, np.bool_)) for value in values)"),
 ("held-out people erased instead of refused", ED, "                    _refuse_brought_in(entrants[column], column, boolean)\n", "                    entrants[column] = entrants[column].where(entrants[column].isna())\n"),
 ("a refusal only for booleans", ED, "    if kept:\n", "    if kept and booleans:\n"),
 ("lost people unseen when all come back twice", ED, "    _check_person_ids(after[\"person_id\"], \"claiming step's result\")\n", ""),
 ("the mask of the first admission for all", ED, "marked | (newcomer & ~_let_in(frame, process, newcomer, marked))", "marked | (newcomer & ~_let_in(frame, process, newcomer, marked)[0])"),
 ("a missing day counts as the 1st", DI, "first = (days == 1).fillna(False)", "first = (days == 1).fillna(True)"),
 ("the error loses its code when copied", DI, "super().__init__(code, detail)", "super().__init__(f\"{code}: {detail}\")"),
]
for name, path, *pairs in FAULTS:
    text = Path(path).read_text()
    bad = text
    planted = True
    for old, new in zip(pairs[::2], pairs[1::2]):
        if old == new:
            continue
        planted &= bad.count(old) == 1
        bad = bad.replace(old, new)
    if not planted:
        print("NOT PLANTED", name); continue
    Path(path).write_text(bad)
    try:
        done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", T], capture_output=True, text=True, timeout=100)
        failed = sorted(set(re.findall(r"^FAILED \S+?::(\w+)", done.stdout, re.M)))
        print(name, "->", ", ".join(failed[:2]) or "SURVIVES " + done.stdout.strip().splitlines()[-1], f"({len(failed)})", flush=True)
    except subprocess.TimeoutExpired:
        print(name, "-> TIMEOUT", flush=True)
    finally:
        Path(path).write_text(text)
