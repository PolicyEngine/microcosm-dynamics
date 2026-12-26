"""Plant one fault at a time and name the tests that fail."""
import re, subprocess, sys
from pathlib import Path

S = "src/populace_dynamics/engine/"
DI, ED = S + "di_entitlement.py", S + "entrant_domains.py"
T = "tests/test_di_entitlement_domains.py"
FAULTS = [
 ("residents draw a number each only if needed", DI, "        out[np.argsort(newcomer, kind=\"stable\")] = rng.random(len(person_ids))", "        order = np.argsort(newcomer, kind=\"stable\")\n        order = order[needed[order]]\n        out[order] = rng.random(len(order))"),
 ("any boolean makes a boolean column", ED, "return all(isinstance(value, (bool, np.bool_)) for value in values)", "return any(isinstance(value, (bool, np.bool_)) for value in values)"),
 ("newcomers draw among themselves by reverse number", DI, "np.argsort(newcomer, kind=\"stable\")", "np.lexsort((np.where(newcomer, -np.arange(len(newcomer)), np.arange(len(newcomer))), newcomer))"),
 ("an added column copies the first resident", ED, "pd.Series(False, index=entrants.index, dtype=dtype)", "pd.Series(True, index=entrants.index, dtype=dtype)"),
 ("the days are read as months", DI, "    return frame[\"birth_day\"] if \"birth_day\" in frame else None", "    return frame[\"birth_month\"] if \"birth_day\" in frame else None"),
 ("mortality keeps the order of numbers", DI, "        _newcomers(ordered),\n        np.ones(len(ordered), dtype=bool),", "        np.zeros(len(ordered), dtype=bool),\n        np.ones(len(ordered), dtype=bool),"),
 ("the entitlement is asked of residents' columns only", DI, "inside = ~outside_process(frame.loc[guessed], \"disability\")", "inside = ~outside_process(frame.loc[guessed], \"claiming\")"),
]
for name, path, *pairs in FAULTS:
    text = Path(path).read_text()
    bad = text
    planted = True
    for old, new in zip(pairs[::2], pairs[1::2]):
        if old == new:
            continue
        planted &= bad.count(old) == 1
        bad = bad.replace(old, new)
    if not planted:
        print("NOT PLANTED", name); continue
    Path(path).write_text(bad)
    try:
        done = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", T], capture_output=True, text=True, timeout=100)
        failed = sorted(set(re.findall(r"^FAILED \S+?::(\w+)", done.stdout, re.M)))
        print(name, "->", ", ".join(failed[:2]) or "SURVIVES " + done.stdout.strip().splitlines()[-1], f"({len(failed)})", flush=True)
    except subprocess.TimeoutExpired:
        print(name, "-> TIMEOUT", flush=True)
    finally:
        Path(path).write_text(text)
