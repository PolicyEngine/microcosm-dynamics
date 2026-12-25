"""Plant one fault at a time in the two programs; a test has to fail."""

import re
import subprocess
import sys
from pathlib import Path

FOLDER = Path("src/populace_dynamics/mortality_ses")
RATIOS, GROUPS = "earnings_ratios", "earnings_groups"

FAULTS = [
    # -- the lines at the top, and blanks
    (RATIOS, "no stop at a chance above 1",
     "_HIGHEST_CHANCE = 1.0", "_HIGHEST_CHANCE = math.inf"),
    (RATIOS, "the stop only where rates make the table",
     "    for row in copy.rows:\n        _chance(copy, row)\n", ""),
    (RATIOS, "rates not divided by the people they stand for",
     "float(row.rate) / copy.people_per_rate", "float(row.rate)"),
    (RATIOS, "chances turned into chances again",
     'if copy.rate_kind == "rate":', "if True:"),
    (RATIOS, "rates taken as chances", "chance /= 1 + chance / 2", "pass"),
    (RATIOS, "dashes and stars refused",
     "if _BLANK.fullmatch(cell[name]):", "if False:"),
    (RATIOS, "stars refused", "\\u2212*]+", "\\u2212]+"),
    (RATIOS, "a dash with a star refused",
     "[-\\u2010-\\u2015\\u2212*]+", "[-\\u2010-\\u2015\\u2212]+|[*]+"),
    (RATIOS, "a number with another script's digits",
     r'r"[0-9]+(\.[0-9]*)?|\.[0-9]+"', r'r"\d+(\.\d*)?|\.\d+"'),
    (RATIOS, "a whole number with another script's digits",
     '_WHOLE = re.compile(r"[0-9]+")', r'_WHOLE = re.compile(r"\d+")'),
    (RATIOS, "spaces cut off", "        line for line in csv.reader(",
     "        [cell.strip() for cell in line] for line in csv.reader("),
    (RATIOS, "rows of empty cells left out",
     'newline="")) if line\n', 'newline="")) if any(line)\n'),
    (RATIOS, "a zero in front of the number of people",
     'cells[1] in ("", *choices)', 'cells[1].lstrip("0") in ("", *choices)'),
    (RATIOS, "ages past 120",
     "row.age_lower <= top <= MAX_AGE:", "row.age_lower <= top:"),
    (RATIOS, "a zero under ratio isn't a number",
     "any(row.ratio for row in self.rows)",
     'any(row.ratio.strip("0.") for row in self.rows)'),
    (RATIOS, "long dashes refused", "\\u2010-\\u2015\\u2212", ""),
    (RATIOS, "one of U and K may be empty",
     "if bool(people) != bool(kind):", "if False:"),
    (RATIOS, "U and K need not fit the rates",
     "if bool(kind) != any(row.rate for row in rows):", "if False:"),
    (RATIOS, "any number of people", '"1000", "100000")',
     '"1000", "10000", "100000")'),
    (RATIOS, "another word on line K", '("rate", "chance")',
     '("rate", "chance", "ratio")'),
    (RATIOS, "more cells behind U",
     'cells[0] == name and not any(cells[2:])', "cells[0] == name"),
    # -- bands
    (RATIOS, "an open band ends a year late",
     "year_last - 1 - copy.first", "year_last - copy.first"),
    (RATIOS, "an open band ends with its first year",
     "year_last - 1 - copy.first", "year - 1 - copy.first"),
    (RATIOS, "an open band ends before it begins",
     "max(first, oldest) if last", "oldest if last"),
    (RATIOS, "an open band passes 120",
     "min(MAX_AGE, year_last - 1 - copy.first_birth_year)",
     "year_last - 1 - copy.first_birth_year"),
    (RATIOS, "gaps between bands refused",
     "above <= below\n", "above != below + 1\n"),
    (RATIOS, "bands may share an age", "above <= below\n", "above < below\n"),
    (RATIOS, "blank bands count",
     "kept = np.flatnonzero(~np.isnan(values).all(axis=1))",
     "kept = np.arange(len(bands))"),
    (RATIOS, "a year that lacks a group counts",
     "            and not np.isnan(item.values).all(axis=0).any()\n", ""),
    (RATIOS, "a year that doesn't count lends sizes",
     "sizes = _complete_sizes(counted)\n",
     "sizes = [\n            size\n            for size, item in zip(\n"
     "                _complete_sizes(prints), prints, strict=True\n"
     "            )\n            if any(item is one for one in counted)\n"
     "        ]\n"),
    # -- sizes and blanks
    (RATIOS, "equal only if no group has a size",
     "if missing.all(axis=0).any():", "if missing.all():"),
    (RATIOS, "another year from its youngest band",
     "_outward(begin_by_then - 1, len(item.lower))",
     "_outward(0, len(item.lower))"),
    (RATIOS, "another year from the band before",
     "sum(lower <= age for", "sum(lower < age for"),
    (RATIOS, "the oldest band before the nearest older",
     "*range(start + 1, count)]", "*reversed(range(start + 1, count))]"),
    (RATIOS, "the older band first",
     "[*range(start, -1, -1), *range(start + 1, count)]",
     "[*range(start, count), *range(start - 1, -1, -1)]"),
    (RATIOS, "the later of two equally near years",
     "                other.year,\n", "                -other.year,\n"),
    (RATIOS, "sizes not divided by their sum",
     "sizes / total[:, None]", "sizes"),
    (RATIOS, "blanks filled before sizes",
     "_fill_values(sex, item, size, ",
     "_fill_values(sex, item, np.nan_to_num(item.sizes), "),
    (RATIOS, "no quotient", "quotient = here / there", "quotient = 1.0"),
    (RATIOS, "a blank takes what was filled in for the band before",
     "if known[b, group]", "if not np.isnan(out[b, group])",
     "= printed[other, group] * quotient", "= out[other, group] * quotient"),
    (RATIOS, "groups filled in enter the quotient",
     "shared = known[band] & known[other]",
     "shared = ~np.isnan(out[band] + out[other])",
     "* printed[band, shared]", "* out[band, shared]",
     "* printed[other, shared]", "* out[other, shared]"),
    (RATIOS, "a shared group of size 0 counts", " & (sizes[band] > 0)", ""),
    (RATIOS, "the other band's size decides",
     " & (sizes[band] > 0)", " & (sizes[other] > 0)"),
    (RATIOS, "no stop between rates", "elif not ratios:", "elif False:"),
    (RATIOS, "a stop between ratios too", "elif not ratios:", "else:"),
    (RATIOS, "a stop as soon as the copy has rates",
     "size, ratios=copy.prints_ratios)", "size, ratios=not copy.rate_kind)"),
    (RATIOS, "the stop names the other band",
     "age {item.lower[band]}, ", "age {item.lower[other]}, "),
    (RATIOS, "the stop names the group before",
     "group {group + 1}: no", "group {group}: no"),
    (RATIOS, "no stop where a band's sizes add to zero",
     "if (total <= 0).any():", "if False:"),
    # -- ages
    (RATIOS, "gaps stay empty",
     "        out.extend(_part(later, free, lower - 1))\n", ""),
    (RATIOS, "ages past the last band stay empty",
     "    out.extend(_part(later, free, MAX_AGE))\n", ""),
    (RATIOS, "gaps stay open in the last year",
     "MAX_AGE if is_last else item.lower[band + 1] - 1",
     "MAX_AGE if is_last else upper"),
    (RATIOS, "in every year a band reaches up to the next",
     "if not later:\n            upper = MAX_AGE if",
     "if not (later and is_last):\n            upper = MAX_AGE if"),
    (RATIOS, "a band below 62 stands from 62 on",
     "if upper >= lower:", "if True:"),
    (RATIOS, "no last band where none reaches 62",
     "if age >= FIRST_AGE), top", "if age >= FIRST_AGE)"),
    (RATIOS, "the first band even below 62",
     "if age >= FIRST_AGE), top", "if age >= 0), top"),
    (RATIOS, "borrowed ages not cut below",
     "lower=max(span.lower, lower)", "lower=span.lower"),
    (RATIOS, "borrowed ages not cut above",
     "upper=min(span.upper, upper)", "upper=span.upper"),
    (RATIOS, "borrowed ages all",
     "if max(span.lower, lower) <= min(span.upper, upper)", "if True"),
    (RATIOS, "an empty stretch between two bands",
     "if max(span.lower, lower) <= min(span.upper, upper)",
     "if span.lower <= upper and span.upper >= lower"),
    # -- runs
    (RATIOS, "left out only if both sexes lack an early print",
     "    if missing:\n", "    if len(missing) == 2:\n"),
    (RATIOS, "later prints lend to the run before the pandemic",
     "copy, earlier, 0.0", "copy, main, 0.0"),
    (RATIOS, "prints that begin before 2020",
     "item.year_last < ends_before", "item.year < ends_before"),
    # -- sorting
    (GROUPS, "marks ignored", "            *marked,\n",
     "            *(np.zeros_like(one) for one in marked),\n"),
    (GROUPS, "a missing mark counts as unknown",
     "    table[\"reason\"] = np.select(",
     "    for name in _MARKS:\n        if name in people:\n"
     "            known &= people[name].notna().to_numpy()\n"
     "    table[\"reason\"] = np.select("),
    (GROUPS, "missing insurance or disability counts as known",
     " & insured_known & disabled_known\n", "\n"),
    (GROUPS, "an unknown year of birth goes on",
     "if np.isnan(birth_year).any():", "if False:",
     "if (birth_year != np.floor(birth_year)).any():", "if False:"),
    (GROUPS, "a mark counts before something unknown",
     '    "unknown",\n    "totalization agreement",\n'
     '    "pension from uncovered work",\n',
     '    "totalization agreement",\n'
     '    "pension from uncovered work",\n    "unknown",\n',
     "            ~known,\n            *marked,\n",
     "            *marked,\n            ~known,\n"),
    (GROUPS, "something unknown counts before 1917",
     '    "born before 1917",\n    "unknown",\n',
     '    "unknown",\n    "born before 1917",\n',
     "            birth_year < FIRST_BIRTH_YEAR,\n            ~known,\n",
     "            ~known,\n            birth_year < FIRST_BIRTH_YEAR,\n"),
    (GROUPS, "a pension counts before an agreement",
     '    "totalization agreement",\n    "pension from uncovered work",\n',
     '    "pension from uncovered work",\n    "totalization agreement",\n',
     '("totalization", "uncovered_pension")',
     '("uncovered_pension", "totalization")'),
    (GROUPS, "no stop at a list without weight",
     "if not weight.sum() > 0:", "if False:"),
    (GROUPS, "the later of two equally near birth years first",
     "(abs(b - birth_year), b)", "(abs(b - birth_year), -b)"),
    (GROUPS, "unknown insurance counts as none",
     "insured_known & ~insured,", "~insured,"),
    (GROUPS, "sizes from the year in which the age is 62",
     "turned = birth_year + FIRST_AGE", "turned = birth_year + 63"),
    (GROUPS, "wages from the year in which the age is 60",
     "_INDEXING_AGE = 60", "_INDEXING_AGE = 61"),
    (GROUPS, "no width on a cut", "_ON_A_CUT = 1e-9", "_ON_A_CUT = 0.0"),
    (GROUPS, "a joiner's own half counts",
     "return float(self.weight[below].sum() / self._total())",
     "return float((self.weight[below].sum() + 0.5) / self._total())"),
]


