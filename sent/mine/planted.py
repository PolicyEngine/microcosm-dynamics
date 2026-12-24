"""Changed copies of the two payment modules: one mended, the others broken."""

import types
from pathlib import Path

import populace_dynamics.from_2024.in_payment as in_payment
import populace_dynamics.from_2024.widowing as widowing

SOURCE = {"pay": Path(in_payment.__file__).read_text(), "new_widow": Path(widowing.__file__).read_text()}

# 402(q)(3)(C): with an own disability benefit the cut is on the rest alone.
MENDED = (
    "    more = widow_benefit(own, float(full), early, float(factor), law) - own\n",
    "    full, factor = float(full), float(factor)\n"
    "    whole = full * max(1.0, factor)\n"
    "    excess = max(0.0, whole - float(row[\"monthly_disability\"]))\n"
    "    benefit = whole - survivor_reduction(early, law) * excess\n"
    "    if factor < 1:\n"
    "        benefit = min(benefit, full * max(factor, law.rib_lim_pia_share))\n"
    "    more = max(own, benefit) - own\n",
)


def changed(name, old, new):
    text = SOURCE[name]
    assert text.count(old) == 1, (name, old, text.count(old))
    text = text.replace(old, new).replace("import widow_benefit\n", "import widow_benefit\nfrom populace_dynamics.ss.benefits import survivor_reduction\n")
    module = types.ModuleType("changed")
    import sys
    sys.modules["changed"] = module
    exec(compile(text, name, "exec"), module.__dict__)
    return {name: getattr(module, name)}


FAULTS = {
    "raised by the increase of the year itself": ("pay", "increase(year - 1)}, year - 1, year)", "increase(min(year, 2026))}, year - 1, year)"),
    "a converted amount is lost": ("pay", 'work.put(converts, RETIREMENT, both, "converted")', "pass"),
    "an own amount that ends isn't given back": ("pay", 'work.put(paid, column, table[column] + lost, "own_ended")', "pass"),
    "children are paid until 19": ("pay", "CHILD_UNTIL = 18", "CHILD_UNTIL = 19"),
    "a child counts as in care until 18": ("pay", "IN_CARE_UNTIL = 16", "IN_CARE_UNTIL = 18"),
    "a wife's amount goes on after the death": ("pay", 'work.put(widowed, DEPENDENTS, 0.0, "worker_died")', "pass"),
    "a wife's amount goes on after his recovery": ("pay", 'work.put(stops, DEPENDENTS, 0.0, "worker_not_paid")\n    return ended', "return ended"),
    "nobody keeps the old amount": ("pay", 'kept = asked["age"].ge(WIDOW_FROM) & ended.gt(0)', 'kept = asked["age"].ge(200) & ended.gt(0)'),
    "only the waiting are asked": ("pay", 'OPEN_OUTCOMES = ("waiting", "own_is_larger", "earlier_is_larger")', 'OPEN_OUTCOMES = ("waiting",)'),
    "full age is 67 for every survivor": ("new_widow", "date(int(row[\"birth_year\"]), 7, 1)", "date(1970, 7, 1)"),
    "the own benefit isn't taken off": ("new_widow", "float(factor), law) - own\n", "float(factor), law)\n"),
    "his early claim is forgotten": ("new_widow", "early, float(factor), law)", "early, max(1.0, float(factor)), law)"),
    "his late claim is forgotten": ("new_widow", "early, float(factor), law)", "early, min(1.0, float(factor)), law)"),
}
HARMLESS = ("pay", "nothing = table[SURVIVORS].eq(0) & table[DEPENDENTS].eq(0)", "nothing = (table[SURVIVORS] + table[DEPENDENTS]).eq(0)")

# The same at a recovery: the whole widow's benefit, with the cut of the start.
RECOVERY = (
    "    _own_record(work, year)\n",
    "    _own_record(work, year)\n"
    "    started = _is(table[\"di_recovery_year\"], year) & table[\"survivor_outcome\"].eq(\"started\")\n"
    "    for label, row in table[started].iterrows():\n"
    "        row[\"age\"] = max(WIDOW_FROM, row[\"partner_died_year\"] - row[\"birth_year\"])\n"
    "        row[SURVIVORS] = 0.0\n"
    "        work.put([label], SURVIVORS, [new_widow(row)[0]], \"own_ended\")\n",
)
