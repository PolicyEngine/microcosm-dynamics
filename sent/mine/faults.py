"""Plant one fault at a time and list the tests that fail."""
import re
import subprocess
import sys
from pathlib import Path

CODE = Path("src/populace_dynamics/from_2024/widowing.py")
MORE = "widow_benefit(own, float(full), early, float(factor), law) - own"
LINK = '    if pd.isna(row["late_spouse_person_id"]):\n        return paid, "no_link"\n'
PAIR = '(gap, "male") if sex == "female" else (-gap, "female")'
GENERATOR = 'context.person_generator("marital_core", person)'
WRONG = "    wrong = linked & (has_row == died)\n"
CASES = [
    # name, [(old, new), ...], is it harmless?
    ("control: no change", [], True),
    ("control: half a cent for a cent", [("_CENT = 0.01", "_CENT = 0.006")], True),
    ("control: twenty names in the error", [("tolist()[:10]", "tolist()[:20]")], True),
    # the page's faults
    ("1 the early claim forgotten", [(MORE, MORE.replace("float(factor)", "1.0"))], False),
    ("2 67 for everybody", [("law = replace(params, survivor_reduction_period_months=span)", "law = params")], False),
    ("3 raised again here", [(MORE, MORE.replace("float(full)", "float(full) * 1.05"))], False),
    ("4 own amount not taken off", [('return more, "started"', 'return more + own, "started"')], False),
    ("5 the cut taken at the age of the death", [("survivor_months_early(12 * age, law)",
      'survivor_months_early(12 * int(row["partner_died_year"] - row["birth_year"]), law)')], False),
    ("6 60 asked for at the death", [('age = int(row["age"])', 'age = int(row["partner_died_year"] - row["birth_year"])')], False),
    ("7 only waiting can start", [(LINK, LINK + '    if row["survivor_outcome"] != "waiting":\n        return paid, row["survivor_outcome"]\n')], False),
    ("8 the last digit starts a benefit", [("if more < _CENT:", "if more <= 0:")], False),
    ("9 the last digit replaces an earlier amount", [("if more - paid < _CENT:", "if more - paid <= 0:")], False),
    ("10 a widow without a row", [("marked = survivors.copy()", "marked = before.copy()")], False),
    ("11 absence read as death", [(WRONG, "    died |= linked & ~has_row\n    wrong = linked & has_row & died\n")], False),
    ("12 the partner is 80", [("_assumed_partner(age - 1, sex", "_assumed_partner(age, sex")], False),
    ("13 the partner is 75", [(PAIR, '(-gap, "male") if sex == "female" else (gap, "female")')], False),
    ("14 one stream for all", [("    del rng\n", ""), (GENERATOR, "rng")], False),
    # others
    ("15 the same luck each year", [(GENERATOR, "np.random.default_rng(person)")], False),
    ("16 no draw for the unlinked", [("    widowed.loc[alone] = np.array(drawn, dtype=bool)\n", "")], False),
    ("17 the partner has the same sex", [(PAIR, '(gap, sex) if sex == "female" else (-gap, sex)')], False),
    ("18 partners under 18", [("_YOUNGEST, _OLDEST = 18, 119", "_YOUNGEST, _OLDEST = 0, 119")], False),
    ("19 partners over 119", [("_YOUNGEST, _OLDEST = 18, 119", "_YOUNGEST, _OLDEST = 18, 200")], False),
    ("20 a dead partner with a row let through", [(WRONG, "    wrong = linked & ~has_row & ~died\n")], False),
    ("21 a death of another year accepted", [('state["partner_died_year"].eq(year).fillna(False).astype(bool)', 'state["partner_died_year"].notna()')], False),
    ("22 the link stays", [('    state.loc[widowed, "spouse_person_id"] = pd.NA\n', "")], False),
    ("23 the late spouse's number lost", [('    state.loc[widowed, "late_spouse_person_id"] = spouse[widowed]\n', "")], False),
    ("24 the reason stays", [('    state.loc[widowed, "no_link_reason"] = None\n', "")], False),
    ("25 no year for the unlinked", [('    state.loc[widowed, "partner_died_year"] = year\n    state.loc[widowed, "surv', '    state.loc[widowed, "surv')], False),
    ("26 no outcome", [('    state.loc[widowed, "survivor_outcome"] = "waiting"\n', "")], False),
    ("27 a draw for the unmarried too", [('.eq("married")', '.ne("widowed")')], False),
    ("28 everybody's spouse marked dead", [("isin(dead)", "isin(numbers)")], False),
    ("29 the disability benefit isn't taken off", [('float(row["monthly_retirement"] + row["monthly_disability"])', 'float(row["monthly_retirement"])')], False),
    ("30 credits for claiming late forgotten", [(MORE, MORE.replace("float(factor)", "min(1.0, float(factor))"))], False),
    ("31 62 for 60", [("if age < params.survivor_earliest_claim_age:", "if age < 62:")], False),
    ("32 on top of an earlier amount", [('return more, "started"', 'return more + paid, "started"')], False),
    ("33 an earlier amount not looked at", [("if more - paid < _CENT:", "if False:")], False),
    ("34 waiting before the final outcomes", [(LINK, '    if row["age"] < 60:\n        return paid, "waiting"\n' + LINK)], False),
    ("35 never paid, but not_yet lets through", [('!= "paid"', '== "never"')], False),
    ("36 a missing factor not noticed", [("if pd.isna(full) or pd.isna(factor):", "if pd.isna(full):")], False),
    ("37 ten cents for a cent", [("_CENT = 0.01", "_CENT = 0.1")], False),
    ("38 a wrong month of birth: January 1", [("7, 1))", "1, 1))")], False),
]
bad, text = 0, CODE.read_text()
for name, changes, harmless in CASES:
    new = text
    for old, put in changes:
        if new.count(old) != 1:
            print("NOT PLANTED", name, new.count(old), old[:60])
            bad += 1
            break
        new = new.replace(old, put)
    else:
        CODE.write_text(new)
        try:
            done = subprocess.run(
                [sys.executable, "-m", "pytest", "tests/from_2024/test_widowing.py", "-q", "-p", "no:cacheprovider", "--tb=line"],
                capture_output=True, text=True)
        finally:
            CODE.write_text(text)
        failed = re.findall(r"^(?:FAILED|ERROR) \S+::(\S+)", done.stdout, re.M)
        names = sorted({f.split("[")[0] for f in failed})
        ok = done.returncode == (0 if harmless else 1)
        bad += not ok
        last = done.stdout.strip().splitlines()[-1]
        print("as wanted" if ok else "NOT AS WANTED", "|", name, "|", last, "|", ", ".join(names))
        sys.stdout.flush()
print(bad, "not as wanted")
sys.exit(bool(bad))
