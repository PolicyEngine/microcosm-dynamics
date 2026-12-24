"""Faults that the builder's list lacks. Each line: caught or not, and by which tests."""
import re, subprocess, sys
from pathlib import Path
CODE = Path("src/populace_dynamics/from_2024/widowing.py"); text = CODE.read_text()
CASES = [
 ("the stream of the deaths step", '"marital_core"', '"mortality"'),
 ("the survivors' table changed in place", "marked = survivors.copy()", "marked = survivors"),
 ("the caller's table changed in place", '*_MARRIAGE]].copy()', '*_MARRIAGE]]'),
 ("rows by number, not in the frame's order", "return MaritalStepResult(sim_years=state", 'return MaritalStepResult(sim_years=state.sort_values("person_id")'),
 ("dependents' amount counted as the own", 'row["monthly_retirement"] + row["monthly_disability"]', 'row["monthly_retirement"] + row["monthly_disability"] + row["monthly_dependents"]'),
 ("nobody's partner over 100", "_YOUNGEST, _OLDEST = 18, 119", "_YOUNGEST, _OLDEST = 18, 118"),
 ("the chance of the year before", "death_rate(year, *", "death_rate(year - 1, *"),
 ("a death at a chance just above", "        < death_rate(", "        <= death_rate("),
 ("the higher limit only: 82.5 percent", "early, float(factor), law", "early, (0.8 if factor < 1 else float(factor)), law"),
 ("the limit left out for factors over .825", "early, float(factor), law", "early, (1.0 if .825 < factor < 1 else float(factor)), law"),
 ("a cent on the wrong side of the earlier amount", "if more - paid < _CENT:", "if more - paid < -_CENT:"),
 ("born in December", "7, 1))", "12, 31))"),
 ("the missing late spouse seen as not paid", 'return paid, "no_link"', 'return paid, "partner_not_paid"'),
 ("only separated people draw", 'state["marital_status"].eq("married") & ~linked', 'state["no_link_reason"].eq("separated")'),
 ("age 60 a year late", "if age < params.survivor_earliest_claim_age:", "if age <= params.survivor_earliest_claim_age:"),
 ("numbers over the row of a later year", "date(int(row[\"birth_year\"]), 7, 1)", "date(int(row[\"year\"] - row[\"age\"]), 7, 1)"),
]
for name, old, new in CASES:
    if text.count(old) != 1: print("NOT PLANTED", name, text.count(old)); continue
    CODE.write_text(text.replace(old, new))
    try: out = subprocess.run([sys.executable, "-m", "pytest", "tests/from_2024/test_widowing.py", "-q", "-p", "no:cacheprovider", "--tb=line"], capture_output=True, text=True).stdout
    finally: CODE.write_text(text)
    print("caught" if "failed" in out.strip().splitlines()[-1] else "NOT CAUGHT", "|", name, "|", ", ".join(sorted({f.split("[")[0] for f in re.findall(r"^FAILED \S+::(\S+)", out, re.M)})), flush=True)
