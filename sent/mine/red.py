"""The new tests on the program as it was before the change."""
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

NEW = "window_is_named or months_before or before_the_window or each_marriage or dead_worker or what_a_disabled or two_former or disabled_person_is_named or readme"
with tempfile.TemporaryDirectory() as folder:
    copy = Path(folder)
    shutil.copytree("tests", copy / "tests")
    shutil.copytree("mine/old", copy / "scripts")
    for page in ("README.md", "facts.md", "by_hand.csv"):
        shutil.copy(Path("mine/pages") / page, copy / "scripts/joined_run_invented" / page)
    found = subprocess.run(
        [sys.executable, "-m", "pytest", "tests/test_joined_run_invented.py", "-q", "--tb=short", "-rfE", "-p", "no:cacheprovider", "-k", NEW],
        cwd=copy, capture_output=True, text=True,
    ).stdout
for line in found.splitlines():
    if re.match(r"^(FAILED|ERROR|\d+ (failed|passed))", line) or "passed" in line:
        print(line[:260])
