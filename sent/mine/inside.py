"""Take the force out of one check's subject, and see that check fail.

These changes are in a copy of the tests. Each one leaves something in place
that the test takes out, or leaves out a kind of sample that it counts.
"""

import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

A = "tests/group_breakdowns/test_compared_tables.py"
B = "tests/group_breakdowns/test_source_groups.py"
FAULTS = [
    (
        "a statement of its own is still there",
        A,
        "        wrong = [line.replace(said, new) for line in lines]",
        "        wrong = [*lines]",
        "test_a_statement_that_the_extract_lacks_is_refused",
        "assert not any(said in line for line in wrong)",
    ),
    (
        "a shared statement is still there",
        A,
        "            lines = [line.replace(text, new) for line in lines]",
        "            lines = [*lines]",
        "test_a_statement_that_tables_share_is_missed_in_the_first",
        "assert not any(text in line for line in lines)",
    ),
    (
        "a missing line is still there",
        A,
        '            "missing": [],',
        '            "missing": [old],',
        "test_a_line_missing_changed_or_doubled_is_refused_by_name",
        'assert words not in "".join(lines[n - 1 : n])',
    ),
    (
        "a changed line isn't changed",
        A,
        '"changed": [old.replace(text, altered(text))]',
        '"changed": [old]',
        "test_a_line_missing_changed_or_doubled_is_refused_by_name",
        'assert words not in "".join(lines[n - 1 : n])',
    ),
    (
        "the labels aren't changed",
        A,
        "        change(block)\n        assert json",
        "        assert json",
        "test_labels_that_differ_are_refused_by_line",
        "assert json.dumps(block) != old",
    ),
    (
        "the line of labels is still there",
        A,
        "        old, lines[at] = lines[at], bad",
        "        old = lines[at]",
        "test_an_extract_that_cannot_be_read_is_refused_by_name",
        "assert old not in lines",
    ),
    (
        "a quote of its own is still in its place",
        A,
        "            lines[at] = lines[at].replace(text, word())",
        "            lines[at] += word()",
        "test_a_quote_on_the_line_beside_its_own_is_refused",
        "assert text not in lines[at] and text in lines[at + beside]",
    ),
    (
        "a line of quotes is still in its place",
        A,
        "        old, lines[at] = lines[at], word()",
        "        old = lines[at]",
        "test_a_line_of_quotes_beside_its_place_is_missed_in_the_first",
        "assert not any(text in lines[at] for text in moved)",
    ),
    *(
        (
            f"every sample but {left_out} ones is there",
            B,
            '    kinds += ["no weight"] * 20 + ["as drawn"] * 200',
            f"    kinds = {kinds}",
            "test_fifths_are_cut_by_exact_weights",
            'assert set(counted) == {"ranked", "blank", "refused"}, option',
        )
        for left_out, kinds in (
            ("ranked", ["no value", "no weight"]),
            ("blank", ["all of both", "no weight"]),
            ("refused", ["no value", "all of both"]),
        )
    ),
    (
        "a word may be any text that isn't an earlier word",
        A,
        "if USED.isdisjoint(runs(new)):\n            USED.update(runs(new))",
        "if new not in USED:\n            USED.add(new)",
        "",
        "BROKEN test_compared_tables: no word of the register",
    ),
    (
        "a word may be any text that isn't an earlier word, in the other file",
        B,
        "if USED.isdisjoint(runs(new)):\n            USED.update(runs(new))",
        "if new not in USED:\n            USED.add(new)",
        "",
        "BROKEN test_source_groups: no word of the register",
    ),
    (
        "nobody is sure to have a sex",
        B,
        "known = [sex for sex in sexes if sex is not None]",
        "known = sexes",
        "",
        "BROKEN at the worst",
    ),
    ("nothing is changed", A, "RNG = ", "RNG = ", "", "0 broken promises"),
]


def attempt(fault):
    name, file, old, new, test, reason = fault
    with tempfile.TemporaryDirectory() as top:
        for part in ("src", "data", "tests", "mine"):
            shutil.copytree(part, Path(top, part))
        shutil.copy("pyproject.toml", top)
        path = Path(top, file)
        text = path.read_text(encoding="utf-8")
        if text.count(old) != 1:
            return False, f"{name}: the text is there {text.count(old)} times"
        path.write_text(text.replace(old, new), encoding="utf-8")
        command = ["mine/helpers.py"]
        if test:
            command = ["-m", "pytest", "-q", "-rf", "--tb=short", "-vv"]
            command += ["-p", "no:cacheprovider", f"{file}::{test}"]
        done = subprocess.run(
            [sys.executable, *command],
            cwd=top,
            env={"PYTHONPATH": "src", "COLUMNS": "300", "PATH": "/usr/bin"},
            capture_output=True,
            text=True,
        )
    out = done.stdout
    failed = re.findall(rf"^FAILED \S+::({test}.*?)(?: - |$)", out, re.M)
    good = reason in out and (bool(failed) if test else True)
    line = f"{name}: {test or 'the helpers'}, {len(failed)} cases"
    line += f", at {reason!r}" if reason in out else ", at another place"
    if not good:
        line += "\n" + out[-2500:] + done.stderr[-1500:]
    return good, line


if __name__ == "__main__":
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(attempt, FAULTS))
    for good, line in results:
        print("CAUGHT" if good else "MISSED", line)
    print(sum(good for good, _ in results), "of", len(results), "as expected")
