"""Plant one fault at a time, run the tests that should see it, take it back."""
import re
import subprocess
import sys
from pathlib import Path

B = "src/populace_dynamics/benefit_rules.py"
P = "src/populace_dynamics/projected_deaths_check.py"
D = "src/populace_dynamics/disabled_worker_deaths_check.py"
G = "tests/test_old_benefit_rules.py"
TESTS = {
    B: "tests/test_benefit_rules.py",
    P: "tests/test_projected_deaths_check.py",
    D: "tests/test_disabled_worker_deaths_check.py",
    G: G,
}
ROOTED = ["test_no_new_user", "test_the_helper_has_an_argument"]
FAULTS = [
    ("disability asks for fully", B, [('answer = insured(person_id, _whole(month, "month"), test)', 'test = InsuredTest.FULLY if test is InsuredTest.DISABILITY else test\n    answer = insured(person_id, _whole(month, "month"), test)')]),
    ("one order for both", B, [("    if own_first:\n", "    if True:\n")]),
    ("own amount in place of own paid", B, [("half * (1 - cut) - paid)", "half * (1 - cut) - own)")]),
    ("half of the worker's doesn't end it", B, [("    if own >= half:\n", "    if own > 10 * half:\n")]),
    ("ends only above half", B, [("    if own >= half:\n", "    if own > half:\n")]),
    ("compares with the floored half", B, [("    if own >= half:\n", "    if own >= floor_dime(half):\n")]),
    ("no dime", B, [("    half = floor_dime(half)\n", "")]),
    ("credits before insured, claim", B, [("months = min(claim, _AGE_70) - max(fra, insured_from)", "months = min(claim, _AGE_70) - fra")]),
    ("credits before insured, death", B, [("months = min(death, _AGE_70) - max(fra, insured_from)", "months = min(death, _AGE_70) - fra")]),
    ("credits from the month after", B, [("months = min(claim, _AGE_70) - max(fra, insured_from)", "months = min(claim, _AGE_70) - max(fra, insured_from + 1)")]),
    ("claim before insured passes", B, [("    if claim < insured_from:\n", "    if claim < insured_from - 1:\n")]),
    ("death in the insured month refused", B, [("    if death < insured_from:\n", "    if death <= insured_from:\n")]),
    ("guard: any argument will do", G, [('any("span" in (word.arg or "") for word in call.keywords)', "len(call.args) + len(call.keywords) > 1")]),
    ("guard: own name for it missed", G, [("alias.asname or alias.name\n        for node in ast.walk(tree)\n        if isinstance(node, ast.ImportFrom)", "alias.name\n        for node in ast.walk(tree)\n        if isinstance(node, ast.ImportFrom)")]),
    ("slices checked together", P, [("parts.append(_checked_slice(frame))", "parts.append(frame)"), ("cells = pd.concat(parts, ignore_index=True)", "cells = _checked_slice(pd.concat(parts, ignore_index=True))")]),
    ("logs checked together", P, [("parts.append(_checked_people(part))", "parts.append(part)")]),
    ("two years in one key", P, [('"year": [year] * len(cells),', '"year": year,')]),
    ("any value looked up as a name", P, [("    if isinstance(value, str):\n        text = str.__str__(value)", "    if True:\n        text = value")]),
    ("a name stays as it came", P, [("text = str.__str__(value)", "text = value")]),
    ("rounded, then whole", P, [("return float(whole) if whole == value else np.nan", "return _number(value) if _number(value) % 1 == 0 else np.nan")]),
    ("wide floats rounded first", P, [("(given == np.floor(given))", "(out == np.floor(out))")]),
    ("only second rows looked at", P, [('["year", "person_id"], keep=False)', '["year", "person_id"])')]),
    ("ages in the order of text", P, [("return missing, 0.0 if missing else number, str(value)", 'return missing, 0.0, str(value)')]),
    ("only a second death refused", P, [('after = cells["year"] > cells["person_id"].map(died)', 'after = (cells["year"] > cells["person_id"].map(died)) & cells["death"]')]),
    ("the year of the death refused too", P, [('after = cells["year"] > cells', 'after = cells["year"] >= cells')]),
    ("the latest death counts", P, [('groupby("person_id")["year"].min()', 'groupby("person_id")["year"].max()')]),
    ("upper end rounded", P, [('upper = _whole_or_missing(cells, "band_upper")', 'upper = _numbers(cells, "band_upper")')]),
    ("Table 50 of any width", D, [('    _need_cells(row, _TABLE_50_CELLS, "Table 50")\n', "")]),
    ("Table 19 of any width", D, [("            _need_cells(row, _TABLE_19_CELLS, cell)\n", "")]),
    ("line below Table 50's heading ignored", D, [("or below != [[*_TABLE_50_BELOW]]", "")]),
    ("Table 19's heading ignored", D, [('!= _TABLE_19_HEADING:', "== ():")]),
    ("ages rounded first", D, [('"ages", _whole_number)', '"ages")')]),
    ("sex looked up as it is", D, [("    sex = _name(sex, SEXES)\n", "    sex = sex if sex in SEXES else None\n")]),
    ("footing stays as it came", D, [("        footing=footing,\n", "        footing=population_footing,\n")]),
]
only = sys.argv[1:]
for name, path, changes in FAULTS:
    if only and name not in only:
        continue
    kept = Path(path).read_text()
    text = kept
    for old, new in changes:
        if text.count(old) != 1:
            print("NOT PLANTED", name, text.count(old))
            break
        text = text.replace(old, new)
    else:
        Path(path).write_text(text)
        skip = [f"--deselect={G}::{t}" for t in ()]
        run = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-x", "--no-header", "-p", "no:cacheprovider",
             "-k", " and ".join(f"not {t}" for t in ROOTED), TESTS[path]],
            capture_output=True, text=True,
        )
        seen = re.findall(r"^(?:FAILED|ERROR) \S+?::(\w+)", run.stdout, re.M)
        print(("caught  " if run.returncode == 1 and seen else f"SURVIVED {run.returncode} "), name, "|", *seen[:1])
        Path(path).write_text(kept)
