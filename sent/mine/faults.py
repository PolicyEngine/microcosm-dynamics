"""Plants one fault at a time in a copy of the code; each has to fail a test.

Usage: faults.py. It prints a line for each fault with the tests that failed.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path.cwd()
PACKAGE = "src/populace_dynamics/"
OURS = PACKAGE + "from_2024/"
TESTS = "tests/from_2024/"
C, S, R = "columns.py", "start_invented.py", "runner.py"
COLUMNS, START, RUNNER = "test_columns.py", "test_start_invented.py", "test_runner.py"

# What it is, the file, the old text, the new text, the test files.
FAULTS = [
    ("control: another way to write a number", C, "_ROUNDING = 1e-6", "_ROUNDING = 0.000001", [COLUMNS, START, RUNNER]),
    ("control: another way to copy", R, "    return frame.assign(**{name: result[name].array for name in MARRIAGE})", "    out = frame.copy()\n    for name in MARRIAGE:\n        out[name] = result[name].array\n    return out", [RUNNER]),
    ("copy_marriage returns the frame unchanged", R, "    return frame.assign(**{name: result[name].array for name in MARRIAGE})", "    return frame", [RUNNER]),
    ("copy_marriage copies by position", R, '.set_index("person_id").loc[frame["person_id"]]', '.set_index("person_id")', [RUNNER]),
    ("copy_marriage takes other people", R, 'if sorted(result["person_id"]) != sorted(frame["person_id"]) or not (', "if not (", [RUNNER]),
    ("copy_marriage takes another year", R, 'result["year"].eq(context.year).all()', "True", [RUNNER]),
    ("copy_partners runs at the start only", R, "    table = copy_partners(frame)\n", "    table = frame\n", [RUNNER]),
    ("check_table runs at the start only", R, "    table = copy_partners(frame)\n    check_table(table)\n", "    table = copy_partners(frame)\n", [RUNNER]),
    ("check_table doesn't run at the start", R, "    table = copy_partners(table)\n    check_table(table)\n", "    table = copy_partners(table)\n", [RUNNER]),
    ("the first year's amounts aren't checked", R, "    for year in years:\n        check_changes(", "    for year in years[1:]:\n        check_changes(", [RUNNER]),
    ("the last year's amounts aren't checked", R, "    for year in years:\n        check_changes(", "    for year in years[:-1]:\n        check_changes(", [RUNNER]),
    ("conversions a year early", R, "                fra_schedule=params.fra_months,\n            ),\n            earnings", "                fra_schedule=lambda born: params.fra_months(born) - 12,\n            ),\n            earnings", [RUNNER]),
    ("conversions a year late", R, "                fra_schedule=params.fra_months,\n            ),\n            earnings", "                fra_schedule=lambda born: params.fra_months(born) + 12,\n            ),\n            earnings", [RUNNER]),
    ("the disabled past full age pass at the start", R, "        first, rates=rates, fra_schedule=params.fra_months\n", "        first, rates=rates, fra_schedule=lambda born: 840\n", [RUNNER]),
    ("whoever reached full age in 2024 starts as disabled", S, "(reached <= START)", "(reached < START)", [START]),
    ("whoever reaches full age in 2025 starts as retired", S, "(reached <= START)", "(reached <= START + 1)", [START]),
    ("the moved amount is paid twice", S, 'disability = found["monthly_disability"] - moved', 'disability = found["monthly_disability"]', [START]),
    ("the moved amount is lost", S, 'found["monthly_retirement"] + moved', 'found["monthly_retirement"]', [START]),
    ("a converted worker stays a disabled worker", S, "converted & was_disabled,", "converted & ~was_disabled,", [START]),
    ("the year of the conversion isn't kept", S, "reached.where(converted)", "reached.where(reached < 0)", [START]),
    ("codes 3 and 6 count as divorced", S, '**dict.fromkeys((1, 2, 3, 6), "married")', '**dict.fromkeys((1, 2), "married"), 3: "divorced", 6: "divorced"', [START]),
    ("a link to somebody divorced stays", S, "both = married & found", "both = married | found", [START]),
    ("a dropped link counts twice", S, "int(dropped.sum()) // 2", "int(dropped.sum())", [START]),
    ("separated and absent change places", S, '    3: "spouse_absent",\n    6: "separated",', '    6: "spouse_absent",\n    3: "separated",', [START]),
    ("a level for the amount only", S, 'full_benefit=found["pia_in_payment_year"]', 'full_benefit=found["pia_in_payment_year"] / persons["source_year"].map({2022: 1.0816}).fillna(1.0)', [START]),
    ("the amounts of 2022 stay as they are", S, "{name: persons[name] * factor for name in yearly}", "{name: persons[name] for name in yearly}", [START]),
    ("only the first two amounts get a level", S, "for name in AMOUNTS]", "for name in AMOUNTS[:2]]", [START]),
    ("a year without a factor passes", S, "if factor.isna().any():", "if False:", [START]),
    ("a child of 18 isn't a child", S, "| ((age == 18) & ~disabled)", "", [START]),
    ("a disabled person of 18 is a child", S, "((age == 18) & ~disabled)", "(age == 18)", [START]),
    ("an adult child is an adult", S, '        "adult_child": table["marital_status"] == "never_married",\n', "", [START]),
    ("a spouse is an adult at 63", S, "(age >= 62)", "(age >= 63)", [START]),
    ("a spouse is an adult at 61", S, "(age >= 62)", "(age >= 61)", [START]),
    ("a survivor is an adult at 61", S, "(age >= 60)", "(age >= 61)", [START]),
    ("a survivor is an adult at 59", S, "(age >= 60)", "(age >= 59)", [START]),
    ("a disabled survivor is an adult at 51", S, "(age >= 50)", "(age >= 51)", [START]),
    ("a disabled survivor is an adult at 49", S, "(age >= 50)", "(age >= 49)", [START]),
    ("a disabled spouse of 50 is an adult", S, "((survivors > 0) & survivor)", "survivor", [START]),
    ("care of a child of 16", S, "table[age < 16]", "table[age <= 16]", [START]),
    ("care of the oldest", S, '.sort_values(["age", "person_id"])', '.sort_values(["age", "person_id"], ascending=False)', [START]),
    ("of two children of one age the first row's", S, '.sort_values(["age", "person_id"])', '.sort_values("age", kind="stable")', [START]),
    ("unpaid at 70 is not_yet", S, "age >= 70", "age > 70", [START]),
    ("unpaid at 69 is never", S, "age >= 70", "age >= 69", [START]),
    ("a loss is negative pay", S, "        ).clip(lower=0),", "        ),", [START]),
    ("the claim age is the first paid year", S, 'found["birth_year"] + found["claim_age"]', 'found["claim_age"]', [START]),
    ("the seed of the invented file isn't used", S, "draw_invented_frame(n_households=n_households, seed=seed)", "draw_invented_frame(n_households=n_households, seed=1)", [START]),
    ("the seed isn't passed on", R, "draw_index=seed, ", "", [RUNNER]),
    ("a draw by row, counted from the last one", "../engine/di_entitlement.py", "    if context.rng_registry is None:\n        return rng.random(len(person_ids))\n", "    if True:\n        return rng.random(len(person_ids))[::-1]\n", [RUNNER]),
    ("new awards", R, "                rates=replace(\n                    di_rates, incidence=np.zeros_like(di_rates.incidence)\n                ),", "                rates=di_rates,", [RUNNER]),
    ("percent aren't turned into fractions", R, "tables.increase(y - 1) / 100", "tables.increase(y - 1)", [RUNNER]),
    ("any increase passes", R, "if not 0 <= increase <= _LARGEST_INCREASE:", "if False:", [RUNNER]),
    ("a negative increase passes", R, "if not 0 <= increase <= _LARGEST_INCREASE:", "if not increase <= _LARGEST_INCREASE:", [RUNNER]),
    ("any chance passes", R, "if not 0 <= chance <= 1:", "if False:", [RUNNER]),
    ("a negative chance passes", R, "if not 0 <= chance <= 1:", "if not chance <= 1:", [RUNNER]),
    ("the chance at the last age isn't asked for", R, "range(LAST_AGE + 1)", "range(LAST_AGE)", [RUNNER]),
    ("a year more is asked for", R, "    years = range(START + 1, last + 1)\n", "    years = range(START + 1, last + 1)\n    tables.increase(START - 1)\n", [RUNNER]),
    ("pay gets this December's increase", R, "increase=increases.__getitem__,", "increase=lambda y: increases[min(y + 1, last - 1)],", [RUNNER]),
    ("another gap than the one given", R, "partner_age_gap=partner_age_gap,", "partner_age_gap=2,", [RUNNER]),
    ("new_widow without the law", R, "new_widow=partial(new_widow, params=params)", "new_widow=partial(new_widow, params=None)", [RUNNER]),
    ("a spouse is gone without a mark", R, "wrong = int((gone != dead).sum())", "wrong = int((dead & ~gone).sum())", [RUNNER]),
    ("marked as dead and still there", R, "wrong = int((gone != dead).sum())", "wrong = int((gone & ~dead).sum())", [RUNNER]),
    ("the marks lose somebody", R, 'if set(marked["person_id"]) != set(survivors["person_id"]):', "if False:", [RUNNER]),
    ("dollars without the weight", R, "total = (weight * dollars[who]).sum()", "total = dollars[who].sum()", [RUNNER]),
    ("a dead parent is forgotten after a year", R, 'bereaved |= set(last.loc[gone & paid, "household_id"])', 'bereaved = set(last.loc[gone & paid, "household_id"])', [RUNNER]),
    ("any death at home counts as a paid worker's", R, "last.loc[gone & paid,", "last.loc[gone,", [RUNNER]),
    ("every child counts, whoever died", R, '                & table["household_id"].isin(bereaved),\n', "                ,\n", [RUNNER]),
    ("adults of 59 are old enough", R, "(age < 60) &", "(age < 59) &", [RUNNER]),
    ("own amounts at any age are counted", R, "(age < 18) & (own > 0)", "(own > 0)", [RUNNER]),
    ("the list isn't printed", R, "        LEFT_OUT,\n", "", [RUNNER]),
    ("a missing flag turns into True", C, '    _refuse({f"no value in {name}": table[name].isna() for name in flags})\n', "", [COLUMNS]),
    ("a spouse of 61 is old enough", R, "(age < 62),", "(age < 61),", [RUNNER]),
    ("a spouse of 62 is too young", R, "(age < 62),", "(age < 63),", [RUNNER]),
    ("copy_partners clears the others", C, "    out = frame.copy()\n    linked", '    out = frame.copy()\n    out["partner_full_benefit"] = np.nan\n    linked', [COLUMNS]),
    ("copy_partners copies by position", C, 'theirs = frame.set_index("person_id").reindex(\n        out.loc[linked, "spouse_person_id"].astype("int64")\n    )\n    for name', 'theirs = frame[linked]\n    for name', [COLUMNS]),
]
# Every rule of the two checks, left out one at a time.
RULES = """an age that isn't
an age outside
a repeated person_id
a code in sex
a code in marital_status
a code in no_link_reason
a code in survivor_outcome
a code in family_role
a code in worker_type
a code in claim_state
a code in partner_worker_type
a code in partner_claim_state
a code in di_event
a wrong amount in weight
a wrong amount in earnings
a wrong amount in monthly_retirement
a wrong amount in monthly_disability
a wrong amount in monthly_survivors
a wrong amount in monthly_dependents
a wrong amount in full_benefit
a wrong amount in claim_factor
a wrong amount in partner_full_benefit
a wrong amount in partner_claim_factor
neither a link nor
a reason on
a link to oneself
a link to nobody
a one-sided link
a link to somebody who isn't married
an outcome without
the partner's birth_year
the partner's worker_type
the partner's full_benefit
the partner's claim_factor
the partner's first_paid_year
the partner's claim_state
di_entitled that
claim_state that
family_role that
a full benefit times
a full benefit that
a carer without
care of a child
a child in care
unknown kind or reason
a change of another year
a change for somebody
two changes
retirement: changed and not listed
disability: changed and not listed
survivors: changed and not listed
dependents: changed and not listed
retirement: listed and not changed
retirement: other amounts
a late spouse's""".splitlines()
RULE = "for rule, n in counts.items() if n]"
FAULTS += [(f"left out: {rule}", C, RULE, RULE.replace("if n]", f"if n and {rule!r} not in rule]"), [COLUMNS]) for rule in RULES]
NAMES = "for what, names in wrong.items() if names"
FAULTS += [(f"left out: {what}", C, NAMES, f"{NAMES} and what != {what!r}", [COLUMNS]) for what in ("missing columns", "unknown columns", "columns of another type")]


