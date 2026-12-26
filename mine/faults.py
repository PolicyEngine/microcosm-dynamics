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
    ("no key asked", C, 'plain_int(year, "the year of an increase"): percents[year]', "year: percents[year]"),
    ("a new marriage of a widow", Y, "again = is_married & people.isin(living", "again = is_married & people.isin(weddings"),
    ("the dead and the departed", Y, '~kind.isin(\n        ["death", "departure"]\n    )', "True"),
    ("whoever came isn't known", Y, "anyone = pd.concat([ever, now])", "anyone = pd.concat([before['person_id'], now])"),
    ("last year isn't known", Y, "anyone = pd.concat([ever, now])", "anyone = pd.concat([came, now])"),
    ("two who came and part", Y, "one in there and not", "not"),
    ("pay below 0 in the past", Y, 'faults["EARNINGS_NEGATIVE"] = pay == -np.inf', 'faults["EARNINGS_NEGATIVE"] = pay < 0'),
    ("the facts' pay", Y, '"past_pay": "labor", "facts": "earnings"', '"past_pay": "labor"'),
    ("our own names with digits", Y, "    if any(label in columns for columns in groups):\n        return True\n", ""),
    ("an array of groups", Y, "pd.Series, pd.Index, np.ndarray)", "pd.Series, pd.Index)"),
    ("a table of groups", Y, "cells = (str, pd.DataFrame,", "cells = (str,"),
    ("a table's name that isn't text", Y, "    if not isinstance(name, str):\n        # A table", "    if False:\n        # A table"),
    ("a birth of last year", Y, '(roster["birth_year"] == year)', '(roster["birth_year"] == year - 1)'),
    ("a partner without a row", Y, "(is_alone & late.isna().to_numpy())", "is_alone"),
    ("a late spouse of a new marriage", Y, "late.isna().to_numpy() | late_wed | late_last", "late_wed | late_last"),
    ("a new late spouse of the unwidowed", Y, "~is_widowed & (late.isna().to_numpy() | late_wed | late_last)", "~is_widowed"),
    ("a new year of the unwidowed", Y, "~is_widowed & since.isna().to_numpy()", "~is_widowed"),
    ("a year of widowhood ahead", Y, '_known(widowhood > roster["year"])', '_known(widowhood < 0)'),
    ("a divorce ends what a wedding began", Y, "ended = people.isin(divorces[\"person_id\"]) | _known(\n        last_link.isin(unnamed)\n    )", "ended = people.isin(divorces[\"person_id\"])"),
    ("the table's age before the facts'", Y, 'table["di_award_age"].fillna(known["di_award_age"])', 'known["di_award_age"].fillna(table["di_award_age"])'),
    ("the table's year before the facts'", Y, 'table["di_award_year"].fillna(known["di_award_year"])', 'known["di_award_year"].fillna(table["di_award_year"])'),
    ("the conversion and the claim", Y, 'roster["di_entitled"] | roster["di_conversion_year"].notna()', 'roster["di_entitled"]'),
    ("the kind of a birth", Y, "_known(entry.isin([ENTRY_KIND_BIRTH])) & (", "(True) & ("),
    ("births are arrivals", Y, "is_arrival = _known(entry.isin([ENTRY_KIND_IMMIGRANT]))", "is_arrival = _known(entry.isin([ENTRY_KIND_IMMIGRANT, ENTRY_KIND_BIRTH]))"),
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
