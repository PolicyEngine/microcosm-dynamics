"""Plant one fault at a time and name the tests that fail."""

import re
import subprocess
import sys

HERE = "src/populace_dynamics/open_population/"
TESTS = "tests/open_population/test_"
P, B = "population_gate_cells.py", "birth_gate_cells.py"
FAULTS = [
    # The eight that were named.
    ("birthday left out", P, "sex, age + 1, top_age", "sex, age, top_age"),
    ("short stay half a year", P, "both=1 / 3", "both=1 / 2"),
    ("few records or equal", P, "records.sum() < min_r", "records.sum() <= min_r"),
    (
        "arrival weights loosely",
        P,
        'if read["weight"].tolist() != [entered[person] for person in read.index]:',
        'if not np.allclose(read["weight"], [entered[p] for p in read.index]):',
    ),
    (
        "every birth weighs 1",
        B,
        "born = weights[mothers]",
        "born = np.ones(len(mothers))",
    ),
    ("boys over 1000", B, "amount / (1000 + amount)", "amount / 1000"),
    ("a mother of 0", B, "_YOUNGEST_MOTHER = 2", "_YOUNGEST_MOTHER = 0"),
    (
        "boys without births",
        B,
        "        elif eligible:\n",
        "        elif eligible and group:\n",
    ),
    # The repairs.
    ("a mother of 1", B, "_YOUNGEST_MOTHER = 2", "_YOUNGEST_MOTHER = 1"),
    ("no mother of 2", B, "_YOUNGEST_MOTHER = 2", "_YOUNGEST_MOTHER = 3"),
    ("durations are ids", B, "value, (bool, np.timedelta64)", "value, bool"),
    ("yes is an id", B, "value, (bool, np.timedelta64)", "value, np.timedelta64"),
    (
        "duration is an amount",
        B,
        "    if isinstance(value, np.timedelta64):\n",
        "    if False:\n",
    ),
    (
        "a timed link is no link",
        B,
        "isinstance(link, _TIMES) and not _missing(link)",
        "False",
    ),
    (
        "a missing time is a time",
        B,
        "isinstance(link, _TIMES) and not _missing(link)",
        "isinstance(link, _TIMES)",
    ),
    ("age below 0", B, "if min(ages, default=0) < 0:", "if False:"),
    ("event id unread", B, "if not _is_id(event.person_id):", "if False:"),
    (
        "newborns of any age",
        B,
        "if not np.array_equal(ages == 0, born):",
        "if ((ages == 0) & ~born).any():",
    ),
    (
        "anybody may be 0",
        B,
        "if not np.array_equal(ages == 0, born):",
        "if ages[born].any():",
    ),
    (
        "durations are numbers",
        P,
        "value, (bool, np.bool_, np.timedelta64)",
        "value, (bool, np.bool_)",
    ),
    (
        "event ids unread",
        P,
        "if not all(_is_integer(event.person_id) for event in events):",
        "if False:",
    ),
    (
        "newborns of any age here",
        P,
        'not np.array_equal(rows["age"] == 0, born)',
        '((rows["age"] == 0) & ~born).any()',
    ),
    (
        "anybody may be 0 here",
        P,
        'not np.array_equal(rows["age"] == 0, born)',
        'rows["age"][born].any()',
    ),
    (
        "December unchecked",
        P,
        "            _born(result, people, day.year)\n",
        "            pass\n",
    ),
    ("first December checked", P, "if day.year > result.s", "if day.year >= result.s"),
    # Others nearby.
    ("newborns age", P, 'to_numpy() - ~born', "to_numpy() - 1"),
    ("half on every day", P, "both=2 * gone * (1 - gone)", "both=gone * (1 - gone)"),
    ("girls are boys", B, "boys.append(not female[child])", "boys.append(female[child])"),
]
missed = 0
for name, module, old, new in FAULTS:
    path = HERE + module
    text = open(path).read()
    if text.count(old) != 1:
        print(f"NOT PLANTED {name}: {text.count(old)}")
        missed += 1
        continue
    open(path, "w").write(text.replace(old, new))
    try:
        out = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "--tb=no", "-p",
             "no:cacheprovider", "--maxfail=40", TESTS + module],
            capture_output=True, text=True,
        ).stdout
    finally:
        open(path, "w").write(text)
    failed = re.findall(r"^(?:FAILED|ERROR) \S+?::(\w+)", out, re.M)
    names = sorted(set(failed))
    missed += not failed
    print(f"{'caught' if failed else 'SURVIVED'} {name}: {len(failed)} {names[:4]}")
print(f"{len(FAULTS)} faults, {missed} missed")
