"""Put one fault at a time into the module, and list the tests that fail."""

import re
import subprocess
import sys
from pathlib import Path

SOURCE = Path("src/populace_dynamics/income_resources/rank_ageing.py")
TESTS = "tests/income_resources/test_rank_ageing.py"
CASE = {
    1: "test_debts_zeros_and_a_rank_that_equals_a_share",
    2: "test_equal_amounts_share_one_rank",
    3: "test_a_total_adds_aged_parts_each_with_its_own_index",
    4: "test_a_unit_without_an_amount_is_named_and_counted",
}
STEPS = (
    "        steps = equal[:, None] if value[equal[0]] == 0 "
    "else equal[None, :]\n"
)
# Name, old text, new text, and the hand-made case that has to fail.
FAULTS = [
    (
        "an unknown is read as 0",
        "    numbers = np.full(len(column), np.nan)\n",
        "    numbers = np.zeros(len(column))\n",
        4,
    ),
    (
        "one rank for all zeros",
        STEPS,
        "        steps = equal[None, :]\n",
        1,
    ),
    (
        "equal amounts ranked by row order",
        STEPS,
        "        steps = equal[:, None]\n",
        2,
    ),
    (
        "interpolation between values",
        '            value[at] = cell["value"].to_numpy()[reached] * factor\n',
        "            value[at] = factor * np.interp(\n"
        '                rank[at], cell["share_at_or_below"], cell["value"]\n'
        "            )\n",
        1,
    ),
    (
        "one factor for all amounts",
        "    for name, factor in factors.items():\n",
        "    for name in factors:\n"
        "        factor = next(iter(factors.values()))\n",
        3,
    ),
    (
        "a unit without an amount is left out of the counts",
        "        for one in states\n",
        '        for one in states\n        if one != "not_at_start"\n',
        4,
    ),
    # More faults than the plan for the module asks for.
    (
        "the share has to exceed the rank",
        'np.searchsorted(cell["share_at_or_below"], rank[at])',
        'np.searchsorted(cell["share_at_or_below"], rank[at], "right")',
        1,
    ),
    (
        "the start's group gives the amount",
        '_rows_by_group(now, state == "aged")',
        '_rows_by_group(then, state == "aged")',
        1,
    ),
    (
        "a thin group is used later",
        "~(pd.Series(then).isin(used) & pd.Series(now).isin(used))",
        "~pd.Series(then).isin(used)",
        4,
    ),
    (
        "a thin group is used at the start",
        "~(pd.Series(then).isin(used) & pd.Series(now).isin(used))",
        "~pd.Series(now).isin(used)",
        4,
    ),
    (
        "a total ignores the signs",
        "sum(sign * aged[part] for part, sign in parts.items())",
        "sum(aged[part] for part in parts)",
        3,
    ),
    (
        "units that are gone count by a weight of 1",
        'rows["weight"].to_numpy()\n',
        "np.ones(len(rows))\n",
        4,
    ),
    (
        "running sums are rounded at each step",
        "            below = _exact_sum([*below, *here])\n",
        "            below = [sum([*below, *here])]\n",
        "test_ranks_equal_shares_for_weights_that_floats_cannot_hold",
    ),
    (
        "index levels keep the precision they came in",
        "    levels = {year: float(level) for year, level in index.items()}\n",
        "    levels = index\n",
        "test_an_index_in_single_precision_loses_nothing_more",
    ),
    (
        "the changed households come first",
        "            [position < 0, changed, ~known, no_group, thin],\n"
        "            AMOUNT_STATES[:-1],\n",
        "            [changed, position < 0, ~known, no_group, thin],\n"
        '            ("changed", "not_at_start", *AMOUNT_STATES[2:-1]),\n',
        "test_the_first_state_that_applies_is_given",
    ),
]


def failed_tests():
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
        + ["--tb=line", "-rfE", TESTS],
        capture_output=True,
        text=True,
    )
    names = re.findall(r"^(?:FAILED|ERROR) \S+?::(\w+)", done.stdout, re.M)
    return names, done.stdout.strip().splitlines()[-1]


clean = SOURCE.read_text()
names, last = failed_tests()
print("without a fault:", last)
bad = bool(names)
for name, old, new, case in FAULTS:
    assert clean.count(old) == 1, (name, clean.count(old))
    SOURCE.write_text(clean.replace(old, new))
    names, last = failed_tests()
    SOURCE.write_text(clean)
    expected = CASE.get(case, case)
    caught = expected in names
    bad |= not caught
    print("caught" if caught else "MISSED", "|", name, "| by", expected)
    print("    all that fail:", ", ".join(sorted(set(names))), "|", last)
names, last = failed_tests()
print("the faults taken out again:", last)
sys.exit(bad or bool(names))
