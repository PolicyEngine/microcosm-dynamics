"""Put one fault at a time into the module and see which tests fail."""

import re
import subprocess
import sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/trust_fund_feed.py")
TESTS = "tests/test_trust_fund_feed.py"
FIVE = [
    (
        "unresolved tax dropped",
        [("assigned = unresolved if fund == unresolved_to else 0", "assigned = 0")],
        "test_one_year_closing",
        "6999600",
    ),
    (
        "HI's tax given to OASI",
        [
            (
                '+ amounts[f"tax_{own}"]\n',
                '+ amounts[f"tax_{own}"]\n'
                '        + (amounts["tax_hi"] if own == "oasi" else 0)\n',
            )
        ],
        "test_no_income_is_lost_in_either_run",
        "",
    ),
    (
        "the exchange's sign turned",
        [("+ extra.railroad_exchange", "- extra.railroad_exchange")],
        "test_one_year_cost",
        "5460000",
    ),
    (
        "earnings as the denominator",
        [('            exact["weighted_taxable_payroll"],\n', '            exact["total_earnings"],\n')],
        "test_one_year_rates",
        "Fraction(561, 5080)",
    ),
    (
        "None read as 0",
        [
            ("if getattr(row, name, 0) is None", "if False"),
            (
                "    if type(value) not in (int, Fraction):\n",
                "    value = 0 if value is None else value\n"
                "    if type(value) not in (int, Fraction):\n",
            ),
        ],
        "test_an_unknown_amount_is_never_zero",
        "DID NOT RAISE",
    ),
]
OTHER = [
    ("later years forget", [("so_far = so_far and complete", "so_far = complete")]),
    ("share without rows", [("return refused == 0 and share == 0", "return refused == 0")]),
    ("rate of 1 refused", [("and item.rate > 1", "and item.rate >= 1")]),
    ("losses forgotten", [(' or amounts["earnings_unresolved"] or losses', ' or amounts["earnings_unresolved"]')]),
    ("one run's income unchecked", [('income + amounts["tax_fund_unresolved"],', "income,")]),
    ("payroll cut, not rounded", [("round(year.taxable_payroll)", "int(year.taxable_payroll)")]),
    ("cost cut, not rounded", [("round(cost)", "int(cost)")]),
    (
        "income rounded with the tax",
        [("round(income) + assigned", "round(income + (year.tax_fund_unresolved if fund == unresolved_to else 0))")],
    ),
    ("payable ratio from the wrong path", [("ratio, rates = measure.payable_ratio", "ratio, rates = measure.scheduled_ratio")]),
    ("negative exchange refused", [('if value < 0 and name != "railroad_exchange"', "if value < 0")]),
    ("years in the caller's order", [("for year in sorted(rows)", "for year in rows")]),
    ("rates read once", [("rates = tuple(interest_rates)", "rates = interest_rates")]),
    ("depletion of the other run", [("depletion = assigned.accounts", "depletion = run.to_oasi.accounts")]),
    ("fixed-width integers kept", [("operator.index(value.numerator), operator.index(value.denominator)", "value.numerator, value.denominator")]),
    ("the two runs swapped", [('assign("OASI"), assign("DI")', 'assign("DI"), assign("OASI")')]),
    ("payroll years unmatched", [('    _match_years(payroll, table, "the payroll")\n', "")]),
    ("share above 1 taken", [("if not 0 <= share <= 1", "if share < 0")]),
    ("cost rounded half up", [("round(cost)", "int(cost + Fraction(1, 2))")]),
    ("tax rounded half up", [("round(year.tax_fund_unresolved)", "int(year.tax_fund_unresolved + Fraction(1, 2))")]),
    ("one share for all", [("getattr(year, name).refused_share", "year.tax_coverage.refused_share")]),
    ("complete so far in both columns", [('"complete": year.complete,', '"complete": year.complete_so_far,')]),
    ("blank source taken", [("or not row.source.strip()", "or not row.source")]),
    ("outside years unmatched", [("    if rows.keys() != wanted:", "    if wanted - rows.keys():")]),
    ("sources swapped", [("sources=(oasi.source, di.source)", "sources=(di.source, oasi.source)")]),
    ("tax cut, not rounded", [("round(year.tax_fund_unresolved)", "int(year.tax_fund_unresolved)")]),
    ("income cut, not rounded", [("round(income) + assigned", "int(income) + assigned")]),
    ("income rounded half up", [("round(income) + assigned", "(2 * income + 1) // 2 + assigned")]),
    ("rows without share", [("return refused == 0 and share == 0", "return share == 0")]),
    ("unresolved earnings forgotten", [('unresolved or amounts["earnings_unresolved"] or losses', "unresolved or losses")]),
    ("negative cost taken", [('        ("cost", cost),\n', "")]),
    ("payroll repeats taken", [("        if year in payroll:\n", "        if False:\n")]),
    ("table repeats taken", [("        if year in table:\n", "        if False:\n")]),
    ("other cost forgotten", [("        + extra.other_cost\n", "")]),
    ("other income forgotten", [("        + extra.other_income\n", "")]),
]


def tests():
    done = subprocess.run(
        [sys.executable, "-m", "pytest", TESTS, "-vv", "-rf", "--tb=short", "-p", "no:cacheprovider"],
        capture_output=True,
        text=True,
    )
    failed = re.findall(r"^FAILED \S+::(\w+)", done.stdout, re.M)
    last = done.stdout.strip().splitlines()[-1]
    return failed, last, done.stdout


clean = MODULE.read_text()
failed, last, _ = tests()
print("clean:", last)
if failed:
    sys.exit("the clean module fails, so planting says nothing")
bad = 0
for name, edits, *named in FIVE + OTHER:
    text = clean
    for old, new in edits:
        if text.count(old) != 1:
            sys.exit(f"{name}: found {text.count(old)} times: {old!r}")
        text = text.replace(old, new)
    MODULE.write_text(text)
    try:
        failed, last, output = tests()
    finally:
        MODULE.write_text(clean)
    caught = bool(failed)
    if named:
        caught = named[0] in failed and named[1] in output
        name = f"FIVE {name} -> {named[0]}"
    bad += not caught
    print("caught" if caught else "MISSED", "|", name, "|", last, "|", *sorted(set(failed))[:6])
failed, last, _ = tests()
print("clean again:", last, "| missed:", bad)
sys.exit(bool(bad or failed))
