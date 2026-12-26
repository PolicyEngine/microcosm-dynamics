import re
import subprocess
import sys
from pathlib import Path

R = "src/populace_dynamics/benefit_rules.py"
G = "tests/test_old_benefit_rules.py"
T = ["tests/test_benefit_rules.py", G]
SKIP = "not no_new_user and not has_an_argument"
EDITS = [
    ("only the ends of a schedule", R, "    if not all(map(_is_integer, years)) or any(\n        a >= b for a, b in zip(years, years[1:], strict=False)\n    ):", "    if not all(map(_is_integer, years)) or (\n        len(years) > 1 and years[0] >= years[-1]\n    ):"),
    ("only the first two rows", R, "in zip(years, years[1:], strict=False)", "in list(zip(years, years[1:], strict=False))[:1]"),
    ("a year may be missing", R, "not all(map(_is_integer, years)) or ", ""),
    ("an age may be missing", R, 'return _whole(params.fra_months(birth_year), "retirement age")', "return params.fra_months(birth_year)"),
    ("limit 10", R, "_AFTER_BIRTHDAY = 11", "_AFTER_BIRTHDAY = 10"),
    ("limit 12", R, "_AFTER_BIRTHDAY = 11", "_AFTER_BIRTHDAY = 12"),
    ("widows from 1911", R, "SURVIVOR_BIRTH_YEAR = 1912", "SURVIVOR_BIRTH_YEAR = 1911"),
    ("widows from 1913", R, "SURVIVOR_BIRTH_YEAR = 1912", "SURVIVOR_BIRTH_YEAR = 1913"),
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
    ("a year twice passes", R, "a >= b for a, b", "a > b for a, b"),
    ("no order asked of the credits", R, '    _check_order(params.delayed_credit_by_birth_year, "delayed credits")\n', ""),
    ("no order asked of the widow's ages", R, "        )\n    _check_order(params.fra_months_by_birth_year, \"retirement ages\")\n", "        )\n"),
    ("the flag the other way round", R, "if not known and insured_from", "if known and insured_from"),
    ("the insured month replaces a later death", R, "death = max(death, insured_from)", "death = insured_from"),
    ("star imports pass", G, 'alias.name in (HELPER, "*")', "alias.name == HELPER"),
    ("a new name on import passes", G, "alias.name == HELPER and alias.asname not in (None, HELPER)", "False"),
    ("own benefit off before its reduction", R, "return max(Fraction(0), half * (1 - cut) - paid)", "return max(Fraction(0), (half - paid) * (1 - cut))"),
    ("half to the dime left out", R, "    half = floor_dime(half)\n", ""),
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
