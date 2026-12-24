"""Plant one fault at a time in the new module and see which tests fail."""
import re, subprocess, sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/open_population/birth_gate_cells.py")
TESTS = "tests/open_population/test_birth_gate_cells.py"
WOMEN = "women = _by_age(ages[female], weights[female], younger)"
RETURN = '    return total, tally.loc[name, "woman_years"]'
# (name, the brief's test or None, text, text with the fault)
FAULTS = [
    ("only births move to a - 1", "test_two_years_by_hand", WOMEN, WOMEN.replace("younger)", "0)")),
    ("persons counted, not weights", "test_share_of_boys_is_weighted",
     "births += [math.fsum(born[boys]), math.fsum(born[~boys])]",
     "births += [float(boys.sum()), float((~boys).sum())]"),
    ("women of 50 join the last group", "test_only_births_move_at_the_ends", RETURN,
     '    more = tally.loc[FROM_50, "woman_years"] if name == AGE_GROUPS[-1] else 0\n'
     '    return total, tally.loc[name, "woman_years"] + more'),
    ("a group without a birth is dropped", "test_zero_rate_stays",
     '"value": np.asarray(values, dtype=np.float64),\n            }\n        ),',
     '"value": np.asarray(values, dtype=np.float64),\n            }\n        ).loc[lambda rows: rows["value"] != 0],'),
    ("a sex ratio read as a share", "test_sex_ratio_becomes_a_share",
     "amount = amount / (1000 + amount)", "amount = amount / 1000"),
    # More of the builder's own.
    ("the two ages swapped", None, "younger * math.fsum(weights[before == row])\n        + (1 - younger) * math.fsum(weights[after == row])",
     "younger * math.fsum(weights[after == row])\n        + (1 - younger) * math.fsum(weights[before == row])"),
    ("the last group ends at 50", None, "40, 45, 50)", "40, 45, 51)"),
    ("a missing flag counts as true", None, "flagged = flags.isin([True])", "flagged = (flags.isin([True]) | flags.isna())"),
    ("women out of domain leave the rates", None, WOMEN,
     "women = _by_age(ages[female & ~(flagged if flagged is not None else ~female)], weights[female & ~(flagged if flagged is not None else ~female)], younger)"),
    ("no flag reads 0", None, "out = [math.nan] * len(_AGE_ROWS)", "out = [0.0] * len(_AGE_ROWS)"),
    ("large floats pass as links", None, " or (isinstance(link, float) and abs(link) >= 2**53)", ""),
    ("the mother's weight isn't compared", None, "if weights[mother] != event.weight:", "if False:"),
    ("a man can be the mother", None, "if mother is None or not female[mother]:", "if mother is None:"),
    ("the start year passes", None, "if not result.start_year < year <=", "if not result.start_year <= year <="),
    ("the slice before is read", None, "result.projection.slices[year - result.start_year]", "result.projection.slices[year - result.start_year - 1]"),
    ("the ends share one setting", None, "name == AGE_GROUPS[-1] and rule.from_50 is", "name == AGE_GROUPS[-1] and rule.under_15 is"),
    ("the unit of the rates is ignored", None, "scale = RATE_UNITS[cells.units[name]] if group else 1", "scale = 1"),
    ("a used sex ratio passes", None, "if boys and eligible and year in used:", "if False:"),
    ("an undefined eligible rate is missing", None, "elif eligible:", "elif False:"),
    ("a kind other than gate passes", None, 'if kind != "gate":', "if False:"),
    ("an unknown sex passes", None, "if not (female | male).all():", "if False:"),
    ("an eligible rate of 0 passes", None, "if reference == 0 and eligible:", "if False:"),
    ("births of other years count", None, "born[event.year].append(event)", "[born[y].append(event) for y in born]"),
    ("arrivals are no woman-years", None, WOMEN,
     'women = _by_age(ages[female & ~frame.get("entry_kind", frame["sex"]).isin(["immigrant_cohort"]).to_numpy(dtype=bool)], weights[female & ~frame.get("entry_kind", frame["sex"]).isin(["immigrant_cohort"]).to_numpy(dtype=bool)], younger)'),
    ("the detail shows births after they moved", None, "births += [math.fsum(born[boys])", "births[1] += births[0]; births += [math.fsum(born[boys])"),
    ("a share of boys without births is 0", None, "if base > 0:", "if base > 0 or not group:\n            base = base or 1.0"),
    ("women are all persons", None, 'female = frame["sex"].isin(["female"])', 'female = frame["sex"].isin(["female", "male"])'),
]


def run(*args):
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", "-rfE", *args], capture_output=True, text=True)
    failed = sorted(set(re.findall(r"^(?:FAILED|ERROR) \S+?::(\w+)", done.stdout, re.M)))
    return done.returncode, failed, done.stdout.strip().splitlines()[-1:]


text = MODULE.read_text()
code, failed, last = run(TESTS)
print("without a fault:", code, failed, last)
bad = code != 0
for name, test, old, new in FAULTS:
    if text.count(old) != 1:
        print("NOT PLANTED", text.count(old), name); bad = True; continue
    MODULE.write_text(text.replace(old, new))
    try:
        if test:
            code, failed, last = run(TESTS, "-k", test)
            caught = code == 1 and failed == [test]
        else:
            code, failed, last = run(TESTS, "-k", "not test_births_and and not test_order_and")
            caught = code == 1 and bool(failed)
    finally:
        MODULE.write_text(text)
    bad |= not caught
    print("caught" if caught else "NOT CAUGHT", "|", name, "|", ", ".join(failed), "|", *last)
code, failed, last = run(TESTS)
print("after the faults:", code, failed, last)
sys.exit(bad or code != 0)
