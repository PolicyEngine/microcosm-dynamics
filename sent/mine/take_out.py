"""Take each new line out once, and say which tests then fail.

Works on copies of this folder, four at a time.  Give ``check`` as the only
word to see whether each piece stands in its file exactly once.  Nothing new
starts after the given number of seconds; the rest is counted.
"""

import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Queue

PROGRAM = "src/populace_dynamics/mortality_ses/earnings_check.py"
CASES = "src/populace_dynamics/mortality_ses/earnings_check_cases.py"
TESTS = "tests/mortality_ses/test_earnings_check.py"
SLOW = (
    "test_a_right_table_with_chances_of_one_passes_on_all_runs",
    "test_a_release_needs_equal_copies_and_every_run",
    "test_the_check_passes_the_right_table_and_sees_every_fault",
    "test_the_right_table_passes_in_every_year",
    "test_the_printed_years_come_from_the_chances_people_have",
    "test_the_level_is_one_if_the_model_is_exactly_right",
    "test_the_invented_people_show_half_of_a_joiners_own_weight",
)

P, C = PROGRAM, CASES
TAKE_OUT = [
    (
        "lines at the top in any order",
        P,
        "        if row[0] != name or len(row) < 2",
        "        if row[0] not in TOP_LINES or len(row) < 2",
    ),
    (
        "lines at the top may hold more",
        P,
        "len(row) < 2 or any(row[2:]):",
        "len(row) < 2:",
    ),
    (
        "01000 is read as 1000",
        P,
        'marks["U"] not in ("", *PEOPLE_COUNTS)',
        'marks["U"].lstrip("0") not in ("", *PEOPLE_COUNTS)',
    ),
    (
        "U can be any number",
        P,
        ' or marks["U"] not in ("", *PEOPLE_COUNTS):',
        ":",
    ),
    (
        "U may be empty with K filled",
        P,
        "    elif copy.per_people is None:\n",
        "    elif False:\n",
    ),
    (
        "spaces may stand beside a number",
        P,
        "cells = [row for row in rows if any(row)]",
        "cells = [[c.strip() for c in row] for row in rows if any(row)]",
    ),
    (
        "no blank: hyphen of its own",
        P,
        'BLANK_SIGNS = "-\\u2010\\u2011\\u2012\\u2013\\u2014\\u2015\\u2212*"',
        'BLANK_SIGNS = "-\\u2011\\u2012\\u2013\\u2014\\u2015\\u2212*"',
    ),
    (
        "no blank: hyphen that doesn't break",
        P,
        'BLANK_SIGNS = "-\\u2010\\u2011\\u2012\\u2013\\u2014\\u2015\\u2212*"',
        'BLANK_SIGNS = "-\\u2010\\u2012\\u2013\\u2014\\u2015\\u2212*"',
    ),
    (
        "no blank: figure dash",
        P,
        'BLANK_SIGNS = "-\\u2010\\u2011\\u2012\\u2013\\u2014\\u2015\\u2212*"',
        'BLANK_SIGNS = "-\\u2010\\u2011\\u2013\\u2014\\u2015\\u2212*"',
    ),
    (
        "no blank: en dash",
        P,
        'BLANK_SIGNS = "-\\u2010\\u2011\\u2012\\u2013\\u2014\\u2015\\u2212*"',
        'BLANK_SIGNS = "-\\u2010\\u2011\\u2012\\u2014\\u2015\\u2212*"',
    ),
    (
        "no blank: em dash",
        P,
        'BLANK_SIGNS = "-\\u2010\\u2011\\u2012\\u2013\\u2014\\u2015\\u2212*"',
        'BLANK_SIGNS = "-\\u2010\\u2011\\u2012\\u2013\\u2015\\u2212*"',
    ),
    (
        "no blank: long bar",
        P,
        'BLANK_SIGNS = "-\\u2010\\u2011\\u2012\\u2013\\u2014\\u2015\\u2212*"',
        'BLANK_SIGNS = "-\\u2010\\u2011\\u2012\\u2013\\u2014\\u2212*"',
    ),
    (
        "no blank: minus",
        P,
        'BLANK_SIGNS = "-\\u2010\\u2011\\u2012\\u2013\\u2014\\u2015\\u2212*"',
        'BLANK_SIGNS = "-\\u2010\\u2011\\u2012\\u2013\\u2014\\u2015*"',
    ),
    (
        "no blank: star",
        P,
        'BLANK_SIGNS = "-\\u2010\\u2011\\u2012\\u2013\\u2014\\u2015\\u2212*"',
        'BLANK_SIGNS = "-\\u2010\\u2011\\u2012\\u2013\\u2014\\u2015\\u2212"',
    ),
    (
        "a ratio of 0 lets the rates in",
        P,
        "return not any(line.ratio for line in self.lines)",
        "return not any(_number(line.ratio) > 0 for line in self.lines)",
    ),
    (
        "rates that share no group have quotient 1",
        P,
        "quotient = 1.0 if here.ratios else np.nan",
        "quotient = 1.0",
    ),
    (
        "ratios that share no group stop",
        P,
        "quotient = 1.0 if here.ratios else np.nan",
        "quotient = np.nan",
    ),
    (
        "a blank that stays doesn't stop the run",
        P,
        "in np.argwhere(np.isnan(value)):",
        "in []:",
    ),
    (
        "the stop names the wrong group",
        P,
        "group {group + 1} is blank",
        "group {group} is blank",
    ),
    (
        "the stop names the wrong band",
        P,
        "the band from {here.lowers[band]}: ",
        "the band from {here.lowers[0]}: ",
    ),
    (
        "the target never takes the engine's chance",
        P,
        "    if engine is not None:\n",
        "    if False:\n",
    ),
    (
        "only the group at 1 takes the engine's chance",
        P,
        "(chances >= 1).any(axis=-1, keepdims=True)",
        "chances >= 1",
    ),
    (
        "the target takes the engine's chance at every age",
        P,
        "(chances >= 1).any(axis=-1, keepdims=True)",
        "chances >= 0",
    ),
    (
        "the check forgets the engine's chances",
        P,
        "target_life_years(target, years, in_groups)",
        "target_life_years(target, years)",
    ),
    (
        "a chance above 1 stays between two studies",
        P,
        "years_of_life(np.moveaxis(np.minimum(1, chances), 2, -1))",
        "years_of_life(np.moveaxis(chances, 2, -1))",
    ),
    (
        "the target beside the printed years knows no engine",
        P,
        "            if model is None\n",
        "            if True\n",
    ),
    (
        "an unknown year of birth goes on",
        P,
        '    if people["birth_year"].isna().any():\n',
        "    if False:\n",
    ),
    (
        "nothing is unknown",
        P,
        '    mark(unknown, "unknown")\n',
        "",
    ),
    (
        "a pension is named before an agreement",
        P,
        '    "totalization": "totalization agreement",\n    "uncovered_pension": "pension from uncovered work",\n',
        '    "uncovered_pension": "pension from uncovered work",\n    "totalization": "totalization agreement",\n',
    ),
    (
        "no birth year is too early",
        P,
        '    mark(birth < FIRST_BIRTH_YEAR, "born before 1917")\n',
        "",
    ),
    (
        "ages below everybody have no factor",
        P,
        "    source = np.where(younger >= 0, younger, older)\n",
        "    source = np.maximum(younger, 0)\n",
    ),
    (
        "the next older age comes first",
        P,
        "    source = np.where(younger >= 0, younger, older)\n",
        "    source = older\n",
    ),
    (
        "cells below 65 count",
        P,
        'max(cell["band_lower"], LIFE_AGE)',
        'cell["band_lower"]',
    ),
    (
        "ages far below 65 are taken off",
        P,
        "max(0, ages.stop - first)",
        "ages.stop - first",
    ),
    (
        "every cell counts",
        P,
        '                if cell["infeasible"]:\n',
        "                if True:\n",
    ),
    (
        "a run without the disability part counts 0 cells",
        P,
        "            None if disability_log is None else without_deaths\n",
        "            without_deaths\n",
    ),
    (
        "0 cells aren't said",
        P,
        "    if factors.cells_without_other_deaths is not None:\n",
        "    if factors.cells_without_other_deaths:\n",
    ),
    (
        "a band that can't be filled keeps its line",
        P,
        "if not len(ages) or not average > 0:",
        "if not len(ages):",
    ),
    (
        "sizes of 0 stop the level",
        P,
        "            shares = _filled_shares(prints, at)\n            values",
        "            shares = _sizes(prints, at)\n            values",
    ),
    (
        "sizes of 0 don't stop the sorting",
        P,
        "share = _sizes(prints, at)[first]",
        "share = _filled_shares(prints, at)[first]",
    ),
    (
        "sizes of 0 don't stop the target",
        P,
        "shares = [_sizes(prints, at) for",
        "shares = [_filled_shares(prints, at) for",
    ),
    (
        "no print lies halfway",
        C,
        "(2014, 2015): (60,",
        "(2013, 2015): (60,",
    ),
    (
        "U and K may be filled without a rate",
        P,
        "    elif not has_rate:\n",
        "    elif False:\n",
    ),
    (
        "a number may go on after its digits",
        P,
        "PRINTED_NUMBER.fullmatch(text)",
        "PRINTED_NUMBER.match(text)",
    ),
    (
        "any number of points",
        P,
        'r"[0-9]+\\.?[0-9]*|\\.[0-9]+"',
        'r"[0-9.]+"',
    ),
    (
        "digits of other scripts are read",
        P,
        'r"[0-9]+\\.?[0-9]*|\\.[0-9]+"',
        'r"\\d+\\.?\\d*|\\.\\d+"',
    ),
    (
        "digits of other scripts are read in years",
        P,
        "if not (text.isascii() and text.isdecimal()):",
        "if not text.isdecimal():",
    ),
    (
        "a band may go past 120",
        P,
        "if not lower <= (MAX_AGE if upper is None else upper) <= MAX_AGE:",
        "if not lower <= (MAX_AGE if upper is None else upper):",
    ),
    (
        "a band may end before it begins",
        P,
        "if not lower <= (MAX_AGE if upper is None else upper) <= MAX_AGE:",
        "if upper is not None and upper > MAX_AGE:",
    ),
    (
        "nobody in the shared groups gives no quotient",
        P,
        "        if size.sum() > 0:\n",
        "        if size.size:\n",
    ),
    (
        "no two blanks stand in a row",
        C,
        "FIRST_BAND_BLANK, *TWO_BLANKS)",
        "FIRST_BAND_BLANK)",
    ),
    (
        "no print goes into the pandemic",
        C,
        "(2018, 2021): (60,",
        "(2018, 2018): (60,",
    ),
    (
        "chances per 1,000 aren't tried",
        C,
        '        "chances per 1,000": right_copy_of_chances(1000),\n',
        "",
    ),
    (
        "chances per 1,000 lose digits",
        C,
        "decimals = 7 - len(str(per_people))",
        "decimals = 5 - len(str(per_people))",
    ),
    (
        "chances aren't printed per 1,000",
        C,
        "copy.chance(line) * per_people:",
        "copy.chance(line):",
    ),
    (
        "a print with ratios and a chance above 1 isn't tried",
        C,
        '        "ratios and rates": replace(right_copy(), per_people=1),\n',
        "",
    ),
    (
        "too few people join late",
        C,
        "seed: int = 9, run: tuple[int, int] = (2010, 2040), each: int = 30",
        "seed: int = 7, run: tuple[int, int] = (2010, 2040), each: int = 14",
    ),
    (
        "swapped years keep the wrong last year",
        C,
        "year_last=printed[year])",
        "year_last=line.year_last)",
    ),
    (
        "a line with only a size is lost",
        P,
        "if line.share or line.ratio or line.rate\n",
        "if line.ratio or line.rate\n",
    ),
    (
        "a line with only a rate is lost",
        P,
        "if line.share or line.ratio or line.rate\n",
        "if line.share or line.ratio\n",
    ),
    (
        "the check doesn't see that a program goes on",
        C,
        "            went_on += 1\n",
        "            went_on += 0\n",
    ),
    (
        "a program that stops counts as going on",
        C,
        '            notes.append(f"{name}: {error}")\n',
        '            notes.append(f"{name}: {error}")\n            went_on += 1\n',
    ),
    (
        "the number of groups isn't compared",
        P,
        '"last_year", "first_birth_year", "per_people", "rate_is", "groups"',
        '"last_year", "first_birth_year", "per_people", "rate_is"',
    ),
    (
        "the number of people isn't divided out",
        P,
        "value = _number(line.rate) / self.per_people",
        "value = _number(line.rate)",
    ),
    (
        "a printed chance is converted too",
        P,
        "return chance_from_rate(value) if self.rate_is == RATE else value",
        "return chance_from_rate(value)",
    ),
    (
        "a rate stays a rate",
        P,
        "return chance_from_rate(value) if self.rate_is == RATE else value",
        "return value",
    ),
    (
        "dashes and stars aren't blanks",
        P,
        'return text if text.strip(BLANK_SIGNS) else ""',
        "return text",
    ),
    (
        "rates without U and K are accepted",
        P,
        "        if has_rate:\n",
        "        if False:\n",
    ),
    (
        "K can be any word",
        P,
        "elif copy.rate_is not in (RATE, CHANCE):",
        'elif copy.rate_is == "":',
    ),
    (
        "U without K is accepted",
        P,
        "elif copy.rate_is not in (RATE, CHANCE):",
        'elif copy.rate_is not in ("", RATE, CHANCE):',
    ),
    (
        "gaps between bands are refused",
        P,
        "if upper is None or not lower <= upper < following:",
        "if upper is None or upper + 1 != following:",
    ),
    (
        "overlapping bands are accepted",
        P,
        "if upper is None or not lower <= upper < following:",
        "if upper is None or upper < lower:",
    ),
    (
        "U isn't written",
        P,
        '    writer.writerow(["U", "" if copy.per_people is None else copy.per_people])\n',
        '    writer.writerow(["U", ""])\n',
    ),
    (
        "K isn't written",
        P,
        'writer.writerow(["K", copy.rate_is])',
        'writer.writerow(["K", ""])',
    ),
    (
        "U isn't compared",
        P,
        '"last_year", "first_birth_year", "per_people", "rate_is", "groups"',
        '"last_year", "first_birth_year", "rate_is", "groups"',
    ),
    (
        "K isn't compared",
        P,
        '"last_year", "first_birth_year", "per_people", "rate_is", "groups"',
        '"last_year", "first_birth_year", "per_people", "groups"',
    ),
    (
        "a row of dashes isn't a missing row",
        P,
        "            if line.share or line.ratio or line.rate\n",
        "",
    ),
    (
        "only a printed ratio makes a row",
        P,
        "if line.share or line.ratio or line.rate\n",
        "if line.ratio\n",
    ),
    (
        "an open band ends a year later",
        P,
        "oldest = self.year_last - 1 - first_birth_year",
        "oldest = self.year_last - first_birth_year",
    ),
    (
        "an open band can end before it starts",
        P,
        "max(oldest, lower) if upper is None else upper",
        "oldest if upper is None else upper",
    ),
    (
        "a band below 62 can be the first",
        P,
        "old = [band for band, end in enumerate(ends) if end >= FIRST_AGE]",
        "old = list(range(len(ends)))",
    ),
    (
        "a chance above 1 isn't seen",
        P,
        "if chance > 1}",
        "if chance > 9}",
    ),
    (
        "a chance of 1 is refused",
        P,
        "if chance > 1}",
        "if chance >= 1}",
    ),
    (
        "a chance above 1 doesn't stop the target",
        P,
        "if stop and not chances.passed:",
        "if False:",
    ),
    (
        "the stop can't be switched off",
        P,
        "if stop and not chances.passed:",
        "if not chances.passed:",
    ),
    (
        "the release goes on after a chance above 1",
        P,
        "    if not verdicts[-1].passed:\n        return verdicts\n",
        "",
    ),
    (
        "only the first copy's chances are looked at",
        P,
        "(check_chances(read_copy(copy)) for copy in (copy_a, copy_b))",
        "(check_chances(read_copy(copy)) for copy in (copy_a,))",
    ),
    (
        "a band without a value stays",
        P,
        "counts = np.isfinite(values).any(axis=1)",
        "counts = np.ones(len(values), dtype=bool)",
    ),
    (
        "a band without a value leaves its sizes",
        P,
        "values, shares = values[counts], shares[counts]",
        "young = [np.flatnonzero(counts[:i + 1])[-1:] for i in range(len(counts))]\n        for i in np.flatnonzero(~counts):\n            for j in young[i]:\n                shares[j] = np.where(np.isfinite(shares[i]), shares[i], shares[j])\n        values, shares = values[counts], shares[counts]",
    ),
    (
        "a year without a group stays",
        P,
        "if np.isfinite(values).any(axis=0).all():",
        "if np.isfinite(values).any():",
    ),
    (
        "another year's first band gives the missing size",
        P,
        "order = prints[i].band_order(here.lowers[band])",
        "order = prints[i].band_order(here.lowers[band] if i == at else 0)",
    ),
    (
        "the first band doesn't reach down to 62",
        P,
        "starts = [FIRST_AGE, *here.lowers[first + 1 :]]",
        "starts = [here.lowers[first], *here.lowers[first + 1 :]]",
    ),
    (
        "in the last year, only the last band is stretched",
        P,
        "ends = [*(start - 1 for start in starts[1:]), MAX_AGE]",
        "ends = [*ends[:-1], MAX_AGE]",
    ),
    (
        "in the last year, the last band stops",
        P,
        "ends = [*(start - 1 for start in starts[1:]), MAX_AGE]",
        "ends = [*(start - 1 for start in starts[1:]), 110]",
    ),
    (
        "a gap takes the younger band's number",
        P,
        "            if start <= age <= end:\n",
        "            if start <= age <= max(end, *(s - 1 for s in starts[band - first + 1 : band - first + 2]), 0):\n",
    ),
    (
        "a gap takes the older band's number",
        P,
        "            if start <= age <= end:\n",
        "            if age <= end:\n",
    ),
    (
        "a mark that's missing means none",
        P,
        "            mark(marked.fillna(False).to_numpy(dtype=bool), reason)\n",
        "            mark(marked.fillna(False).to_numpy(dtype=bool), reason)\n            unknown |= marked.isna().to_numpy()\n",
    ),
    (
        "the pension mark isn't read",
        P,
        '    "uncovered_pension": "pension from uncovered work",\n',
        "",
    ),
    (
        "the places are cut by the last band's sizes",
        P,
        "first = here.first_band(copy.first_birth_year)",
        "first = -1",
    ),
    (
        "the rounding isn't divided by U",
        P,
        "return low / per_people, high / per_people",
        "return value / per_people - half, value / per_people + half",
    ),
    (
        "a printed chance isn't turned into a rate",
        P,
        "turn = chance_from_rate if copy.rate_is == RATE else rate_from_chance",
        "turn = chance_from_rate",
    ),
    (
        "a printed chance counts as a rate",
        P,
        "(printed, turned) if copy.rate_is == RATE else (turned, printed)",
        "(printed, turned)",
    ),
    (
        "the level takes an open band up to 120",
        P,
        "            ends = here.ends(copy.first_birth_year)\n",
        "            ends = [MAX_AGE if u is None else u for u in here.uppers]\n",
    ),
    (
        "the mark isn't passed on",
        P,
        'if self.sources is None or not self.sources["mark"].any():',
        "if True:",
    ),
    (
        "a source can stand beside itself",
        P,
        "    if stands_in and second is not None:\n",
        "    if False:\n",
    ),
    (
        "nobody says that a source stands in",
        P,
        "    if stands_in:\n",
        "    if False:\n",
    ),
    (
        "rates count as printed when they aren't",
        P,
        "has_rates = any(copy.chance(line) > 0 for line in copy.lines)",
        "has_rates = True",
    ),
    (
        "no band is blank between two others",
        C,
        "GAP, TOP, LAST_YEAR_GAP)",
        "TOP, LAST_YEAR_GAP)",
    ),
    (
        "no band is blank at the top",
        C,
        "GAP, TOP, LAST_YEAR_GAP)",
        "GAP, LAST_YEAR_GAP)",
    ),
    (
        "no size is missing after the gap",
        C,
        "(NO_SIZE, SIZE_AFTER_THE_GAP)",
        "(NO_SIZE,)",
    ),
    (
        "the last band's end is counted as before",
        C,
        "end = copy.last_year - 1 - copy.first_birth_year",
        "end = MAX_AGE",
    ),
    (
        "the wrong rates are right",
        C,
        "make_without_stop(write_copy(rates_as_if_per_person()))",
        "make_without_stop(write_copy(right_copy_of_rates()))",
    ),
    (
        "the wrong chances are right",
        C,
        "twice = replace(right_copy_of_chances(), rate_is=RATE)",
        "twice = right_copy_of_chances()",
    ),
    (
        "the right prints of rates and chances aren't tried",
        C,
        '        "rates": right_copy_of_rates(),\n',
        "",
    ),
]


