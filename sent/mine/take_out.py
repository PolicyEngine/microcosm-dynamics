"""Take each new line out once, and say which tests then fail.

Works on copies of this folder, four at a time.  Give ``check`` as the only
word to see whether each piece stands in its file exactly once.
"""

import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Queue

PROGRAM = "src/populace_dynamics/mortality_ses/earnings_check.py"
CASES = "src/populace_dynamics/mortality_ses/earnings_check_cases.py"
TESTS = "tests/mortality_ses/test_earnings_check.py"
SLOW = (
    "test_the_check_passes_the_right_table_and_sees_every_fault",
    "test_the_right_table_passes_in_every_year",
    "test_the_printed_years_come_from_the_chances_people_have",
    "test_the_level_is_one_if_the_model_is_exactly_right",
)

P, C = PROGRAM, CASES
TAKE_OUT = [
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
        'stopped, note = False, "it went on"',
        'stopped, note = True, "it went on"',
    ),
    (
        "a program that stops counts as going on",
        C,
        "stopped, note = True, str(error)",
        "stopped, note = False, str(error)",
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
        "stars aren't blanks",
        P,
        'BLANK_SIGNS = "-\\u2013\\u2014\\u2212*"',
        'BLANK_SIGNS = "-\\u2013\\u2014\\u2212"',
    ),
    (
        "the lines U and K may be missing",
        P,
        'if set(marks) != {"T", "B", "U", "K"}:',
        'marks = {"U": "", "K": ""} | marks\n    if set(marks) != {"T", "B", "U", "K"}:',
    ),
    (
        "rates without U and K are accepted",
        P,
        "if any(line.rate for line in lines):",
        "if False:",
    ),
    (
        "U can be any number",
        P,
        "elif copy.per_people not in PEOPLE_COUNTS:",
        "elif copy.per_people is None:",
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
    ("a chance above 1 isn't seen", P, "if chance > 1}", "if chance > 9}"),
    ("a chance of 1 is refused", P, "if chance > 1}", "if chance >= 1}"),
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
        "young = [np.flatnonzero(counts[:i + 1])[-1:] for i in range(len(counts))]\n"
        "        for i in np.flatnonzero(~counts):\n"
        "            for j in young[i]:\n"
        "                shares[j] = np.where(np.isfinite(shares[i]), shares[i], shares[j])\n"
        "        values, shares = values[counts], shares[counts]",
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


def pytest(folder, *words):
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            "-q",
            "--tb=no",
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

    quiet = []
    with ThreadPoolExecutor(4) as pool:
        for name, failed in pool.map(one, TAKE_OUT):
            print(
                f"{name}: {', '.join(failed[:4]) or 'NO TEST FAILS'}"
                f"{f' and {len(failed) - 4} more' if len(failed) > 4 else ''}",
                flush=True,
            )
            if not failed:
                quiet.append(name)
    print(len(TAKE_OUT), "pieces,", len(quiet), "that no test sees:", quiet)


main()
