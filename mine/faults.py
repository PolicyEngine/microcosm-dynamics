"""Put one old piece back at a time and count the tests that notice."""

import re
import subprocess
import sys
from pathlib import Path

SCRIPT = Path("scripts/count_test_tiers.py")
POLICY = Path("tests/test_tier_policy.py")
FAULTS = [
    ("options ignored", SCRIPT, "parser.parse_args()", "parser.parse_known_args()[0]", 3),
    ("short options", SCRIPT, "        allow_abbrev=False,\n", "", 1),
    ("pytest at the top", SCRIPT, "if TYPE_CHECKING:\n    import pytest", "import pytest", 7),
    ("no stop for fit", SCRIPT, "if not args.totals and fit_installed():", "if False:", 1),
    ("totals stop too", SCRIPT, "if not args.totals and fit_installed():", "if fit_installed():", 1),
    ("totals write", SCRIPT, "    if not args.totals:\n        MANIFEST", "    if True:\n        MANIFEST", 2),
    ("None for missing", POLICY, ', "missing")', ")", 2),
    ("old message", POLICY, "Run it and this test where", "Run it where", 1),
    ("no empty-tier check", POLICY, '    assert found == set(tier_names), f"Tiers without tests: {empty}"\n', "", 1),
    ("pytest before the stop", SCRIPT, "    if not args.totals and fit_installed():", "    import pytest\n\n    if not args.totals and fit_installed():", 1),
    ("no package at all", SCRIPT, "except ModuleNotFoundError:", "except ZeroDivisionError:", 1),
]
bad = 0
for name, path, old, new, expected in FAULTS:
    text = path.read_text()
    assert old in text, name
    path.write_text(text.replace(old, new))
    run = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/test_count_test_tiers.py", "-q", "--tb=no", "-p", "no:cacheprovider"],
        capture_output=True, text=True,
    )
    path.write_text(text)
    found = re.search(r"(\d+) failed", run.stdout)
    failed = int(found[1]) if found else 0
    print(f"{name}: {failed} failed, expected {expected}", *re.findall(r"^FAILED (\S+)", run.stdout, re.M), sep="\n    ")
    bad |= failed != expected
sys.exit(bad)
