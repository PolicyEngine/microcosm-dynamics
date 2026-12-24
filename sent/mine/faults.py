"""Plants one fault at a time and prints which tests fail."""

import re
import subprocess
import sys
import time
from pathlib import Path

CODE = Path("src/populace_dynamics/from_2024/in_payment.py")
TESTS = "tests/from_2024/test_in_payment.py"
FAULTS = [
    # what's wrong, the line, the line with the fault, a test that must fail
    ("last year's increase twice", "increase(year - 1)}", "increase(max(year - 2, 2024))}", "worked_example[Jo]"),
    ("the given table is raised", "table = frame.reset_index(drop=True)", "table = frame", "the_start_isnt_raised"),
    ("rows come back by number", "    table.index = frame.index\n    return table", "    return table.sort_values('person_id', ignore_index=True)", "order_of_rows"),
    ("late partner's record stands still", '"full_benefit", "partner_full_benefit"]]', '"full_benefit"]]', "wilmas_late"),
    ("own full benefit stands still", '"full_benefit", "partner_full_benefit"]]', '"partner_full_benefit"]]', "everybody_is_explained"),
    ("rounded to cents", '"partner_full_benefit"]] *= up', '"partner_full_benefit"]] *= up\n    table[AMOUNTS] = table[AMOUNTS].round(2)', "everybody_is_explained"),
    ("conversion loses the amount", '    work.put(converts, RETIREMENT, both, "converted")\n', "", "worked_example[Carl]"),
    ("conversion pays twice", '    work.put(converts, DISABILITY, 0.0, "converted")\n', "", "worked_example[Carl]"),
    ("conversion drops an earlier retirement amount", "both = table[RETIREMENT] + table[DISABILITY]", "both = table[DISABILITY].copy()", "two_worker_amounts"),
    ("still a disabled worker", 'table.loc[converts & disabled_worker, "worker_type"] = "retired_worker"', "pass", "carl_becomes"),
    ("every converted record is a retired worker's", "table.loc[converts & disabled_worker,", "table.loc[converts,", "two_worker_amounts"),
    ("paid after a recovery", '    work.put(recovers, DISABILITY, 0.0, "recovered")\n', "", "worked_example[Frank]"),
    ("the record outlives a recovery", "unpaid = recovers & table[RETIREMENT].eq(0)", "unpaid = recovers & False", "has_no_record_left"),
    ("the record goes with a retirement amount left", "    unpaid = recovers & table[RETIREMENT].eq(0)\n    table.loc[unpaid, \"worker", "    unpaid = recovers\n    table.loc[unpaid, \"worker", "two_worker_amounts"),
    ("only the difference stays", '        work.put(paid, column, table[column] + lost, "own_ended")\n', "", "worked_example[Dora]"),
    ("added for survivors' amounts only", "    gains = recovers & (adult | table[\"family_role\"].eq(\"carer\"))\n    for column in (SURVIVORS, DEPENDENTS):", "    gains = recovers & (adult | table[\"family_role\"].eq(\"carer\"))\n    for column in (SURVIVORS,):", "an_own_amount_that_ends"),
    ("added below 60 too", ' & table["age"].ge(WIDOW_FROM)\n    gains', "\n    gains", "an_own_amount_that_ends"),
    ("not added for carers", '(adult | table["family_role"].eq("carer"))', "adult", "an_own_amount_that_ends"),
    ("added for every role", 'gains = recovers & (adult | table["family_role"].eq("carer"))', "gains = recovers.copy()", "an_own_amount_that_ends"),
    ("added to both", "        gains &= ~paid\n", "", "survivors_amount_first"),
    ("paid to 19", "CHILD_UNTIL = 18", "CHILD_UNTIL = 19", "worked_example[Gabe]"),
    ("the disabled child stops too", "work.put(grown & ~disabled,", "work.put(grown,", "a_child_reaches_18[True]"),
    ("a disabled child stays a child", 'table.loc[grown & disabled, "family_role"] = "adult_child"', "pass", "a_child_reaches_18[True]"),
    ("the child outlasts the worker's recovery", '    work.put(stops, DEPENDENTS, 0.0, "worker_not_paid")\n\n\ndef _carers', "\n\ndef _carers", "worked_example[Finn]"),
    ("an adult child outlasts it", '.isin(["child", "adult_child"])', '.isin(["child"])', "children_when_a_worker"),
    ("others at home aren't looked at", "child & recovery_at_home & ~paid_at_home", "child & recovery_at_home", "children_when_a_worker"),
    ("nobody paid at home ends a child's amount", "child & recovery_at_home & ~paid_at_home", "child & ~paid_at_home", "an_unpaid_worker"),
    ("a recovery anywhere", 'recovery_at_home = recovers.groupby(home).transform("any")', "recovery_at_home = recovers.any()", "children_when"),
    ("in care to 18", "IN_CARE_UNTIL = 16", "IN_CARE_UNTIL = 18", "only_child_reaches_16"),
    ("no other child looked for", "follows[looks]\n\n    alone = looks & follows.isna()", "pd.NA\n\n    alone = looks", "worked_example[Gail]"),
    ("the oldest under 16", '.sort_values(["age", "person_id"])', '.sort_values(["age", "person_id"], ascending=False)', "next_child_in_care"),
    ("twins by row", '.sort_values(["age", "person_id"])', '.sort_values(["age"], kind="stable")', "next_child_in_care"),
    ("a disabled child isn't in care", "young | disabled, ", "young, ", "disabled_child_stays"),
    ("a dead child is still in care", 'looks = carer & ~table["care_child_person_id"].isin(in_care)', 'looks = carer & table["care_child_person_id"].isin(table["person_id"]) & ~table["care_child_person_id"].isin(in_care)', "gail_cares"),
    ("always the youngest", 'looks = carer & ~table["care_child_person_id"].isin(in_care)', "looks = carer", "next_child_in_care"),
    ("no other right than a child", "adult = age.ge(SPOUSE_FROM) | (table[SURVIVORS].gt(0) & widow)", "adult = age.lt(0)", "lena_as_a_carer"),
    ("a wife from 61 on", "WIDOW_FROM, DISABLED_WIDOW_FROM = 62,", "WIDOW_FROM, DISABLED_WIDOW_FROM = 61,", "only_child_reaches_16"),
    ("a wife from 63 on", "WIDOW_FROM, DISABLED_WIDOW_FROM = 62,", "WIDOW_FROM, DISABLED_WIDOW_FROM = 63,", "only_child_reaches_16"),
    ("a widow from 59 on", " = 62, 60, 50", " = 62, 59, 50", "only_child_reaches_16"),
    ("a widow from 61 on", " = 62, 60, 50", " = 62, 61, 50", "only_child_reaches_16"),
    ("disabled widows from 49 on", " = 62, 60, 50", " = 62, 60, 49", "only_child_reaches_16"),
    ("disabled widows from 51 on", " = 62, 60, 50", " = 62, 60, 51", "only_child_reaches_16"),
    ("50 without a disability", "(disabled & age.ge(DISABLED_WIDOW_FROM))", "age.ge(DISABLED_WIDOW_FROM)", "only_child_reaches_16"),
    ("60 without a survivors' amount", "(table[SURVIVORS].gt(0) & widow)", "widow", "only_child_reaches_16"),
    ("a carer goes on without a child", '        work.put(alone & ~adult, column, 0.0, "no_child_under_16")', "        pass", "only_child_reaches_16"),
    ("a wife's amount outlives the worker", '    work.put(widowed, DEPENDENTS, 0.0, "worker_died")\n', "", "worked_example[Ines]"),
    ("a wife's amount outlasts his recovery", '    work.put(stops, DEPENDENTS, 0.0, "worker_not_paid")\n    return ended', "    return ended", "worked_example[Fay]"),
    ("a wife stops though he has a retirement amount", "table.loc[recovers & table[RETIREMENT].eq(0), ", "table.loc[recovers, ", "two_worker_amounts"),
    ("a zero read as an ending", "table.loc[recovers & table[RETIREMENT].eq(0), ", "table.loc[table[[RETIREMENT, DISABILITY]].eq(0).all(axis=1), ", "an_unpaid_worker"),
    ("an event of an earlier year", "return years.eq(year).fillna(False).astype(bool)", "return years.le(year).fillna(False).astype(bool)", "an_unpaid_worker"),
    ("she falls to 0", '    work.put(asked.index[kept], SURVIVORS, least, "kept")\n', "", "worked_example[Ines]"),
    ("a floor for some outcomes only", "    kept &= least.gt", '    kept &= answers["outcome"].isin(["no_link", "partner_not_paid", "no_full_benefit"])\n    kept &= least.gt', "nobody_falls_from_60_on[1950-0.0-answer0"),
    ("a floor at any age", 'kept = asked["age"].ge(WIDOW_FROM) & ended.gt(0)', "kept = ended.gt(0)", "nobody_falls_from_60_on[1966"),
    ("a floor from 61 on", 'kept = asked["age"].ge(WIDOW_FROM)', 'kept = asked["age"].gt(WIDOW_FROM)', "nobody_falls_from_60_on[1965"),
    ("the floor forgets the earlier amount", "least = asked[SURVIVORS] + ended", "least = ended", "nobody_falls_from_60_on[1950-40.0"),
    ("the floor beats a larger answer", '    kept &= least.gt(answers["amount"])\n', "", "nobody_falls_from_60_on[1950-0.0-answer6"),
    ("kept, but not as an adult", "adult = kept | answers", "adult = answers", "carer_with_a_widows"),
    ("asked while waiting only", 'OPEN_OUTCOMES = ("waiting", "own_is_larger", "earlier_is_larger")', 'OPEN_OUTCOMES = ("waiting",)', "worked_example[Edna]"),
    ("asked after a start", 'OPEN_OUTCOMES = ("waiting",', 'OPEN_OUTCOMES = ("started", "waiting",', "who_is_asked"),
    ("the outcome isn't written", '    table.loc[asked.index, "survivor_outcome"] = answers["outcome"]\n', "", "who_is_asked"),
    ("a new widow has no role", 'adult = kept | answers["outcome"].eq("started")', "adult = kept", "carer_with_a_widows"),
    ("asked before the year's other events", "    _own_record(work, year)\n    _children(work, year)\n    _carers(work)\n    ended = _partners(work, year)\n    _new_widows(work, ended, new_widow)\n", "    ended = _partners(work, year)\n    _new_widows(work, ended, new_widow)\n    _own_record(work, year)\n    _children(work, year)\n    _carers(work)\n", "her_own_amount_and_her_husband"),
    ("a role without an amount", '    table.loc[nothing, "family_role"] = "none"\n', "", "everybody_is_explained"),
    ("an adult keeps a child in care", '    table.loc[~carer, "care_child_person_id"] = pd.NA\n', "", "everybody_is_explained"),
    ("only falls are written down", "np.nonzero(after != before)", "np.nonzero(after < before)", "everybody_is_explained"),
    ("the first reason is named", "        self.reasons.loc[changed, column] = reason", "        new = changed[self.reasons.loc[changed, column].isna()]\n        self.reasons.loc[new, column] = reason", "both_partners_recover"),
    ("a reason without a change", "        self.reasons.loc[changed, column] = reason", "        self.reasons.loc[before.index, column] = reason", "survivors_amount_first"),
    ("before is last year's, not raised", "    before = table[AMOUNTS].to_numpy(copy=True)\n", "    before = table[AMOUNTS].to_numpy(copy=True) / up\n", "everybody_is_explained"),
    ("(control) both columns in the other order", '    for column in (SURVIVORS, DEPENDENTS):\n        work.put(grown', '    for column in (DEPENDENTS, SURVIVORS):\n        work.put(grown', None),
    ("(control) another comment", "#: The outcomes with which", "#: Outcomes with which", None),
]


