"""Take each new line of the program out, or turn it round, one at a time."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

RUN = "src/populace_dynamics/group_breakdowns/compared_run.py"
PAY = "src/populace_dynamics/estimates/lifetime_measures.py"
T_RUN = "tests/group_breakdowns/test_compared_run.py"
T_PAY = "tests/estimates/test_lifetime_measures.py"
ROOT = Path.cwd()

# name, file, old text, new text, the tests that should notice
CHANGES = [
    ("sources of the wage index", RUN, "From 1975 on, the wage index comes from", "The wage index comes from", "wage_index"),
    ("every spouse compared", RUN, "        every_spouse_history=True,\n", "", "(record_that_disagrees and unpaid) or single_spouse"),
    ("case 8 after the others", RUN, "missing_index(shared) & ~others", "missing_index(shared)", "missing_index_counts"),
    ("case 8, all others", RUN, "list(reasons[:-1])", "list(reasons[:3])", "missing_index_counts"),
    ("same people as the cohort", RUN, "        cohort.careers.keys() == set(pool.person_id)\n        and careers", "        careers", "other_pay_than"),
    ("spouses of the cohort alone", RUN, "history.spouse_person_id[history.person_id.isin(pool.person_id)]", "history.spouse_person_id", "outside_the_cohort"),
    ("spouses outside the cohort", RUN, "        set(linked.dropna()) - set(pool.person_id),\n", "        set(linked.dropna()),\n", "outside_the_cohort"),
    ("22 by the last year", RUN, "            if record.birth_year + 22 <= cohort.start_year\n", "", "outsider_without"),
    ("their last year", RUN, "        spouses, raw.observed_earnings, cohort.start_year\n", "        spouses, raw.observed_earnings, cohort.start_year + 1\n", "young_spouse"),
    ("their careers", RUN, "    careers = pd.concat([careers, theirs])\n", "", "outside_the_cohort"),
    ("their unknown years", RUN, "    careers = pd.concat([careers, theirs])\n    careers = careers[careers.provenance != CareerProvenance.UNKNOWN.value]\n", "    careers = careers[careers.provenance != CareerProvenance.UNKNOWN.value]\n    careers = pd.concat([careers, theirs])\n", "outsider_without"),
    ("total has no shares", RUN, '    if group == TOTAL:\n        return {}\n', "", "poverty_both or every_row"),
    ("cases kept by OWN_ONLY", RUN, "            masks[case] = values[case].to_numpy(bool) & excludes\n", "            masks[case] = values[case].to_numpy(bool)\n", "shared_coverage"),
    ("everybody left out", RUN, '    return masks | {"all left out": assignment.unclassified_mask(group)}\n', "    return masks\n", "shared_coverage"),
    ("explained by a case", RUN, "        explained = np.logical_or.reduce([masks[case] for case in CASES])\n", "        explained = np.ones(len(missing), dtype=bool)\n", "left_out_without_a_case"),
    ("people behind each share", RUN, "                    Block(table, group, option, cells, shares, low, lines)\n", "                    Block(table, group, option, cells, shares, low)\n", "(alone_gain and cola)"),
    ("all rows together", RUN, "        if unsafe or gap:\n", "        if unsafe:\n", "few_who_gain"),
    ("those who lose a row", RUN, "            for mask in (old & ~new, new & ~old)\n        )", "            for mask in (new & ~old,)\n        )", "few_who_gain"),
    ("those who gain a row", RUN, "            for mask in (old & ~new, new & ~old)\n        )", "            for mask in (old & ~new,)\n        )", "few_who_gain"),
    ("each kept option", RUN, "            (_everybody(previous[table]), _everybody(block))\n            for previous in kept\n", "            (_everybody(previous[table]), _everybody(block))\n            for previous in kept[:1]\n", "later_of_two"),
    ("recipients alone", RUN, "name): mask & everybody\n", "name): mask\n", "share_that_shows"),
    ("everybody is 100 percent", RUN, "    known, withheld = {group_of(everybody)}, set()\n", "    known, withheld = set(), set()\n", "share_that_shows"),
    ("totals before cases", RUN, "in sorted(lines, key=lambda line: line[-1] in CASES):", "in lines:", "share_that_shows or two_options_show"),
    ("few people already hidden", RUN, "        if small(new[0]):\n            continue\n", "", "share_that_shows"),
    ("small in any draw", RUN, "        return any(0 < n[list(group)].sum() < 100 for n in people)\n", "        return all(0 < n[list(group)].sum() < 100 for n in people)\n", "one_draw_withholds"),
    ("a share within another", RUN, "                if group <= other:\n                    new.append(other - group)\n                elif", "                if", "share_that_shows or never_show"),
    ("another within a share", RUN, "                elif other <= group:\n                    new.append(group - other)\n", "", "share_that_shows or never_show"),
    ("go on from there", RUN, "            known = found\n", "            known.add(group_of(lines[line]))\n", "share_that_shows or never_show"),
    ("the other projection", RUN, "        if b.table == FIG3 or (b.group", "        if (b.group", "two_options_show"),
    ("printed options alone", RUN, "        if b.table == FIG3 or (b.group, b.option) not in dropped\n", "", "two_options_show"),
    ("test 4 has no people", RUN, "    if results.sample is None:\n        return Marks(hidden, dropped)\n    # The two", "    # The two", "minimum_public or option_by_number"),
    ("withheld in the file", RUN, "marks.withheld)", "())", "share_that_shows"),
    ("words for a share", RUN, 'WITHHELD = DROPPED.replace("this option", "this share")', "WITHHELD = DROPPED", "share_that_shows"),
    ("sentence on dates", RUN, "marriages. A marriage without a reported end goes on, also after ", "marriages. A marriage goes on after ", "survey_leaves_open"),
    ("sentence on the index", RUN, "but a missing wage index counts only people ", "but a missing wage index counts all people ", "survey_leaves_open"),
    ("sentence on sex", RUN, "The finished test leaves out ", "The test has no ", "unknown_sex"),
    ("off unless chosen", PAY, "    every_spouse_history: bool = False\n", "    every_spouse_history: bool = True\n", "every_spouse_history"),
    ("default needs pay", PAY, "                spouse_years is not None and marital.has_history(spouse)\n", "                marital.has_history(spouse)\n", "every_spouse_history"),
    ("a marriage shows a history", PAY, "                else marital.has_history(spouse) or spouse in roster\n", "                else spouse in roster\n", "every_spouse_history"),
    ("never married", PAY, "                else marital.has_history(spouse) or spouse in roster\n", "                else marital.has_history(spouse)\n", "every_spouse_history"),
    ("no roster", PAY, "(history_ids or ())", "history_ids", "every_spouse_history"),
    ("named in the record", PAY, '                    {"every_spouse_history": True}\n', "                    {}\n", "every_spouse_history"),
]


def tests(place, path, names):
    env = dict(os.environ, PYTHONPATH=f"{place}/src", COLUMNS="260")
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:warnings", "--tb=no", "-rfE", path, "-k", names],
        cwd=place, env=env, capture_output=True, text=True, timeout=400,
    )
    found = re.findall(r"^(FAILED|ERROR) \S+?::(\S+)(?: - (.*))?$", done.stdout, re.M)
    return done.returncode, found, done.stdout.strip().splitlines()[-1:]


def try_one(change):
    name, path, old, new, names = change
    text = (ROOT / path).read_text()
    if text.count(old) != 1:
        return name, f"NOT TRIED: the text occurs {text.count(old)} times", []
    with tempfile.TemporaryDirectory() as folder:
        place = Path(folder)
        for part in ("src", "tests", "scripts", "data", "docs"):
            shutil.copytree(ROOT / part, place / part)
        shutil.copy(ROOT / "pyproject.toml", place)
        (place / path).write_text(text.replace(old, new))
        try:
            code, found, last = tests(place, T_RUN if path == RUN else T_PAY, names)
        except subprocess.TimeoutExpired:
            return name, "TIMED OUT", []
    return name, f"{'NOTICED' if code == 1 and found else 'MISSED'} {last}", found


if __name__ == "__main__":
    # The unchanged files first.
    for path, column in ((T_PAY, PAY), (T_RUN, RUN)):
        names = " or ".join(sorted({c[4] for c in CHANGES if c[1] == column}))
        code, found, last = tests(ROOT, path, names)
        print("unchanged", path, "exit", code, last, found[:5], flush=True)
    with ThreadPoolExecutor(3) as pool:
        for name, result, found in pool.map(try_one, CHANGES):
            print(f"{name}: {result}")
            for kind, test, why in found[:2]:
                print(f"    {kind} {test[:100]} | {why[:80]}", flush=True)
