"""Faults that the second check plants: five that matter, then others."""

FIVE = [
    ("plain ints refused",
     [("    if type(value) not in (int, Fraction):\n",
       "    if type(value) is not Fraction:\n")]),
    ("payroll compared in whole cents",
     [("            if exact[name] != expected:\n",
       "            if round(exact[name]) != round(expected):\n")]),
    ("a share of exactly 1 refused",
     [("    if not 0 <= share <= 1:\n", "    if not 0 <= share < 1:\n")]),
    ("OASI's income with the tax unchecked",
     [("        if total < 0:\n",
       '        if total < 0 and not (fund == "OASI" and "tax" in label):\n')]),
    ("a cost just below 0 taken",
     [('        ("cost", cost),\n', '        ("cost", round(cost)),\n')]),
]
MORE = [
    ("only the last rate checked",
     [("    for item in rates:\n", "    for item in rates[-1:]:\n")]),
    ("an income just below 0 taken",
     [('        ("income", income),\n', '        ("income", round(income)),\n')]),
    ("a fund's income without the tax unchecked",
     [('        ("income", income),\n', "")]),
    ("the period runs to the end",
     [("            last_year=last_year,\n",
       "            last_year=years[-1].year,\n")]),
    ("one target for both funds",
     [("            targets=targets,\n",
       '            targets={f: targets["OASI"] for f in targets},\n')]),
    ("only the first unknown amount named",
     [('"the table has no amount for " + ", ".join(unknown)',
       '"the table has no amount for " + unknown[0]')]),
    ("the interest convention fixed",
     [("        measures = summary.summarize_funds(\n",
       '        interest_convention = "opening_balance"\n'
       "        measures = summary.summarize_funds(\n"),
      ('    def assign(fund: Literal["OASI", "DI"]) -> AssignedRun:\n',
       '    def assign(\n        fund, interest_convention=interest_convention\n'
       "    ):\n")]),
    ("dollars rounded twice",
     [("    return float(cents / 100)\n", "    return float(cents) / 100\n")]),
    ("administration of the other fund",
     [("        oasi, di = (extras[year, fund] for fund in _FUNDS)\n",
       "        di, oasi = (extras[year, fund] for fund in _FUNDS)\n")]),
    ("DI's tax counted as OASI's",
     [('        + amounts[f"tax_{own}"]\n', '        + amounts["tax_oasi"]\n')]),
    ("the carry flag inside complete",
     [("        complete = answered and not (\n",
       "        complete = answered and not row.odd_year_carry_affected and not (\n")]),
    ("depletion on scheduled rows too",
     [("ratio, depletion = measure.scheduled_ratio, None",
       "ratio, depletion = measure.scheduled_ratio, "
       "assigned.accounts.depletion_years[row.fund]")]),
]


def planted(text, edits):
    for old, new in edits:
        if text.count(old) != 1:
            raise SystemExit(f"found {text.count(old)} times: {old!r}")
        text = text.replace(old, new)
    return text
