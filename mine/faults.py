"""Plants a fault in place, runs the piece's quick tests, names what caught it, takes it out."""
import re, subprocess, sys
from pathlib import Path
LIVE = Path("src/populace_dynamics/open_population/coming_of_age.py")
TESTS = "tests/open_population/test_coming_of_age.py"
CLEAN = LIVE.read_text()
F = [
 ("a missing entry kind counts as the start", "    if unknown:\n        # The steps", "    if False:\n        # The steps"),
 ("sexes counted together", "    facts = list(\n", "    sex = ['female'] * len(sex)\n    facts = list(\n"),
 ("an age too high passes", "plain_int(said) != number or", "plain_int(said) < number or"),
 ("rules read by their place, not their name", "    return {process: rules[process] for process in PROCESSES}", "    return dict(zip(PROCESSES, rules.values(), strict=True))"),
 ("a missing birth year is skipped", '''        except JoinedRunError:
            bad += 1
    if bad:
        raise JoinedRunError(
            "NOT_A_YEAR"''', '''        except JoinedRunError:
            years.append(1986)
            bad += not pd.isna(cell)
    if bad:
        raise JoinedRunError(
            "NOT_A_YEAR"'''),
 ("weight of a start person asked", 'table["weight"].array[came], "weight"', 'table["weight"].array, "weight"'),
 ("a second door waits a year", "        cells[column] = let_in\n", "        if process != 'disability' and cells.get('admitted_disability') is not None:\n            let_in = let_in & ~(cells['admitted_disability'] & (age == law.age if law is not CLOSED else False))\n        cells[column] = let_in\n"),
]
def run():
    done = subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", "-rfE", TESTS, "-k", "not four_closed"], capture_output=True, text=True)
    names = [re.sub(r"\[.*", "", l.split("::")[1].split(" ")[0]) for l in done.stdout.splitlines() if l.startswith(("FAILED", "ERROR")) and "::" in l]
    return done.returncode, names, done.stdout.strip().splitlines()[-1]
print("clean:", run()[2])
for name, old, new in F:
    if CLEAN.count(old) != 1:
        print(name, "NOT PLANTED", CLEAN.count(old)); continue
    LIVE.write_text(CLEAN.replace(old, new))
    try: code, names, last = run()
    finally: LIVE.write_text(CLEAN)
    print(f"{name}: {'CAUGHT' if code == 1 and names else 'SURVIVED'} by {sorted(set(names))} ({last})")
print("clean again:", LIVE.read_text() == CLEAN)
