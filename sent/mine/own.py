"""The new tests on the files before the change, and on three planted faults."""
import os, re, shutil, subprocess, sys, tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TOP, HERE = Path(os.environ.get("TOP", ".")).resolve(), Path(__file__).resolve().parent
PLAN = "        plan = known(end.claim_age)\n"
TURNED = PLAN + "        if known(end.di_conversion_year):\n            plan = int(end.di_conversion_year - end.birth_year)\n"
JOBS = [
    ("control", {}, [], set()),
    ("the README before", {"README.md"}, [], {"test_the_readme_names_every_stand_in_and_every_rate", "test_the_readme_says_what_would_surprise_a_reader"}),
    ("opening.py before", {"opening.py"}, [], {"test_the_opening_names_whom_it_leaves_without_a_past"}),
    ("the change at 70 dates the claim in the book", {}, [("history.py", PLAN, TURNED)], {"test_the_change_at_70_stays_out_of_the_book"}),
    ("other code for the awards of the drawn", {}, [("steps.py", "    apply_di_entitlement,\n    prepare_opening_di_state,\n)\n", "    apply_di_entitlement as theirs,\n    prepare_opening_di_state,\n)\n"), ("steps.py", "LAST = 2034\n", "LAST = 2034\n\n\ndef apply_di_entitlement(*given, **more):\n    return theirs(*given, **more)\n\n\n")], {"test_the_steps_are_the_models_functions"}),
    ("half of the README's births", {}, [("steps.py", "            else rates.other_birth\n", "            else rates.other_birth / 2\n")], {"test_the_steps_are_the_models_functions"}),
]
WHICH = "readme or leaves_without or change_at_70 or models_functions or follows_from or luck or another_december"


def planted(folder, before, edits):
    (folder / "tests").mkdir(parents=True)
    shutil.copytree(TOP / "scripts/joined_run_invented", folder / "scripts/joined_run_invented", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(TOP / "tests/test_joined_run_loop.py", folder / "tests")
    for name in before:
        shutil.copy(HERE / "before" / name, folder / "scripts/joined_run_invented" / name)
    for name, old, new in edits:
        file = folder / "scripts/joined_run_invented" / name
        text = file.read_text()
        assert text.count(old) == 1, (text.count(old), name, old)
        file.write_text(text.replace(old, new))
        compile(file.read_text(), name, "exec")


def tested(job):
    name, before, edits, want = job
    with tempfile.TemporaryDirectory() as folder:
        planted(Path(folder), before, edits)
        done = subprocess.run([sys.executable, "-m", "pytest", "tests/test_joined_run_loop.py", "-q", "-p", "no:cacheprovider", "--tb=no", "-rfE", "-k", WHICH],
                              cwd=folder, capture_output=True, text=True, env=os.environ | {"COLUMNS": "230"})
    failed = {m[0]: m[1] for m in re.findall(r"^(?:FAILED|ERROR) \S+?::(\w+)\S*(?: - (.*))?$", done.stdout, re.M)}
    return name, want, failed, done.stdout.strip().splitlines()[-1]


if sys.argv[1:] == ["dry"]:
    for _, before, edits, _ in JOBS:
        with tempfile.TemporaryDirectory() as folder:
            planted(Path(folder), before, edits)
    print(len(JOBS), "edits find their places")
    sys.exit()
bad = 0
with ThreadPoolExecutor(4) as pool:
    for name, want, failed, last in pool.map(tested, JOBS):
        ok = want <= failed.keys() if want else not failed and "passed" in last
        bad += not ok
        print("OK  " if ok else "MISS", name, "|", last)
        for test, why in failed.items():
            print("       ", test, "-", why[:110])
print("not as they should be:", bad, "of", len(JOBS))
