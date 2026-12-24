"""Faults that the old tests let through: the old tests pass, the new ones fail."""
import re
import subprocess
import sys
from pathlib import Path

CODE = Path("src/populace_dynamics/from_2024/widowing.py")
OLD, NEW = "mine/old_tests.py", "tests/from_2024/test_widowing.py"
STREAM = '"marital_core"'
ALONE = 'state["marital_status"].eq("married") & ~linked'
RESULT = "return MaritalStepResult(sim_years=state"
CASES = [
    ("control: no change", CODE.name, CODE.name),
    ("the stream of the deaths step", STREAM, '"mortality"'),
    ("the stream of the births step", STREAM, '"fertility"'),
    ("the stream of the claims step", STREAM, '"claiming"'),
    ("only the separated draw", ALONE, 'state["no_link_reason"].eq("separated")'),
    ("no draw where the link is missing", ALONE, ALONE + ' & state["no_link_reason"].ne("link_missing")'),
    ("no draw where the spouse is absent", ALONE, ALONE + ' & state["no_link_reason"].ne("spouse_absent")'),
    ("rows by number", RESULT, RESULT + '.sort_values("person_id")'),
]


def failed(tests):
    done = subprocess.run(
        [sys.executable, "-m", "pytest", tests, "-q", "-p", "no:cacheprovider", "--tb=line"],
        capture_output=True, text=True)
    names = re.findall(r"^(?:FAILED|ERROR) \S+::(\S+)", done.stdout, re.M)
    return done.returncode, done.stdout.strip().splitlines()[-1], sorted({n.split("[")[0] for n in names})


bad, text = 0, CODE.read_text()
for name, old, new in CASES:
    control = name.startswith("control")
    if not control:
        assert text.count(old) == 1, name
    CODE.write_text(text if control else text.replace(old, new))
    try:
        before, after = failed(OLD), failed(NEW)
    finally:
        CODE.write_text(text)
    ok = before[0] == 0 and after[0] == (0 if control else 1)
    bad += not ok
    print("as wanted" if ok else "NOT AS WANTED", "|", name, "| old:", before[1], "| new:", after[1], "|", ", ".join(after[2]), flush=True)
print(bad, "not as wanted")
sys.exit(bool(bad))
