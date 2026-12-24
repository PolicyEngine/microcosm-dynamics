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
done = subprocess.run(
    [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
    + ["--tb=short", "tests/test_benefit_totals.py"],
    capture_output=True,
    text=True,
)
print("without a fault:", done.stdout.strip().splitlines()[-1])
if done.returncode:
    print(done.stdout[-3000:])
    sys.exit("a test fails without a fault, so no fault can be judged")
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
MORE += [
    ("refused people have two benefits", "        if line.status != REFUSED\n        and line.second_type is not None\n", "        if line.second_type is not None\n"),
    ("no bracket is a KeyError", "            except KeyError as error:\n", "            except IndexError as error:\n"),
    ("one December only", "_once(seen.setdefault(person.year, set()), [person.person_id])", "_once(seen.setdefault(0, set()), [person.person_id])"),
    ("the flag forgets the money", "            spouse_or_survivor=bool(row.types & _SPOUSE_OR_SURVIVOR)\n            or any(", "            spouse_or_survivor=bool(row.types & _SPOUSE_OR_SURVIVOR)\n            and any("),
    ("withheld money is paid", "own_paid, second_paid, cut = own_due - withheld, Fraction(0), withheld", "own_paid, second_paid, cut = own_due, Fraction(0), withheld"),
    ("only refusals give 0", "    elif not people and refused:\n", "    elif False:\n"),
    ("a worker's own benefit is unchecked", "        if answer.worker_benefit != due:\n", "        if False:\n"),
    ("a beneficiary's own benefit is unchecked", "            if rows[person].own_benefit != due:\n", "            if False:\n"),
    ("another kind", "if answer.kind is not state.kind or answer.pia != state.pia:", "if answer.pia != state.pia:"),
    ("units of money", "dollars *= table.money_unit", "dollars *= 1"),
    ("entries for others pass", "    if others:\n        raise InvalidInputError(\n            f\"own_withheld names", "    if False:\n        raise InvalidInputError(\n            f\"own_withheld names"),
    ("a refused family with entries passes", "        if family.own_withheld:\n", "        if False:\n"),
    ("a refusal of other records passes", "        if refusal.beneficiary_id not in {None, *named}:\n", "        if False:\n"),
    ("another year's table passes", "    if others:\n        raise PublishedTableError(\n", "    if False:\n        raise PublishedTableError(\n"),
    ("dead workers' children aren't survivors", "    CHILD_OF_DISABLED_WORKER,\n}\n_UNITS", "    CHILD_OF_DISABLED_WORKER,\n    CHILD_OF_DECEASED_WORKER,\n}\n_UNITS"),
    ("a refused person's second type is lost", "        first, second = second, None\n    return PersonDecember(\n", "        first, second = second, None\n    second = None\n    return PersonDecember(\n"),
    ("the family's reason is lost", "                refusal.reason.value,\n", "                ROLE_WITHOUT_TYPE,\n"),
    ("no role is outside the table", "_ROLE_TYPES.get(member.role, {}).get(state.kind, NOT_KNOWN)", "_ROLE_TYPES.get(member.role, _SURVIVOR_TYPES).get(state.kind, NOT_KNOWN)"),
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
    errors = done.stdout.count("ERROR ") + done.stdout.count("error during")
    survivors += not names
    print("extra", "caught" if names else "SURVIVED", "|", what, "|", names[:4], errors)
print("extra faults that survived:", survivors)
assert MODULE.read_text() == sound
sys.exit(bad)
