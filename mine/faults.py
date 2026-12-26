"""Plant a fault, run the whole test file, take it out."""
import subprocess, sys
from pathlib import Path
SRC = Path("src/populace_dynamics/open_population/origins.py")
FAULTS = {
 "before_missing_flag": ("            or (FIRST_CELLS[group][name] is None and kind in _FULL)\n", ""),
 "before_birth_2025": (" | (age < 0)}", "}"),
 "newborn_weights_unchecked": ('    weight = _weights(table)\n    years = set', '    weight = table["weight"].to_numpy(dtype=np.float64)\n    years = set'),
 "arrivals_births_without_draw": ("step_pairs=step_pairs, seed=seed, draw=draw\n    )\n    cells", "step_pairs=step_pairs, seed=seed\n    )\n    cells"),
 "provenance_shared": ("deepcopy(schedule.provenance)", "schedule.provenance"),
 "alignment_shared": ("deepcopy(schedule.alignment)", "schedule.alignment"),
 "sum_not_fsum": ("math.fsum(those)", "sum(those)"),
 "dead_father_not_counted_again": ("            late[place] = True\n            if second[place] is None:\n                second[place] = dead", "            if second[place] is None:\n                late[place] = True\n                second[place] = dead"),
 "dead_father_over_living": ("            if second[place] is None:\n                second[place] = dead", "            second[place] = dead"),
 "child_of_any_entry": ("entered.isna().to_numpy() | _known(entered == ENTRY_KIND_BIRTH)", "True"),
 "listed_by_place": ("persons = persons.iloc[[listed[person] for person in people]]", "persons = persons.iloc[sorted(listed[person] for person in people)]"),
 "entry_year_of_cohort_unasked": ('                    & (cohort["entry_year"] == year)\n', ""),
 "groups_in_given_order_core": ('for group in (*_OWN, *others)', 'for group in others'),
 "drawn_one_year": ("        if years > 1:\n", "        if years:\n"),
 "same_parent_twice": ("        parents = {\n            parent\n            for parent in named\n            if parent is not None and (child, parent) not in step\n        }", "        parents = [\n            parent\n            for parent in named\n            if parent is not None and (child, parent) not in step\n        ]"),
 "origin_flag_unasked": ("not away\n", "not away and False\n"),
}
for name in sys.argv[1:] or FAULTS:
    old, new = FAULTS[name]; whole = SRC.read_text()
    if whole.count(old) != 1: print(name, "NOT PLANTED:", whole.count(old)); continue
    try:
        SRC.write_text(whole.replace(old, new))
        run = subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "-p", "no:warnings", "--tb=line", "tests/open_population/test_origins.py"], capture_output=True, text=True)
    finally: SRC.write_text(whole)
    out = run.stdout.strip().splitlines(); failed = [l.split("::")[-1][:80] for l in out if l.startswith("FAILED")]
    print(f"{name}: {'CAUGHT ' + failed[0] if failed else 'GOT THROUGH ' + str(out[-1:])}", flush=True)
