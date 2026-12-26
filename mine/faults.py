"""Plant one fault at a time and name the tests that fail."""
import os, re, subprocess, sys
from pathlib import Path

S = "src/populace_dynamics/"
RP, A7, GB = S + "group_breakdowns/respondents.py", S + "estimates/cola_age_profile.py", S + "estimates/group_breakdown.py"
G = "tests/group_breakdowns/test_respondents.py"
FAULTS = [
 ("reasons count all unclassified people", GB, "inside[rows] = population[rows]", "inside[rows] = True"),
 ("reasons count rows", GB, "out[reason] = count_codes(respondent, inside)", "out[reason] = count_codes(None, inside)"),
 ("a reason with nobody is listed", GB, "            if inside.any():\n", "            if True:\n"),
 ("reasons without a source are filtered too", GB, "                out[reason] = len(rows)\n", "                out[reason] = int(population[rows].sum())\n"),
 ("no beneficiaries before the change", GB, "context.population | context.masks[0] | context.masks[1]", "context.population | context.masks[1]"),
 ("no beneficiaries with the change", GB, "context.population | context.masks[0] | context.masks[1]", "context.population | context.masks[0]"),
 ("no people with a decrease", GB, "context.population | context.masks[0] | context.masks[1]", "context.masks[0] | context.masks[1]"),
 ("each id in its own encoding", RP, "bare = [_bare(each, encoding) for each in ids]", "bare = [_bare(each, _encoding([each])) for each in ids]"),
 ("only the first id sets the encoding", RP, "encoding = _encoding(ids)", "encoding = _encoding(ids[:1])"),
 ("always Latin-1", RP, 'return "utf-8"', 'return "latin-1"'),
 ("increases count rows", GB, '"n_increase": n_increase,', '"n_increase": int(np.count_nonzero(members["n_increase"])),'),
 ("decreases count rows", GB, '"n_decrease": n_decrease,', '"n_decrease": int(np.count_nonzero(members["n_decrease"])),'),
 ("poor people count rows", GB, "name: count_codes(respondent, members)\n", "name: count_codes(None, members)\n"),
 ("a split by person ignores copies", GB, "linked_units(units, _static_respondents(normalized)), seeds", "(units if floor_split_unit == PERSON else linked_units(units, _static_respondents(normalized))), seeds"),
 ("a split by person takes families", GB, "        units = normalized[floor_split_unit].to_numpy()\n", "        units = normalized[FAMILY_UNIT].to_numpy()\n"),
 ("a projection's split by person takes families", GB, "        if config.floor_split_unit == a7.FAMILY_UNIT\n", "        if True\n"),
 ("the profile's split ignores copies", A7, "{unit: linked_units(unit_values.tolist(), rows.respondent)}", "{unit: linked_units(unit_values.tolist(), None)}"),
 ("the note promises families in each split", GB, '"a split, and a split by family, the default, also keeps their families "\n    "together"', '"a split, together with their families"'),
 ("a last digit moves with a source, in rates of poverty", GB, '"weighted_n": _fsum(weights[mask]),', '"weighted_n": _fsum(weights[mask]) * (1.0 if respondent is None else 1 + 2**-51),'),
 ("a last digit moves with a source, in a projection", GB, "_fsum(context.rows.weight[current]),", "_fsum(context.rows.weight[current]) * (1.0 if context.rows.respondent is None else 1 + 2**-51),"),
 ("a last digit moves with a source, in the profile", A7, "    weight_base = _fsum(w[s_base])\n", "    weight_base = _fsum(w[s_base]) * (1.0 if rows.respondent is None else 1 + 2**-51)\n"),
]
caught = 0
for name, path, old, new in FAULTS:
    text = Path(path).read_text()
    if text.count(old) != 1:
        print("NOT PLANTED", name, text.count(old)); continue
    Path(path).write_text(text.replace(old, new))
    try:
        done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", G], capture_output=True, text=True, timeout=120)
        failed = sorted(set(re.findall(r"^FAILED \S+?::(\w+)", done.stdout, re.M)))
        caught += bool(failed)
        print(name, "->", ", ".join(failed[:3]) or "SURVIVES " + done.stdout.strip().splitlines()[-1], f"({len(failed)})")
    except subprocess.TimeoutExpired:
        print(name, "-> TIMEOUT")
    finally:
        Path(path).write_text(text)
print("caught", caught, "of", len(FAULTS))
