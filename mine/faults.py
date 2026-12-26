"""Plant one fault at a time and name the tests that fail."""

import pathlib
import re
import subprocess
import sys

P = "src/populace_dynamics/open_population/"
T = "tests/open_population/"
FAM, GATE, AGES = "immigrant_families", "immigration_gate_cells", "entry_ages"
FAULTS = [
    ("1 text weights pass", FAM, "if not (is_integer_dtype(dtype) or is_float_dtype(dtype)):", "if False:"),
    ("1b whole weights refused", FAM, "if not (is_integer_dtype(dtype) or is_float_dtype(dtype)):", "if not is_float_dtype(dtype):"),
    ("1c infinite weight passes the first check", FAM, "if not ((values > 0) & (values < math.inf)).all():", "if False:"),
    ("2 two factors pass", FAM, "if not np.array_equal(*weights):", "if False:"),
    ("2b two factors nearly equal pass", FAM, "if not np.array_equal(*weights):", "if not np.allclose(*weights):"),
    ("3 earlier entrants escape the draw", AGES, "entry < year - completed", "entry < year"),
    ("4 fractions as IDs pass", FAM, 'if not is_integer_dtype(frame["person_id"].dtype):', "if False:"),
    ("4b one ID twice passes", FAM, 'if frame["person_id"].duplicated().any():', "if False:"),
    ("4c one ID in two cohorts passes", FAM, "if not entrants.isdisjoint(ids.tolist()):", "if False:"),
    ("5 partners emptied", FAM, "        frames[year] = frame\n", '        frame["partner_person_id"] = pd.NA\n        frames[year] = frame\n'),
    ("5b one partner's number lost", FAM, "        frames[year] = frame\n", '        frame.loc[frame["partner_person_id"].lt(frame["person_id"]).fillna(False), "partner_person_id"] = pd.NA\n        frames[year] = frame\n'),
    ("5c IDs in the cohort's order", FAM, "ids[positions] = frame", "ids[:] = frame"),
    ("6 infants at 0", FAM, "entry_age=-1", "entry_age=0"),
    ("7 any real limit passes", GATE, "if type(error) not in (float, int):", "if not isinstance(error, Real):"),
    ("7b the limit as a binary fraction", GATE, "_decimal(rule.maximum_relative_error)", "Fraction(rule.maximum_relative_error)"),
    ("7c a limit of 0 or infinity passes", GATE, "if not 0 < error <= sys.float_info.max or float(error) != error:", "if not 0 <= error:"),
    ("8 replicates only under the first seed", GATE, "if any(total <= 0 for total in totals):", "if any(total <= 0 for total in (totals if replicates else totals[:1])):"),
    ("8b a total of 0 passes", GATE, "if any(total <= 0 for total in totals):", "if any(total < 0 for total in totals):"),
    ("9 a lost spread stays eligible", GATE, '        return "spread_lost_in_rounding"\n', "        pass\n"),
    ("9b one lost repeat is enough", GATE, "if all(_rounded(value) == _rounded(run) for value in design):", "if any(_rounded(value) == _rounded(run) for value in design):"),
    ("9c a cancelled spread has the other name", GATE, "if all(value == run for value in design):", "if False:"),
    ("10 donors' further draws repeat the first", GATE, "_pooled(again, rule, main)", "_pooled(first, rule, main)"),
    ("10b the later year's draws repeat the first", GATE, "zip(plan.seeds[1:], others, strict=True)", "zip(plan.seeds[1:], [first] * len(others), strict=True)"),
    ("11 age 0 counts as unborn", GATE, "born = age[file.rows] >= 0", "born = age[file.rows] > 0"),
    ("12 weights of other rows", GATE, "file.columns[born]", "file.columns[: int(born.sum())]"),
    ("13 equal years not divided", GATE, "whole = len(picked)", "whole = 1"),
    ("14 thin cells judged by the first year", GATE, "if any(people < rule.minimum_people for _, _, people, _, _ in rows):", "if rows[0][2] < rule.minimum_people:"),
]
caught = 0
for name, module, old, new in FAULTS:
    path = pathlib.Path(P + module + ".py")
    before = path.read_text()
    if before.count(old) != 1:
        print(f"{name}: NOT PLANTED, {before.count(old)} places")
        continue
    path.write_text(before.replace(old, new))
    tests = [T + "test_entry_ages.py", T + f"test_{FAM}.py"] if module == AGES else [T + f"test_{module}.py"]
    out = subprocess.run(
        [sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", "-rfE", *tests],
        capture_output=True, text=True,
    ).stdout
    path.write_text(before)
    failed = re.findall(r"^(?:FAILED|ERROR) \S*?::(\w+)", out, re.M)
    names = list(dict.fromkeys(failed))
    caught += bool(names)
    print(f"{name}: {len(failed)} fail: {', '.join(names[:3]) or 'SURVIVED ' + out[-80:]}")
print(f"{caught} of {len(FAULTS)} caught")
