"""Put each fault into ret_years.py, run the named tests, take it out."""

import re
import subprocess
import sys
from hashlib import sha256
from pathlib import Path

CODE = Path("src/populace_dynamics/track_b/ret_years.py")
TESTS = "tests/test_track_b_ret_years.py"
WHOLE = CODE.read_text()

# name, old text, new text, tests to run ("" for all), what the failure shows
FIVE = [
    (
        "1 a blank grace state each year",
        "GraceYearState() if person.grace is None else person.grace,",
        "GraceYearState(),",
        "test_rosa_loses_nine_months",
        r"2023, 7\)",
    ),
    (
        "2 the year's own months left out",
        "        found = _lost_months(record, outcome.ledger)\n"
        "        plan = in_force(found, entitled)\n",
        "        found = _lost_months(record, outcome.ledger)\n"
        "        plan = in_force({}, entitled)\n",
        "test_rosa_loses_nine_months",
        r"8333, 5|1666\.6",
    ),
    (
        "3 partial months left out",
        "            partial_work_deduction_months=so_far.partial,\n",
        "",
        "test_a_couple_shares",
        r"3854, 5|770\.8",
    ),
    (
        "4 the months of 2025 credited before 2029",
        "            left = outcome.benefits.adjusted_reduction_months\n",
        "            left = reduction.months - len(\n"
        "                {m for m in credits if first <= m < max(january, due)}\n"
        "            )\n",
        "test_a_widow_s_months_count_at_62",
        r"5693, 5|1138\.6",
    ),
    (
        "5 a refused year read as having no lost months",
        "LostMonths(unknown=months))",
        "LostMonths())",
        "test_a_refused_year_leaves_its_mark",
        r"2024: |lost_months_unknown",
    ),
]
MORE = [
    ("a raise without entitlement", "or (due >= january and not counts):", "or False:"),
    ("the dead's unknown months refuse", "            if counts and any(\n", "            if any(\n"),
    ("no raise at 62", "        raises.insert(0, at_62)\n", "        pass\n"),
    ("grace_history_unknown never", "        return refuse(_GRACE_UNKNOWN)\n", "        pass\n"),
    ("two records keep the grace year", "            and on_record[person_id].two_record_entitlement\n", "            and False\n"),
    ("a refused year keeps the grace year", "        return finish(None, reason, (), {}, unknown)",
     "        kept = {p: q.grace for p, q in people.items()}\n        return finish(None, reason, (), kept, unknown)"),
    ("two prices at most", "    for _ in range(1 + due):\n", "    for _ in range(min(2, 1 + due)):\n"),
    ("the limit itself is not quiet", "work.wages[month - 1] <= limit", "work.wages[month - 1] < limit"),
    ("services ignored", "                and month not in work.substantial_service_months,\n", "                and True,\n"),
    ("the usual limit in the FRA year", "        if fra_month\n", "        if False\n"),
    ("old claims forgotten", "{**state.claims, **claims}", "dict(claims)"),
    ("the worker's rate under the maximum", "or (maximum and not old_age)", "or maximum"),
    ("no cap for a disabled widow", "min(pair[1], period)", "pair[1]"),
    ("rates before the claim checked", "            if index < reduction.first:\n                continue\n", ""),
    ("every raise listed", "            if due >= january and left < months[start]:\n", "            if due >= january:\n"),
    ("the raise refusal ignored", "                if counts and refusal is None:\n", "                if False:\n"),
    ("unknown state never settled", "(person_id in known or decision.protected_months)", "(person_id in known)"),
    ("months before the run known", "LostMonths(unknown=earlier)", "LostMonths()"),
    ("endings ignored", "tuple(family_year.endings.get(person_id, ()))", "()"),
    ("the chart's limit ignored", "    if policy is MonthlyLimitPolicy.NONSTATUTORY_CHART_CEILING:\n", "    if False:\n"),
    ("the proration ignored", "                nese_proration_policy=nese_proration_policy,\n", ""),
    ("this year's raises in the first price", "    table = in_force(found, {}).months\n",
     "    table = in_force(found, {k: range(1, 13) for k in claims}).months\n"),
    ("full and partial swapped", "(part if row.net_due else full)", "(full if row.net_due else part)"),
    ("a wife's months count for the widow", "        kind = _KINDS.get(types[row.beneficiary_id][row.month - 1])\n",
     "        kind = _KINDS.get(types[row.beneficiary_id][11])\n"),
    ("counts drop refused families", '("everybody", "refused", result.reason)', '("refused", result.reason)'),
]


def run(tests):
    command = [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", TESTS]
    done = subprocess.run(command + (["-k", tests] if tests else []), capture_output=True, text=True)
    return done.returncode, done.stdout


def plant(name, old, new, tests="", shows=""):
    assert WHOLE.count(old) == 1, (name, WHOLE.count(old))
    CODE.write_text(WHOLE.replace(old, new))
    try:
        code, text = run(tests)
    finally:
        CODE.write_text(WHOLE)
    failed = re.findall(r"^FAILED \S+::(\S+)", text, re.M)
    caught = code == 1 and bool(failed) and (not shows or re.search(shows, text) is not None)
    print("caught" if caught else "MISSED", "|", name, "|", *failed)
    if shows:
        lines = [x.strip()[:150] for x in text.splitlines() if x.startswith("E ") and re.search(shows, x)]
        print("      ", *lines[:2], sep="\n       ")
    return caught


code, text = run("")
print("without a fault:", text.strip().splitlines()[-1])
assert code == 0, text[-6000:]
results = [plant(*fault) for fault in FIVE]
print("the five:", sum(results), "of", len(results))
results = [plant(*fault) for fault in MORE]
print("the others:", sum(results), "of", len(results))
print("taken out again:", sha256(CODE.read_bytes()).hexdigest() == sha256(WHOLE.encode()).hexdigest())
