"""Plant one fault at a time and name the tests that catch it."""

import pathlib
import re
import subprocess
import sys

M = pathlib.Path("src/populace_dynamics/track_b/ret_years.py")
T = "tests/test_track_b_ret_years.py"
GOOD = M.read_text()
FAULTS = [
    ("flag counts for a worker", "        claim.kind is ARFBenefitKind.WIDOW\n        and ARFUnsupportedReason.DISABLED_WIDOW in claim.conditions", "        ARFUnsupportedReason.DISABLED_WIDOW in claim.conditions"),
    ("flag excuses a worker's rate", "claim.conditions - {ARFUnsupportedReason.DISABLED_WIDOW}", "claim.conditions"),
    ("flag never counts", "        and ARFUnsupportedReason.DISABLED_WIDOW in claim.conditions", "        and False"),
    ("whole benefit asked of new claims only", "        if kind in person.paid_whole and _starts", "        if latest is None and kind in person.paid_whole and _starts"),
    ("care asked of new claims only", "            kind is ARFBenefitKind.SPOUSE\n            and _index(first) < by_age", "            kind is ARFBenefitKind.SPOUSE\n            and state.claims.get((person_id, kind)) is None\n            and _index(first) < by_age"),
    ("care in any earlier month", "    return _month(month) in claim.child_in_care_months", "    return any(_index(m) <= month for m in claim.child_in_care_months)"),
    ("a history's whole benefit is ignored", "            and kind not in person.paid_whole\n", ""),
    ("a claim ahead can't move", "            latest = None  # Listed", "            pass  # Listed"),
    ("a started claim can move", "_index(latest.first_reduction_month) >= january", "_index(latest.first_reduction_month) >= january - 12"),
    ("a claim left out is kept", "if claim is None or _index(claim.first_reduction_month) < january", "if True"),
    ("care claim without a benefit", "        and first.month not in months\n", "        and False\n"),
    ("care claim overtaken by a death", "        and first.month < months[-1]\n", ""),
    ("death ending ignored", "            if ending.reason is TerminationReason.DEATH:", "            if False:"),
    ("every ending is a death", "            if ending.reason is TerminationReason.DEATH:", "            if True:"),
    ("death ending a month early", "_month(january + ending.last_entitled_month)", "_month(january + ending.last_entitled_month - 1)"),
    ("dead stranger forgotten", "            dead[nh_id] = min(by, dead.get(nh_id, by), key=_index)", "            pass"),
    ("dead stranger's month grows", "            dead[nh_id] = min(by, dead.get(nh_id, by), key=_index)", "            dead[nh_id] = by"),
    ("dead stranger joins alive", "            joining = _with_dead_by(person_id, joining, dead.pop(person_id))", "            dead.pop(person_id)"),
    ("dead by December", "nh_id, by = record.nh_id, _month(january)", "nh_id, by = record.nh_id, _month(january - 1)"),
    ("a bound is a date", "    return replace(person, dead_by=by)", "    return replace(person, death=by, dead_by=None)"),
    ("a later date passes", "person.dead_by is not None and _index(death) > _index(person.dead_by)", "False"),
    ("a bound survives the date's check", "    return replace(person, death=death, dead_by=None)", "    return replace(person, dead_by=death)"),
    ("a bound stops no payment", "        latest, named = person.latest_death, row.death_month", "        latest, named = person.death, row.death_month"),
    ("a silent record of a bound", "            if person.death is not None or person_id == record.nh_id:", "            if person.death is not None:"),
    ("claims after a death", "            > _index(person.latest_death)", "            > _index(person.latest_death) + 9999"),
    ("no claim in the month of death", "            > _index(person.latest_death)", "            >= _index(person.latest_death)"),
    ("claims after this year's death", "    _check_claims_of_the_dead(after, claims)\n", ""),
    ("divorced under 62", "    if divorced and divorced[0] < by_age:", "    if False:"),
    ("divorced, one month early", "    if divorced and divorced[0] < by_age:", "    if divorced and divorced[0] < by_age - 1:"),
    ("divorced before the claim", "            if divorced[0] < starts:", "            if False:"),
    ("divorced, whole before retirement age", "                starts = _index(\n", "                starts = 0 * _index(\n"),
    ("care month while divorced", "    _check_no_care_when_divorced(person_id, claim, map(_month, divorced))\n", ""),
    ("care month while divorced, later", "        _check_no_care_when_divorced(person_id, claim, person.divorced)\n", ""),
    ("divorce forgotten", "            divorced=person.divorced\n", "            divorced=frozenset()\n"),
]
missed = 0
only = sys.argv[1:]
for name, old, new in FAULTS:
    if only and name not in only:
        continue
    if GOOD.count(old) != 1:
        print("NOT PLANTED", GOOD.count(old), name)
        missed += 1
        continue
    M.write_text(GOOD.replace(old, new))
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", T],
        capture_output=True,
        text=True,
    )
    failed = re.findall(r"^(?:FAILED|ERROR) \S+?::(\w+)", done.stdout, re.M)
    failed = list(dict.fromkeys(failed))
    missed += not failed
    print("caught" if failed else "MISSED", "|", name, "|", *failed[:3])
M.write_text(GOOD)
print(len(FAULTS), "faults,", missed, "missed")
