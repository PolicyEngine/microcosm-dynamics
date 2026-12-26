"""Put one fault after the other in, and name the tests that fail."""
import re
import subprocess
import sys

M = "src/populace_dynamics/joined/abroad_paid.py"
T = "tests/joined/test_abroad_paid.py"
F = {
    "death_in_the_month_of_leaving": ("and left[one] <= end", "and left[one] < end"),
    "ever_had_is_old": ('here["benefit_month"] == _left', 'here["benefit_month"] <= _left'),
    "up_to_the_month_asked": ("else up_to(left)", "else up_to(max(month, left))"),
    "float_weights": ("append(exact_weight(weights[person]))", "append(Fraction(weights[person]))"),
    "float_weights_of_years": ("append(exact_weight(weight))", "append(Fraction(weight))"),
    "in_the_books_order": ('.sort_values("person_id")', ""),
    "zero_is_paid": ("(dollars > 0)", "(dollars >= 0)"),
    "december_leavers_missing": ('["departure_month"] <= december', '["departure_month"] < december'),
    "refused_in_any_year": ('rows.loc[rows["reason"].notna(), "person_id"]', 'abroad.loc[abroad["reason"].notna(), "person_id"]'),
    "any_death_of_a_spouse": ("and end not in (died[one], died.get(other))", "and end != died[one]"),
    "january_touches_everybody_who_left": ("        if left is None or year < left // 12:\n", "        if left is not None:\n            self._touched.add((NO_NEW_PAY_FROM_THE_YEAR_OF_LEAVING, worker))\n        if left is None or year < left // 12:\n"),
    "not_insured_is_touched": ("found == _NOT_INSURED:\n", "found == _NOT_INSURED:\n            self._touched.add((CLAIM_AFTER_LEAVING, person_id))\n"),
    "dollars_of_the_refused_are_zero": ("dollars.mask(refused)", "dollars"),
}
clean = open(M).read()
for name, (old, new) in F.items():
    if clean.count(old) != 1:
        print(name, "NOT PLANTED", clean.count(old))
        continue
    open(M, "w").write(clean.replace(old, new))
    for only in ("not nothing_gets_lost", "nothing_gets_lost"):
        out = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", "-x", "-k", only, T],
            capture_output=True, text=True,
        ).stdout
        found = sorted({re.sub(r"\[.*", "", x) for x in re.findall(r"(?:FAILED|ERROR) \S+::(\w+)", out)})
        if found:
            break
    print(name, found[:4] or "GOT THROUGH")
open(M, "w").write(clean)
