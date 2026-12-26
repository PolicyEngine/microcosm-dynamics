"""Plant one fault at a time and name the tests that fail."""

import re
import subprocess
import sys

S = "src/populace_dynamics/"
P = S + "priced_household.py"
B = S + "beneficiary_type.py"
T = S + "benefit_totals.py"
FAULTS = [
    ("0 nothing", P, "class PricedHousehold:", "class PricedHousehold:"),
    (
        "1 backwards",
        P,
        "key=lambda row: row.beneficiary_id,",
        "key=lambda row: row.beneficiary_id, reverse=True,",
    ),
    (
        "2 count of kinds",
        T,
        "unknown = sum(not _is_one_of(t, BENEFIT_TYPES) for t in self.types)",
        "unknown = int(any(not _is_one_of(t, BENEFIT_TYPES) "
        "for t in self.types))",
    ),
    (
        "3 rows, not labels",
        T,
        "shared = sum(count > 1 for count in labels.values())",
        "shared = len(rows) - len(labels)",
    ),
    (
        "4 dead workers' children left out",
        T,
        "                CHILD_OF_DISABLED_WORKER,\n"
        "                CHILD_OF_DECEASED_WORKER,\n",
        "                CHILD_OF_DISABLED_WORKER,\n",
    ),
    (
        "5a household refusal loses the mark",
        B,
        "_refused(p, reason, p in own_record)",
        "_refused(p, reason, False)",
    ),
    (
        "5b late disability loses the mark",
        B,
        "_refused(person, _LATE, here)",
        "_refused(person, _LATE, False)",
    ),
    (
        "5c role without type loses the mark",
        B,
        "return _refused(person, _NO_TYPE, here)",
        "return _refused(person, _NO_TYPE, False)",
    ),
    (
        "5d role without type gains the mark",
        B,
        "return _refused(person, _NO_TYPE, here)",
        "return _refused(person, _NO_TYPE, True)",
    ),
    (
        "6 years, not lines",
        T,
        "others = sum(line.year != table.year for line in lines)",
        "others = len({line.year for line in lines} - {table.year})",
    ),
    (
        "7 refused take the first weight",
        T,
        "                family.weights[person],\n"
        "                refusal.reason.value,",
        "                next(iter(family.weights.values())),\n"
        "                refusal.reason.value,",
    ),
    (
        "8 NumPy numbers pass",
        T,
        "if type(value) not in (int, Fraction, Decimal, float):",
        "if not isinstance(value, (int, Fraction, Decimal, float)):",
    ),
    (
        "9 two percent",
        T,
        "> dollars / 100",
        "> dollars / 50",
    ),
    (
        "10 birth year printed",
        T,
        "                unknown += 1\n            else:",
        "                raise InvalidInputError(\n"
        '                    f"no full retirement age for {birth_year}"\n'
        "                ) from None\n            else:",
    ),
    (
        "11 family counted in the other month",
        T,
        "sum(f.priced.payment_month != december for f in families)",
        "sum(f.priced.payment_month.year != year for f in families)",
    ),
    (
        "12 records keep the given order",
        P,
        "    if all(type(key) is str for key in ordered):\n"
        "        return dict(sorted(ordered.items()))\n",
        "",
    ),
    (
        "13 a yes for every own benefit",
        B,
        "own_record_here=here,\n    )\n\n\ndef household_types",
        "own_record_here=bool(own),\n    )\n\n\ndef household_types",
    ),
]
TESTS = [
    "tests/test_beneficiary_type.py",
    "tests/test_priced_household.py",
    "tests/test_benefit_totals.py",
]
for name, path, old, new in FAULTS:
    clean = open(path).read()
    if clean.count(old) != 1:
        print("NOT PLANTED", name, clean.count(old))
        continue
    open(path, "w").write(clean.replace(old, new))
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "--tb=no", "-p"]
        + ["no:cacheprovider", *TESTS],
        capture_output=True,
        text=True,
    )
    open(path, "w").write(clean)
    failed = re.findall(r"^(?:FAILED|ERROR) \S*?::(\S+)", done.stdout, re.M)
    ran = done.stdout.strip().splitlines()[-1]
    print(name, "->", ran, "|", ", ".join(failed[:5]) or "SURVIVED")
