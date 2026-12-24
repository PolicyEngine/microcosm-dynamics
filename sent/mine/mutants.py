"""Takes the model's steps out one at a time, or puts other code in their place, and runs the tests of the loop.

mutants.py dry            says whether each edit finds its place
mutants.py show FOLDER    writes each changed steps.py there
mutants.py                runs them, four at a time
"""
import os, re, shutil, subprocess, sys, tempfile, time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TOP = Path(os.environ.get("TOP", ".")).resolve()
O, S, H = "opening.py", "steps.py", "history.py"
END = None
NEW = "models_functions or follows_from or every_rate"
WRAP = '''

_real = modules


def modules(seed, script, rates, former, death_log):
    real = _real(seed, script, rates, former, death_log)

%s

    return replace(real, %s)
'''


def step(body, change):
    lines = body.strip("\n").splitlines()
    return [(S, END, WRAP % ("\n".join("    " + line if line else "" for line in lines), change))]


OPEN_OWN = step('''
def start(frame):
    empty = pd.array([pd.NA] * len(frame), dtype="Int64")
    return frame.assign(
        di_award_age=frame["di_award_year"] - frame["birth_year"],
        di_recovery_year=empty,
        di_conversion_year=empty,
        di_converted=False,
        di_event="opening",
    )
''', "initialize=start")
NOBODY_DIES = step('''
def deaths(frame, context, rng):
    death_log[context.year] = frame.iloc[:0][["person_id"]]
    return frame.sort_values("person_id").reset_index(drop=True)
''', "mortality=deaths")
OWN_DEATHS = '''
def deaths(frame, context, rng):
    rows = frame.sort_values("person_id").reset_index(drop=True)
    chance = death_chance(rows, context, script=script, rates=rates)
    ill = rows["di_award_year"].notna().to_numpy(dtype=bool)
    chance = np.where(ill, chance * rates.disabled_die_times, chance)
    luck = [LUCK for p in rows["person_id"]]
    dead = np.array(luck) < chance
    death_log[context.year] = rows.loc[dead, ["person_id"]].reset_index(drop=True)
    return rows[~dead].reset_index(drop=True)
'''
MODELS_LUCK = 'context.person_generator(ProjectionModule.MORTALITY, p).random()'
BY_HASH = 'share(seed, "own death", int(p), year=context.year)'
NO_ONE_AGES = step('''
def ages(frame, context, rng):
    return frame.assign(year=context.year)
''', "aging=ages")
OWN_AGES = step('''
def ages(frame, context, rng):
    return frame.assign(age=frame["age"].astype("int64") + 1, year=context.year)
''', "aging=ages")
NO_WEDDINGS = step('''
def marriages(frame, context, rng):
    state = frame[["person_id", "year", "marital_status", "spouse_person_id"]].reset_index(drop=True)
    names = ["year", "event", "person_id", "spouse_person_id"]
    return MaritalStepResult(sim_years=state, births=pd.DataFrame(), panel=pd.DataFrame([], columns=names))
''', "marital_core=marriages")
LINKS = '''
def births(frame, context, marital, rng):
    state = marital.sim_years.set_index("person_id").loc[frame["person_id"]]
    frame = frame.assign(
        spouse_person_id=state["spouse_person_id"].array,
        marital_status=state["marital_status"].to_numpy(dtype=object),
    )
'''
NO_BIRTHS = step(LINKS + "    return frame", "fertility=births")
OWN_BIRTHS = step(LINKS + '''
    names, mothers = script.names(frame), []
    due = {m for m, year in script.children if year == context.year}
    for row, name in zip(frame.itertuples(), names):
        age, number = context.year - row.birth_year, int(row.person_id)
        chance = rates.birth if 20 <= age <= 40 and not pd.isna(row.parity) and row.parity < 3 else rates.other_birth
        able = name is None and row.sex == "female" and not pd.isna(row.spouse_person_id) and 15 <= age <= 49
        if number in due or able and share(seed, "own birth", number, year=context.year) < chance:
            mothers.append((number, int(row.parity) + 1))
    count = dict(mothers)
    parity = [count.get(int(p), k) for p, k in zip(frame["person_id"], frame["parity"])]
    frame = frame.assign(parity=pd.array(parity, dtype="Int64"))
    born = pd.DataFrame({
        "parent_person_id": pd.array([m for m, _ in mothers], dtype="Int64"),
        "birth_year": pd.array([context.year] * len(mothers), dtype="Int64"),
        "birth_order": pd.array([k for _, k in mothers], dtype="Int64"),
    })
    return append_newborn_packet(frame, born, context, marital, rng, sex_ratio=SexRatioPin(rates.boys, SOURCE))
''', "fertility=births")
CLEAN = '''
def awarded(frame, context, rng):
    frame = frame.copy()
    for cell in ("di_entitled", "di_converted"):
        frame[cell] = frame[cell].fillna(False).astype(bool)
'''
NO_AWARDS = step(CLEAN + "    return frame", "disability=awarded")
OWN_AWARDS = step(CLEAN + '''
    for row, name in zip(frame.index, script.names(frame)):
        age, number = context.year - 1 - frame.at[row, "birth_year"], int(frame.at[row, "person_id"])
        if pd.isna(frame.at[row, "di_award_year"]):
            hit = 25 <= age <= 60 and share(seed, "own award", number, year=context.year) < rates.award
            if script.happens(name, "award_month", context.year) if name is not None else hit:
                frame.at[row, "di_entitled"] = True
                frame.at[row, "di_award_year"] = context.year
    return frame
''', "disability=awarded")
NO_PAY = step('''
def pays(frame, context, rng):
    return frame.assign(earnings=frame["earnings"].fillna(0.0).astype(float))
''', "earnings=pays")
OWN_PAY = step('''
pay = StandInPay(seed, script, rates)

def pays(frame, context, rng):
    found = [pay.pay(frame.iloc[row], context.year) for row in range(len(frame))]
    return frame.assign(earnings=np.array(found, dtype=float))
''', "earnings=pays")
NO_CLAIMS = step('''
def claims(frame, context, rng):
    return frame.assign(claimed=frame["claimed"].fillna(False).astype(bool))
''', "claiming=claims")
OWN_CLAIMS = step('''
def claims(frame, context, rng):
    frame, ages = frame.copy(), sorted(CLAIM_AGES)
    reached = np.cumsum([CLAIM_AGES[age] for age in ages]) / 100
    for row in frame.index[(frame["claim_age"].isna() & frame["age"].ge(50)).to_numpy(dtype=bool)]:
        luck = share(seed, "own plan", int(frame.at[row, "person_id"]))
        frame.loc[row, "claim_age"] = ages[int(np.searchsorted(reached, luck, side="right"))]
    before = frame["claimed"].fillna(False).to_numpy(dtype=bool)
    now = before | (frame["age"].to_numpy(dtype=int) >= frame["claim_age"].fillna(999).to_numpy(dtype=int))
    frame["claimed"] = now
    frame.loc[now & ~before, "claim_year"] = context.year
    return frame
''', "claiming=claims")
BARE = [(S, "    result = run_gate(\n        start.first,\n        (steps or modules)(\n            seed, Script(script), rates or Rates(), former, log\n        ),\n        GateRunRequest(horizon=last, draw_index=seed, start_year=START),\n    )\n    return LoopRun(result.projection.slices, log, result)",
         "    from populace_dynamics.engine.loop import ProjectionEngine\n\n    made = (steps or modules)(seed, Script(script), rates or Rates(), former, log)\n    done = ProjectionEngine(made).project(start.first, end_year=last, draw_index=seed)\n"
         "    result = SimpleNamespace(projection=done, events=(), horizon=last, accounting=SimpleNamespace(periods=done.traces))\n    return LoopRun(done.slices, log, result)")]


