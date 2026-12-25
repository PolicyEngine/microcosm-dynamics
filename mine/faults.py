"""Plants one fault at a time and names the tests that fail."""
import pathlib
import re
import subprocess
import sys

BASE = pathlib.Path("src/populace_dynamics/baselines/base.py")
COMMON = pathlib.Path("src/populace_dynamics/baselines/common2026.py")
FAULTS = [
    ("the old module", BASE, None, pathlib.Path("mine/old_base.txt").read_text()),
    ("the mask forgotten in the model", BASE, "array = _plain(by_sex[sex])", "array = np.array(by_sex[sex], dtype=np.float64)"),
    ("the mask forgotten when padding", BASE, "    values = _plain(q)\n    if values.ndim", "    values = np.asarray(q, dtype=np.float64)\n    if values.ndim"),
    ("broken ages cut to whole ones", BASE, "(np.isfinite(given) & (given == np.floor(given))).all()", "np.isfinite(given).all()"),
    ("the smaller of a falling pair replaced", BASE, "* following) / (2.0", "* np.maximum(following, here)) / (2.0"),
    ("the divisor of the exact age", BASE, "/ (2.0 - here)", "/ 2.0"),
    ("the default choices always", COMMON, "load_di_entitlement_rates(spec or DIEntitlementSpec())", "load_di_entitlement_rates(DIEntitlementSpec())"),
]
for name, path, old, new in FAULTS:
    kept = path.read_text()
    if old is None:
        path.write_text(new)
    else:
        assert kept.count(old) == 1, (name, kept.count(old))
        path.write_text(kept.replace(old, new))
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", "--tb=no", "-p", "no:cacheprovider", "tests/baselines/test_age_footing.py"], capture_output=True, text=True)
    path.write_text(kept)
    failed = sorted(set(re.findall(r"^FAILED \S+::(\w+)", done.stdout, re.M)))
    errors = done.stdout.count("ERROR")
    print(f"FAULT {name}: exit {done.returncode}, {len(failed)} tests, {errors} errors:", ", ".join(failed)[:300])
