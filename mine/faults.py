import re
import subprocess
import sys

BASE = "src/populace_dynamics/baselines/base.py"
FAULTS = [
    ("only-none-is-unknown", "not _is_number(rate) or not np.isfinite(rate)",
     "rate is None"),
    ("infinite-passes", " or not np.isfinite(rate):", ":"),
    ("true-counts", "not _is_number(rate) or not np.isfinite(rate)",
     "rate is None or rate != rate or rate in ('0.03', np.inf)"),
    ("numpy-not-read", "law._percent(float(rate))", "law._percent(rate)"),
    ("nan-is-zero", "    if not _is_number(rate) or",
     "    rate = 0.0 if rate != rate else rate\n"
     "    if not _is_number(rate) or"),
    ("1995-not-compared", "first = law._BASE_YEAR + 1",
     "first = law._BASE_YEAR + 2"),
    ("2026-not-compared", "if first <= year <= law.LAST_PUBLISHED_YEAR",
     "if first <= year < law.LAST_PUBLISHED_YEAR"),
    ("starts-from-first-listed", "base = bases[max(bases)]",
     "base = bases[min(bases)]"),
    ("whole-number-type", "bases[year] = float(base)", "bases[year] = base"),
    ("increase-of-this-year", "increases[year - 1]", "increases[year]"),
    ("empty-list-passes", "    if not bases:\n",
     "    bases = bases or {2026: 184_500.0}\n    if not bases:\n"),
    ("callers-list-changes",
     "    return dataclasses.replace(replaced, wage_base=bases)",
     "    params.wage_base.update(bases)\n"
     "    return dataclasses.replace(replaced, wage_base=bases)"),
    ("refusal-type-lost", '    if gap:\n        raise law.ParameterPathRefusal'
     '(\n            "baseline_too_short",\n',
     "    if gap:\n        raise ValueError(\n"),
    ("caller-gets-new-year", "    wages, rates = dict(awi), dict(increases)\n",
     "    wages, rates = dict(awi), dict(increases)\n"
     "    increases.by_determination_year.setdefault(2026, 0.0)\n"),
    ("projected-from-2028", "range(last_published + 1, last + 1)",
     "range(last_published + 2, last + 1)"),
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


print("clean:", tests()[1])
for name, old, new in FAULTS:
    text = open(BASE).read()
    if text.count(old) != 1:
        print(name, "NOT PLANTED", text.count(old))
        continue
    open(BASE, "w").write(text.replace(old, new))
    failed, last = tests()
    open(BASE, "w").write(text)
    print(name, "CAUGHT" if failed else "SURVIVES", len(failed), failed[:2])
print("clean again:", tests()[1])