def rate(name, old, new):
    return [(S, f"    {name}: float = {old}\n", f"    {name}: float = {new}\n")]


MUTANTS = [
    ("control: a comment in each file", [(O, END, "\n# A comment.\n"), (S, END, "\n# A comment.\n"), (H, END, "\n# A comment.\n")]),
    # Another function in the place of the model's.
    ("own code for the start", OPEN_OWN),
    ("own code for deaths, the model's random numbers", step(OWN_DEATHS.replace("LUCK", MODELS_LUCK), "mortality=deaths")),
    ("own code for deaths, numbers from the hash", step(OWN_DEATHS.replace("LUCK", BY_HASH), "mortality=deaths")),
    ("own code for ageing", OWN_AGES),
    ("own code for births, numbers from the hash", OWN_BIRTHS),
    ("own code for awards, numbers from the hash", OWN_AWARDS),
    ("own code for pay", OWN_PAY),
    ("own code for claims, numbers from the hash", OWN_CLAIMS),
    # The model's function with another input than the README says.
    ("the disabled die like others", [(S, "            rates=tables,\n            death_log=death_log,", "            rates=disability_rates(replace(rates, disabled_die_times=1.0), award_chances(rates)),\n            death_log=death_log,")]),
    ("deaths of others netted, the step's default", [(S, 'DIEntitlementSpec(non_di_mortality="population_total")', "DIEntitlementSpec()"), (S, "            population_age_bands=SINGLE_YEAR_AGE_BANDS,", "            population_age_bands=SINGLE_YEAR_AGE_BANDS,\n            weight_column=None,")]),
    ("claims at 62 to 70 equally likely in the loop", [(S, "chances = {(sex, START): CLAIM_AGES for sex in", "chances = {(sex, START): dict.fromkeys(CLAIM_AGES, 1) for sex in")]),
    ("births: any number of children", [(S, "            if 20 <= age <= 40 and children < 3\n", "            if 20 <= age <= 40\n")]),
    ("births: 10 percent at 20 to 30 only", [(S, "            if 20 <= age <= 40 and children < 3\n", "            if 20 <= age <= 30 and children < 3\n")]),
    ("the change at 67, not at 70", [(S, "FULL_AGE_MONTHS = 840", "FULL_AGE_MONTHS = 804")]),
    ("rate: divorce 5 percent", rate("divorce", "0.04", "0.05")),
    ("rate: 10 percent look for a partner", rate("pairing", "0.08", "0.10")),
    ("rate: births 12 percent", rate("birth", "0.10", "0.12")),
    ("rate: 60 percent boys", rate("boys", "0.5", "0.6")),
    ("rate: awards 2 percent", rate("award", "0.015", "0.02")),
    ("rate: the disabled die four times as often", rate("disabled_die_times", "3.0", "4.0")),
    # A step taken out.
    ("out: the start", step("", "initialize=None")),
    ("out: deaths", NOBODY_DIES),
    ("out: ageing", NO_ONE_AGES),
    ("out: marriage", NO_WEDDINGS),
    ("out: births", NO_BIRTHS),
    ("out: the newborn's packet", [(S, "        partial(append_newborn_packet, sex_ratio=ratio),", "        lambda frame, births, context, marital, rng: materialize_maternal_births(frame, births, context, rng),"), (S, "    apply_earnings,\n)", "    apply_earnings,\n    materialize_maternal_births,\n)")]),
    ("out: awards", NO_AWARDS),
    ("out: pay", NO_PAY),
    ("out: claims", NO_CLAIMS),
    ("out: the gate's account, only the bare loop", BARE),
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
    name, edits = job
    with tempfile.TemporaryDirectory() as folder:
        planted(Path(folder), edits)
        done = subprocess.run([sys.executable, "-m", "pytest", "tests/test_joined_run_loop.py", "-q", "-p", "no:cacheprovider", "--tb=no", "-rfE", "-k", NEW],
                              cwd=folder, capture_output=True, text=True, env=os.environ | {"COLUMNS": "260"})
    failed = re.findall(r"^(FAILED|ERROR) \S+?::(.+?)(?: - (.*))?$", done.stdout, re.M)
    return name, failed, (done.stdout.strip().splitlines() or [done.stderr[-300:]])[-1]


def main():
    if sys.argv[1:2] in (["dry"], ["show"]):
        for number, (name, edits) in enumerate(MUTANTS):
            with tempfile.TemporaryDirectory() as folder:
                planted(Path(folder), edits)
                if sys.argv[1] == "show":
                    shutil.copytree(Path(folder) / "scripts/joined_run_invented", Path(sys.argv[2]) / f"m{number:02d}/joined_run_invented")
        print(len(MUTANTS), "edits find their places")
        return
    clock, unseen = time.time(), []
    with ThreadPoolExecutor(4) as pool:
        for name, failed, last in pool.map(tested, MUTANTS):
            print("SEEN  " if failed else "UNSEEN", name, "|", last)
            for kind, test, why in failed[:3]:
                print("       ", kind, test, "-", (why or "")[:70])
            if not failed:
                unseen.append(name)
            sys.stdout.flush()
    print("no test noticed:", len(unseen), "of", len(MUTANTS), unseen, "in", round(time.time() - clock), "seconds")


main()
