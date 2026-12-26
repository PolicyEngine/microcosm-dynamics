"""Plant one fault at a time in the check and name the test that fails."""

import os
import re
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

FILE = Path("src/populace_dynamics/from_2024/columns.py")
GOOD = FILE.read_text()
T = "tests/from_2024/test_from_2024_"
FILES = "third_review reasons paid_for_a_child second_review reviewed_cases"
FAULTS = {
    "the next child isn't asked for": (" & ~another\n", "\n"),
    "the row's own care_record is asked": (
        'old["care_record"].reindex(new.index)',
        'new["care_record"]',
    ),
    "any young child at home counts": (
        'follows["care_record"].eq("partner")',
        'follows["care_child_person_id"].notna()',
    ),
    "last year's amounts of the children": (
        "new.reset_index().assign(care_record=knew_all)",
        "new.assign(monthly_dependents=old['monthly_dependents'].reindex("
        "new.index)).reset_index().assign(care_record=knew_all)",
    ),
    "nothing goes before another event": (
        "fits &= ~ended[line.kind]",
        "pass",
    ),
    "a benefit can't start in that year": (
        ' and line.reason != "widowed"',
        "",
    ),
    "the end of care isn't stopped by a recovery": (
        '!= "to nothing" and line.reason != "widowed"',
        '== "up by the disability benefit"',
    ),
    "only a partner's events go before": (
        'if line.moves == "to nothing":',
        'if line.moves == "to nothing" and "partner" in line.event:',
    ),
    "the end of one kind ends every kind": (
        "fits &= ~ended[line.kind]",
        "fits &= ~np.any(list(ended.values()), axis=0)",
    ),
    "the partner has to have an own amount": (
        "    for line in WHY:\n        named =",
        '    paid = new["monthly_retirement"] + new["monthly_disability"]\n'
        '    link = now["spouse_person_id"]\n'
        "    theirs = link.map(paid).fillna(0).astype(float).eq(0)\n"
        '    ended["dependents"] |= (link.notna() & theirs).to_numpy()\n'
        "    for line in WHY:\n        named =",
    ),
    "no part of a cent": ("disability + unpaid_part +", "disability +"),
    "a cent, not raised": ("_CENT * up, 0.0", "_CENT, 0.0"),
    "a cent beside every amount": (
        "np.where(before <= _ROUNDING, _CENT * up, 0.0)",
        "_CENT * up",
    ),
    "two cents": ("_CENT * up, 0.0", "2 * _CENT * up, 0.0"),
    "no cap on the rise": (
        "rises & (after <= before + disability + unpaid_part + _ROUNDING)",
        "rises",
    ),
    "a cap without the disability benefit": (
        "before + disability + unpaid_part",
        "before + unpaid_part",
    ),
    "kept: the earlier amount doesn't count": (
        '    recovers &= was["monthly_survivors"].to_numpy() == 0\n',
        "",
    ),
    "kept: the own benefit isn't added": (
        "is_now(dependents + added)",
        "is_now(dependents)",
    ),
    "kept: always added": (
        "np.where(recovers, disability, 0.0)",
        "disability",
    ),
    "the child hasn't left care": (
        "left & knew & ~knows & ~another",
        "knew & ~another",
    ),
}


def run(names, src):
    for name in names:
        done = subprocess.run(
            ["python", "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider"]
            + ["--tb=no", "-rf", f"{T}{name}.py"],
            capture_output=True,
            text=True,
            env=os.environ | {"PYTHONPATH": str(src)},
        )
        found = re.findall(r"^FAILED \S*2024_(\S+)", done.stdout, re.M)
        if done.returncode not in (0, 1):
            return "COULD NOT RUN " + done.stdout[-200:]
        if found:
            return found[0]
    return ""


def plant(name):
    right, wrong = FAULTS[name]
    if GOOD.count(right) != 1:
        return f"NOT PLANTED | {name} | {GOOD.count(right)}"
    with tempfile.TemporaryDirectory() as top:
        src = Path(top, "src")
        shutil.copytree("src", src)
        Path(top, FILE).write_text(GOOD.replace(right, wrong))
        found = run(FILES.split(), src)
    return f"{'caught' if found else 'SURVIVES'} | {name} | {found}"


with ThreadPoolExecutor(4) as pool:
    for line in pool.map(plant, FAULTS):
        print(line, flush=True)
