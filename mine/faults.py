"""Put one fault at a time into the new module and see which tests fail."""

import re
import subprocess
import sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/older_earnings.py")
RUN = "test_a_run_pays_ages_65_to_69_by_the_law_and_nobody_from_70"
CASE_1 = "test_chance_of_pay_is_the_weighted_logit"
CASE_2 = "test_a_draw_takes_the_residual_whose_weight_share_passes_the_uniform"
AMOUNT = "test_amount_of_pay_is_weighted_least_squares_on_the_log"
AGAIN = "test_ages_measured_a_year_later_give_the_same_coefficients"
FAULTS = [
    ("65 is drawn by the existing law", "~(age < FIRST_AGE)",
     "~(age < FIRST_AGE + 1)", [RUN]),
    ("an amount is divided by the drawn year's index",
     "normalization_index(paid)", "normalization_index(year)", [CASE_2, RUN]),
    ("an unknown amount is read as 0",
     "        if np.isnan(earlier):\n            name =",
     "        earlier = np.nan_to_num(earlier)\n"
     "        if np.isnan(earlier):\n            name =", [RUN]),
    ("weights are ignored", '    weight = rows["weight"].to_numpy()\n',
     '    weight = np.ones(len(rows))\n', [CASE_1, AMOUNT, CASE_2]),
    ("70 is treated like 69", ">= LAST_AGE + 1", "> LAST_AGE + 1", [RUN]),
    ("the panel's age is used without age_lead",
     '_numbers(kept, "age") - age_lead', '_numbers(kept, "age")', [AGAIN]),
    # The builder's own, beside the six that were asked for.
    ("the earlier amount is divided by the last one's index",
     "paid = year - lag * PERIOD_STEP", "paid = year - PERIOD_STEP",
     ["test_each_past_amount_is_divided_by_its_own_years_index"]),
    ("nobody asks for people without pay", '("without pay", group["pay"] == 0)',
     '("without pay", group["pay"] >= 0)', ["test_a_group_with_too_few_people_is_refused"]),
    ("missing pay is 0 as a past amount", "    return pay.reindex(before).to_numpy()",
     "    return pay.fillna(0.0).reindex(before).to_numpy()",
     ["test_missing_pay_is_unknown_and_not_zero_as_a_past_amount"]),
    ("the domain is not asked for", "self.base.validate_domain(frame) & ~(age < FIRST_AGE)",
     "~(age < FIRST_AGE)", ["test_somebody_outside_the_domain_goes_to_the_base"]),
    ("the base checks people from 70 too", "self.base.validate_domain(frame.loc[~over])",
     "self.base.validate_domain(frame)[~over]", [RUN]),
    ("one uniform is drawn only for those with pay", "uniforms = rng.random(2)",
     "uniforms = (rng.random(), rng.random() if self.law.groups['both'].chance['constant'] > 0 else 0.5)",
     ["test_a_draw_always_takes_two_uniforms"]),
    ("rows are counted and not people", '["person"][some].nunique()', '["person"][some].size',
     ["test_a_group_with_too_few_people_is_refused"]),
    ("the panel's own order is kept", 'return rows.sort_values(["person", "year"], ignore_index=True)',
     "return rows", ["test_the_order_of_the_rows_changes_no_bit"]),
    ("rows after the boundary are checked", "kept = panel.loc[year <= boundary_year]",
     '_checked_ages = panel["earnings"] < 0\n    if _checked_ages.any():\n        raise OlderEarningsError("bad_panel", "x")\n    kept = panel.loc[year <= boundary_year]',
     ["test_rows_after_the_boundary_change_no_bit"]),
    ("the unknown groups are fitted on those with an unknown amount only",
     '"last_unknown": last > 0,', '"last_unknown": (last > 0) & np.isnan(earlier),',
     ["test_a_row_of_weight_zero_still_serves_as_last_and_earlier_amount"]),
]


def failed():
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--tb=no", "-rfE", "-p",
         "no:cacheprovider", "tests/test_older_earnings.py", "-k",
         "not scikit_learn and not under_65"],
        capture_output=True, text=True,
    )
    lines = done.stdout.splitlines()
    names = {re.split(r"[\[ ]", line.split("::")[1])[0]
             for line in lines if line.startswith(("FAILED", "ERROR")) and "::" in line}
    return names, lines[-1]


text = MODULE.read_text()
names, last = failed()
print("without a fault:", sorted(names), last)
good = not names and "passed" in last
for what, old, new, wanted in FAULTS:
    found = text.count(old)
    MODULE.write_text(text.replace(old, new))
    names, last = failed()
    MODULE.write_text(text)
    caught = found > 0 and set(wanted) <= names
    good &= caught
    print("CAUGHT" if caught else "MISSED", "|", what, "| places:", found, "|", last)
    for name in sorted(names):
        print("     ", "*" if name in wanted else " ", name)
names, last = failed()
print("after the last fault:", sorted(names), last)
sys.exit(0 if good and not names else 1)
