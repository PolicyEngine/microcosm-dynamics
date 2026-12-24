"""Plants one fault at a time, in four copies of the folder side by side.

Each entry: what's wrong; a test that has to fail ("" for any, None for no
test); the lines and what takes their place.
"""

import os
import queue
import re
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CODE = "src/populace_dynamics/from_2024/in_payment.py"
TESTS = "tests/from_2024/test_in_payment.py"
FAULTS = [
    ("last year's increase twice", 'worked_example[Jo]', [('increase(year - 1)}', 'increase(max(year - 2, 2024))}')]),
    ('the given table is raised', 'the_start_isnt_raised', [('table = frame.reset_index(drop=True)', 'table = frame')]),
    ('rows come back by number', 'order_of_rows', [('    table.index = frame.index\n    return table', "    return table.sort_values('person_id', ignore_index=True)")]),
    ("late partner's record stands still", 'wilmas_late', [('"full_benefit", "partner_full_benefit"]]', '"full_benefit"]]')]),
    ('own full benefit stands still', 'everybody_is_explained', [('"full_benefit", "partner_full_benefit"]]', '"partner_full_benefit"]]')]),
    ('rounded to cents', 'everybody_is_explained', [('"partner_full_benefit"]] *= up', '"partner_full_benefit"]] *= up\n    table[AMOUNTS] = table[AMOUNTS].round(2)')]),
    ('conversion loses the amount', 'worked_example[Carl]', [('    work.put(converts, RETIREMENT, both, "converted")\n', '')]),
    ('conversion pays twice', 'worked_example[Carl]', [('    work.put(converts, DISABILITY, 0.0, "converted")\n', '')]),
    ('conversion drops an earlier retirement amount', 'two_worker_amounts', [('both = table[RETIREMENT] + table[DISABILITY]', 'both = table[DISABILITY].copy()')]),
    ('still a disabled worker', 'carl_becomes', [('table.loc[converts & disabled_worker, "worker_type"] = "retired_worker"', 'pass')]),
    ("every converted record is a retired worker's", 'two_worker_amounts', [('table.loc[converts & disabled_worker,', 'table.loc[converts,')]),
    ('paid after a recovery', 'worked_example[Frank]', [('    work.put(recovers, DISABILITY, 0.0, "recovered")\n', '')]),
    ('the record outlives a recovery', 'has_no_record_left', [('unpaid = recovers & table[RETIREMENT].eq(0)', 'unpaid = recovers & False')]),
    ('the record goes with a retirement amount left', 'two_worker_amounts', [('    unpaid = recovers & table[RETIREMENT].eq(0)\n    table.loc[unpaid, "worker', '    unpaid = recovers\n    table.loc[unpaid, "worker')]),
    ('only the difference stays', 'worked_example[Dora]', [('        work.put(paid, column, table[column] + lost, "own_ended")\n', '')]),
    ("added for survivors' amounts only", 'an_own_amount_that_ends', [('    gains = recovers & (adult | table["family_role"].eq("carer"))\n    for column in (SURVIVORS, DEPENDENTS):', '    gains = recovers & (adult | table["family_role"].eq("carer"))\n    for column in (SURVIVORS,):')]),
    ('added below 60 too', 'an_own_amount_that_ends', [(' & table["age"].ge(WIDOW_FROM)\n    gains', '\n    gains')]),
    ('not added for carers', 'an_own_amount_that_ends', [('(adult | table["family_role"].eq("carer"))', 'adult')]),
    ('added for every role', 'an_own_amount_that_ends', [('gains = recovers & (adult | table["family_role"].eq("carer"))', 'gains = recovers.copy()')]),
    ('added to both', 'survivors_amount_first', [('        gains &= ~paid\n', '')]),
    ('paid to 19', 'worked_example[Gabe]', [('CHILD_UNTIL = 18', 'CHILD_UNTIL = 19')]),
    ('the disabled child stops too', 'a_child_reaches_18[True]', [('work.put(grown & ~disabled,', 'work.put(grown,')]),
    ('a disabled child stays a child', 'a_child_reaches_18[True]', [('table.loc[grown & disabled, "family_role"] = "adult_child"', 'pass')]),
    ("the child outlasts the worker's recovery", 'worked_example[Finn]', [('    work.put(stops, DEPENDENTS, 0.0, "worker_not_paid")\n\n\ndef _carers', '\n\ndef _carers')]),
    ('an adult child outlasts it', 'children_when_a_worker', [('.isin(["child", "adult_child"])', '.isin(["child"])')]),
    ("others at home aren't looked at", 'children_when_a_worker', [('child & recovery_at_home & ~record_at_home', 'child & recovery_at_home')]),
    ("nobody paid at home ends a child's amount", 'an_unpaid_worker', [('child & recovery_at_home & ~record_at_home', 'child & ~record_at_home')]),
    ('a recovery anywhere', 'children_when', [('recovery_at_home = recovers.groupby(home).transform("any")', 'recovery_at_home = recovers.any()')]),
    ('in care to 18', 'only_child_reaches_16', [('IN_CARE_UNTIL = 16', 'IN_CARE_UNTIL = 18')]),
    ('no other child looked for', 'worked_example[Gail]', [('follows[looks]\n\n    alone = looks & follows.isna()', 'pd.NA\n\n    alone = looks')]),
    ('the oldest under 16', 'next_child_in_care', [('.sort_values(["age", "person_id"])', '.sort_values(["age", "person_id"], ascending=False)')]),
    ('twins by row', 'next_child_in_care', [('.sort_values(["age", "person_id"])', '.sort_values(["age"], kind="stable")')]),
    ("a disabled child isn't in care", 'disabled_child_stays', [('young | disabled, ', 'young, ')]),
    ('a dead child is still in care', 'gail_cares', [('looks = carer & ~table["care_child_person_id"].isin(in_care)', 'looks = carer & table["care_child_person_id"].isin(table["person_id"]) & ~table["care_child_person_id"].isin(in_care)')]),
    ('always the youngest', 'next_child_in_care', [('looks = carer & ~table["care_child_person_id"].isin(in_care)', 'looks = carer')]),
    ('no other right than a child', 'lena_as_a_carer', [('adult = age.ge(SPOUSE_FROM) | (table[SURVIVORS].gt(0) & widow)', 'adult = age.lt(0)')]),
    ('a wife from 61 on', 'only_child_reaches_16', [('WIDOW_FROM, DISABLED_WIDOW_FROM = 62,', 'WIDOW_FROM, DISABLED_WIDOW_FROM = 61,')]),
    ('a wife from 63 on', 'only_child_reaches_16', [('WIDOW_FROM, DISABLED_WIDOW_FROM = 62,', 'WIDOW_FROM, DISABLED_WIDOW_FROM = 63,')]),
    ('a widow from 59 on', 'only_child_reaches_16', [(' = 62, 60, 50', ' = 62, 59, 50')]),
    ('a widow from 61 on', 'only_child_reaches_16', [(' = 62, 60, 50', ' = 62, 61, 50')]),
    ('disabled widows from 49 on', 'only_child_reaches_16', [(' = 62, 60, 50', ' = 62, 60, 49')]),
    ('disabled widows from 51 on', 'only_child_reaches_16', [(' = 62, 60, 50', ' = 62, 60, 51')]),
    ('50 without a disability', 'only_child_reaches_16', [('(disabled & age.ge(DISABLED_WIDOW_FROM))', 'age.ge(DISABLED_WIDOW_FROM)')]),
    ("60 without a survivors' amount", 'only_child_reaches_16', [('(table[SURVIVORS].gt(0) & widow)', 'widow')]),
    ('a carer goes on without a child', 'only_child_reaches_16', [('        work.put(alone & ~adult, column, 0.0, "no_child_under_16")', '        pass')]),
    ("a wife's amount outlives the worker", 'worked_example[Ines]', [('    work.put(widowed, DEPENDENTS, 0.0, "worker_died")\n', '')]),
    ("a wife's amount outlasts his recovery", 'worked_example[Fay]', [('    work.put(stops, DEPENDENTS, 0.0, "worker_not_paid")\n    return ended', '    return ended')]),
    ('a wife stops though he has a retirement amount', 'two_worker_amounts', [('table.loc[recovers & table[RETIREMENT].eq(0), ', 'table.loc[recovers, ')]),
    ('a zero read as an ending', 'an_unpaid_worker', [('table.loc[recovers & table[RETIREMENT].eq(0), ', 'table.loc[table[[RETIREMENT, DISABILITY]].eq(0).all(axis=1), ')]),
    ('an event of an earlier year', 'an_unpaid_worker', [('return years.eq(year).fillna(False).astype(bool)', 'return years.le(year).fillna(False).astype(bool)')]),
    ('she falls to 0', 'worked_example[Ines]', [('    work.put(asked.index[kept], SURVIVORS, least, "kept")\n', '')]),
    ('a floor for some outcomes only', 'nobody_falls_from_60_on[1950-0.0-answer0', [('    kept &= least.gt', '    kept &= answers["outcome"].isin(["no_link", "partner_not_paid", "no_full_benefit"])\n    kept &= least.gt')]),
    ('a floor at any age', 'nobody_falls_from_60_on[1966', [('kept = asked["age"].ge(WIDOW_FROM) & ended.gt(0)', 'kept = ended.gt(0)')]),
    ('a floor from 61 on', 'nobody_falls_from_60_on[1965', [('kept = asked["age"].ge(WIDOW_FROM)', 'kept = asked["age"].gt(WIDOW_FROM)')]),
    ('the floor forgets the earlier amount', 'nobody_falls_from_60_on[1950-40.0', [('least = asked[SURVIVORS] + ended', 'least = ended')]),
    ('the floor beats a larger answer', 'nobody_falls_from_60_on[1950-0.0-answer6', [('    kept &= least.gt(answers["amount"])\n', '')]),
    ('kept, but not as an adult', 'carer_with_a_widows', [('adult = kept | answers', 'adult = answers')]),
    ('asked while waiting only', 'worked_example[Edna]', [('OPEN_OUTCOMES = ("waiting", "own_is_larger", "earlier_is_larger")', 'OPEN_OUTCOMES = ("waiting",)')]),
    ('asked after a start', 'who_is_asked', [('OPEN_OUTCOMES = ("waiting",', 'OPEN_OUTCOMES = ("started", "waiting",')]),
    ("the outcome isn't written", 'who_is_asked', [('    table.loc[asked.index, "survivor_outcome"] = answers["outcome"]\n', '')]),
    ('a new widow has no role', 'carer_with_a_widows', [('adult = kept | answers["outcome"].eq("started")', 'adult = kept')]),
    ("asked before the year's other events", 'her_own_amount_and_her_husband', [('    _own_record(work, year)\n    _children(work, year)\n    _carers(work)\n    ended = _partners(work, year)\n    _new_widows(work, ended, new_widow)\n', '    ended = _partners(work, year)\n    _new_widows(work, ended, new_widow)\n    _own_record(work, year)\n    _children(work, year)\n    _carers(work)\n')]),
    ('a role without an amount', 'everybody_is_explained', [('    table.loc[nothing, "family_role"] = "none"\n', '')]),
    ('an adult keeps a child in care', 'everybody_is_explained', [('    table.loc[~carer, "care_child_person_id"] = pd.NA\n', '')]),
    ('only falls are written down', 'everybody_is_explained', [('np.nonzero(after != before)', 'np.nonzero(after < before)')]),
    ('the first reason is named', 'both_partners_recover', [('        self.reasons.loc[changed, column] = reason', '        new = changed[self.reasons.loc[changed, column].isna()]\n        self.reasons.loc[new, column] = reason')]),
    ('a reason without a change', 'survivors_amount_first', [('        self.reasons.loc[changed, column] = reason', '        self.reasons.loc[before.index, column] = reason')]),
    ("before is last year's, not raised", 'everybody_is_explained', [('    before = table[AMOUNTS].to_numpy(copy=True)\n', '    before = table[AMOUNTS].to_numpy(copy=True) / up\n')]),
    ('(control) both columns in the other order', None, [('    for column in (SURVIVORS, DEPENDENTS):\n        work.put(grown', '    for column in (DEPENDENTS, SURVIVORS):\n        work.put(grown')]),
    ('(control) another comment', None, [('#: The outcomes with which', '#: Outcomes with which')]),
    ('18 only on the birthday itself', 'a_child_of_18_in_the_first_table', [('table["age"].ge(CHILD_UNTIL)', 'table["age"].eq(CHILD_UNTIL)')]),
    ("at 18 the survivors' amount alone ends", '', [('    for column in (SURVIVORS, DEPENDENTS):\n        work.put(grown', '    for column in (SURVIVORS,):\n        work.put(grown')]),
    ("at 18 the dependents' amount alone ends", '', [('    for column in (SURVIVORS, DEPENDENTS):\n        work.put(grown', '    for column in (DEPENDENTS,):\n        work.put(grown')]),
    ("a disability amount at home doesn't count as paid", 'children_when_a_worker_at_home_recovers[aunt2]', [('paid = table[[RETIREMENT, DISABILITY]].gt(0).any(axis=1)', 'paid = table[RETIREMENT].gt(0)')]),
    ("a retirement amount at home doesn't count as paid", '', [('paid = table[[RETIREMENT, DISABILITY]].gt(0).any(axis=1)', 'paid = table[DISABILITY].gt(0)')]),
    ('next child from any home', '', [('        .set_index("household_id")["person_id"]\n        .astype("Int64")\n    )\n    follows = table["household_id"].map(youngest)', '        .set_index("household_id")["person_id"]\n        .astype("Int64")\n    )\n    follows = table["household_id"].map(youngest).fillna(youngest.iloc[0] if len(youngest) else pd.NA)')]),
    ("a carer's amount outlives the worker", '', [('widowed = adult & _is(table["partner_died_year"], year)', 'widowed = table["family_role"].eq("adult") & _is(table["partner_died_year"], year)')]),
    ("the partner's record rises after the question", 'the_question_has_this_years_amounts', [('    table[[*AMOUNTS, "full_benefit", "partner_full_benefit"]] *= up\n', '    table[[*AMOUNTS, "full_benefit"]] *= up\n'), ('    _new_widows(work, ended, new_widow)\n    nothing', '    _new_widows(work, ended, new_widow)\n    table["partner_full_benefit"] *= up\n    nothing')]),
    ('asked with the row as it was given', '', [('[new_widow(row) for _, row in asked.iterrows()]', '[new_widow(row) for _, row in work.given.loc[asked.index].iterrows()]'), ('    work = _Year(table, reasons)\n', '    work = _Year(table, reasons)\n    work.given = frame.reset_index(drop=True)\n    work.given[SURVIVORS] *= up\n')]),
    ('asked before her own amount ends', '', [('[new_widow(row) for _, row in asked.iterrows()]', '[new_widow(row) for _, row in work.given.loc[asked.index].iterrows()]'), ('    work = _Year(table, reasons)\n', '    work = _Year(table, reasons)\n    work.given = table.copy()\n')]),
    ("the worker's end comes before the child's", 'a_childs_16th_birthday', [('    _carers(work)\n    ended = _partners(work, year)\n', '    ended = _partners(work, year)\n    _carers(work)\n')]),
    ('claim_state stays paid after a recovery', '', [('    table.loc[unpaid, "claim_state"] = "not_yet"\n', '')]),
    ('claim_state never after a recovery', '', [('"claim_state"] = "not_yet"', '"claim_state"] = "never"')]),
    ('the factor stays after a recovery', '', [('["full_benefit", "claim_factor"]] = np.nan', '["full_benefit"]] = np.nan')]),
    ('a wife loses her amount as he converts', None, [('recovers = _is(table["di_recovery_year"], year)\n    unpaid = table.loc[recovers', 'recovers = _is(table["di_recovery_year"], year) | _is(table["di_conversion_year"], year)\n    unpaid = table.loc[recovers')]),
    ('a child of 18 at home is in care', '', [('young = age.lt(IN_CARE_UNTIL)', 'young = age.le(IN_CARE_UNTIL)')]),
    ('a disabled adult at home follows as the child', '', [('        table[young]\n', '        table[young | disabled]\n')]),
    ("the own amount added is last year's", '', [('    lost = table[DISABILITY].copy()\n', '    lost = (table[DISABILITY] / 1.02).copy()\n')]),
    ("a survivors' amount at 18 for the disabled only", '', [('work.put(grown & ~disabled, column', 'work.put(grown & disabled, column')]),
    ("a death without a dependents' amount is kept too", 'an_answer_that_starts_nothing', [('kept = asked["age"].ge(WIDOW_FROM) & ended.gt(0)\n    kept &= least.gt(answers["amount"])', 'kept = asked["age"].ge(WIDOW_FROM)\n    kept &= least.ge(answers["amount"])')]),
    ('one who started keeps the old role', '', [('adult = kept | answers["outcome"].eq("started")', 'adult = kept | (answers["outcome"].eq("started") & asked["family_role"].eq("none"))')]),
    ('a grown child who recovers alone at home goes on', 'an_adult_child_who_recovers', [('stops = child & recovery_at_home & ~record_at_home', 'stops = child & recovery_at_home & ~record_at_home & ~recovers')]),
    ("the index isn't given back", '', [('    table.index = frame.index\n', '')]),
    ("the changes are those of the table's order by person", None, [('np.nonzero(after != before)', 'np.nonzero(np.abs(after - before) > 1)')]),
    ('(control) nothing changed', None, [('#: The outcomes with which', '#: Outcomes with which')]),
    ("a dead parent's child loses the amount", 'a_child_whose_parent_died_is_paid_on[700.0-0.0-2026]', [('(paid | widowed)', 'paid')]),
    ('the same, in the year of the death', 'a_child_whose_parent_died_is_paid_on[700.0-0.0-2025]', [('(paid | widowed)', 'paid')]),
    ('only a death of this year counts', 'a_child_whose_parent_died_is_paid_on[700.0-0.0-2026]', [('widowed = table["partner_died_year"].notna()', 'widowed = _is(table["partner_died_year"], year)')]),
    ('only a death of an earlier year counts', 'a_child_whose_parent_died_is_paid_on[700.0-0.0-2025]', [('widowed = table["partner_died_year"].notna()', 'widowed = table["partner_died_year"].notna() & ~_is(table["partner_died_year"], year)')]),
    ('a death in another home counts', 'worked_example[Finn]', [('(paid | widowed).groupby(home).transform("any")', 'paid.groupby(home).transform("any") | widowed.any()')]),
    ('only a death counts, not an own amount', 'children_when_a_worker', [('(paid | widowed)', 'widowed')]),
    ("only the recovering person's own loss counts", 'a_child_whose_parent_died_is_paid_on[0.0-300.0-2026]', [('(paid | widowed)', '(paid | (widowed & recovers))')]),
]
clean = Path(CODE).read_text()
folders = queue.Queue()
for n in range(4):
    top = Path(tempfile.mkdtemp()) / "copy"
    shutil.copytree(".", top, ignore=shutil.ignore_patterns("mine"))
    folders.put(top)


