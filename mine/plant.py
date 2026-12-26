"""Put one fault after the other in, and name the tests that fail."""
import re
import subprocess
import sys

M = "src/populace_dynamics/joined/abroad_paid.py"
T = "tests/joined/test_abroad_paid.py"
F = {
    "death_in_the_month_of_leaving": ("and left[one] <= end", "and left[one] < end"),
    "ever_had_is_old": ('here["benefit_month"] == _left', 'here["benefit_month"] <= _left'),
    "unknown_kind_ignored": ('kind = {"unknown_kind": unknown_kind}', 'kind = {"unknown_kind": "retirement"}'),
    "laws_of_abroad_alone": ("pd.concat([abroad[names], here[names]])", "abroad[names]"),
    "up_to_the_month_asked": ("else up_to(left)", "else up_to(max(month, left))"),
    "float_weights": ("append(exact_weight(weights[person]))", "append(Fraction(weights[person]))"),
    "float_weights_of_years": ("append(exact_weight(weight))", "append(Fraction(weight))"),
    "one_law_for_records": ("rows.groupby(_RECORD_MONTH)", 'rows.assign(law=rows["law"].max()).groupby(_RECORD_MONTH)'),
    "age_a_year_late": ('year - people["birth_year"]', 'year - people["birth_year"] - 1'),
    "year_of_the_month": ('abroad[abroad["paid_year"] == year]', 'abroad[abroad["benefit_month"] // 12 == year]'),
    "refused_rights_do_not_count": ("_rights(rows) - old", '_rights(rows[rows["reason"].isna()]) - old'),
    "in_the_books_order": ('.sort_values("person_id")', ""),
    "death_row_not_read": ("if None not in (left[p], died[p])", "if False"),
    "worker_not_looked_up": ('    _find(payments["worker_id"], book)\n', ""),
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
