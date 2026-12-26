"""Plant one fault at a time and name the tests that fail."""
import re, subprocess, sys
from pathlib import Path
S = Path("src/populace_dynamics/joined/opening_records.py")
good = S.read_text()
ASK = "        fault = _date_fault(person, law)\n"
FAULTS = {
 "two amounts, one is enough": ("(retired > 0) & (disabled > 0),", "(retired > 0) | (disabled > 0),"),
 "dates not asked where the file has a reason": (ASK, "        fault = None if _why_no_record(person) else _date_fault(person, law)\n"),
 "dates not asked of who isn't paid": (ASK, '        fault = None if person.worker_type == "none" else _date_fault(person, law)\n'),
 "dates not asked of an unused award": ("    if not pd.isna(person.award_month):\n", '    if not pd.isna(person.award_month) and not (person.worker_type == "retired_worker" and pd.isna(converted)):\n'),
 "reason lost after the conversion": ("if self.on_award and self", 'if self.kind == "disability" and self'),
 "missing people counted twice": ("[True] * len(missing)", "[True] * (len(ids ^ others) + len(awarded - ids))"),
 "strangers among the awards not seen": ("missing = (ids ^ others) | (awarded - ids)", "missing = ids ^ others"),
 "stored rates not allowed for": ("_RATE_ROUNDING = Fraction(5, 10**9)", "_RATE_ROUNDING = Fraction(0)"),
 "allowance hides a month": ("_RATE_ROUNDING = Fraction(5, 10**9)", "_RATE_ROUNDING = Fraction(5, 10**3)"),
 "allowance on both sides": ("factor <= exact + _FACTOR_TOLERANCE", "factor <= exact + early * _RATE_ROUNDING + _FACTOR_TOLERANCE"),
 "allowance whatever the months": ("exact - early * _RATE_ROUNDING", "exact - 60 * _RATE_ROUNDING"),
 "missing award year passes": ('"AWARD_YEAR_MISSING": known.isna(),', '"AWARD_YEAR_MISSING": known.isna() & False,'),
 "no entitlement passes": ('& ~people["di_entitled"]', '& ~people["di_entitled"] & False'),
 "award in the month of full age": ("if award >= month_reached(born, full_age)", "if award > month_reached(born, full_age)"),
 "one full age for all": ("full_age = law.fra_months(cohort)", "full_age = 804"),
 "calendar year for the cohort of full age": ("full_age = law.fra_months(cohort)", "full_age = law.fra_months(born.year)"),
 "award in December passes": ("if award > _FILE_MONTH", "if award > _FILE_MONTH + 1"),
 "award in November refused": ("if award > _FILE_MONTH", "if award >= _FILE_MONTH"),
 "award in the month of birth refused": ("if award < month_index(born", "if award <= month_index(born"),
 "claim in December passes": ("int(person.claim_age_months)) > _FILE_MONTH", "int(person.claim_age_months)) > _FILE_MONTH + 1"),
 "claim in November refused": ("int(person.claim_age_months)) > _FILE_MONTH", "int(person.claim_age_months)) >= _FILE_MONTH"),
 "claims asked of who is paid before 62": ('in ("retired_worker", "two_worker_amounts")\n        and pd', 'in ("retired_worker", "two_worker_amounts", "retirement_before_62")\n        and pd'),
 "claims of the converted asked": ("        and pd.isna(converted)\n", ""),
 "claims beside two amounts not asked": ('in ("retired_worker", "two_worker_amounts")\n        and pd', 'in ("retired_worker",)\n        and pd'),
 "62 by the day before the birthday": ("claimed < first_full_month(born, _AT_62)", "claimed < month_reached(born, _AT_62)"),
 "credits beyond the file's": ('late=min(plain_int(late, "months late"), most)', 'late=plain_int(late, "months late")'),
 "credits stop a month too soon": ('"months of credits")', '"months of credits") - 1'),
 "no waiting months": ("_WAITING_MONTHS = 5 ", "_WAITING_MONTHS = 0 "),
 "a record from a conversion lacks its pay": ("    if claim.on_award:\n        year", '    if claim.kind == "disability":\n        year'),
 "conversion year doesn't matter": ("award // 12 > converted:", "award // 12 > converted + 9:"),
}
for name, (old, new) in FAULTS.items():
    if good.count(old) != 1:
        print("NOT PLANTED", name, good.count(old)); continue
    S.write_text(good.replace(old, new))
    out = subprocess.run([sys.executable, "-m", "pytest", "-q", "--tb=no", "-p", "no:cacheprovider", "tests/joined/test_opening_records.py"], capture_output=True, text=True).stdout
    names = sorted({re.sub(r"\[.*", "", m) for m in re.findall(r"^(?:FAILED|ERROR) \S+?::(\S+)", out, re.M)})
    print("caught  " if names else "SURVIVES", name, "|", len(names), "|", ", ".join(names[:2]), "" if names else out[-80:].strip())
S.write_text(good)
