"""Put further faults in with the same procedure as planted.py."""

import sys

import planted

planted.FAULTS = {
    "a a list of service months is taken": (
        "        self_employment_months,\n"
        "        substantial_service_months,\n    ):\n",
        "        self_employment_months,\n    ):\n",
    ),
    "b unresolved church pay is listed as a wage": (
        '        "covered_self_employment", False, "self_employment_facts_unresolved"\n',
        '        "covered_self_employment", False, "wage_eligibility_unresolved"\n',
    ),
    "c thresholds go for a noncovered gain of unknown type too": (
        '        and part.coverage == "unresolved"\n'
        "        and part.amount_cents > 0\n",
        "        and part.amount_cents > 0\n",
    ),
    "d thresholds go for any unresolved gain": (
        '        part.kind == "unknown"\n'
        '        and part.coverage == "unresolved"\n',
        '        part.coverage == "unresolved"\n',
    ),
    "e an excluded part leaves payroll as well": (
        "    return _with_statuses(pay, (part.coverage for part in pay.parts))\n",
        "    return _with_statuses(\n"
        "        pay,\n"
        "        (\n"
        '            "noncovered"\n'
        '            if part.earnings_test == "excluded"\n'
        "            else part.coverage\n"
        "            for part in pay.parts\n"
        "        ),\n"
        "    )\n",
    ),
    "f the most ignores the yearly maximum": (
        "parameters, se_threshold_cents=0, church_threshold_cents=0\n",
        "parameters,\n"
        "            se_threshold_cents=0,\n"
        "            church_threshold_cents=0,\n"
        "            taxable_maximum_cents=2**62,\n",
    ),
    "g a missing amount is found in the first part only": (
        "    if any(part.amount_cents is None for part in pay.parts):\n",
        "    if any(part.amount_cents is None for part in pay.parts[:1]):\n",
    ),
    "h counts leave the weights out": (
        "Count(year, label, len(found), sum(found, Fraction()))",
        "Count(year, label, len(found), Fraction(len(found)))",
    ),
}
sys.exit(planted.main(sys.argv[1:], ""))
