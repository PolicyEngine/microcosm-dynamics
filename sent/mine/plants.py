"""More faults, one at a time. For each: do the tests see it, and does my
comparison? One that only the comparison sees is a hole in the tests."""

import re
import subprocess
import sys
import time
from pathlib import Path

CODE = Path("src/populace_dynamics/from_2024/in_payment.py")
TESTS = "tests/from_2024/test_in_payment.py"
ENDS = "    for column in (SURVIVORS, DEPENDENTS):\n        work.put(grown"
FAULTS = [
    ("18 only on the birthday itself", 'table["age"].ge(CHILD_UNTIL)', 'table["age"].eq(CHILD_UNTIL)'),
    ("at 18 the survivors' amount alone ends", ENDS, "    for column in (SURVIVORS,):\n        work.put(grown"),
    ("at 18 the dependents' amount alone ends", ENDS, "    for column in (DEPENDENTS,):\n        work.put(grown"),
    ("a disability amount at home doesn't count as paid", "paid = table[[RETIREMENT, DISABILITY]].gt(0).any(axis=1)", "paid = table[RETIREMENT].gt(0)"),
    ("a retirement amount at home doesn't count as paid", "paid = table[[RETIREMENT, DISABILITY]].gt(0).any(axis=1)", "paid = table[DISABILITY].gt(0)"),
    ("next child from any home", '        .set_index("household_id")["person_id"]\n        .astype("Int64")\n    )\n    follows = table["household_id"].map(youngest)', '        .set_index("household_id")["person_id"]\n        .astype("Int64")\n    )\n    follows = table["household_id"].map(youngest).fillna(youngest.iloc[0] if len(youngest) else pd.NA)'),
    ("a carer's amount outlives the worker", 'widowed = adult & _is(table["partner_died_year"], year)', 'widowed = table["family_role"].eq("adult") & _is(table["partner_died_year"], year)'),
    ("the partner's record rises after the question", '    table[[*AMOUNTS, "full_benefit", "partner_full_benefit"]] *= up\n', '    table[[*AMOUNTS, "full_benefit"]] *= up\n', '    _new_widows(work, ended, new_widow)\n    nothing', '    _new_widows(work, ended, new_widow)\n    table["partner_full_benefit"] *= up\n    nothing'),
    ("asked with the row as it was given", "[new_widow(row) for _, row in asked.iterrows()]", "[new_widow(row) for _, row in work.given.loc[asked.index].iterrows()]", "    work = _Year(table, reasons)\n", "    work = _Year(table, reasons)\n    work.given = frame.reset_index(drop=True)\n    work.given[SURVIVORS] *= up\n"),
    ("asked before her own amount ends", "[new_widow(row) for _, row in asked.iterrows()]", "[new_widow(row) for _, row in work.given.loc[asked.index].iterrows()]", "    work = _Year(table, reasons)\n", "    work = _Year(table, reasons)\n    work.given = table.copy()\n"),
    ("the worker's end comes before the child's", "    _carers(work)\n    ended = _partners(work, year)\n", "    ended = _partners(work, year)\n    _carers(work)\n"),
    ("claim_state stays paid after a recovery", '    table.loc[unpaid, "claim_state"] = "not_yet"\n', ""),
    ("claim_state never after a recovery", '"claim_state"] = "not_yet"', '"claim_state"] = "never"'),
    ("the factor stays after a recovery", '["full_benefit", "claim_factor"]] = np.nan', '["full_benefit"]] = np.nan'),
    ("a wife loses her amount as he converts", 'recovers = _is(table["di_recovery_year"], year)\n    unpaid = table.loc[recovers', 'recovers = _is(table["di_recovery_year"], year) | _is(table["di_conversion_year"], year)\n    unpaid = table.loc[recovers'),
    ("a child of 18 at home is in care", "young = age.lt(IN_CARE_UNTIL)", "young = age.le(IN_CARE_UNTIL)"),
    ("a disabled adult at home follows as the child", "        table[young]\n", "        table[young | disabled]\n"),
    ("the own amount added is last year's", "    lost = table[DISABILITY].copy()\n", "    lost = (table[DISABILITY] / 1.02).copy()\n"),
    ("a survivors' amount at 18 for the disabled only", "work.put(grown & ~disabled, column", "work.put(grown & disabled, column"),
    ("a death without a dependents' amount is kept too", 'kept = asked["age"].ge(WIDOW_FROM) & ended.gt(0)\n    kept &= least.gt(answers["amount"])', 'kept = asked["age"].ge(WIDOW_FROM)\n    kept &= least.ge(answers["amount"])'),
    ("one who started keeps the old role", 'adult = kept | answers["outcome"].eq("started")', 'adult = kept | (answers["outcome"].eq("started") & asked["family_role"].eq("none"))'),
    ("a grown child who recovers alone at home goes on", "stops = child & recovery_at_home & ~paid_at_home", "stops = child & recovery_at_home & ~paid_at_home & ~recovers"),
    ("the index isn't given back", "    table.index = frame.index\n", ""),
    ("the changes are those of the table's order by person", "np.nonzero(after != before)", "np.nonzero(np.abs(after - before) > 1)"),
    ("(control) nothing changed", "#: The outcomes with which", "#: Outcomes with which"),
]


def failing():
    done = subprocess.run([sys.executable, "-m", "pytest", TESTS, "-q", "-x", "-p", "no:cacheprovider", "--tb=no", "-rfE"],
                          capture_output=True, text=True)  # fmt: skip
    return re.findall(r"^(?:FAILED|ERROR) \S*::test_(\S+)", done.stdout, re.M) or (["?"] if done.returncode else [])


clean, start, odd = CODE.read_text(), time.time(), 0
for name, *pairs in FAULTS:
    text = clean
    for old, new in zip(pairs[::2], pairs[1::2], strict=True):
        if text.count(old) != 1:
            print("NOT PLANTED", name, text.count(old))
            odd += 1
        text = text.replace(old, new)
    CODE.write_text(text)
    tests = failing()
    mine = subprocess.run([sys.executable, "mine/compare.py", "quick"], capture_output=True, text=True)
    sees = [x for x in mine.stdout.splitlines() if x.startswith("BAD")]
    word = "seen by the tests" if tests else ("ONLY THE COMPARISON" if sees else "nobody sees it")
    print(f"{word:20} {name}: tests {tests[:1]}, comparison {len(sees)} of its checks: {sees[0][4:70] if sees else ''}")
CODE.write_text(clean)
print(len(FAULTS), "tried,", odd, "not planted,", round(time.time() - start), "s")
