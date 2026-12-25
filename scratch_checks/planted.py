"""Plant one wrong rule at a time in a copy of the package and see which test fails.

Usage: python planted.py [check | run]. `check` only applies each change to the text.
"""
import json
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from queue import Queue

S = "src/populace_dynamics/income_resources/coverage_%s.py"
J = "data/external/income_resources_ce1/coverage_rules.json"
CO, CX, CL, LI, FA, CT = (S % n for n in (
    "conditions", "exclusions", "classifier", "limits", "facts", "contradictions"))


def text(file, old, new, count=1):
    def change(root):
        path = root / file
        body = path.read_text()
        if body.count(old) != count:
            raise SystemExit("%s: %d of %r" % (file, body.count(old), old[:70]))
        path.write_text(body.replace(old, new))
    return change


def meaning(old, new):
    """Change a fact's words, which are split over lines of source."""
    def change(root):
        path = root / FA
        body = path.read_text()
        words = [re.escape(w) for w in old.split()]
        found = list(re.finditer(r'(?:\s|"\n\s*")+'.join(words), body))
        if len(found) != 1:
            raise SystemExit("facts: %d of %r" % (len(found), old[:70]))
        path.write_text(body[:found[0].start()] + new + body[found[0].end():])
    return change


def case(rule_ids, case_id, consequence):
    def change(root):
        path = root / J
        data = json.loads(path.read_text())
        done = 0
        for rule in data["rules"]:
            for each in rule["cases"]:
                if rule["rule_id"] in rule_ids and each["case_id"] == case_id:
                    each["consequence"] = consequence
                    done += 1
        if done != len(rule_ids):
            raise SystemExit("%s: %d rows" % (case_id, done))
        path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
    return change


def both(*changes):
    def change(root):
        for each in changes:
            each(root)
    return change


