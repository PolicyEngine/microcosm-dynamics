"""Plant one fault at a time and name the test that sees it."""

import re
import subprocess
from pathlib import Path

S = "src/populace_dynamics/income_resources/ssi/"
A, P = S + "account_values.py", S + "person_status.py"
FAULTS = [
    ("whole balance", A, 'maximum_lump_sum=given["withdrawable"]', 'maximum_lump_sum=given["balance"]'),
    ("job-bound fund counts", A, 'withdrawal_requires_separation=given["employment_exit_required"]', "withdrawal_requires_separation=False"),
    ("no penalty", A, 'early_withdrawal_penalty=given["withdrawal_penalty"]', "early_withdrawal_penalty=0"),
    ("every withdrawal leaves income", A, 'counts = assessed.reason == "available_lump_sum"', "counts = True"),
    ("the value decides", A, 'counts = assessed.reason == "available_lump_sum"', "counts = assessed.countable_value > 0"),
    ("withdrawals below 0", A, "if taken is None or taken < 0:", "if taken is None:"),
    ("a cent too much", A, "if rest <= -CENT:", "if rest < -CENT:"),
    ("a cent without a source", A, "if every and rest >= CENT:", "if every and rest > CENT:"),
    ("distributions below 0", A, "    if total < 0:", "    if total < -(10**9):"),
    ("numbers in base 2", A, "return Fraction(str(amount))", "return Fraction(amount)"),
    ("a sum that depends on the order", A, "return math.fsum(amounts)", "return __import__('functools').reduce(lambda a, b: a + b, amounts)"),
    ("withdrawals stay income", A, "            if not value.not_income\n", "            if True\n"),
    ("a cent more than withdrawable", A, "_exact(most) >= CENT", "_exact(most) > CENT"),
    ("money from a job that goes on", A, 'and given["separated_from_employer"] is False', 'and given["separated_from_employer"] is None'),
    ("a length of time is a number", A, " and not isinstance(value, np.timedelta64)", ""),
    ("units aren't searched", A, "    if isinstance(household.marital_units, (tuple, list)):", "    if False:"),
    ("a Fraction reaches the runner", A, "    if odd:", "    if False:"),
    ("inputs in the caller's order", A, "        sorted(\n            {", "        list(\n            {"),
    ("ages to 120", A, "0 <= age <= 125", "0 <= age <= 120"),
    ("a mask is known", A, "return value is np.ma.masked or pd.isna(value) is True", "return pd.isna(value) is True"),
    ("two people with one ID", A, " and times[person.person_id] == 1", ""),
    ("blank IDs", A, "all(name.strip() for name in", "all(name for name in"),
    ("the amounts lose their year", A, "overrides = YearOverrides(overrides.year, _plain_inputs(overrides))", "overrides = _plain_inputs(overrides)"),
    ("a bank below 0", A, "return amount if amount is not None and amount >= 0 else None", "return amount"),
    ("no mapping of inputs", A, "    if not isinstance(inputs, Mapping):\n        return inputs\n", ""),
    ("no mapping to search", A, "                if isinstance(group, Mapping)\n", ""),
    ("units that aren't records", A, "    if isinstance(units, (tuple, list)) and all(\n        isinstance(unit, MaritalUnit) for unit in units\n    ):", "    if isinstance(units, (tuple, list)):"),
    ("values don't reach the bank", A, "[_bank_assets(person), *(value.countable_value for value in values)]", "[_bank_assets(person)]"),
    ("the whole not_income of a case", P, "tuple(islice(left, len(person.retirement_accounts)))", "tuple(islice(left, 99))"),
    ("the caller's own household", A, "return replace(case, household=household, parameter_overrides=overrides)", "return replace(case, parameter_overrides=overrides)"),
    ("the caller's tax_unit_inputs", A, "        tax_unit_inputs=_plain_inputs(household.tax_unit_inputs),\n", ""),
    ("the caller's family_inputs", A, "        family_inputs=_plain_inputs(household.family_inputs),\n", ""),
    ("the caller's spm_unit_inputs", A, "        spm_unit_inputs=_plain_inputs(household.spm_unit_inputs),\n", ""),
    ("the caller's units", A, "replace(unit, inputs=_plain_inputs(unit.inputs)) for unit in units", "unit for unit in units"),
    ("a twin runs", P, "if times[case.case_id] > 1:", "if False:"),
    ("computed people get lost", P, "dropna=False", "dropna=True"),
    ("refused people get 0", P, "outcome.condition, None, None, None)", "outcome.condition, 0.0, None, None)"),
    ("one account's money", P, "moved = math.fsum(value.not_income for value in owned[position])", "moved = max([v.not_income for v in owned[position]], default=0.0)"),
    ("everybody is touched", P, "row = (WITHDRAWAL_RULE, len(touched),", "row = (WITHDRAWAL_RULE, len(people),"),
    ("dollars of the first", P, 'math.fsum(touched["not_income"])', 'math.fsum(touched["not_income"][:1])'),
    ("the runner's own list", P, "runner.run_many(list(cases))", "runner.run_many(cases)"),
    ("over 65 only", P, "if age >= 65:", "if age > 65:"),
    ("amounts below 0", P, "amount is None or amount < 0 for", "amount is None for"),
    ("another year", P, "if str(outcome.period) != str(case.period):", "if False:"),
    ("SSI taken up", P, "tuple(outcome.potential_federal_ssi)", "tuple(outcome.federal_ssi)"),
    ("a refusal without a reason", P, "or not condition.strip()", ""),
]
caught = 0
for name, path, before, after in FAULTS:
    text = Path(path).read_text()
    if text.count(before) != 1:
        print("NOT PLANTED", name, text.count(before))
        continue
    Path(path).write_text(text.replace(before, after))
    out = subprocess.run(
        "python -m pytest -q -x -p no:cacheprovider --tb=line "
        "tests/income_resources/test_ssi_account_values.py "
        "tests/income_resources/test_ssi_person_status.py",
        shell=True, capture_output=True, text=True,
    ).stdout
    Path(path).write_text(text)
    found = re.findall(r"^FAILED \S+::(\S+)", out, re.M)
    caught += bool(found)
    print(f"{name}: {found[0] if found else 'MISSED ' + out[-200:]}")
print(caught, "of", len(FAULTS), "caught")