def failed(test):
    """The names of the tests that fail."""
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--tb=no", "-rfE",
         "-p", "no:warnings", "-p", "no:cacheprovider", test],
        capture_output=True, text=True, timeout=300,
    )
    names = re.findall(r"^(?:FAILED|ERROR) \S+?(?:::(\S+))?(?: |$)",
                       done.stdout, re.M)
    if done.returncode not in (0, 1):
        names.append(f"pytest ended with {done.returncode}")
    return names


def main():
    missed = 0
    for module in (RATIOS, GROUPS):
        names = failed(f"tests/mortality_ses/test_{module}.py")
        print(module, "unchanged:", names or "all pass")
        if names:
            return 1
    for number, (module, what, *edits) in enumerate(FAULTS, 1):
        path = FOLDER / f"{module}.py"
        text = path.read_text()
        planted = text
        pairs = list(zip(edits[::2], edits[1::2], strict=True))
        if any(text.count(old) != 1 for old, _ in pairs):
            print(f"{number:2} NOT PLANTED: {what}")
            missed += 1
            continue
        for old, new in pairs:
            planted = planted.replace(old, new)
        path.write_text(planted)
        try:
            names = failed(f"tests/mortality_ses/test_{module}.py")
        finally:
            path.write_text(text)
        missed += not names
        shown = ", ".join(names[:2]) or "NOTHING FAILS"
        print(f"{number:2} {what}: {len(names)}: {shown}", flush=True)
    print(len(FAULTS), "faults,", missed, "missed")
    return 0


sys.exit(main())
