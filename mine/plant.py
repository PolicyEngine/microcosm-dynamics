"""The gaps before and after the repairs of the tests."""

import json
import os
import re
import subprocess
import sys
from pathlib import Path

TOP = Path.cwd()
FOLDER = Path("tests/known_answers")
S = "src/populace_dynamics/"
TODAY = {
    check["id"]: check["today"]
    for path in (FOLDER / "cases").glob("*.json")
    for case in json.loads(path.read_text())["cases"]
    for check in case["checks"]
}
CLAIM_YEAR = [
    (
        "engine/claiming.py",
        'out.loc[new_claim, "claim_year"] = context.year\n',
        'out.loc[new_claim, "claim_year"] = context.year + 1\n',
    )
]
LATE_SPOUSE = [
    (
        "cola_track_a/adapters.py",
        '        state.loc[widowed, "late_spouse_person_id"]'
        " = spouse[widowed]\n",
        "",
    )
]
AFTER_70 = [
    (
        "ss/benefits.py",
        "    window = min(params.max_delayed_months, _AGE_70_MONTHS - fra)\n",
        "    window = 10**6\n",
    ),
    (
        "claiming.py",
        "    capped = min(int(claim_age_months), _AGE_70_MONTHS)\n",
        "    capped = int(claim_age_months)\n",
    ),
]
CONVERSION = [
    (
        "engine/di_entitlement.py",
        "    conversion_year[convert] = year\n",
        "    conversion_year[convert] = year + 1\n",
    )
]
LAST_INCREASE = [
    (
        "track_b/recompute.py",
        "    colas = _colas_as_paid(colas, basis.eligibility_year, effective)\n"
        "    aime = ",
        "    colas = _colas_as_paid(colas, basis.eligibility_year, effective)\n"
        "    colas = colas[:-1]\n"
        "    aime = ",
    )
]
MONTHLY_REFUSES = [
    (
        "track_b/gross_benefits.py",
        "        validated[year] = percent\n"
        "    years = _cola_years(eligibility_year, payment_month)",
        "        validated[year] = percent\n"
        "    if any(0 < value < 0.1 for value in validated.values()):\n"
        "        raise InvalidFamilyInput('fractions')\n"
        "    years = _cola_years(eligibility_year, payment_month)",
    )
]
RECOMPUTATION_REFUSES = [
    (
        "track_b/recompute.py",
        '        values.append(_exact(history[year], f"COLA {year}"))\n',
        '        values.append(_exact(history[year], f"COLA {year}"))\n'
        "        if 0 < values[-1] < Fraction(1, 10):\n"
        "            raise InvalidFamilyInput('fractions')\n",
    )
]
# As the repair is planned: in the baseline's own method.
MAXIMUM = [
    (
        "baselines/tr2026_intermediate.py",
        "        return replace_awi(\n            params,\n",
        "        done = replace_awi(\n            params,\n",
    ),
    (
        "baselines/tr2026_intermediate.py",
        '                f"{LAST_YEAR}"\n            ),\n        )\n',
        '                f"{LAST_YEAR}"\n            ),\n        )\n'
        "        import dataclasses\n\n"
        "        rates = self.cola_rates(1979, LAST_YEAR)"
        ".by_determination_year\n"
        "        base, bases = done.wage_base_for(2026), dict(done.wage_base)\n"
        "        for year in range(2027, max(done.nawi) + 3):\n"
        "            grown = 60_600 * done.nawi[year - 2] / 22_935.42 / 300\n"
        "            if rates[year - 1] > 0:\n"
        "                base = max(base, 300.0 * int(grown + 0.5))\n"
        "            bases[year] = base\n"
        "        return dataclasses.replace(done, wage_base=bases)\n",
    ),
]
STEP_1 = (
    "not 2.1 and not 2.2 and not 2.6 and not 2.8 and not 2.9"
    " and not 6.8 and not 6.9 and not 5.1 and not 5.2 and not 5.3"
    " and not 5.4 and not 5.5 and not 5.7 and not 5.8"
)
ALL = ("pay", "claims", "families", "start_and_books", "comings_and_goings")
# name, edits, modules, -k, on the tests before the repair too
JOBS = [
    ("a new claim is dated a year late", CLAIM_YEAR, ("claims",), "2.1a or 2.6a or 2.8a or 2.10a", False),
    ("a widow loses the link to her husband", LATE_SPOUSE, ("deaths",), "1.1a", False),
    ("credits go on after 70", AFTER_70, ("claims",), "2.3a", False),
    ("a conversion is dated a year late", CONVERSION, ("claims",), "2.8a", False),
    ("a recomputed amount lacks the last increase", LAST_INCREASE, ("pay", "claims"), "3.5a or 2.5a", True),
    ("repair 26 in the monthly function alone", MONTHLY_REFUSES, ("pay", "start_and_books"), "3.5a or 3.5b or 6.6a or 6.6b", True),
    ("repair 26 in the recomputation alone", RECOMPUTATION_REFUSES, ("pay", "start_and_books"), "3.5a or 3.5b or 6.6a or 6.6b", False),
    ("repair 4 in the baseline's own method", MAXIMUM, ALL, STEP_1, True),
]


def tree(name, edits, old):
    top = TOP.parent / name
    subprocess.run(["cp", "-al", str(TOP), str(top)], check=True)
    for file, before, after in edits:
        path = top / S / file
        text = path.read_text()
        assert text.count(before) == 1, (file, text.count(before), before)
        path.unlink()
        path.write_text(text.replace(before, after))
    if old:
        for path in (TOP / "mine/old").glob("*.py"):
            target = top / FOLDER / path.name
            target.unlink()
            target.write_text(path.read_text())
    return top


def main():
    for number, (name, edits, modules, pick, both) in enumerate(JOBS):
        for old in (True, False) if both else (False,):
            top = tree(f"copy-{number}-{old}", edits, old)
            files = [str(FOLDER / f"test_{module}.py") for module in modules]
            done = subprocess.run(
                [sys.executable, "-m", "pytest", "-q", "--tb=no", "-rfpXx"]
                + ["-p", "no:cacheprovider", "-k", pick, *files],
                cwd=top,
                env=os.environ | {"PYTHONPATH": str(top / "src")},
                capture_output=True,
                text=True,
            )
            said = done.stdout + done.stderr
            found = re.findall(
                r"^(PASSED|FAILED|XFAIL|XPASS|ERROR) \S+?\[([^\]]+)\](.*)$",
                said,
                re.M,
            )
            strict = [c for w, c, rest in found if "XPASS(strict)" in rest]
            red = [
                c
                for w, c, _ in found
                if w in ("FAILED", "ERROR") and c not in strict
            ]
            stay = [c for w, c, _ in found if w == "XFAIL"]
            print(
                "before" if old else "after ",
                f"{name}: red {' '.join(red) or '-'};",
                f"red by strict {' '.join(strict) or '-'};",
                f"still expected {' '.join(stay)[:120] or '-'};",
                f"passed {sum(w == 'PASSED' for w, *_ in found)}",
                "" if found else said[-500:],
                flush=True,
            )


if __name__ == "__main__":
    main()
