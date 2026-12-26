import re
import subprocess
import sys

BASE = "src/populace_dynamics/baselines/base.py"
LAW = "src/populace_dynamics/benefit_parameter_path.py"
FAULTS = [
    ("listed-year-required", BASE, "listed.get(year, base) != base",
     "listed[year] != base"),
    ("increases-not-copied", BASE, "dict(awi), dict(increases)",
     "dict(awi), increases"),
    ("wages-not-copied", BASE, "dict(awi), dict(increases)",
     "awi, dict(increases)"),
    ("gap-not-refused", BASE, "    if gap:\n", "    if False:\n"),
    ("gap-only-to-2026", BASE, "set(range(first, last))",
     "set(range(first, min(last, 2027)))"),
    ("gap-only-from-1993", BASE, "set(range(first, last))",
     "set(range(max(first, 1993), last))"),
    ("gap-names-one-year", BASE, "leaves out {gap}", "leaves out {gap[:1]}"),
    ("missing-increase-is-zero", BASE, "increases[year - 1]",
     "increases.get(year - 1, 0.0)"),
    ("wage-of-last-year", BASE, "wages[year - 2]", "wages[year - 1]"),
    ("last-year-left-out", BASE, "range(last_published + 1, last + 1)",
     "range(last_published + 1, last)"),
    ("later-entries-stay", BASE, "if year <= last_published\n",
     "if year <= 9999\n"),
    ("listed-not-checked", BASE,
     "    _check_listed_bases(params, wages, rates)\n", ""),
    ("no-floor", LAW, "max(prior, _nearest(product, _BASE_STEP))",
     "_nearest(product, _BASE_STEP)"),
    ("zero-increase-ignored", LAW, "if increase_percent == 0:",
     "if increase_percent == -1:"),
]


def tests():
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "standin", "-p",
         "no:cacheprovider", "--tb=no", "-rfE",
         "tests/baselines/test_projected_bases.py"],
        capture_output=True, text=True)
    names = re.findall(r"^(?:FAILED|ERROR) \S+?(?:::(\S+))?(?: |$)",
                       done.stdout, re.M)
    return names, done.stdout.strip().splitlines()[-1]


for name, file, old, new in FAULTS:
    text = open(file).read()
    if text.count(old) != 1:
        print(name, "NOT PLANTED", text.count(old))
        continue
    open(file, "w").write(text.replace(old, new))
    failed, last = tests()
    open(file, "w").write(text)
    print(name, "CAUGHT" if failed else "SURVIVES", len(failed), failed[:3])
print("clean again:", tests()[1])
