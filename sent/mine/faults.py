"""Plants one fault at a time in a copy of the program and runs the tests on it.

faults.py dry   says whether each edit finds its place
faults.py       runs them, three at a time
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
    ("1 a household is lost before the book", "1", [(O, 'table = person_table(tables).sort_values("person_id")', 'table = person_table(tables).sort_values("person_id")\n    table = table[table["household_id"] != 1001]')]),
    ("1 a sex is flipped", "1", [(O, 'sex = "female" if row.is_female else "male"', 'sex = "female" if row.is_female != (number == 100_007) else "male"')]),
    ("2 a row is lost in StandInHome", "2", [(S, "        return frame.assign(\n            household_id=np.array(", "        frame = frame.iloc[:-1]\n        return frame.assign(\n            household_id=np.array(")]),
    ("2 a survivor is lost in the death step", "2", [(S, END, LOST)]),
    ("3 a person is lost", "3", [(H, END, LOSE)]),
    ("3 a death comes a year late", "3", [(H, "return event_month(self.seed, kind, year, person)", 'return event_month(self.seed, kind, year, person) + 12 * (kind == "death" and year == 2029)')]),
    ("3 two people's pay is swapped", "3", [(H, END, SWAP)]),
    ("4 one side is cleared", "4", [(S, "for person, spouse in ((one, other), (other, one)):", "for person, spouse in ((one, other),):")]),
    ("4 one partner doesn't move in", "4", [(S, "                home[other] = home[one]\n", "                home[other] = home[other]\n")]),
    ("5 a former spouse is forgotten", "5", [(O, "if row.start_month <= last:", "if row.start_month <= last and row.person_id not in (21, 22):")]),
    ("5 a divorce shifts by a month", "5", [(H, "                return when\n", '                return when + (kind == "divorce")\n')]),
    ("6 a month comes from the row number", "6", [(O, 'born=event_month(seed, "birth", START - age, number)', 'born=month(START - age, 1 + list(tables["person"]["person_id"]).index(number) % 12)')]),
    ("6 a key lacks the numbers", "6", [(O, "return month(year, 1 + word(seed, kind, *numbers, year=year) % 12)", "return month(year, 1 + word(seed, kind, year=year) % 12)")]),
    ("7 nobody dies", "7", [(S, "death: float = 0.0002", "death: float = 0.0")]),
    ("7 nobody is divorced", "7", [(S, "divorce: float = 0.04", "divorce: float = 0.0")]),
    ("7 nobody marries", "7", [(S, "pairing: float = 0.08", "pairing: float = 0.0")]),
    ("7 nobody is born", "7", [(S, "    birth: float = 0.10", "    birth: float = 0.0"), (S, "other_birth: float = 0.001", "other_birth: float = 0.0")]),
    ("7 nobody gets an award", "7", [(S, "award: float = 0.015", "award: float = 0.0")]),
    ("7 no pay grows", "7", [(S, "pay_growth: float = 0.04", "pay_growth: float = 0.0")]),
    ("7 nobody claims", "7", [(S, END, IDLE)]),
    ("7 nobody moves", "7", [(S, END, STAY)]),
    ("14 past pay times three", "14", [(O, "return float(round(level * families.wage_index(year)))", "return float(round(3 * level * families.wage_index(year)))")]),
    ("14 a late spouse for the wrong person", "14", [(O, "for late, person in enumerate(old, FIRST_LATE):", "for late, person in enumerate(old[::-1], FIRST_LATE):")]),
]
#: Faults in what the loop makes of the hand-written families: the test of the paid rows has to fail.
PAID = [
    ("control: a comment in each file", [(O, END, "\n# A comment.\n"), (S, END, "\n# A comment.\n"), (H, END, "\n# A comment.\n")]),
    ("a former spouse is forgotten", [(O, "if row.start_month <= last:", "if row.start_month <= last and row.person_id not in (21, 22):")]),
    ("a divorce shifts by a month", [(H, "                return when\n", '                return when + (kind == "divorce")\n')]),
    ("a death shifts by a month", [(H, 'in {year}")\n        return when\n', 'in {year}")\n        return when + (kind == "death" and when % 12 < 11)\n')]),
    ("the newborn has no father", [(H, "                *parents,\n", "                *(parents if person in before.index or name is None else (parents[0], None)),\n")]),
    ("claims come a year later", [(H, "None if plan is None else 12 * plan,", "None if plan is None else 12 * min(plan + 1, 70),")]),
    ("the script's pay is lost", [(S, "return self.script.pay[name, year]", "return 0.0 * self.script.pay[name, year]")]),
]


def planted(folder, edits):
    (folder / "tests").mkdir(parents=True)
    shutil.copytree(TOP / "scripts/joined_run_invented", folder / "scripts/joined_run_invented", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(TOP / "tests/test_joined_run_loop.py", folder / "tests")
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
        for name, *_, edits in [(n, e) for n, _, e in TABLE] + PAID:
            with tempfile.TemporaryDirectory() as folder:
                planted(Path(folder), edits)
        print(len(TABLE), "and", len(PAID), "edits find their places")
        return
    clock = time.time()
    jobs = [(n, c, e, "test_check and not paid") for n, c, e in TABLE]
    jobs += [("paid: " + n, "5" if n[:7] != "control" else "", e, "are_paid") for n, e in PAID]
    bad = 0
    with ThreadPoolExecutor(3) as pool:
        for name, check, code, failed, last in pool.map(tested, jobs):
            checks = sorted({m.group(1) for n, _ in failed if (m := re.match(r"test_check_(\d+)", n))}, key=int)
            ok = check in checks if check else not failed and code == 0
            print("OK  " if ok else "MISS", name, "-> checks", ",".join(checks) or "none", "|", last)
            for n, why in failed:
                if check and n.startswith(f"test_check_{check}_"):
                    print("       ", n, "-", (why or "")[:170])
            bad += not ok
            sys.stdout.flush()
    print("faults missed:", bad, "of", len(jobs), "in", round(time.time() - clock), "seconds")


main()