FIRST = (
    'too few people join late',
    'sizes of 0 stop the level',
    "sizes of 0 don't stop the sorting",
    "sizes of 0 don't stop the target",
    'no print lies halfway',
)
#: These were seen to fail in the run before, on the same program.
SEEN = {
    'the wrong chances are right',
    "the right prints of rates and chances aren't tried",
    'lines at the top in any order',
    'lines at the top may hold more',
    '01000 is read as 1000',
    'U can be any number',
    'U may be empty with K filled',
    'spaces may stand beside a number',
    'no blank: hyphen of its own',
    "no blank: hyphen that doesn't break",
    'no blank: figure dash',
    'no blank: en dash',
    'no blank: em dash',
    'no blank: long bar',
    'no blank: minus',
    'no blank: star',
    'a ratio of 0 lets the rates in',
    'rates that share no group have quotient 1',
    'ratios that share no group stop',
    "a blank that stays doesn't stop the run",
    'the stop names the wrong group',
    'the stop names the wrong band',
    "the target never takes the engine's chance",
    "only the group at 1 takes the engine's chance",
    "the target takes the engine's chance at every age",
    "the check forgets the engine's chances",
    'a chance above 1 stays between two studies',
    'the target beside the printed years knows no engine',
    'an unknown year of birth goes on',
    'nothing is unknown',
    'a pension is named before an agreement',
    'no birth year is too early',
    'ages below everybody have no factor',
    'the next older age comes first',
    'cells below 65 count',
    'ages far below 65 are taken off',
    'every cell counts',
    'a run without the disability part counts 0 cells',
    "0 cells aren't said",
    "a band that can't be filled keeps its line",
}
TAKE_OUT = [piece for piece in TAKE_OUT if piece[0] not in SEEN]
TAKE_OUT.sort(key=lambda piece: piece[0] not in FIRST)