CELLS, ORDER = "test_each_person_has_the_files_own_cells", "test_benefits_in_another_order_stop_it"
LIST, MOST = "test_what_the_run_leaves_out_is_counted_and_printed", "test_the_largest_increase_and_chance_are_allowed"
GOOD = "test_a_good_table_passes"
SEX = 'np.where(persons["is_female"], "female", "male")'
TWO = 'two_benefits_possible=found["limit_two_reasons"]'
CELL = "        year=START,\n        age=age,"
SAME = 'if not found["person_id"].equals(persons["person_id"]):'
YOUNG = '(role == "adult") & (survivors > 0) & too_young'
OLDER = '(table["source_year"] < START) & (every > 0)'
PAIR = '                table["worker_type"] == "two_worker_amounts",\n                own,'
DIVORCED = '(table["marital_status"] == "divorced") & (dependents > 0),\n                dependents,'
UNDER_62 = '(role == "adult") & (dependents > 0) & (age < 62)'
# The same, and the test that has to fail.
AIMED = [
    ("men and women change places", S, SEX, 'np.where(persons["is_female"], "male", "female")', [START], CELLS),
    ("everybody is a woman", S, SEX, '"female"', [START], CELLS),
    ("the second reason is lost", S, TWO, "two_benefits_possible=False", [START], CELLS),
    ("the second reason is another flag", S, TWO, 'two_benefits_possible=found["limit_needs_linked_pia"]', [START], CELLS),
    ("the clone index is lost", S, CELL, "        support_clone_index=0,\n" + CELL, [START], CELLS),
    ("the source year is lost", S, CELL, "        source_year=START,\n" + CELL, [START], CELLS),
    ("everybody shares one home", S, CELL, "        household_id=1,\n" + CELL, [START], CELLS),
    ("everybody has one weight", S, 'weight=persons["person_weight"]', "weight=2.0", [START], CELLS),
    ("benefits in another order pass", S, SAME, "if False:", [START], ORDER),
    ("benefits need the same people only", S, SAME, 'if set(found["person_id"]) != set(persons["person_id"]):', [START], ORDER),
    ("care of a child under 15 only", S, "table[age < 16]", "table[age < 15]", [START], "test_family_roles"),
    ("120 years are too many", C, "between(0, 120)", "between(0, 119)", [COLUMNS], GOOD),
    ("newborns are refused", C, "between(0, 120)", "between(1, 120)", [COLUMNS], GOOD),
    ("20 percent is refused", R, "if not 0 <= increase <= _LARGEST_INCREASE:", "if not 0 <= increase < _LARGEST_INCREASE:", [RUNNER], MOST),
    ("0 percent is refused", R, "if not 0 <= increase <= _LARGEST_INCREASE:", "if not 0 < increase <= _LARGEST_INCREASE:", [RUNNER], LIST),
    ("a chance of 1 is refused", R, "if not 0 <= chance <= 1:", "if not 0 <= chance < 1:", [RUNNER], MOST),
    ("the list names a worker's benefit only", R, "a worker's, a spouse's or a child's benefit,", "a worker's benefit,", [RUNNER], LIST),
    ("the list is silent on recoveries at home", R, " A recovery at home ends\n", "\n", [RUNNER], LIST),
    ("older years: unpaid people count", R, OLDER, '(table["source_year"] < START)', [RUNNER], LIST),
    ("older years: 2024 counts", R, OLDER, '(table["source_year"] <= START) & (every > 0)', [RUNNER], LIST),
    ("a lost worker: adult children don't count", R, 'role.isin(["child", "adult_child"])', 'role.isin(["child"])', [RUNNER], LIST),
    ("a lost worker: children don't count", R, 'role.isin(["child", "adult_child"])', 'role.isin(["adult_child"])', [RUNNER], LIST),
    ("a lost worker: anybody at home counts", R, 'role.isin(["child", "adult_child"])\n                & (dependents > 0)', "(dependents > 0)", [RUNNER], LIST),
    ("adult children: without a survivors' amount", R, '(role == "adult_child") & (survivors > 0)', '(role == "adult_child")', [RUNNER], LIST),
    ("too young: anybody", R, YOUNG, "(survivors > 0) & too_young", [RUNNER], LIST),
    ("too young: carers count", R, YOUNG, 'role.isin(["adult", "carer"]) & (survivors > 0) & too_young', [RUNNER], LIST),
    ("too young: children count", R, YOUNG, 'role.isin(["adult", "child"]) & (survivors > 0) & too_young', [RUNNER], LIST),
    ("too young: without a survivors' amount", R, YOUNG, '(role == "adult") & too_young', [RUNNER], LIST),
    ("too young: disabled people under 50 don't count", R, "too_young = (age < 50) | (", "too_young = (age < 0) | (", [RUNNER], LIST),
    ("too young: disabled people of 50 count", R, "too_young = (age < 50) | (", "too_young = (age <= 50) | (", [RUNNER], LIST),
    ("too young: only under 50", R, 'too_young = (age < 50) | ((age < 60) & ~table["reports_disability"])', "too_young = age < 50", [RUNNER], LIST),
    ("too young: the disabled under 60 count", R, '((age < 60) & ~table["reports_disability"])', "(age < 60)", [RUNNER], LIST),
    ("two amounts: the dollars of all four", R, PAIR, PAIR.replace("own,", "every,"), [RUNNER], LIST),
    ("divorced: the dollars of all four", R, DIVORCED, DIVORCED.replace("dependents,", "every,"), [RUNNER], LIST),
    ("under 62: anybody", R, UNDER_62, "(dependents > 0) & (age < 62)", [RUNNER], LIST),
    ("waiting: the dollars of all four", R, "== outcome,\n                    survivors,", "== outcome,\n                    every,", [RUNNER], LIST),
    ("own amounts under 18: at 18 too", R, "(age < 18) & (own > 0)", "(age <= 18) & (own > 0)", [RUNNER], LIST),
    ("marks with the year before", R, "mark_deaths(frame, survivors, context.year)", "mark_deaths(frame, survivors, context.year - 1)", [RUNNER], "test_the_year_of_a_death_shows_a_widow_with_his_number_and_record"),
]
FAULTS = [(*fault, None) for fault in FAULTS] + AIMED



