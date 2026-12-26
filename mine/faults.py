"""Plant one fault at a time and name the tests that fail."""
import re, subprocess, sys
from pathlib import Path

S = "src/populace_dynamics/"
CC, PS, WP = S + "career_coverage.py", S + "pay_state.py", S + "wage_path.py"
RP, A7, GB = S + "group_breakdowns/respondents.py", S + "estimates/cola_age_profile.py", S + "estimates/group_breakdown.py"
T = {CC: "tests/test_career_coverage.py", PS: "tests/test_pay_state.py", WP: "tests/test_wage_path.py"}
G = "tests/group_breakdowns/test_respondents.py"
FAULTS = [
 ("early pay only is no record", CC, "    if not amounts:\n", "    if not own_years:\n"),
 ("own-years refusal gone", CC, "    elif own_mean and not own_years:\n", "    elif False:\n"),
 ("the claim year counts", CC, "career.claim_year - 1)", "career.claim_year)"),
 ("entry year itself is before", CC, "        year < career.entered for year in empty", "        year <= career.entered for year in empty"),
 ("share must be above the least", CC, "sum(shares.values()) < rule.least_share", "sum(shares.values()) <= rule.least_share"),
 ("complete career gets the entry label", CC, "    labels: tuple[str, ...] = ()\n", "    labels: tuple[str, ...] = (ENTRY_YEAR_UNKNOWN,) if career.entered == ENTRY_UNKNOWN else ()\n"),
 ("filled before entry becomes known zero", CC, "years[year] = CareerYear(None, Origin.UNKNOWN)", "years[year] = CareerYear(0.0, Origin.KNOWN)"),
 ("filled before entry is dropped", CC, "            for year, item in years.items():\n                if year < entered and item.origin is Origin.FILLED:\n                    years[year] = CareerYear(None, Origin.UNKNOWN)", "            object.__setattr__(self, \"years\", {y: i for y, i in years.items() if y >= entered or i.origin is not Origin.FILLED})"),
 ("caller's own years changed", CC, "        years = {_whole(y, \"a year\"): item for y, item in self.years.items()}\n", "        years = self.years\n"),
 ("rule without source", CC, "person=career.person, reason=reason, rule=rule, **shares", "person=career.person, reason=reason, rule=CoverageRule(22, 61, rule.least_share, rule.unknown_years, rule.source), **shares"),
 ("factor upside down", WP, "    return Rescaled(pay=amount * factor, factor=factor)", "    return Rescaled(pay=amount / factor, factor=1 / factor)"),
 ("law index of the pay year", WP, "        law_index, drawn_year, \"the law's index\"", "        law_index, year, \"the law's index\""),
 ("model age 16", PS, "FIRST_MODEL_AGE = 15", "FIRST_MODEL_AGE = 16"),
 ("static reasons by row", GB, "assignment._reasons(dimension.key, respondent)", "assignment._reasons(dimension.key, None)"),
 ("projection reasons by row", GB, "assignment._reasons(dimension.key, normalized.respondent)", "assignment._reasons(dimension.key, None)"),
 ("ratio reads the base only", GB, "            n_keys = (\"n_base\", \"n_reform\")", "            n_keys = (\"n_base\",)"),
 ("rows sorted before count", GB, "            _, n_of_rows = min(\n                (c[key], c[\"rows\"][key]) for c in cells for key in n_keys\n            )", "            n_of_rows = min((c[\"rows\"][key], c[key]) for c in cells for key in n_keys)[0]"),
 ("numerator of the first draw only", GB, "_numerator_flag([c[_NUMERATORS[statistic]] for c in cells])", "_numerator_flag([c[_NUMERATORS[statistic]] for c in cells[:1]])"),
 ("numerator limit 9", GB, "if 1 <= n < SSA_NUMERATOR_MIN]", "if 1 <= n < SSA_NUMERATOR_MIN - 1]"),
 ("cluster without its stratum", GB, "    places = normalized[[SOURCE_PERSON, \"stratum\", \"cluster\"]]", "    places = normalized[[SOURCE_PERSON, \"cluster\"]]"),
 ("largest part, not the total", A7, "_fsum(np.array(found))", "max(found)"),
 ("first and last draw only", A7, "math.isclose(min(each), max(each), rel_tol=1e-12)", "math.isclose(each[0], each[-1], rel_tol=1e-12)"),
 ("weights within a tenth are the same", A7, "max(each), rel_tol=1e-12)", "max(each), rel_tol=0.1)"),
 ("first two draws' people only", A7, "            s == person_sets[0] for s in person_sets\n", "            s == person_sets[0] for s in person_sets[:2]\n"),
 ("line separators aren't blanks", RP, "_BLANKS = (\"Cc\", \"Cf\", \"Zl\", \"Zp\", \"Zs\")", "_BLANKS = (\"Cc\", \"Cf\", \"Zs\")"),
 ("alike counts pairs", RP, "sum(times for times in found.values() if times > 1)", "sum(1 for times in found.values() if times > 1)"),
 ("inner blanks go too", RP, "    bare = text[ink[0] : ink[-1] + 1] if ink else \"\"", "    bare = \"\".join(text[i] for i in ink)"),
 ("gaps count ids, not rows", RP, "is missing in {int(gaps.sum())} of", "is missing in {1} of"),
 ("links don't chain", RP, "sorted((root(first.setdefault(code, unit)), root(unit)))", "sorted((first.setdefault(code, unit), unit))"),
 ("order chooses the label", RP, "    return [root(unit) for unit in units]", "    seen = {}\n    return [seen.setdefault(root(unit), unit) for unit in units]"),
]
for name, path, old, new in FAULTS:
    text = Path(path).read_text()
    if text.count(old) != 1:
        print("NOT PLANTED", name, text.count(old)); continue
    Path(path).write_text(text.replace(old, new))
    try:
        done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", T.get(path, G)], capture_output=True, text=True, timeout=120)
        failed = sorted(set(re.findall(r"^FAILED \S+?::(\w+)", done.stdout, re.M)))
        print(name, "->", ", ".join(failed[:2]) or "SURVIVES " + done.stdout.strip().splitlines()[-1], f"({len(failed)})")
    except subprocess.TimeoutExpired:
        print(name, "-> TIMEOUT")
    finally:
        Path(path).write_text(text)