KEEP = 'if work is not None and pays_for_other_work_too(work, component):'
FAULTS = {
    "certificate_reaches_whoever_works_there": text(
        CO, '_reached("actual_certificate"),', '_waiver("actual_certificate"),'),
    "not_listed_and_hired_before_is_covered": text(
        CO, '"waiver_nonconcurring_existing_employee": _reached(\n        "actual_certificate", "not_reached"\n    ),',
        '"waiver_nonconcurring_existing_employee": _reached(\n        "actual_certificate", "reached"\n    ),'),
    "deemed_certificate_reaches_all": text(
        CO, '_reached("deemed_certificate"),', '_waiver("deemed_certificate"),'),
    "taken_out_until_december_1976_only": text(
        CT, "during=Not(ServedBefore(date(1977, 7, 1)))", "during=Not(ServedBefore(date(1977, 1, 1)))"),
    "taken_out_after_june_1977_too": text(
        CT, "during=Not(ServedBefore(date(1977, 7, 1)))", "during=Not(ServedBefore(date(1984, 1, 1)))"),
    "words_payments_that_ended_any_time": meaning(
        "ended before 1 October 1976, and the pay came after it;", "had ended when the pay came;"),
    "words_no_later_hires": meaning(
        "or the worker was hired after the filing quarter, and the organization paid the taxes in that "
        "period for nobody hired after it.", "or neither."),
    "request_of_1977_does_nothing": text(CO, '_request("section_312c"),', '_request("section_3"),'),
    "cooperative_without_the_50_dollars": text(
        CO, '''            "employer_exempt_status", "other_501a", "section_521_cooperative"
        ),
    },
    "nonprofit_1978_1983"''', '''            "employer_exempt_status", "other_501a"
        ),
    },
    "nonprofit_1978_1983"'''),
    "fifty_dollars_by_payment": text(
        LI, "counted=CountedPay.ALL, under_409g=True, by_the_work=True",
        "counted=CountedPay.ALL, under_409g=True"),
    "words_hospitals_alone": meaning(
        "assigned or attached to a hospital, clinic, or medical or dental laboratory that a federal "
        "agency operates,", "in a federal hospital,"),
    "federal_hospital_students_counted_in": case(
        ("federal_1968_1972", "federal_1973_1983", "federal_1984_1986", "federal_1987_2026"),
        "federal_hospital_student_employee", "covered"),
    "class_m_in_every_year": text(CT, "ServedBefore(date(1982, 6, 1))", "ServedBefore(date(1961, 1, 1))"),
    "class_m_from_january_1982": text(
        CT, "ServedBefore(date(1982, 6, 1))", "ServedBefore(date(1982, 1, 1))"),
    "class_q_in_every_year": text(CT, "ServedBefore(date(1991, 10, 1))", "ServedBefore(date(1961, 1, 1))"),
    "words_class_f_without_vocational": meaning(
        "To 31 May 1982 it held vocational students too.", ""),
    "words_class_f_without_commuters": meaning(
        "(F)(i), and from 2 November 2002 the border commuter of (F)(iii).", "(F)(i)."),
    "words_class_q_without_trainees": meaning(
        "From 30 October 1998 to 30 September 2008 it held the trainee of (Q)(ii)(I) too.", ""),
    "year_of_50_dollars_in_1994": both(
        text(CO, "_domestic_year_pay(0, 1_000_00)", "_domestic_year_pay(50_00, 1_000_00)"),
        case(("domestic_service_1994",), "benefit_credit_transition_1994", "covered")),
    "domestic_1994_left_open": case(
        ("domestic_service_1994",), "benefit_credit_transition_1994", "open"),
    "farm_home_1994_by_the_household_limit": text(
        CO, '''    "domestic_service_1994": {
        "domestic_farm_service_before_1995": _FARM_HOME,''', '''    "domestic_service_1994": {
        "domestic_farm_service_before_1995": _all(_FARM_HOME, InYears(1968, 1993)),'''),
    "marianas_from_1986": text(CO, "_WITH_THE_MARIANAS = InYears(1987, 2026)", "_WITH_THE_MARIANAS = InYears(1986, 2026)"),
    "marianas_from_1988": text(CO, "_WITH_THE_MARIANAS = InYears(1987, 2026)", "_WITH_THE_MARIANAS = InYears(1988, 2026)"),
    "marianas_never": text(CO, "_WITH_THE_MARIANAS = InYears(1987, 2026)", "_WITH_THE_MARIANAS = InYears(2026, 2026)"),
    "words_supplement_from_its_quarter_alone": meaning(
        "Or on a supplement filed by the end of the month after the filing quarter.", ""),
    "tips_under_household_limits": text(
        LI, "counted=CountedPay.CASH, by_the_employer=True, work=work", "counted=CountedPay.CASH, work=work"),
    "tips_under_the_farm_limit": text(
        LI, "            by_the_employer=True,\n            work=FARM_WORK,", "            work=FARM_WORK,"),
    "tips_under_a_charitys_limit": text(
        LI, "counted=CountedPay.ALL, by_the_employer=True, under_409g=True",
        "counted=CountedPay.ALL, under_409g=True"),
    "whole_pay_of_a_mixed_job": text(CO, KEEP, KEEP.replace("if work", "if False and work")),
    "lower_election_amount_forgotten": text(
        CL, 'if limit.reading is Reading.DOES_NOT and term == "lower_amount":',
        'if limit.reading is Reading.DOES_NOT and term == "none":'),
    "order_members_small_pay": text(
        LI, "counted=CountedPay.ALL, by_the_employer=True, under_409g=True",
        "counted=CountedPay.ALL, by_the_employer=True"),
    "member_paid_by_fees_open": text(
        CL, "        evaluate(_SYSTEM_MEMBER, component) is Truth.TRUE\n        or evaluate(_ELECTED_OUT, component) is Truth.FALSE",
        "        evaluate(_ELECTED_OUT, component) is Truth.FALSE"),
    "clause_beside_more_than_half_excluded": text(
        CL, "    if split.employment is Truth.FALSE:\n        if beside.includes:",
        "    if split.employment is Truth.FALSE:\n        if False and beside.includes:"),
    "split_doesnt_drop_the_election_limit": text(
        CL, "    if all_employment:\n        kept = frozenset()\n", ""),
    "no_mark_on_1994": text(CL, "                InYears(1994, 1994),", "                InYears(1967, 1967),"),
    "no_mark_on_trusts": text(CL, "found = (_TRUSTS_LOW_PAY,) if otherwise_wages else ()", "found = ()"),
    "sect_mark_for_all_years": text(CL, "InYears(1968, 1988),", "InYears(1968, 2026),"),
    "childs_share_from_1987": text(
        CO, "_CHILDREN_LEFT_OUT = date(1986, 4, 7)", "_CHILDREN_LEFT_OUT = date(1987, 1, 1)"),
    "taxed_share_is_wages_to_1977": text(
        CO, "            _FICA, InYears(1968, 1975)\n", "            _FICA, InYears(1968, 1977)\n"),
    "church_income_from_1987": text(
        CO, "_SECT_LIMIT_ENACTED = date(1986, 10, 22)", "_SECT_LIMIT_ENACTED = date(1987, 1, 1)"),
    "church_income_from_1986": text(
        CO, "_SECT_LIMIT_ENACTED = date(1986, 10, 22)", "_SECT_LIMIT_ENACTED = date(1986, 1, 1)"),
    "trust_pay_from_1978_open": case(
        ("nonprofit_1978_1983", "nonprofit_1984_2026"), "section_401a_trust_small_remuneration", "open"),
}

