"""Put each planted fault into the module, run its test, take it out."""

import re
import subprocess
import sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/benefit_totals.py")
FAULTS = [
    (
        "the second benefit decides the type",
        "            second = claim.role_type\n",
        "            first, second = claim.role_type, None\n",
        "test_lines",
    ),
    (
        "a refused family is dropped",
        "        people.extend(\n            _refused_person(\n",
        "        [].extend(\n            _refused_person(\n",
        "test_everybody_counts",
    ),
    (
        "the second amount is left out",
        "(line.own_dollars + line.second_dollars for line in counted)",
        "(line.own_dollars for line in counted)",
        "test_published_rows",
    ),
    (
        "an unstated rule counts as stated",
        "        and table.two_benefits[line.beneficiary_type] is None\n",
        "        and False\n",
        "test_unstated_rule",
    ),
    (
        "averages are averaged unweighted",
        "return sum((p.weight * getattr(p, name) for p in group), Fraction(0))",
        "return (\n            sum((p.weight for p in group), Fraction(0))\n"
        "            * sum((getattr(p, name) for p in group), Fraction(0))\n"
        "            / len(group)\n        )",
        "test_table_20",
    ),
]
NAMED = [name for *_, name in FAULTS]


def failed(*names):
    chosen = [f"tests/test_benefit_totals.py::{name}" for name in names]
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
        + ["--tb=line", "-rf", *chosen],
        capture_output=True,
        text=True,
    )
    print("   ", done.stdout.strip().splitlines()[-1])
    return set(re.findall(r"FAILED \S+::(\w+)", done.stdout)), done.stdout


sound = MODULE.read_text()
clean, text = failed(*NAMED)
if clean:
    print(text[-3000:])
    sys.exit("the named tests fail without a fault")
bad = 0
for what, right, wrong, name in FAULTS:
    if sound.count(right) != 1:
        print("NOT PLANTED:", what, sound.count(right))
        bad += 1
        continue
    MODULE.write_text(sound.replace(right, wrong))
    try:
        found, _ = failed(*NAMED)
    finally:
        MODULE.write_text(sound)
    caught = name in found
    bad += not caught
    print("caught" if caught else "MISSED", "|", what, "|", name, "|", found)
MORE = [
    ("born in time", "* (year - birth_year) >= limit", "* (year - birth_year) > limit"),
    ("left out, yet counted", "in_table = (PAID,) if left_out else", "in_table = (PAID, PARTLY_WITHHELD) if left_out else"),
    ("not known is nowhere", "        or line.beneficiary_type == NOT_KNOWN\n", ""),
    ("share without the partly withheld", "everybody = paid + partly + refused", "everybody = paid + refused"),
    ("the reserve is forgotten", "cut += row.deduction + row.reserved_work_deduction", "cut += row.deduction"),
    ("the deduction is forgotten", "cut += row.deduction + row.reserved_work_deduction", "cut += row.reserved_work_deduction"),
    ("the dead can be twice", "    return {record.worker_id for record in records.values()} | {", "    return {"),
    ("a second type that isn't due", "if own_due and second_due:", "if own_due and claim.role_type is not None:"),
    ("own type when only the other is due", "elif not own_due and claim.role_type is not None:", "elif False:"),
    ("more withheld than due", "if withheld > own_due:", "if False:"),
    ("the flag looks at the unpaid", "                for line in counted\n            ),", "                for line in two\n            ),"),
    ("ten percent", "dollars / 100", "dollars / 10"),
    ("everybody is entitled", "        and g.RecordCondition.WORKER_NOT_ENTITLED not in state.conditions\n", ""),
    ("nothing paid is partly withheld", "if own_paid + second_paid == 0:", "if own_paid + second_paid == 0 and not cut:"),
    ("the first of several types", "if len(self.role_types) > 1:", "if False:"),
    ("another PIA", " or answer.pia != state.pia", ""),
    ("another role", "if rows[person].role is not member.role:", "if False:"),
    ("other people", "if set(rows) != {m.beneficiary_id for m in record.beneficiaries}:", "if False:"),
    ("own birth years", "for year in (member.birth_year, own and own.birth_year):", "for year in (member.birth_year,):"),
    ("no age limit in refused families", "        _check_disability_ages(family.records, claims, year, params)\n        refusal = family.outcome.unsupported\n", "        refusal = family.outcome.unsupported\n        if refusal is None:\n            _check_disability_ages(family.records, claims, year, params)\n"),
    ("the wrong order of reasons", "    if table.partly_withheld is None and partly:\n        reason = PARTLY_WITHHELD_NOT_STATED\n    elif unstated:\n        reason = TWO_BENEFITS_NOT_STATED\n", "    if unstated:\n        reason = TWO_BENEFITS_NOT_STATED\n    elif table.partly_withheld is None and partly:\n        reason = PARTLY_WITHHELD_NOT_STATED\n"),
    ("units of people", "people *= table.number_unit", "people *= 1"),
    ("a missing entry is 0", "    if missing:\n", "    if False:\n"),
    ("the outcome's month", "if benefits.payment_month != g.YearMonth(year, 12):", "if benefits.payment_month.year != year:"),
    ("the outcome's year", "if benefits.payment_month != g.YearMonth(year, 12):", "if benefits.payment_month.month != 12:"),
]
survivors = 0
for what, right, wrong in MORE:
    if sound.count(right) != 1:
        print("NOT PLANTED:", what, sound.count(right))
        survivors += 1
        continue
    MODULE.write_text(sound.replace(right, wrong))
    try:
        done = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
            + ["--tb=no", "-rf", "tests/test_benefit_totals.py"],
            capture_output=True,
            text=True,
        )
    finally:
        MODULE.write_text(sound)
    names = sorted(set(re.findall(r"FAILED \S+::(\w+)", done.stdout)))
    errors = done.stdout.count("ERROR")
    survivors += not names
    print("extra", "caught" if names else "SURVIVED", "|", what, "|", names[:4], errors)
print("extra faults that survived:", survivors)
assert MODULE.read_text() == sound
sys.exit(bad)
