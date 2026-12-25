"""Plant one fault at a time in the module and list the tests that fail."""

import re
import subprocess
import sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/track_b/ret_years.py")
TESTS = "tests/test_track_b_ret_years.py"
FAULTS = {
    "a death without an entry in endings is refused": (
        "if person.death_month is not None or person.beneficiary_id in endings:",
        "if person.beneficiary_id in endings:",
    ),
    "an empty list is no word": (
        "or person.beneficiary_id in endings:",
        "or endings.get(person.beneficiary_id):",
    ),
    "a spouse's end counts at any age": (
        "and january + month - 1 < by_age",
        "and True",
    ),
    "the month of the 62nd birthday counts as 62": (
        "        by_age += birth.day != 2\n",
        "",
    ),
    "a birth on the 2nd is 62 only from the next month": (
        "by_age += birth.day != 2",
        "by_age += 1",
    ),
    "a benefit that follows doesn't matter": (
        "or month + 1 in person.entitled_months",
        "or person.benefit_types[month] is person.benefit_types[month - 1]\n"
        "                and month + 1 in person.entitled_months",
    ),
    "December's end is refused": (
        "for month in range(1, 12):",
        "for month in range(1, 13):",
    ),
    "November's end is missed": (
        "for month in range(1, 12):",
        "for month in range(1, 11):",
    ),
    "a second record doesn't excuse a lower rate": (
        "if not (person.two_record_entitlement or person.deemed_entitled)",
        "if not person.deemed_entitled",
    ),
    "a deemed entitlement doesn't excuse a lower rate": (
        "if not (person.two_record_entitlement or person.deemed_entitled)",
        "if not person.two_record_entitlement",
    ),
    "one named month is enough for all": (
        "            person.entitled_months - record.family_maximum_binding_months\n",
        "            ()\n"
        "            if record.family_maximum_binding_months\n"
        "            else person.entitled_months\n",
    ),
    "a disabled adult child is left out": (
        "{BenefitType.CHILD, BenefitType.CDB, BenefitType.MOTHER_FATHER}",
        "{BenefitType.CHILD, BenefitType.MOTHER_FATHER}",
    ),
    "a mother is left out": (
        "{BenefitType.CHILD, BenefitType.CDB, BenefitType.MOTHER_FATHER}",
        "{BenefitType.CHILD, BenefitType.CDB}",
    ),
    "the rates are compared first": (
        "        if _ending_not_stated(record, people, family_year.endings):\n",
        "        _check_rates(\n"
        "            record, reductions, table, _entitled(record), ssa_parameters\n"
        "        )\n"
        "        if _ending_not_stated(record, people, family_year.endings):\n",
    ),
    "the maximum comes before the ending": (
        "        if _ending_not_stated(record, people, family_year.endings):\n",
        "        if _maximum_not_stated(record):\n"
        "            return refuse(_MAXIMUM_NOT_STATED)\n"
        "        if _ending_not_stated(record, people, family_year.endings):\n",
    ),
}


def run():
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", TESTS],
        capture_output=True,
        text=True,
    )
    lines = done.stdout.splitlines()
    failed = [
        re.sub(r" - .*", "", line.split("::", 1)[1])
        for line in lines
        if line.startswith(("FAILED", "ERROR")) and "::" in line
    ]
    return failed, lines[-1] if lines else done.stderr[-300:]


good = MODULE.read_text()
failed, last = run()
print("no fault:", last, failed)
for name, (old, new) in FAULTS.items():
    if good.count(old) != 1:
        print("NOT PLANTED", name, good.count(old))
        continue
    MODULE.write_text(good.replace(old, new))
    failed, last = run()
    print(f"{'caught' if failed else 'MISSED'}: {name}: {last}")
    for one in failed[:6]:
        print("    ", one)
MODULE.write_text(good)
