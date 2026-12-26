"""Plant one fault at a time in a copy, and name the test that sees it."""

import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

C = "src/populace_dynamics/joined/run_calendar.py"
Y = "src/populace_dynamics/joined/yearly_table.py"
TESTS = ["tests/joined/test_run_calendar.py", "tests/joined/test_yearly_table.py"]
NO = "np.zeros(len(people), dtype=bool)"
F = [
    ("control", C, "", ""),
    ("bounds cut to whole years", C, "_checked_year(first), _checked_year(last)", "_checked_year(int(first)), _checked_year(int(last))"),
    ("only the keys asked for", C, "        for year in percents.keys()\n", "        for year in percents.keys()\n        if year in years\n"),
    ("a day in the message", C, '"the month has no such day"', 'f"{year} has no day {day}"'),
    ("a month in the message", C, '"a month is outside 1 to 12"', 'f"month {number} is outside 1 to 12"'),
    ("the second check overwrites", Y, "            wrong |= table", "            wrong = table"),
    ("a missing year of widowhood", Y, "~_known(since == year)", "_known(since != year)"),
    ("a kept year isn't asked", Y, "stayed & ~kept_year", NO),
    ("widowed again keeps the year", Y, ' | people.isin(weddings["person_id"])', ""),
    ("a newcomer's widowhood", Y, "        bereaved,\n    )", f"        {NO},\n    )"),
    ("an unknown second person", Y, "& ~_known(others.isin(anyone))", "& False"),
    ("an award to nobody", Y, '        ["death", "departure"]\n', '        ["death", "departure", "award"]\n'),
    ("missing dollars", Y, 'if name != "file_amounts":', "if True:"),
    ("endless dollars", Y, "good = _known((cells >= 0) & (cells < np.inf))", "good = _known(cells >= 0)"),
    ("pay without end below 0", Y, "= pay == -np.inf", "= pay == np.inf"),
    ("the age of another source", Y, "return year, year - born", "return year, age.fillna(year - born)"),
    ("the facts' own year and age", Y, "wrong[0] | wrong[1]", "wrong[0]"),
    ("only an age is known", Y, "year = year.fillna(born + age)", "year = year"),
    ("an award's age in the roster", Y, '_known(award_age != roster["di_award_age"])', "_known(award_age != award_age)"),
    ("a divorce asked of one side", Y, "((first, second), (second, first))", "((first, second),)"),
    ("a divorce without a link", Y, 'there = set(before["person_id"].tolist())', 'there = set(before["person_id"][before["spouse_person_id"].notna()].tolist())'),
    ("a wedding that names nobody", Y, "{(one, other), (one, -1)}", "{(one, other)}"),
    ("a divorce for one spouse", Y, "last_link.isin(unnamed)", "last_link.isin([])"),
    ("an own parent", Y, '_own_numbers(roster, "person_id", ROSTER["parents"])', "{}"),
    ("an own late spouse", Y, 'partners = ("spouse_person_id", "late_spouse_person_id")', 'partners = ("spouse_person_id",)'),
    ("an own place", Y, '    "places": ("worker_id", ("person_id",)),\n', ""),
    ("a late spouse at home", Y, 'late.isin(roster["person_id"])', "late.isin([])"),
    ("a missing late spouse", Y, "bereaved & ~right_late", "bereaved & ~right_late & late.notna().to_numpy()"),
    ("the first of two late spouses", Y, "(late_last & ~remarried & ~is_alone)", "late_last"),
    ("a late spouse changes", Y, "stayed & ~kept_late", NO),
    ("a conversion of last year", Y, "(converted & ~this_year)", "(converted & since.isna().to_numpy())"),
    ("a conversion without its flag", Y, "(this_year & ~converted & ~opening)", "(this_year & False)"),
    ("an opening conversion", Y, "(this_year & ~converted & ~opening)", "(this_year & ~converted)"),
    ("a conversion ahead", Y, '_known(since > roster["year"])', "_known(since < 0)"),
    ("entitled and converted", Y, "(entitled & since.notna().to_numpy())", "(entitled & False)"),
    ("the event of a conversion", Y, '(converted != _known(event.isin(["conversion"])))', "(converted & False)"),
    ("70 on the birthday", Y, 'first_day.astype("int64")', '0 * first_day.astype("int64")'),
    ("never at 70", Y, "(seventy > year)", "(seventy >= year)"),
    ("a newborn's plan", Y, 'asked = plan.notna() | roster["claim_at_fra"].notna()', 'asked = roster["claim_at_fra"].notna()'),
    ("a newborn's age for the plan", Y, 'asked = plan.notna() | roster["claim_at_fra"].notna()', "asked = plan.notna()"),
    ("a birth of another year", Y, 'after["birth_year"] == after["year"]', 'after["birth_year"] <= after["year"]'),
    ("an arrival of any kind", Y, "(arrived & ~is_arrival)", "(arrived & False)"),
    ("the index of the projection's table", Y, '    table = table.reset_index(drop=True)\n    _refuse({"REPEATED_PERSON"', '    _refuse({"REPEATED_PERSON"'),
    ("the index in a step", Y, "table.reset_index(drop=True) for table in (before", "table for table in (before"),
    ("the index in check_rows", Y, "    table = table.reset_index(drop=True)\n    _refuse(\n", "    _refuse(\n"),
    ("cells among the groups", Y, "are no groups ({types})", "are no groups ({unknown})"),
    ("a column in the place of groups", Y, "pd.DataFrame, pd.Series, pd.Index, np.ndarray)", "pd.DataFrame, np.ndarray)"),
    ("a label with a number", Y, "label.isidentifier() and not digits", "label.isidentifier()"),
    ("a wrong name in the message", Y, '"no table has this name"', 'f"no table {name}"'),
]


def one(number):
    name, path, was, new = F[number]
    text = open(path).read()
    if was and text.count(was) != 1:
        return f"{name}: NOT PLANTED ({text.count(was)})"
    top = f"planted/{number}"
    for folder in ("src", "tests", "data"):
        if os.path.isdir(folder):
            shutil.copytree(folder, f"{top}/{folder}")
    shutil.copy("pyproject.toml", top)
    if was:
        open(f"{top}/{path}", "w").write(text.replace(was, new))
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "--tb=no", "-rfE", *TESTS],
        cwd=top,
        env={**os.environ, "PYTHONPATH": os.path.abspath(f"{top}/src")},
        capture_output=True,
        text=True,
    )
    shutil.rmtree(top)
    seen = [line for line in done.stdout.splitlines() if line.startswith(("FAILED", "ERROR"))]
    return f"{name}: {seen[0].split('::')[-1].split(' - ')[0] if seen else 'SURVIVED ' + done.stdout[-60:]}"


with ThreadPoolExecutor(4) as pool:
    for line in pool.map(one, range(len(F))):
        print(line, flush=True)
