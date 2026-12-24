"""Take each new line of the program out, or turn it round, one at a time."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

RUN = "src/populace_dynamics/group_breakdowns/compared_run.py"
TESTS = "tests/group_breakdowns/test_compared_run.py"
ROOT = Path.cwd()
SEEN = '''        psid2010._presence_mask(raw.anchor, psid2010.Presence.IN_FAMILY)
        & raw.anchor.person_id.isin(linked)
'''
AGES = '''        seed_coordinates=seen[["person_id", "age"]].assign(
            year=cohort.start_year, anchor_wave=row.anchor_wave
        ),
'''
FEW = '''        if few:
            groups.append([*rows, _without_row(block)])
'''
SIDES = "            for mask in (old & ~new, new & ~old):\n"

# name, old text, new text, the tests that should notice
CHANGES = [
    ("age in the wave", AGES, "", "age_in_the_wave"),
    ("in the family", SEEN, "        raw.anchor.person_id.isin(linked)\n", "age_in_the_wave"),
    ("ages of linked spouses", SEEN, SEEN.splitlines(True)[0], "outside_the_cohort or age_in_the_wave"),
    ("histories of linked spouses", "        history[history.person_id.isin(linked)],\n", "        history,\n", "outside_the_cohort"),
    ("pay of linked spouses", "        raw.observed_earnings[raw.observed_earnings.person_id.isin(linked)],\n", "        raw.observed_earnings,\n", "outside_the_cohort"),
    ("two birth years", "        required_person_ids=(),\n", "", "two_birth_years"),
    ("no birth year", "            if record.birth_year is not None\n            and record", "            if record", "age_in_the_wave"),
    ("22 by the last year", "            and record.birth_year + 22 <= cohort.start_year\n", "", "outsider_without"),
    ("shared fifths too", "in (OWN, COUPLE)\n    few", "in (OWN,)\n    few", "without_a_fifth"),
    ("fifths alone", "    fifths = blocks[0].group in (OWN, COUPLE)\n", "    fifths = sample is not None\n", "without_a_fifth"),
    ("every option's people", "_without_row(b).mask) for b in blocks\n", "_without_row(b).mask) for b in blocks[:1]\n", "without_a_fifth"),
    ("a fifth goes", "    needed = 2 if hidden else int(few)\n", "    needed = 2 if hidden else 0\n", "without_a_fifth"),
    ("a small fifth never alone", "    needed = 2 if hidden else int(few)\n", "    needed = 1 if hidden else int(few)\n", "without_a_fifth"),
    ("with the hidden fifths", FEW, "", "without_a_fifth"),
    ("hidden fifths alone", "        groups = [rows]\n", "        groups = [] if few else [rows]\n", "without_a_fifth"),
    ("two rows alone", "range(2, len(rows) + 1) if together", "(2,) if together", "any_sets_of_rows or few_who_gain"),
    ("all rows alone", "range(2, len(rows) + 1) if together", "(len(rows),) if together", "any_sets_of_rows"),
    ("those who gain", SIDES, "            for mask in (new & ~old,):\n", "any_sets_of_rows or few_who_gain"),
    ("those who lose", SIDES, "            for mask in (old & ~new,):\n", "any_sets_of_rows or few_who_gain"),
    ("sets of rows", "            for mask in _changes(previous, candidate, together=True)\n", "            for mask in _changes(previous, candidate)\n", "two_pairs_of_fifths"),
    ("each kept option", "            for previous in kept\n            for mask in _changes(previous, candidate, together=True)\n", "            for previous in kept[:1]\n            for mask in _changes(previous, candidate, together=True)\n", "later_of_two"),
    ("recipients alone", "name): mask & everybody\n", "name): mask\n", "share_that_shows"),
    ("everybody is 100 percent", "{everyone.tobytes(): everyone}, set()", "{b'': 0 * everyone}, set()", "share_that_shows"),
    ("small in any draw", "        return ((n > 0) & (n < 100)).any()\n", "        return ((n > 0) & (n < 100)).all()\n", "one_draw_withholds"),
    ("a share within another", "            new.extend(abs(gaps[within]))\n", "", "share_that_shows or never_show"),
    ("nested ones alone", "            new.extend(abs(gaps[within]))\n", "            new.extend(abs(gaps))\n", "share_that_shows or never_show"),
    ("go on from there", "        known = found\n        return True\n", "        return True\n", "share_that_shows or never_show"),
    ("few people already hidden", "        if not small(times[line]) and not learn(times[line]):\n", "        if not learn(times[line]):\n", "share_that_shows"),
    ("totals before cases", "in sorted(lines, key=lambda line: line[-1] in CASES):", "in lines:", "share_that_shows or two_options_show"),
    ("nobody's case", "(block.group, block.option) and share.any()\n", "(block.group, block.option)\n", "several_cases"),
    ("a withheld line", "        if any(line in withheld or small(times[line]) for line in ours):\n", "        if any(small(times[line]) for line in ours):\n", "never_show or share_that_shows"),
    ("a line without a number", "        if any(line in withheld or small(times[line]) for line in ours):\n", "        if any(line in withheld for line in ours):\n", "share_that_shows"),
    ("less all left out", "times[n] if n in cases else -times[n] for n in ours", "times[n] if n in cases else 0 * times[n] for n in ours", "share_that_shows"),
    ("twice too often", "        if cases and (more >= 0).all() and not learn(more):\n", "        if cases and (more >= 0).all() and not learn((more > 0) * 1):\n", "share_that_shows"),
    ("left out without a case", "        if cases and (more >= 0).all() and not learn(more):\n", "        if cases and not learn(more):\n", "share_that_shows"),
    ("beside another option", "        if cases and (more >= 0).all() and not learn(more):\n", "        if cases and (more >= 0).all() and small(more):\n", "several_cases"),
    ("the case that goes", "            withheld.add((kept or cases)[-1])\n", "            withheld.add(cases[-1])\n", "share_that_shows"),
    ("own cases alone", "            withheld.add((kept or cases)[-1])\n", "            withheld.update(kept[-1:])\n", "share_that_shows"),
]


def tests(place, names):
    env = dict(os.environ, PYTHONPATH=f"{place}/src", COLUMNS="260")
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:warnings", "--tb=no", "-rfE", TESTS, "-k", names],
        cwd=place, env=env, capture_output=True, text=True, timeout=200,
    )
    found = re.findall(r"^(FAILED|ERROR) \S+?::(\S+)(?: - (.*))?$", done.stdout, re.M)
    return done.returncode, found, done.stdout.strip().splitlines()[-1:]


part, of = map(int, sys.argv[1].split("/"))
mine = CHANGES[part::of]
text = (ROOT / RUN).read_text()
with tempfile.TemporaryDirectory() as folder:
    place = Path(folder)
    for name in ("src", "tests", "scripts", "data", "docs"):
        shutil.copytree(ROOT / name, place / name)
    shutil.copy(ROOT / "pyproject.toml", place)
    names = " or ".join(sorted({c[3] for c in mine}))
    code, found, last = tests(place, names)
    print("unchanged: exit", code, last, found[:5], flush=True)
    for name, old, new, names in mine:
        if text.count(old) != 1:
            print(f"{name}: NOT TRIED, the text occurs {text.count(old)} times", flush=True)
            continue
        (place / RUN).write_text(text.replace(old, new))
        try:
            code, found, last = tests(place, names)
        except subprocess.TimeoutExpired:
            print(f"{name}: TIMED OUT", flush=True)
            continue
        verdict = "noticed" if code == 1 and found else "MISSED"
        first = f"{found[0][1][:80]} | {found[0][2][:60]}" if found else ""
        print(f"{name}: {verdict} {last[0][:40] if last else ''} {first}", flush=True)
