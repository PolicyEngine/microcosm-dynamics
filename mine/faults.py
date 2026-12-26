import pathlib
import re
import subprocess
import sys

S = pathlib.Path("src/populace_dynamics/engine")
D, E = S / "di_entitlement.py", S / "entrant_domains.py"
FAULTS = [
    ("log reads all weights", D, 'ordered.loc[outside], "weight", "frame of the outside_log"\n        )', 'ordered, "weight", "frame of the outside_log"\n        )[outside]'),
    ("stock reads all weights", D, 'frame.loc[frame["person_id"].isin(people)]', "frame"),
    ("stock reads later weights too", D, "_weights(current, counted - previous_ids, ", "_weights(current, counted, "),
    ("later weight wins", D, "**_weights(previous, counted, weight_column),", "**_weights(previous, counted - current_ids, weight_column),"),
    ("shares read all weights", D, 'weight[entitled] = _row_weights(\n        frame.loc[entitled], weight_column, "DI prevalence frame"\n    )', 'weight = _row_weights(frame, weight_column, "DI prevalence frame")'),
    ("no nullable column", E, "gaps = boolean and bool(advanced[column].isna().any())", "gaps = False"),
    ("held-out column not cast", E, "if gaps or (boolean and entrants[column].isna().any()):", "if boolean and entrants[column].isna().any():"),
    ("0.0 and 1.0 beside a gap are numbers", E, ") or _are_cleared_flags(\n                        incumbents[column], advanced[column]\n                    )", ")"),
    ("any number is a flag", E, "and value in (0, 1)", ""),
    ("a flag needs no old flag", E, "and _holds_booleans(old)\n", ""),
    ("February is the earliest", D, "for month in range(1, 13)]\n        if birth_month", "for month in range(2, 13)]\n        if birth_month"),
    ("December only", D, "for month in range(1, 13)]\n        if birth_month", "for month in range(12, 13)]\n        if birth_month"),
    ("unknown day is the 2nd", D, "[days.fillna(1), days.fillna(2)]", "[days.fillna(2)]"),
    ("day not read", D, "birth_day=_birth_days(converted),", "birth_day=None,"),
    ("month not read", D, "birth_month=_birth_months(converted),", "birth_month=None,"),
    ("opening asks nothing", D, '_refuse_early_conversions(\n        out, conversion_year, fra_schedule, "opening conversion"\n    )', "pass"),
    ("step asks nothing", D, '_refuse_early_conversions(\n        ordered, conversion_year, fra_schedule, "conversion"\n    )', "pass"),
    ("a year early is fine", D, "to_numpy(dtype=np.int64) < earliest", "to_numpy(dtype=np.int64) < earliest - 1"),
    ("the earliest year is refused", D, "to_numpy(dtype=np.int64) < earliest", "to_numpy(dtype=np.int64) <= earliest"),
    ("unsigned ids pass", E, "and int(series.max()) >= 2**63", "and False"),
    ("2**63 passes", E, "and int(series.max()) >= 2**63", "and int(series.max()) > 2**63"),
    ("death log ids unread", D, '_check_person_ids(\n                    logged["person_id"], f"the death log of {year}"\n                )', "pass"),
    ("only entitled deaths read", D, 'logged["person_id"], f"the death log', 'logged.loc[logged["di_entitled"].astype(bool), "person_id"], f"the death log'),
    ("a recovered person converts", D, "convert = entitled & (fra_year == year)", 'convert = (entitled | ordered["di_recovery_year"].notna().to_numpy()) & (fra_year == year)'),
    ("everybody gets the default", D, "if (unset & ~synthetic).any():", "if False:"),
]
tests = ["tests/test_di_entitlement_domains.py", "tests/test_m6_engine_di_entitlement.py", "tests/test_entrant_domains.py"]
caught = 0
for name, path, a, b in FAULTS:
    text = path.read_text()
    if text.count(a) != 1:
        print("NOT PLANTED", name, text.count(a))
        continue
    path.write_text(text.replace(a, b))
    ok = subprocess.run([sys.executable, "-c", "import populace_dynamics.engine.di_entitlement"], capture_output=True).returncode == 0
    names = []
    for test in tests:
        if not names:
            done = subprocess.run([sys.executable, "-m", "pytest", "-q", "--tb=no", "-p", "no:cacheprovider", test], capture_output=True, text=True)
            names = sorted(set(re.findall(r"^FAILED \S+::(\w+)", done.stdout, re.M)))
    path.write_text(text)
    caught += bool(names) and ok
    print("CAUGHT" if names and ok else "SURVIVED", name, "|", len(names), ", ".join(names[:3]))
print(caught, "of", len(FAULTS), "caught")