def pytest(folder, *words):
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "--tb=no",
            "--maxfail=1",
            "-p",
            "no:warnings",
            "-p",
            "no:cacheprovider",
            "-o",
            "tmp_path_retention_policy=none",
            TESTS,
            *words,
        ],
        cwd=folder,
        capture_output=True,
        text=True,
        env={**__import__("os").environ, "PYTHONPATH": str(folder / "src")},
    )
    failed = re.findall(
        r"^(?:FAILED|ERROR) \S+::([^\s\[]+)", done.stdout, re.M
    )
    return done, list(dict.fromkeys(failed)) or (
        ["no test ran"] if done.returncode else []
    )


def main():
    top = Path.cwd()
    for name, file, old, _ in TAKE_OUT:
        count = (top / file).read_text().count(old)
        if count != 1:
            print(f"NOT ONCE ({count}): {name}")
    if sys.argv[1:] == ["check"]:
        return print(len(TAKE_OUT), "pieces looked at")
    until = time.time() + int(sys.argv[1])
    _, failed = pytest(top)
    if failed:
        return print("the tests fail before anything is taken out:", failed)
    folders = Queue()
    for i in range(4):
        shutil.copytree(
            top,
            top.parent / f"copy-{i}",
            ignore=shutil.ignore_patterns("mine"),
        )
        folders.put(top.parent / f"copy-{i}")

    def one(entry):
        name, file, old, new = entry
        if time.time() > until:
            return name, None
        folder = folders.get()
        right = (top / file).read_text()
        try:
            (folder / file).write_text(right.replace(old, new))
            slow = f"not ({' or '.join(SLOW)})"
            _, failed = pytest(folder, "-k", slow)
            if not failed:
                _, failed = pytest(folder, "-k", " or ".join(SLOW))
        finally:
            (folder / file).write_text(right)
            folders.put(folder)
        return name, failed

    quiet, late = [], []
    with ThreadPoolExecutor(4) as pool:
        for name, failed in pool.map(one, TAKE_OUT):
            if failed is None:
                late.append(name)
                continue
            print(
                f"{name}: {', '.join(failed) or 'NO TEST FAILS'}", flush=True
            )
            if not failed:
                quiet.append(name)
    print(len(TAKE_OUT), "pieces,", len(quiet), "that no test sees:", quiet)
    print(len(late), "not tried for lack of time:", late)


main()
