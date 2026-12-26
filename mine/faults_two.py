"""Plant one fault at a time and name the test that sees it."""

import re
import subprocess
from pathlib import Path

S = "src/populace_dynamics/income_resources/ssi/"
A, P = S + "account_values.py", S + "person_status.py"
FAULTS = [
    ("all distributions leave", A, "            if not value.not_income\n", "            if False\n"),
    ("missing distributions become 0", A, "    if known and any(", "    if any("),
    ("the last reason", A, "Refusal(case.case_id, *refusals[0])", "Refusal(case.case_id, *refusals[-1])"),
    ("an open election counts", A, "    if _is_status(status, PeriodicPaymentStatus.ELIGIBLE_ELECTION_UNRESOLVED):", "    if False:"),
    ("no source, no accounts", A, "_withdrawal_fault(person, matched, every=True)", "_withdrawal_fault(person, matched, every=bool(owned))"),
    ("access without money", A, 'if given["lump_sum_access"] is False and _above_zero(', 'if given["lump_sum_access"] is None and _above_zero('),
    ("taxes as a penalty", A, 'early_withdrawal_penalty=given["withdrawal_penalty"]', 'early_withdrawal_penalty=given["withdrawal_penalty"] + given["taxes"]'),
    ("not_income after penalty", A, "not_income = float(taken) if counts else 0.0", "not_income = min(float(taken), assessed.countable_value) if counts else 0.0"),
    ("accounts stay", A, "return replace(person, inputs=inputs, retirement_accounts=())", "return replace(person, inputs=inputs)"),
    ("NumPy ownership flag", A, "resource_ownership_validated=_plain(\n            household.resource_ownership_validated\n        )", "resource_ownership_validated=(\n            household.resource_ownership_validated\n        )"),
    ("NumPy year", A, "period=_plain(case.period)", "period=case.period"),
    ("the caller's members", A, "members=_own(unit.members)", "members=unit.members"),
    ("the caller's tax units", A, "{name: _own(members) for", "{name: members for"),
    ("the caller's assumptions", A, "enabled_assumptions=_own(case.enabled_assumptions)", "enabled_assumptions=case.enabled_assumptions"),
    ("person_ids of None", P, "if not isinstance(given, (tuple, list)) or tuple(given) != ids:", "if tuple(given) != ids:"),
    ("outcomes of None", P, "or not isinstance(\n        batch.outcomes, (tuple, list)\n    ):", "or False:"),
    ("everybody gets the first amount", P, '("computed", None, amounts[position], rule, moved)', '("computed", None, amounts[0], rule, moved)'),
    ("swapped people pass", P, "or tuple(given) != ids:", "or set(given) != set(ids):"),
    ("runner's reasons get lost", P, "        outcomes[index] = outcome\n", "        outcomes[index] = outcome if amounts else Refusal(outcome.case_id, 'REFUSED', '')\n"),
    ("only the first account's rule", P, "                value.rule,\n", "                value.rule if not position else None,\n"),
    ("the caller's accounts", A, "retirement_accounts=tuple(person.retirement_accounts)", "retirement_accounts=person.retirement_accounts"),
    ("one account may exceed", A, "fault = _withdrawal_fault(person, [facts], every=False)", "fault = None"),
    ("65 isn't enough", A, "    if age < 65:", "    if age <= 65:"),
    ("who receives isn't eligible", A, "        PeriodicPaymentStatus.RECEIVING,\n", ""),
    ("an empty bank is refused", A, "amount is not None and amount >= 0 else None", "amount is not None and amount > 0 else None"),
    ("rule without a withdrawal", A, "WITHDRAWAL_RULE if not_income else None", "WITHDRAWAL_RULE if counts else None"),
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
