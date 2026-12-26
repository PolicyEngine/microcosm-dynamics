"""Plant one fault at a time and name the test that sees it."""
import re
import subprocess
import sys
from pathlib import Path

S = "src/populace_dynamics/"
B, P, D, G = S + "benefit_rules.py", S + "projected_deaths_check.py", S + "disabled_worker_deaths_check.py", "tests/test_old_benefit_rules.py"
T = {B: "tests/test_benefit_rules.py", P: "tests/test_projected_deaths_check.py", D: "tests/test_disabled_worker_deaths_check.py", G: G}
FAULTS = [
    ("credits counted before the end at 70", B, "    months = min(claim, _AGE_70) - max(fra, insured_from)", "    months = min(claim - max(fra, insured_from), _AGE_70 - fra)"),
    ("half rounded to the nearer dime", B, "half = floor_dime(half)", "half = floor_dime(half + Fraction(1, 20))"),
    ("half stays, the rest is rounded", B, "    half = floor_dime(half)\n    if own_first:\n        return max(Fraction(0), (half - own)", "    if own_first:\n        return max(Fraction(0), (floor_dime(half) - own)"),
    ("currently asks for fully", B, "    answer = insured(person_id, _whole(month, \"month\"), test)", "    test = InsuredTest.FULLY if test is InsuredTest.CURRENTLY else test\n    answer = insured(person_id, _whole(month, \"month\"), test)"),
    ("unknown reads as no", B, "    if not isinstance(answer, InsuredAnswer):", "    if answer is InsuredAnswer.UNKNOWN:\n        return InsuredAnswer.NO\n    if not isinstance(answer, InsuredAnswer):"),
    ("order may be left out", B, "    own_benefit_first: bool,\n", "    own_benefit_first: bool = True,\n"),
    ("insured month may be left out", B, "    fully_insured_from: int,\n    birth_year: int,\n    params: SSAParameters,\n) -> Fraction:\n    \"\"\"What", "    fully_insured_from: int = 744,\n    birth_year: int,\n    params: SSAParameters,\n) -> Fraction:\n    \"\"\"What"),
    ("weights go by the row's label", P, 'out["weight"] = _checked_amounts(table, "weight")', '_checked_amounts(table, "weight")\n    out["weight"] = table["weight"]'),
    ("deaths go by the row's label", P, 'out["death"] = death.astype(bool)', 'out["death"] = table["death"]'),
    ("sex before age in the named row", P, '("age", "sex", "year") if', '("sex", "age", "year") if'),
    ("year before sex in the named row", P, '("age", "sex", "year") if', '("age", "year", "sex") if'),
    ("almost a name passes", P, "text = str.__str__(value)", "text = str.__str__(value).strip().lower()"),
    ("only the next year after a death", P, 'after = cells["year"] > cells["person_id"].map(died)', 'after = cells["year"] == cells["person_id"].map(died) + 1'),
    ("a death ends the age's rows, not the person's", P, 'after = cells["year"] > cells["person_id"].map(died)', 'after = cells["death"] & (cells["year"] > cells["person_id"].map(died))'),
    ("logs: only the first checked", P, "parts.append(_checked_people(part))", "parts.append(part if parts else _checked_people(part))"),
    ("longer rows pass", D, "    if len(row) != number:", "    if len(row) < number:"),
    ("shorter rows pass", D, "    if len(row) != number:", "    if len(row) > number:"),
    ("width of the women's rows only", D, "            _need_cells(row, _TABLE_19_CELLS, cell)", "            if sex == \"female\":\n                _need_cells(row, _TABLE_19_CELLS, cell)"),
    ("width of the last December only", D, "            _need_cells(row, _TABLE_19_CELLS, cell)", "            if december == 2023:\n                _need_cells(row, _TABLE_19_CELLS, cell)"),
    ("a bad age gets no place", D, "place = int(np.flatnonzero(~fine)[0])", "place = 0"),
    ("the 2000 footing isn't looked at", D, "footing_2000 = _name(footing_2000, FOOTINGS)", "footing_2000 = population_footing"),
    ("guard: only the helper's real name", G, "        if any(\"span\" in (word.arg or \"\") for word in call.keywords)", "        if any(word.arg == \"span\" for word in call.keywords)"),
    ("guard: handed on isn't seen", G, "        and isinstance(node.ctx, ast.Load)\n    ]", "        and isinstance(node.ctx, ast.Load)\n        and any(c.func is node for c in calls)\n    ]"),
    ("guard: another module's isn't seen", G, "        if alias.name == HELPER", "        if alias.name == HELPER and (node.module or \"\").endswith(\"household\")"),
    ("guard: listed files only", G, "(_household_names(tree, path) - {HELPER} or _without_a_span(tree))", "(_household_names(tree, path) - {HELPER})"),
]
only = sys.argv[1:]
for name, path, old, new in FAULTS:
    if only and name not in only:
        continue
    kept = Path(path).read_text()
    if kept.count(old) != 1:
        print("NOT PLANTED", name, kept.count(old))
        continue
    Path(path).write_text(kept.replace(old, new))
    run = subprocess.run([sys.executable, "-m", "pytest", "-q", "-x", "--no-header", "-p", "no:cacheprovider", "-k", "not test_no_new_user and not test_the_helper_has_an_argument", T[path]], capture_output=True, text=True)
    seen = re.findall(r"^(?:FAILED|ERROR) \S+?::(\w+)", run.stdout, re.M)
    print("caught  " if run.returncode == 1 and seen else f"SURVIVED {run.returncode}", name, "|", *seen[:1], flush=True)
    Path(path).write_text(kept)
