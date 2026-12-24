"""Plants one fault at a time in a copy of the program and runs the tests on it.

faults.py dry   says whether each edit finds its place
faults.py       runs them, four at a time
"""
import os, re, shutil, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TOP = Path(os.environ.get("TOP", ".")).resolve()
O, S, H = "opening.py", "steps.py", "history.py"
LOSE = '''

_whole = history


def history(*given):
    book = _whole(*given)
    people = book.people
    tied = set(book.marriages["person_id"])
    for cell in ("parent_person_id", "second_parent_person_id"):
        tied |= set(people[cell].dropna())
    free = [p for p, up in zip(people["person_id"], people["parent_person_id"]) if p > 1000 and p not in tied and pd.isna(up)]
    return only(book, set(people["person_id"]) - {free[0]})
'''
SWAP = '''

_whole = history


def history(*given):
    book = _whole(*given)
    pay = book.careers
    one, other = pay.index[(pay["year"] == 2030) & (pay["earnings"] > 0) & (pay["person_id"] > 1000)][:2]
    pay.loc[[one, other], "earnings"] = pay["earnings"][[other, one]].to_numpy()
    return book
'''
IDLE = '''

_real = modules


def modules(*given):
    def claims(frame, context, rng):
        return frame.assign(claimed=frame["claimed"].fillna(False).astype(bool))

    return replace(_real(*given), claiming=claims)
'''
STAY = IDLE.replace("def claims(frame, context, rng):", "def stay(frame, context, marital, rng):").replace(
    'return frame.assign(claimed=frame["claimed"].fillna(False).astype(bool))', "return frame").replace("claiming=claims", "household_composition=stay")
LOST = '''

_real = modules


def modules(*given):
    real = _real(*given)

    def deaths(*more):
        return real.mortality(*more).iloc[:-1]

    return replace(real, mortality=deaths)
'''
END = None
#: name, the check that has to fail, file, text, other text (END: added at the end)
TABLE = [
    ("control: a comment in each file", "", [(O, END, "\n# A comment.\n"), (S, END, "\n# A comment.\n"), (H, END, "\n# A comment.\n")]),
    ("2 a survivor is lost in the death step", "2", [(S, END, LOST)]),
    ("7 nobody claims", "7", [(S, END, IDLE)]),
    ("7 nobody moves", "7", [(S, END, STAY)]),
]
#: Faults that the table doesn't name, against the whole test file.
MORE = [
    ("women without a partner give birth", [(S, "if name is None and two}", "if name is None}")]),
    ("pay after an award", [(S, 'if known(row["di_award_year"]) or (plan is not None and age >= plan):', "if plan is not None and age >= plan:")]),
    ("pay after a claim", [(S, 'if known(row["di_award_year"]) or (plan is not None and age >= plan):', 'if known(row["di_award_year"]):')]),
    ("children stay behind", [(S, "            if young and there and names[person] is None:", "            if False:")]),
    ("two divorces share a new home", [(S, "                self.highest += 1\n", "")]),
    ("the chance of death a year too old", [(S, 'age = context.year - 1 - frame["birth_year"]', 'age = context.year - frame["birth_year"]')]),
    ("awards from 24 on", [(S, "(ages >= 25)", "(ages >= 23)")]),
    ("a marriage ends with the second death", [(H, "end = min(death_month[person] for person in dead)", "end = max(death_month[person] for person in dead)")]),
    ("a claim plan is dropped", [(H, "None if plan is None else 12 * plan,", "None if plan is None or plan == 66 else 12 * plan,")]),
    ("a newborn's month without the mother", [(H, 'return event_month(self.seed, "newborn", year, mother)', 'return event_month(self.seed, "newborn", year)')]),
    ("the seed doesn't reach the loop", [(S, "GateRunRequest(horizon=last, draw_index=seed, start_year=START)", "GateRunRequest(horizon=last, start_year=START)")]),
    ("the hand-written newborn follows the drawn rates", [(S, "return self.children.get((known(mother), int(born)))", "return None")]),
    ("past claims are dated 2025", [(O, '            "claimed": claimed,\n', '            "claimed": claimed & False,\n')]),
    ("the plan of the first roster", [(H, "plan = known(end.claim_age)", "plan = known(row.claim_age)")]),
    ("a dead person who is still there", [(H, "odd = sorted(dead ^ gone)", "odd = sorted(gone - dead)")]),
    ("a one-sided link passes", [(S, "    need(not one_sided, ", "    need(True, ")]),
    ("former partners marry again", [(S, "                    or tuple(sorted((one, other))) in self.former\n", "")]),
    ("siblings marry", [(S, "                    or parents[one] & parents[other]\n", "")]),
    ("the disabled marry", [(S, '        busy |= set(rows.index[rows["di_award_year"].notna()])\n', "")]),
    ("parents of small children marry", [(S, "if year - born[child] < 18", "if year - born[child] < 0")]),
    ("a second change in a year", [(S, "free = [p for p in drawn if partner[p] is None and p not in changed]", "free = [p for p in drawn if partner[p] is None]")]),
]


