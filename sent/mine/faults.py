"""Plants one fault at a time. Usage: faults.py PROCESSES

Each has to fail the named test for the named reason. A harmless comment has to
fail none of them, and neither has the program as it is.
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from multiprocessing.pool import ThreadPool
from pathlib import Path

HERE = Path.cwd()
P, C, R = "price.py", "checks.py", "run.py"
CARE = "    if care and not widow:\n"
CONTROL = "a harmless comment"
NOVEMBER = "test_a_refused_november_can_hide_a_cut"
DECEMBER = "test_a_refused_december_leaves_open_what_is_protected"
FAULTS = [
    ("November: a refused month says nothing", P, "        cut |= dict.fromkeys(workers, now)\n", "",
     NOVEMBER, r"assert \{1: '', 3: ''\} == \{1: 'savings"),
    ("November: the refused record alone counts", P, "        cut |= dict.fromkeys(workers, now)\n", "        cut[int(outcome.unsupported.record_id or workers[0])] = now\n",
     NOVEMBER, r"assert \{1: '', 3: ''\} == \{1: 'savings"),
    ("November: doubt without looking at December", P, "        if now % 12 == 11:\n            doubt |= {w for w in workers if cut.get(w) == now - 1}\n", "        if now % 12 in (10, 11):\n            doubt |= {*workers}\n",
     "test_a_december_that_is_worked_out_settles_november", r"'savings_"),
    ("a false flag while a child is in care", P, "        return Start(0, first)\n", "        return Start(0, False)\n",
     "test_every_history_of_a_spouses_reduction", r"\d+ months are wrong"),
    ("an award with nobody left isn't looked at", P, "year = people[w].disable and small", "year = people[w].lives(first) and people[w].disable and small",
     "test_each_award_so_far_is_asked_about_small_children", "DID NOT RAISE"),
    ("1: care months counted as reduced", P, CARE, "    if care and place.role is Role.SPOUSE_CHILD_IN_CARE:\n",
     "test_care_after_a_divorce_is_left_out_at_full_age", "assert {1: 666} == {1: 718}"),
    ("1: the same, over all histories", P, CARE, "    if care and place.role is Role.SPOUSE_CHILD_IN_CARE:\n",
     "test_every_history_of_a_spouses_reduction", r"\d+ months are wrong"),
    ("1: care moves the start of the reduction", P, "    if care and not widow:\n        return", "    if care and not widow:\n        past.had.pop((*key, widow), None)\n        return",
     "test_every_history_of_a_spouses_reduction", r"\d+ months are wrong"),
    ("2: the first month as a wife", P, "    if place.role is Role.DIVORCED_SPOUSE:\n        first", "    if not widow:\n        first",
     "test_the_first_month_as_a_divorced_spouse_is_the_one_asked", "assert {1: 603} == 'refused'"),
    ("2: the same, over all histories", P, "    if place.role is Role.DIVORCED_SPOUSE:\n        first", "    if not widow:\n        first",
     "test_every_history_of_a_spouses_reduction", r"\d+ months are wrong"),
    ("4: the caller's tables are trusted", P, "people_of(replace(lives), law)", "people_of(lives, law)",
     "test_a_book_that_was_changed_later_is_refused", "DID NOT RAISE"),
    ("4: two families in one group", R, "        assert same.all()", "        assert len(same) >= 0",
     "test_a_table_never_mixes_two_families", "DID NOT RAISE"),
    ("5: a marriage counts after its end", P, "if m.end is None or now <= m.end", "if m.end is None or m.end",
     "test_a_month_with_a_small_child", "had no pay in 2025"),
    ("5: a child counts after its death", P, "now <= (p.death or now)", "now",
     "test_a_month_with_a_small_child", "had no pay in 2025"),
    ("5: the month of a divorce doesn't count", P, "if m.end is None or now <= m.end", "if m.end is None or now < m.end",
     "test_a_month_with_a_small_child", "DID NOT RAISE"),
    ("7: any reason will do", C, 'isinstance(r, str) and r.strip() != ""', 'r is None or r != ""',
     "test_accounts_miss_no_row_and_no_person", "DID NOT RAISE"),
    ("8: a refused row's one record", P, "{*workers, *living}", "{workers[0], *living, *living.values()}",
     "test_a_refused_month_hides_no_record", "a group without a later birth has changed"),
    ("a widow's lost months stay in at 62", P, "    elif widow and now >= person.born + AGE_62:", "    elif widow and now >= full:",
     "test_every_history_of_a_widows_reduction", r"\d+ months are wrong"),
    ("December: what November had is forgotten", P, "        if now % 12 == 11:\n            doubt", "        if now % 12 == 12:\n            doubt",
     DECEMBER, r"assert \['', 'divorce.*', '', ''\] == \['', 'divorce"),
    ("December: one family's doubt is everybody's", P, "{w for w in workers if cut.get(w) == now - 1}", "{w for w in cut if cut[w] == now - 1}",
     DECEMBER, r"assert \['', 'savings.*\] == \['', '', '', ''\]"),
    ("December: a worker alone is refused too", P, "return any(b.subject_to_family_maximum for b in there)", "return bool(doubt & {*workers})",
     DECEMBER, r"assert \['', 'divorce.*unknown'\] == \['', 'divorce.*', '', ''\]"),
    ("a record with nobody on it stops", P, "{w: set() for w in guards} | on_records(places)", "on_records(places)",
     "test_a_refusal_outlasts_a_gap", "the guard expects"),
    (CONTROL, P, CARE, "    # Nothing changes here.\n" + CARE, None, None),
    ("nothing", P, CARE, CARE, None, None),
]
TESTS = sorted({fault[4] for fault in FAULTS if fault[4]})


def run(fault):
    name, file, old, new, test, reason = fault
    with tempfile.TemporaryDirectory() as folder:
        for part in ("scripts", "tests"):
            shutil.copytree(HERE / part, Path(folder, part))
        path = Path(folder, "scripts/joined_run_invented", file)
        text = path.read_text()
        assert text.count(old) == 1, (name, text.count(old))
        path.write_text(text.replace(old, new))
        found = subprocess.run(
            [sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=short", "tests", "-k", test or " or ".join(TESTS)],
            cwd=folder, capture_output=True, text=True, env=os.environ | {"TMPDIR": folder},
        )
    out = found.stdout
    last = out.strip().splitlines()[-1]
    if test is None:
        return f"{'ok  ' if found.returncode == 0 else 'BAD '} {name}: {last}"
    failed = set(re.findall(r"^FAILED \S+::(\w+)", out, re.M))
    lines = [line for line in out.splitlines() if line.startswith("E  ") and re.search(reason, line)]
    exact = re.escape(reason) if reason.startswith("assert") else reason
    lines = lines or [line for line in out.splitlines() if line.startswith("E  ") and re.search(exact, line)]
    good = found.returncode == 1 and failed == {test} and lines
    return f"{'ok  ' if good else 'BAD '} {name}: {test}: {lines[0][:230].strip() if lines else out[-600:]} | {last}"


for line in ThreadPool(int(sys.argv[1])).imap(run, FAULTS):
    print(line, flush=True)