T = "tests/income_resources/test_coverage_%s.py"
ORDER = ("nonprofit", "credit_and_visas", "facts", "limits", "inclusions", "contradictions", "priors",
         "conditions", "exclusions", "classifier", "registry_conformance")


def copy(root):
    if root.exists():
        shutil.rmtree(root)
    root.mkdir()
    for name in ("src", "data/external/income_resources_ce1",
                 "data/external/snapshots/income_resources_ce1_v1", "docs/design",
                 "tests/income_resources"):
        shutil.copytree(name, root / name, ignore=shutil.ignore_patterns("__pycache__"))
    for name in ("pyproject.toml", "tests/__init__.py", "tests/conftest.py"):
        if os.path.exists(name):
            shutil.copy(name, root / name)


def tests(root, names, *more):
    env = dict(os.environ, PYTHONPATH=str(root / "src"), PYTHONDONTWRITEBYTECODE="1")
    out = []
    for name in names:
        args = ["-k", "not Soundness and not TestProperties"] if name == "classifier" else []
        done = subprocess.run([sys.executable, "-m", "pytest", T % name, "-q", "-p", "no:cacheprovider",
                               "--maxfail=3", *args, *more], cwd=root, env=env, capture_output=True, text=True)
        tail = done.stdout.strip().splitlines()[-1:] or [done.stderr[-200:]]
        failed = re.findall(r"^(?:FAILED|ERROR) (\S+)", done.stdout, re.M)
        out.append((name, done.returncode, tail[0], failed))
        if done.returncode:
            break
    return out


def main():
    home = Path("planted-copies")
    home.mkdir(exist_ok=True)
    if sys.argv[1:] == ["check"]:
        for name, fault in FAULTS.items():
            for file in (CO, CX, CL, LI, FA, CT, J):
                (home / file).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy(file, home / file)
            fault(home)
            for file in (CO, CX, CL, LI, FA, CT):
                compile((home / file).read_text(), file, "exec")
        print(len(FAULTS), "changes apply")
        return
    free = Queue()
    for i in range(4):
        copy(home / str(i))
        free.put((home / str(i)).resolve())
    kept = [CO, CX, CL, LI, FA, CT, J]
    whole = {f: Path(f).read_bytes() for f in kept}

    def one(item):
        name, fault = item
        root = free.get()
        try:
            if fault:
                fault(root)
            start = time.time()
            return name, tests(root, ORDER), time.time() - start
        except BaseException as error:  # a change that doesn't apply is reported, not hidden
            return name, [("none", -1, repr(error), [])], 0
        finally:
            for file, data in whole.items():
                (root / file).write_bytes(data)
            free.put(root)

    survived = 0
    with ThreadPoolExecutor(4) as pool:
        for name, found, seconds in pool.map(one, [("NO FAULT", None), *FAULTS.items()]):
            last = found[-1]
            caught = last[1] not in (0, -1)
            survived += name != "NO FAULT" and not caught
            print("%s | %s | %s | %s | %s | %.0f s" % (
                "caught" if caught else "SURVIVED" if name != "NO FAULT" else "clean", name, last[0],
                last[2], " ".join(f.split("::", 1)[-1] for f in last[3][:3]), seconds), flush=True)
    print(len(FAULTS), "faults,", survived, "survived")


main()
