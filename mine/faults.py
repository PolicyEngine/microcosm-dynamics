"""Put one fault at a time into the new modules; the named test must fail.

python mine/faults.py [NUMBER ...]   all faults, or those with these numbers
"""

import re
import subprocess
import sys
from pathlib import Path

SSI = Path("src/populace_dynamics/income_resources/ssi")
VALUES, PEOPLE = SSI / "account_values.py", SSI / "person_status.py"
TESTS = "tests/income_resources/"
ACCOUNT, PERSON = (
    TESTS + "test_ssi_account_values.py::",
    TESTS + "test_ssi_person_status.py::",
)
NOW = ACCOUNT + "test_only_what_can_be_withdrawn_now_counts"
ALL = PERSON + "test_everybody_is_counted_once"
UNSETTLED = (
    ACCOUNT
    + "test_an_unresolved_election_is_refused_with_or_without_access[False]"
)
# The first seven are the ones that the plan for this piece names.
FAULTS = [
    (
        "a negative bank hidden by the value",
        VALUES,
        "return amount if amount is not None and amount >= 0 else None",
        "return amount",
        ACCOUNT
        + "test_invalid_bank_assets_are_not_hidden_by_a_value[-500]",
    ),
    (
        "the whole balance counted",
        VALUES,
        'maximum_lump_sum=given["withdrawable"]',
        'maximum_lump_sum=given["balance"]',
        NOW,
    ),
    (
        "the job-bound fund counted",
        VALUES,
        'withdrawal_requires_separation=given["employment_exit_required"]',
        "withdrawal_requires_separation=False",
        NOW,
    ),
    (
        "an unknown amount read as 0",
        VALUES,
        "    unknown = [name for",
        "    given = {n: 0 if v is None else v for n, v in given.items()}\n"
        "    unknown = [name for",
        ALL,
    ),
    (
        "computed people lost from the counts",
        PEOPLE,
        "people.groupby(keys, dropna=False)",
        "people.groupby(keys)",
        ALL,
    ),
    (
        "a refused person given 0 dollars",
        PEOPLE,
        "amounts = (None,) * len(members)",
        "amounts = (0.0,) * len(members)",
        ALL,
    ),
    (
        "a twin accepted",
        PEOPLE,
        "Counter(case.case_id for case in cases)",
        "Counter(i.case.case_id for i in valued if i.case is not None)",
        PERSON
        + "test_a_twin_is_refused_although_its_double_never_reaches_the_"
        "runner[order0]",
    ),
    (
        "ordinary taxes deducted",
        VALUES,
        'early_withdrawal_penalty=given["withdrawal_penalty"]',
        "early_withdrawal_penalty="
        'given["withdrawal_penalty"] + given["taxes"]',
        ACCOUNT
        + "test_plan_penalty_is_deducted_and_ordinary_taxes_are_not",
    ),
    (
        "an unresolved election without access worth 0",
        VALUES,
        "if status == PeriodicPaymentStatus.ELIGIBLE_ELECTION_UNRESOLVED:",
        "if False:",
        UNSETTLED,
    ),
    (
        "withdrawals beside a counted account accepted",
        VALUES,
        "if assessed.countable_value > 0 and _above_zero(",
        "if assessed.countable_value < 0 and _above_zero(",
        ACCOUNT + "test_withdrawals_beside_a_counted_account_are_refused",
    ),
    (
        "somebody of exactly 65 read as younger",
        VALUES,
        "    if age < 65:",
        "    if age <= 65:",
        ACCOUNT + "test_owner_age_decides_before_the_account[65-None]",
    ),
    (
        "NaN read as known",
        VALUES,
        "return pd.isna(value) is True",
        "return value is None",
        ACCOUNT + "test_each_unknown_fact_is_named[taxes-nan]",
    ),
    (
        "facts of another number matched as far as they go",
        VALUES,
        "matched = given if len(given) == len(owned) else [None] * len(owned)",
        "matched = [*given, *[None] * len(owned)][: len(owned)]",
        ACCOUNT
        + "test_a_wrong_number_of_facts_refuses_all_of_the_owners_accounts"
        "[3]",
    ),
    (
        "the account left in the case beside its value",
        VALUES,
        "        retirement_accounts=(),\n",
        "",
        PERSON + "test_the_runner_gets_the_value_and_not_the_account",
    ),
    (
        "SSI after take-up given as the potential amount",
        PEOPLE,
        "        amounts = outcome.potential_federal_ssi\n    return",
        "        amounts = outcome.federal_ssi\n    return",
        ALL,
    ),
    (
        "outcomes of other people accepted",
        PEOPLE,
        "if tuple(outcome.person_ids) != ids:",
        "if len(outcome.person_ids) != len(ids):",
        PERSON
        + "test_outcomes_that_do_not_match_the_cases_stop_everything"
        "[people_swapped]",
    ),
    (
        "outcomes of other cases accepted",
        PEOPLE,
        "if outcome.case_id != case.case_id:",
        "if False:",
        PERSON
        + "test_outcomes_that_do_not_match_the_cases_stop_everything"
        "[another_order]",
    ),
    (
        "facts about an account that isn't there ignored",
        VALUES,
        "if given and not owned:",
        "if False:",
        ACCOUNT
        + "test_facts_about_an_account_that_is_not_there_refuse_the_case",
    ),
    (
        "status of exactly 65 read as younger",
        PEOPLE,
        "    if age >= 65:",
        "    if age > 65:",
        PERSON + "test_age_status[65-aged_65_or_over]",
    ),
    (
        "money without access accepted",
        VALUES,
        'if given["lump_sum_access"] is False and _above_zero(',
        "if False and _above_zero(",
        ACCOUNT + "test_money_cannot_be_withdrawable_without_access",
    ),
]


def run(*tests):
    return subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
        + ["--tb=line", *tests],
        capture_output=True,
        text=True,
        check=False,
    )


chosen = {int(number) for number in sys.argv[1:]} or set(
    range(1, len(FAULTS) + 1)
)
names = sorted({fault[4] for fault in FAULTS})
clean = run(*names)
print("without a fault:", clean.stdout.strip().splitlines()[-1])
if clean.returncode:
    sys.exit(clean.stdout[-3000:])
missed = 0
for number, (what, path, old, new, test) in enumerate(FAULTS, 1):
    if number not in chosen:
        continue
    text = path.read_text()
    if text.count(old) != 1:
        sys.exit(f"fault {number}: its place occurs {text.count(old)} times")
    path.write_text(text.replace(old, new))
    try:
        done = run(test)
    finally:
        path.write_text(text)
    caught = done.returncode == 1 and f"FAILED {test}" in done.stdout
    missed += not caught
    why = re.findall(r"^(?:E  |/).*", done.stdout, re.M)
    why = why[-1].split(": ", 1)[-1][:150] if why else done.stdout[-600:]
    print(f"{number:2} {'caught' if caught else 'MISSED'}: {what}")
    print(f"     {test.split('::')[1]}: {why}")
print(len(chosen) - missed, "of", len(chosen), "faults caught")
last = run(*names)
print("afterwards:", last.stdout.strip().splitlines()[-1])
sys.exit(bool(missed or last.returncode))