def failing(text):
    """The names of the tests that fail with this module."""
    top = folders.get()
    try:
        (top / CODE).write_text(text)
        done = subprocess.run(
            [sys.executable, "-m", "pytest", TESTS, "-q", "-p", "no:cacheprovider", "--tb=no", "-rfE"],
            cwd=top, env=os.environ | {"PYTHONPATH": str(top / "src")}, capture_output=True, text=True,
        )
    finally:
        folders.put(top)
    lines = done.stdout.splitlines()
    names = {re.sub(r".*?::test_| - .*", "", x) for x in lines if x.startswith(("FAILED", "ERROR"))}
    if done.returncode not in (0, 1) or bool(names) != (done.returncode == 1):
        return {f"PYTEST {done.returncode} {lines[-3:]}"}
    return names


def tried(fault):
    name, test, pairs = fault
    text = clean
    for old, new in pairs:
        if text.count(old) != 1:
            return f"BAD {name}: not planted", False
        text = text.replace(old, new)
    names = failing(text)
    broken = any(x.startswith("PYTEST") for x in names)
    good = not broken and (not names if test is None else any(test in x for x in names))
    return f"{'ok ' if good else 'BAD'} {name}: {len(names)} fail; {', '.join(sorted(names)[:3])}", good


start = time.time()
if failing(clean):
    raise SystemExit("the tests fail without a fault")
with ThreadPoolExecutor(4) as pool:
    found = list(pool.map(tried, FAULTS))
print("\n".join(line for line, _ in found))
print(len(found), "tried,", sum(not good for _, good in found), "not as expected,", round(time.time() - start), "s")
sys.exit(not all(good for _, good in found))
