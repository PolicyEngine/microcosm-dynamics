"""Plant one fault at a time in the script, and name the tests that fail."""

import subprocess
import sys
from pathlib import Path

SCRIPT = Path("scripts/compare_tax_on_benefits_releases.py")
SOUND = SCRIPT.read_text()
CORE = "    _require_core(inspect_installation(python).core_version, release)\n"
FAULTS = {
    "saved status not worked out": [
        ("    if status != outcome.status:", "    if False:")
    ],
    "adapter's amounts not worked out": [
        ("[name for name in again if values[name] != again[name]]", "[]")
    ],
    "engine's inclusion not checked": [
        ("        wrong += _other_inclusions(values)\n", "")
    ],
    "no allowance for the engine's inclusion": [
        ("if gap > _allowance(iter((expected,))):", "if gap > 0:")
    ],
    "completeness not checked": [
        ("    _check_values(outcome)\n    values = outcome", "    values = outcome")
    ],
    "impossible amount without the unit's name": [
        (
            "    except ValueError as error:\n        raise ReleaseRecordError(f\"{outcome.name}",
            "    except KeyError as error:\n        raise ReleaseRecordError(f\"{outcome.name}",
        )
    ],
    "saved outcome not checked": [
        ("        _check_saved(outcomes[name], units[name])\n", "")
    ],
    "all units as single filers": [
        ("        unit.filing_status,\n", '        "SINGLE",\n')
    ],
    "living apart forgotten": [
        ("lived_apart_all_year=unit.lived_apart_all_year", "lived_apart_all_year=None")
    ],
    "unknown unit accepted": [
        ("        if name not in units:", "        if False:")
    ],
    "fixed temporary name": [
        ('f"{path.name}.{uuid4().hex}.partial"', 'path.name + ".partial"'),
        ('.open("x")', '.open("w")'),
    ],
    "temporary file overwrites": [('.open("x")', '.open("w")')],
    "temporary file stays": [("        partial.unlink(missing_ok=True)\n", "")],
    "temporary file stays after a stop": [
        ("    except BaseException:", "    except Exception:")
    ],
    "record over a run by another name": [
        (
            "if out.exists() and any(map(out.samefile, (old_path, new_path))):",
            "if out.resolve() in (old_path.resolve(), new_path.resolve()):",
        )
    ],
    "core not asked before a unit": [(CORE + "    try:", "    try:")],
    "core not asked after a failure": [("    " + CORE, "")],
    "core of the answer not checked": [
        ("    _require_core(result.installation.core_version, release)\n", "")
    ],
    "core not asked at the start": [(CORE + "    for worked", "    for worked")],
    "any old status is compared": [
        (
            'if not before.status == after.status == "OK":',
            'if not (before.values and after.status == "OK"):',
        )
    ],
    "any new status is compared": [
        (
            'if not before.status == after.status == "OK":',
            'if not (after.values and before.status == "OK"):',
        )
    ],
    "any two alike are compared": [
        (
            'if not before.status == after.status == "OK":',
            "if not (before.values and before.status == after.status):",
        )
    ],
    "float sets the caller's flag": [
        ("Decimal.from_float(4 *", "Decimal(4 *")
    ],
    "bad text sets the caller's flag": [
        ("        with localcontext(exact_decimal_context()):\n            amount", "        if True:\n            amount")
    ],
}
missed = 0
for fault, changes in FAULTS.items():
    text = SOUND
    for before, after in changes:
        assert text.count(before) == 1, (fault, text.count(before))
        text = text.replace(before, after)
    SCRIPT.write_text(text)
    found = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
        + ["--tb=no", "-rfE", "tests/test_tax_on_benefits_releases.py"],
        capture_output=True,
        text=True,
    ).stdout
    names = sorted(
        {
            line.split("::")[1].split(" ")[0].split("[")[0]
            for line in found.splitlines()
            if line.startswith(("FAILED", "ERROR")) and "::" in line
        }
    )
    missed += not names
    print(f"{fault}: {len(names)}: {', '.join(names[:3])}", flush=True)
SCRIPT.write_text(SOUND)
print(f"{len(FAULTS) - missed} of {len(FAULTS)} faults caught")
