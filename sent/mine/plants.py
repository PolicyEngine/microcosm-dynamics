"""The faults that got through, now with the small tests beside them."""

import re
import subprocess
import sys
from pathlib import Path

CODE = Path("src/populace_dynamics/from_2024/in_payment.py")
FAULTS = [
    ("18 only on the birthday itself", 'table["age"].ge(CHILD_UNTIL)', 'table["age"].eq(CHILD_UNTIL)'),
    ("a disability amount at home doesn't count as paid", "paid = table[[RETIREMENT, DISABILITY]].gt(0).any(axis=1)", "paid = table[RETIREMENT].gt(0)"),
    ("the partner's record rises after the question", '    table[[*AMOUNTS, "full_benefit", "partner_full_benefit"]] *= up\n', '    table[[*AMOUNTS, "full_benefit"]] *= up\n', '    _new_widows(work, ended, new_widow)\n    nothing', '    _new_widows(work, ended, new_widow)\n    table["partner_full_benefit"] *= up\n    nothing'),
    ("the worker's end comes before the child's", "    _carers(work)\n    ended = _partners(work, year)\n", "    ended = _partners(work, year)\n    _carers(work)\n"),
    ("an answer that starts nothing makes an adult", 'kept = asked["age"].ge(WIDOW_FROM) & ended.gt(0)\n    kept &= least.gt(answers["amount"])', 'kept = asked["age"].ge(WIDOW_FROM)\n    kept &= least.ge(answers["amount"])'),
    ("an adult child who recovers alone at home goes on", "stops = child & recovery_at_home & ~paid_at_home", "stops = child & recovery_at_home & ~paid_at_home & ~recovers"),
]
clean = CODE.read_text()
for name, *pairs in FAULTS:
    text = clean
    for old, new in zip(pairs[::2], pairs[1::2], strict=True):
        assert text.count(old) == 1, name
        text = text.replace(old, new)
    CODE.write_text(text)
    for tests in ("tests/from_2024/test_in_payment.py", "mine/test_holes.py"):
        done = subprocess.run([sys.executable, "-m", "pytest", tests, "-q", "-p", "no:cacheprovider", "--tb=no", "-rfE"], capture_output=True, text=True)
        print(f"{name}: {tests.split('/')[-1]}:", re.findall(r"^(?:FAILED|ERROR) \S*::test_(\S+)", done.stdout, re.M), done.stdout.splitlines()[-1])
CODE.write_text(clean)
