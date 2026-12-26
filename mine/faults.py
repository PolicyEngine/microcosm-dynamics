"""Plant one fault at a time and name the first test that fails."""

import re
import subprocess
import sys

MODULE = "src/populace_dynamics/trust_fund_feed.py"
FAULTS = {
    "no pooled check": ("> _MOST_POOLED_GAP", "> 10**6"),
    "two cents allowed": ("_MOST_POOLED_GAP = 1", "_MOST_POOLED_GAP = 2"),
    "no cent allowed": ("_MOST_POOLED_GAP = 1", "_MOST_POOLED_GAP = 0"),
    "gap without abs": (
        'if abs(answers["OASI"] - answers["DI"])',
        'if (answers["OASI"] - answers["DI"])',
    ),
    "single funds compared too": ("if fund != _POOLED:", "if not fund:"),
    "pooled answer of OASI in both": (
        "return answers[unresolved_to]",
        'return answers["OASI"]',
    ),
    "pooled answer of DI in both": (
        "return answers[unresolved_to]",
        'return answers["DI"]',
    ),
    "single fund asks for OASI's run": (
        "return paid_benefit_tax(unresolved_to, fund",
        'return paid_benefit_tax("OASI", fund',
    ),
    "asks for one run twice": (
        "home: paid_benefit_tax(home, fund",
        "home: paid_benefit_tax(unresolved_to, fund",
    ),
    "unusable answer unchecked": (
        "if type(answer) is not int:\n                # The",
        "if False:\n                # The",
    ),
    "other rule name": ('"all_unresolved_tax_to_one_fund"', '"split"'),
    "sides swapped": (
        'f"{name}_to_{fund.lower()}": side[name]',
        "f\"{name}_to_{'di' if fund == 'OASI' else 'oasi'}\": side[name]",
    ),
    "one side twice": (
        'table[table["unresolved_to"] == fund].set_index',
        'table[table["unresolved_to"] == "OASI"].set_index',
    ),
    "depletion stands once": ('        "depletion_year",\n    ]\n', "    ]\n"),
    "unresolved tax dropped": (
        "unresolved if fund == unresolved_to else 0",
        "0",
    ),
    "HI's tax to OASI": (
        'tax_oasi=amounts["tax_oasi"]',
        'tax_oasi=amounts["tax_oasi"] + amounts["tax_hi"]',
    ),
    "exchange turned": ("+ extra.railroad_exchange", "- extra.railroad_exchange"),
    "refused share as a complement": (
        "getattr(year, name).refused_share\n",
        "1 - getattr(year, name).refused_share\n",
    ),
}
with open(MODULE) as file:
    clean = file.read()
caught = 0
try:
    for name, (old, new) in FAULTS.items():
        if clean.count(old) != 1:
            print(f"NOT PLANTED ({clean.count(old)} places): {name}")
            continue
        with open(MODULE, "w") as file:
            file.write(clean.replace(old, new))
        done = subprocess.run(
            [
                sys.executable, "-m", "pytest", "-q", "-x", "--tb=no",
                "-p", "no:cacheprovider", "tests/test_trust_fund_feed.py",
            ],
            capture_output=True,
            text=True,
        )
        failed = re.search(r"^FAILED \S+::(\S+)", done.stdout, re.M)
        caught += bool(failed)
        print(f"{name}: {failed[1] if failed else 'NOT CAUGHT'}")
finally:
    with open(MODULE, "w") as file:
        file.write(clean)
print(f"{caught} of {len(FAULTS)} caught")
