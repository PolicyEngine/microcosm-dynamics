"""Another piece adds a group to the roster: do these tests still pass? OLD puts tuple(ROSTER) back into the test file."""
import subprocess, sys
from pathlib import Path
test, table = Path("tests/joined/test_pay_start_2024.py"), Path("src/populace_dynamics/joined/yearly_table.py")
before = test.read_text(), table.read_text()
new = 'groups=(*STAGE_1, "pay_memory")'
assert before[0].count(new) == 2
if sys.argv[1] == "OLD": test.write_text(before[0].replace(new, "groups=tuple(ROSTER)"))
line = '    "pay": {"earnings": "float64"},'
assert before[1].count(line) == 1
table.write_text(before[1].replace(line, line + ' "later": {"later_column": "float64"},'))
try: print(sys.argv[1], subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:xdist", "-p", "no:warnings", "--tb=no", str(test)], capture_output=True, text=True).stdout.strip().splitlines()[-1])
finally: test.write_text(before[0]); table.write_text(before[1])
