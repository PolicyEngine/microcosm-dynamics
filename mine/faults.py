"""Plant one fault at a time in the file itself, and name the tests that fail."""
import re, subprocess, sys
from pathlib import Path
M, S = "src/populace_dynamics/joined/pay_start_2024.py", "scripts/fit_pay_law_2024.py"
F = [
 (M, "_means: order", 'rows = rows.sort_values(["person", "year"])', "rows = rows.copy()", "shuffled"),
 (M, "reference_group: last weight", "weight[year.sort_values().index]", "weight", "shuffled_rows"),
 (M, "reference_group: a year twice", '            | pd.DataFrame({"person": people, "year": year}).duplicated()\n', "", "reference_group_has"),
 (M, "law_state: unknown origin", '            | (labor.notna() & (past_pay["labor_origin"] == "unknown")),\n', "            ,\n", "wrong_start"),
 (M, "with_memory: others", "    if gone:\n", "    if False:\n", "law_for_other"),
 (M, "check_memory: outside", "& ~missing.all(axis=1).to_numpy()", "& ~missing.any(axis=1).to_numpy()", "memory_that"),
]

bad = 0
for n, (path, name, old, new, words) in enumerate(F):
    file = Path(path); before = file.read_text()
    assert before.count(old) == 1, (n, name, before.count(old))
    file.write_text(before.replace(old, new))
    try:
        out = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:xdist", "-p", "no:warnings", "--tb=no", "-rf", "tests/joined/test_pay_start_2024.py", "-k", words], capture_output=True, text=True).stdout
    finally:
        file.write_text(before)
    failed = re.findall(r"^FAILED [^:]*::(.*?)(?: - .*)?$", out, re.M)
    bad += not failed
    print(n, name, "|", f"CAUGHT ({len(failed)}) by {failed[0]}" if failed else "SURVIVED " + out.strip().splitlines()[-1], flush=True)
print("survivors:", bad)