def failing() -> set[str]:
    done = subprocess.run(
        [sys.executable, "-m", "pytest", TESTS, "-q", "-p", "no:cacheprovider", "--tb=no", "-rfE"],
        capture_output=True,
        text=True,
    )
    lines = done.stdout.splitlines()
    names = {re.sub(r".*::test_| - .*", "", x) for x in lines if x.startswith(("FAILED", "ERROR"))}
    if done.returncode not in (0, 1) or bool(names) != (done.returncode == 1):
        raise SystemExit(f"pytest ended with {done.returncode}: {lines[-5:]}")
    return names


started, clean, wrong = time.time(), CODE.read_text(), 0
if failing():
    raise SystemExit("the tests fail without a fault")
for name, old, new, test in FAULTS:
    if clean.count(old) != 1:
        print("NOT PLANTED", name, clean.count(old))
        wrong += 1
        continue
    CODE.write_text(clean.replace(old, new))
    names = failing()
    if test is None:
        good = not names
    else:
        good = any(part in found for part in test.split("|") for found in names)
    wrong += not good
    print("ok " if good else "BAD", f"{name}: {len(names)} fail;", ", ".join(sorted(names)[:4]))
CODE.write_text(clean)
print(len(FAULTS), "tried,", wrong, "wrong,", round(time.time() - started), "s")
sys.exit(bool(wrong))
