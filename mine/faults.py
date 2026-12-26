import re
import subprocess
import sys
from pathlib import Path

R = "src/populace_dynamics/benefit_rules.py"
G = "tests/test_old_benefit_rules.py"
T = ["tests/test_benefit_rules.py", G]
SKIP = "not no_new_user and not has_an_argument"
EDITS = [
    ("only the ends of a schedule", R, "all(a < b for a, b in zip(years, years[1:], strict=False))", "(len(years) < 2 or years[0] < years[-1])"),
    ("only the first two rows", R, "zip(years, years[1:], strict=False)", "list(zip(years, years[1:], strict=False))[:1]"),
    ("under 62 before the shift", R, "    if not known and insured_from", "    if death < _AGE_62:\n        raise BenefitRuleError('DEATH_BEFORE_62', 'x')\n    if not known and insured_from"),
    ("the latest possible month", R, "death = max(death, insured_from)", "death = max(death, insured_from, death + 11)"),
    ("an estimate earns nothing", R, "    fra = _retirement_age(birth_year, params)\n    months = min(death, _AGE_70) - max(fra, insured_from)", "    fra = _retirement_age(birth_year, params)\n    if not known:\n        return Fraction(1)\n    months = min(death, _AGE_70) - max(fra, insured_from)"),
    ("only 1910 and 1911", R, "if birth_year < _FIRST_SURVIVOR_BIRTH_YEAR:", "if birth_year in (1910, 1911):"),
    ("span of the worker", R, "end = survivor_retirement_age_months(params, birth_year)", "end = params.fra_months(birth_year)"),
    ("credits off in the wrong order", R, "- credits)\n    return max(Fraction(0), half * (1 - cut) - paid)", "- paid)\n    return max(Fraction(0), half * (1 - cut) - credits)"),
    ("modules by their first name", G, "{alias.asname or alias.name.split", "{alias.name.split"),
    ("plain imports only", G, "if isinstance(node, ast.Import | ast.ImportFrom)", "if isinstance(node, ast.ImportFrom)"),
    ("a name inside a function passes", G, "        for node in ast.walk(tree)\n        if isinstance(node, ast.Import | ast.ImportFrom)", "        for node in tree.body\n        if isinstance(node, ast.Import | ast.ImportFrom)"),
    ("any keyword will do", G, 'if any("span" in (word.arg or "") for word in call.keywords)', "if call.keywords"),
]
missed = 0
for name, path, old, new in EDITS:
    file = Path(path)
    text = file.read_text()
    if text.count(old) != 1:
        print("NOT PLANTED", name, text.count(old))
        continue
    file.write_text(text.replace(old, new))
    run = subprocess.run([sys.executable, "-m", "pytest", "-q", "--tb=no", "-rfE", "-k", SKIP, "-p", "no:cacheprovider", *T], capture_output=True, text=True)
    file.write_text(text)
    failed = re.findall(r"^(?:FAILED|ERROR) \S+?::(\w+)", run.stdout, re.M)
    missed += not failed
    print("caught" if failed else "MISSED", "|", name, "|", len(failed), "|", ", ".join(dict.fromkeys(failed))[:200])
print("faults", len(EDITS), "missed", missed)