def plant(fault):
    what, name, old, new, files, aim = fault
    with tempfile.TemporaryDirectory() as place:
        top = Path(place)
        for part in ("src", "tests"):
            shutil.copytree(HERE / part, top / part)
        (top / "data").symlink_to(HERE / "data")
        path = (top / OURS / name).resolve()
        text = path.read_text()
        if text.count(old) != 1:
            return what, aim, None, f"the old text is there {text.count(old)} times"
        path.write_text(text.replace(old, new))
        env = os.environ | {"PYTHONPATH": str(top / "src")}
        done = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", "-rfE", *(TESTS + f for f in files)],
            cwd=top, env=env, capture_output=True, text=True,
        )
        failed = re.findall(r"^(?:FAILED|ERROR) \S*?::(\S+)", done.stdout, re.M)
        tail = done.stdout.strip().splitlines()[-1] if done.stdout.strip() else done.stderr[-200:]
        return what, aim, sorted({f.split("[")[0] for f in failed}), tail


with ThreadPoolExecutor(4) as pool:
    results = list(pool.map(plant, FAULTS))
bad = 0
for what, aim, failed, tail in results:
    good = failed is not None and bool(failed) != what.startswith("control") and (aim is None or aim in failed)
    bad += not good
    print("ok  " if good else "LOOK", "|", what, "|", ", ".join(failed or ["none"]), "|", tail)
print(len(results), "faults and controls,", bad, "to look at")
sys.exit(bool(bad))
