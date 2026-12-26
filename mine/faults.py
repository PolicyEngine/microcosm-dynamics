"""Plant one fault at a time and name the tests that fail."""
import re, subprocess, sys
from pathlib import Path

CC = "src/populace_dynamics/career_coverage.py"
PS = "src/populace_dynamics/pay_state.py"
RP = "src/populace_dynamics/group_breakdowns/respondents.py"
A7 = "src/populace_dynamics/estimates/cola_age_profile.py"
GB = "src/populace_dynamics/estimates/group_breakdown.py"
C = ["tests/test_career_coverage.py"]
P = ["tests/test_pay_state.py"]
G = ["tests/group_breakdowns/test_respondents.py"]
FAULTS = [
 ("filled pay before the entry stays", CC, "if year < entered and item.origin is Origin.FILLED:", "if False:", C),
 ("the year of entry is taken back too", CC, "if year < entered and item.origin", "if year <= entered and item.origin", C),
 ("recorded pay before the entry goes", CC, "year < entered and item.origin is Origin.FILLED", "year < entered and item.origin is not Origin.UNKNOWN", C),
 ("projected pay isn't in the mean", CC, "own_years = [year for year in window if year in amounts]", "own_years = [year for year in window if year in amounts and inside[year].origin is not Origin.PROJECTED]", C),
 ("filled pay isn't in the mean", CC, "own_years = [year for year in window if year in amounts]", "own_years = [year for year in window if year in amounts and inside[year].origin is not Origin.FILLED]", C),
 ("no career without its rule", CC, "reason=reason, rule=rule,", "reason=reason, rule=None,", C),
 ("a claim doesn't end the years", CC, "last = min(last, career.claim_year - 1)", "pass", C),
 ("a known zero counts as pay", PS, "key = (year, age, pay.state.value)", "key = (year, age, 'known_amount' if pay.state is PayState.KNOWN_ZERO else pay.state.value)", P),
 ("two crossing respondents needed", GB, "if split.any():", "if split.sum() > 1:", G),
 ("zero-width characters aren't blanks", RP, '"Cf", ', "", G),
 ("only blanks behind an id count", RP, "text[ink[0] : ink[-1] + 1]", "text[: ink[-1] + 1]", G),
 ("bytes that aren't UTF-8", RP, 'value.decode("latin-1")', 'value.decode("ascii", "replace")', G),
 ("blanks only in text", RP, "names_nobody = [each is not None and not each[1] for each in bare]", "names_nobody = [each is not None and not each[0] and not each[1] for each in bare]", G),
 ("the number of ids that are alike", RP, "alike = sum(times for", "alike = sum(1 for", G),
 ("the heaviest row for the total", A7, "_fsum(np.array(found))", "max(found)", G),
 ("the last digit of a total", A7, "rel_tol=1e-12", "rel_tol=0.0", G),
 ("row ids in the sets of people", A7, "rows.person_id if rows.respondent is None else rows.respondent", "rows.person_id", G),
 ("weights by row without a source", A7, "if len(values) > 1)\n            if respondent is None", "if len(values) > 2)\n            if respondent is None", G),
 ("the most rows in a tie", GB, "(c[key], c[\"rows\"][key]) for c in cells for key in n_keys", "(c[key], -c[\"rows\"][key]) for c in cells for key in n_keys", G),
 ("rows from any draw", GB, "rows=n_of_rows,", "rows=None if n_of_rows is None else min(c['rows'][k] for c in cells for k in n_keys),", G),
 ("rows from one scenario only", GB, "for c in cells for key in n_keys\n            )", "for c in cells for key in n_keys[:1]\n            )", G),
 ("reasons by row in projections", GB, "assignment._reasons(dimension.key, normalized.respondent)", "assignment._reasons(dimension.key, None)", G),
 ("reasons by row in static tables", GB, "assignment._reasons(dimension.key, respondent)", "assignment._reasons(dimension.key, None)", G),
 ("the first unit's name, not the smallest", RP, "low, high = sorted((root(first.setdefault(code, unit)), root(unit)))\n        parent[high] = low", "one, two = root(first.setdefault(code, unit)), root(unit)\n        if one != two:\n            parent[two] = one", G),
 ("the flag for 1 to 9 on shares", GB, "        if statistic in _NUMERATORS:\n            flags.update(\n                _numerator_flag([counts", "        if statistic == SHARE:\n            flags['ssa_numerator_1_to_9'] = True\n        if statistic in _NUMERATORS:\n            flags.update(\n                _numerator_flag([counts", G),
]
for name, path, old, new, tests in FAULTS:
    text = Path(path).read_text()
    if text.count(old) != 1:
        print("NOT PLANTED", name, text.count(old)); continue
    Path(path).write_text(text.replace(old, new))
    try:
        done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", *tests], capture_output=True, text=True, timeout=120)
        failed = sorted(set(re.findall(r"^FAILED \S+?::(\w+)", done.stdout, re.M)))
        print(name, "->", ", ".join(failed[:3]) or "NOTHING FAILED " + done.stdout[-200:], f"({len(failed)})")
    finally:
        Path(path).write_text(text)
