"""Plant one fault at a time and name the tests that fail."""

import re
import subprocess
import sys

S = "src/populace_dynamics/"
P, B, T = (
    S + name
    for name in (
        "priced_household.py",
        "beneficiary_type.py",
        "benefit_totals.py",
    )
)
FAULTS = [
    ("0 nothing", P, "class PricedHousehold:", "class PricedHousehold:"),
    ("1 no order", P, 'held["records"] = _in_order(held["records"])', "pass"),
    (
        "1b by role",
        P,
        "key=lambda row: row.beneficiary_id",
        "key=lambda row: row.role.value",
    ),
    ("1c records unsorted", P, "dict(sorted(ordered.items()))", "ordered"),
    (
        "2 types printed",
        T,
        'f"unknown types in a published row: {unknown}"',
        'f"unknown types in a published row: {self.types}"',
    ),
    (
        "2b equal is enough",
        T,
        "not _is_one_of(t, BENEFIT_TYPES)",
        "t not in BENEFIT_TYPES",
    ),
    (
        "3 swapped labels",
        T,
        '"Widowed mothers and fathers": frozenset({MOTHER_OR_FATHER}),\n'
        '        "Widow(er)s": frozenset({WIDOW_OR_WIDOWER})',
        '"Widowed mothers and fathers": frozenset({WIDOW_OR_WIDOWER}),\n'
        '        "Widow(er)s": frozenset({MOTHER_OR_FATHER})',
    ),
    (
        "3b swapped workers",
        T,
        '"Retired workers": frozenset({RETIRED_WORKER}),\n'
        '        "Disabled workers": frozenset({DISABLED_WORKER})',
        '"Retired workers": frozenset({DISABLED_WORKER}),\n'
        '        "Disabled workers": frozenset({RETIRED_WORKER})',
    ),
    (
        "5 mark follows the amount",
        B,
        "values = [getattr(person, item.name) for person in people]",
        "values = [bool(p.own_amount) if item.name == 'own_record_here' "
        "else getattr(p, item.name) for p in people]",
    ),
    (
        "5b mark follows a kind",
        B,
        "        own_record_here=here,\n    )\n\n\ndef household_types",
        "        own_record_here=kind is not None,\n    )\n\n\n"
        "def household_types",
    ),
    (
        "5c refused lose the mark",
        B,
        "        auxiliary_amount=None,\n        own_record_here=here,",
        "        auxiliary_amount=None,\n        own_record_here=False,",
    ),
    (
        "6 mothers are widows",
        T,
        "{g.FamilyKind.SURVIVOR: MOTHER_OR_FATHER}",
        "{g.FamilyKind.SURVIVOR: WIDOW_OR_WIDOWER}",
    ),
    (
        "7 label printed",
        T,
        'f"{name} of a published row"',
        'f"{name} of {self.label}"',
    ),
    (
        "8 shared label printed",
        T,
        'more than one row: {shared}"',
        'more than one row: {labels}"',
    ),
    (
        "9 number's cause kept",
        T,
        "    except (ValueError, OverflowError):\n"
        '        raise InvalidInputError(f"{label} must be finite") from None',
        "    except (ValueError, OverflowError):\n"
        '        raise InvalidInputError(f"{label} must be finite")',
    ),
    (
        "10 another year passes",
        T,
        "others = sum(line.year != table.year for line in lines)",
        "others = sum(line.year < table.year for line in lines)",
    ),
    (
        "11 wrong place",
        T,
        "place = table.rows.index(row) + 1",
        "place = table.rows.index(row)",
    ),
    (
        "12 year printed",
        T,
        'priced for December of the year: {others}"',
        'priced for December of {year}: {others}"',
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
        + ["no:cacheprovider", "--continue-on-collection-errors", *TESTS],
        capture_output=True,
        text=True,
    )
    open(path, "w").write(clean)
    failed = re.findall(r"^(?:FAILED|ERROR) \S*?::(\S+)", done.stdout, re.M)
    ran = done.stdout.strip().splitlines()[-1]
    print(name, "->", ran, "|", ", ".join(failed[:6]) or "SURVIVED")