def planted(folder, edits):
    (folder / "tests").mkdir(parents=True)
    shutil.copytree(TOP / "scripts/joined_run_invented", folder / "scripts/joined_run_invented", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(TOP / "tests/test_joined_run_loop.py", folder / "tests")
    shutil.copy(Path(__file__).with_name("conftest_shim.py"), folder / "tests/conftest.py")
    for name, old, new in edits:
        file = folder / "scripts/joined_run_invented" / name
        text = file.read_text()
        if old is END:
            text += new
        else:
            assert text.count(old) == 1, (text.count(old), name, old)
            text = text.replace(old, new)
        file.write_text(text)
        compile(text, name, "exec")


def tested(job):
    name, check, edits, which = job
    with tempfile.TemporaryDirectory() as folder:
        planted(Path(folder), edits)
        done = subprocess.run([sys.executable, "-m", "pytest", "tests/test_joined_run_loop.py", "-q", "-p", "no:cacheprovider", "--tb=no", "-rfE", "-k", which],
                              cwd=folder, capture_output=True, text=True, env=os.environ | {"COLUMNS": "230"})
    failed = re.findall(r"^(?:FAILED|ERROR) \S+?::(.+?)(?: - (.*))?$", done.stdout, re.M)
    return name, check, done.returncode, failed, done.stdout.strip().splitlines()[-1]


def main():
    if sys.argv[1:] == ["dry"]:
        for name, *_, edits in [(n, e) for n, _, e in TABLE] + MORE:
            with tempfile.TemporaryDirectory() as folder:
                planted(Path(folder), edits)
        print(len(TABLE), "and", len(MORE), "edits find their places")
        return
    clock = time.time()
    jobs = [(n, c, e, "test_check and not paid") for n, c, e in TABLE] + [(n, None, e, "not paid and not other_seeds") for n, e in MORE]
    bad = 0
    with ThreadPoolExecutor(4) as pool:
        for name, check, code, failed, last in pool.map(tested, jobs):
            checks = sorted({m.group(1) for n, _ in failed if (m := re.match(r"test_check_(\d+)", n))}, key=int)
            if check is None:
                ok = bool(failed)
                print("OK  " if ok else "MISS", "extra:", name, "->", ", ".join(n for n, _ in failed)[:300] or last)
            else:
                ok = check in checks if check else not failed and code == 0
                print("OK  " if ok else "MISS", name, "-> checks", ",".join(checks) or "none", "|", last)
                for n, why in failed:
                    if check and n.startswith(f"test_check_{check}_"):
                        print("       ", n, "-", (why or "")[:170])
            bad += not ok
            sys.stdout.flush()
    print("faults missed:", bad, "of", len(jobs), "in", round(time.time() - clock), "seconds")


main()
