"""Plant one fault at a time and name the test that sees it."""
import re
import subprocess
import sys
from pathlib import Path

S = "src/populace_dynamics/"
B, P, D, G = S + "benefit_rules.py", S + "projected_deaths_check.py", S + "disabled_worker_deaths_check.py", "tests/test_old_benefit_rules.py"
T = {B: "tests/test_benefit_rules.py", P: "tests/test_projected_deaths_check.py", D: "tests/test_disabled_worker_deaths_check.py", G: G}
FAULTS = [
    ("guard: another module's isn't seen", G, "        if alias.name == HELPER", "        if alias.name == HELPER and (node.module or \"\").endswith(\"household\")"),
    ("disability asks for fully", B, "    answer = insured(person_id, _whole(month, \"month\"), test)", "    test = InsuredTest.FULLY if test is InsuredTest.DISABILITY else test\n    answer = insured(person_id, _whole(month, \"month\"), test)"),
    ("half exactly still pays", B, "    if own >= half:", "    if own > half:"),
    ("half of the rounded half ends it", B, "    if own >= half:\n        return Fraction(0)\n    half = floor_dime(half)", "    half = floor_dime(half)\n    if own >= half:\n        return Fraction(0)"),
    ("own amount without credits comes off", B, "half * (1 - cut) - paid)", "half * (1 - cut) - paid + credits)"),
    ("order turned round", B, "    if own_first:\n", "    if not own_first:\n"),
    ("claim in the insured month refused", B, "    if claim < insured_from:", "    if claim <= insured_from:"),
    ("death in the insured month refused", B, "    if death < insured_from:", "    if death <= insured_from:"),
    ("death: credits from FRA", B, "    months = min(death, _AGE_70) - max(fra, insured_from)", "    months = min(death, _AGE_70) - fra"),
    ("claim: credits from FRA", B, "    months = min(claim, _AGE_70) - max(fra, insured_from)", "    months = min(claim, _AGE_70) - fra"),
    ("death: credits from the insured month alone", B, "    months = min(death, _AGE_70) - max(fra, insured_from)", "    months = min(death, _AGE_70) - (insured_from if insured_from > 744 else fra)"),
    ("slices checked together", P, "            parts.append(_checked_slice(frame))\n    if not parts:\n        raise DeathCheckRefused(\"nothing_given\", \"slices\", \"no person\")\n    cells = pd.concat(parts, ignore_index=True)", "            parts.append(frame[list(_SLICE_COLUMNS)])\n    if not parts:\n        raise DeathCheckRefused(\"nothing_given\", \"slices\", \"no person\")\n    cells = _checked_slice(pd.concat(parts, ignore_index=True))"),
    ("only second rows looked at", P, "keep=False).to_numpy()", "keep=\"first\").to_numpy()"),
    ("float before whole", P, "    whole = int(value)\n    return float(whole) if whole == value else np.nan", "    value = _number(value)\n    whole = int(value)\n    return float(whole) if whole == value else np.nan"),
    ("wide floats rounded first", P, "(given == np.floor(given))", "(out == np.floor(out))"),
    ("name comes back as it came", P, "            return text\n", "            return value\n"),
    ("a number's text is a name", P, "    if isinstance(value, str):\n        text = str.__str__(value)", "    if value is not None:\n        text = str(value).strip(\"[]'\")"),
    ("last death counts", P, "[\"year\"].min()", "[\"year\"].max()"),
    ("a row in the year of death refused", P, "after = cells[\"year\"] > ", "after = cells[\"year\"] >= "),
    ("one key's year spread over rows", P, "\"year\": [year] * len(cells),", "\"year\": year,"),
    ("ends of a cell rounded", P, "upper = _whole_or_missing(cells, \"band_upper\")", "upper = _numbers(cells, \"band_upper\")"),
    ("text rank for the named row", P, "0.0 if missing else number, str(value)", "0.0, str(value)"),
    ("row of deaths of any width", D, "    _need_cells(row, _TABLE_50_CELLS, \"Table 50\")\n", ""),
    ("rows of Table 19 of any width", D, "            _need_cells(row, _TABLE_19_CELLS, cell)\n", ""),
    ("only 'Workers' looked at below", D, "below != [[*_TABLE_50_BELOW]]", "not below or below[0][0] != \"Workers\""),
    ("heading of Table 50 not looked at", D, "tuple(header) != _TABLE_50_HEADING or ", ""),
    ("heading of Table 19 not looked at", D, "!= _TABLE_19_HEADING:", "== ():"),
    ("ages rounded first", D, "\"ages\", _whole_number)", "\"ages\", lambda v: np.floor(_number(v)))"),
    ("sex looked up as it came", D, "    sex = _name(sex, SEXES)\n", "    sex = sex if sex in SEXES else None\n"),
    ("population name as it came", D, "population_name=str.__str__(population_name)", "population_name=population_name"),
    ("a first footing that isn't text", D, "population_footing = _name(population_footing, FOOTINGS)", "population_footing = population_footing if population_footing in FOOTINGS else None"),
    ("guard: any two arguments will do", G, "        if any(\"span\" in (word.arg or \"\") for word in call.keywords)", "        if len(call.args) + len(call.keywords) > 1"),
    ("guard: one good call covers all", G, "    return any(id(node) not in named for node in used)", "    return bool(used) and not any(id(node) in named for node in used)"),
    ("guard: attributes aren't seen", G, "getattr(call.func, \"attr\", getattr(call.func, \"id\", \"\")) == HELPER", "getattr(call.func, \"id\", \"\") == HELPER"),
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
