"""My own faults, one at a time in a copy; which tests notice them?"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE, OURS, TESTS = Path.cwd(), "src/populace_dynamics/from_2024/", "tests/from_2024/"
C, S, R = "columns.py", "start_invented.py", "runner.py"
FAULTS = [
    ("control: nothing changed", S, "START = 2024\n", "START = 2024\n"),
    ("men and women change places", S, 'np.where(persons["is_female"], "female", "male")', 'np.where(persons["is_female"], "male", "female")'),
    ("everybody is a woman", S, 'np.where(persons["is_female"], "female", "male")', '"female"'),
    ("two_benefits_possible is always False", S, 'two_benefits_possible=found["limit_two_reasons"]', "two_benefits_possible=False"),
    ("two_benefits_possible is another flag", S, 'two_benefits_possible=found["limit_two_reasons"]', 'two_benefits_possible=found["limit_needs_linked_pia"]'),
    ("first_table takes a stock in another order", S, 'if not found["person_id"].equals(persons["person_id"]):', "if False:"),
    ("the list says that only workers don't claim", R, "a worker's, a spouse's or a child's benefit, gets a new\n", "a worker's benefit, gets a new\n"),
    ("the clone index is lost", S, "        year=START,\n        age=age,", "        year=START,\n        support_clone_index=0,\n        age=age,"),
    ("the source year is lost", S, "        year=START,\n        age=age,", "        year=START,\n        source_year=START,\n        age=age,"),
    ("the stock's seed isn't used", S, "        seed=seed,\n    )\n    return first_table", "        seed=1,\n    )\n    return first_table"),
    ("everybody in the home shares one home", S, "        year=START,\n        age=age,", '        year=START,\n        household_id=1,\n        age=age,'),
    ("an 18-year-old's care counts", S, "table[age < 16]", "table[age < 15]"),
    ("older years: people without amounts count too", R, '(table["source_year"] < START) & (every > 0)', '(table["source_year"] < START)'),
    ("older years: 2024 counts too", R, '(table["source_year"] < START) & (every > 0)', '(table["source_year"] <= START) & (every > 0)'),
    ("a lost parent: adult children don't count", R, 'role.isin(["child", "adult_child"])', 'role.isin(["child"])'),
    ("a lost parent: anybody in the home counts", R, '                role.isin(["child", "adult_child"])\n                & (dependents > 0)', "                (dependents > 0)"),
    ("adult children: without a survivors' amount", R, '(role == "adult_child") & (survivors > 0)', '(role == "adult_child")'),
    ("too young: carers and children count too", R, '(role == "adult") & (survivors > 0) & too_young', "(survivors > 0) & too_young"),
    ("too young: disabled adults under 50 don't count", R, "too_young = (age < 50) | (", "too_young = (age < 0) | ("),
    ("too young: only under 50", R, 'too_young = (age < 50) | ((age < 60) & ~table["reports_disability"])', "too_young = age < 50"),
    ("too young: without a survivors' amount", R, '(role == "adult") & (survivors > 0) & too_young', '(role == "adult") & too_young'),
    ("two amounts: the dollars of all four", R, '                table["worker_type"] == "two_worker_amounts",\n                own,', '                table["worker_type"] == "two_worker_amounts",\n                every,'),
    ("divorced: the dollars of all four", R, "& (dependents > 0),\n                dependents,\n            ),\n            \"children", "& (dependents > 0),\n                every,\n            ),\n            \"children"),
    ("own amounts under 18: at 18 too", R, "(age < 18) & (own > 0)", "(age <= 18) & (own > 0)"),
    ("marks with the year before", R, "marked = mark_deaths(frame, survivors, context.year)", "marked = mark_deaths(frame, survivors, context.year - 1)"),
    ("the marks compare the survivors with themselves", R, "marked = mark_deaths(frame, survivors, context.year)", "marked = mark_deaths(survivors, survivors, context.year)"),
    ("20 percent is refused", R, "if not 0 <= increase <= _LARGEST_INCREASE:", "if not 0 <= increase < _LARGEST_INCREASE:"),
    ("0 percent is refused", R, "if not 0 <= increase <= _LARGEST_INCREASE:", "if not 0 < increase <= _LARGEST_INCREASE:"),
    ("a chance of 1 is refused", R, "if not 0 <= chance <= 1:", "if not 0 <= chance < 1:"),
    ("a death by age 120 only", C, "between(0, 120)", "between(0, 119)"),
    ("newborns are refused", C, "between(0, 120)", "between(1, 120)"),
    ("copy_partners: the partner's own spouse's cells", C, 'theirs[name].astype(COLUMNS[column])', '(theirs[name] if name != "first_paid_year" else theirs[name].fillna(1990)).astype(COLUMNS[column])'),
]


def plant(fault):
    what, name, old, new = fault
    with tempfile.TemporaryDirectory() as place:
        top = Path(place)
        for part in ("src", "tests"):
            shutil.copytree(HERE / part, top / part)
        (top / "data").symlink_to(HERE / "data")
        path = top / OURS / name
        text = path.read_text()
        if text.count(old) != 1:
            return f"??  | {what} | the old text is there {text.count(old)} times"
        path.write_text(text.replace(old, new))
        done = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", "-rfE",
             *(TESTS + f for f in ("test_columns.py", "test_start_invented.py", "test_runner.py", "test_worked_example.py"))],
            cwd=top, env=os.environ | {"PYTHONPATH": str(top / "src")}, capture_output=True, text=True,
        )
        failed = sorted({f.split("[")[0] for f in re.findall(r"^(?:FAILED|ERROR) \S*?::(\S+)", done.stdout, re.M)})
        tail = (done.stdout.strip().splitlines() or [done.stderr[-200:]])[-1]
        return f"{'seen   ' if failed else 'MISSED '} | {what} | {', '.join(failed) or 'none'} | {tail}"


with ThreadPoolExecutor(4) as pool:
    print(*pool.map(plant, FAULTS), sep="\n")
