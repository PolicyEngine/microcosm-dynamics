import re
import subprocess
import sys
from pathlib import Path

R = "src/populace_dynamics/benefit_rules.py"
G = "tests/test_old_benefit_rules.py"
T = ["tests/test_benefit_rules.py", G]
SKIP = "not no_new_user and not has_an_argument"
EDITS = [
    ("limit 12", R, "_AFTER_BIRTHDAY = 11", "_AFTER_BIRTHDAY = 12"),
    ("limit 10", R, "_AFTER_BIRTHDAY = 11", "_AFTER_BIRTHDAY = 10"),
    ("no limit", R, "insured_from - death <= _MOST_MONTHS_AFTER_BIRTHDAY", "True"),
    ("estimate as exact", R, "if not known and", "if False and"),
    ("exact as estimate", R, "if not known and", "if True and"),
    ("a default", R, "death_month_known: bool,", "death_month_known: bool = True,"),
    ("always the insured month", R, "death = max(death, insured_from)", "death = insured_from"),
    ("no check of the flag", R, '_flag(death_month_known, "death_month_known")', "bool(death_month_known)"),
    ("widows from 1913", R, "SURVIVOR_BIRTH_YEAR = 1912", "SURVIVOR_BIRTH_YEAR = 1913"),
    ("widows from 1911", R, "SURVIVOR_BIRTH_YEAR = 1912", "SURVIVOR_BIRTH_YEAR = 1911"),
    ("widows from 1902", R, "SURVIVOR_BIRTH_YEAR = 1912", "SURVIVOR_BIRTH_YEAR = 1902"),
    ("credit rows unchecked", R, '    _check_order(params.delayed_credit_by_birth_year, "delayed credits")\n', ""),
    ("age rows unchecked", R, '    _check_order(params.fra_months_by_birth_year, "retirement ages")\n    try:\n        return', "    try:\n        return"),
    ("age rows unchecked for widows", R, '    _check_order(params.fra_months_by_birth_year, "retirement ages")\n    try:\n        end', "    try:\n        end"),
    ("equal years pass", R, "all(a < b", "all(a <= b"),
    ("base for paid", R, "half * (1 - cut) - paid", "half * (1 - cut) - (paid - credits)"),
    ("paid cut down inside", R, "half * (1 - cut) - paid", "floor_dime(half * (1 - cut) - paid)"),
    ("new names pass", G, "alias.name == HELPER and alias.asname not in (None, HELPER)", "False"),
    ("attributes pass", G, '(getattr(node, "attr", "") == HELPER and _root(node) in modules)', "False"),
    ("only the first name", G, "while isinstance(node, ast.Attribute)", "if isinstance(node, ast.Attribute)"),
    ("star imports pass", G, 'in (HELPER, "*")', "in (HELPER,)"),
    ("every attribute counts", G, "and _root(node) in modules)", "and True)"),
    ("one good call covers all", G, "any(id(node) not in named for", "used and all(id(node) not in named for"),
]
missed = 0
for name, path, old, new in EDITS:
    file = Path(path)
    text = file.read_text()
    if text.count(old) != 1:
        print("NOT PLANTED", name, text.count(old))
        continue
    file.write_text(text.replace(old, new))
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--tb=no", "-rfE", "-k", SKIP, "-p", "no:cacheprovider", *T],
        capture_output=True, text=True,
    )
    file.write_text(text)
    failed = re.findall(r"^(?:FAILED|ERROR) \S+?::(\w+)", run.stdout, re.M)
    missed += not failed
    print("caught" if failed else "MISSED", "|", name, "|", len(failed), "|", ", ".join(dict.fromkeys(failed))[:230])
print("faults", len(EDITS), "missed", missed)
