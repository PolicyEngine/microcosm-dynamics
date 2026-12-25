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


CLF = "tests/income_resources/test_coverage_classifier.py"
CHILD = '"child_under_18_for_parent": _CHILD_UNDER_18,'
OWNER = '"child_under_18_for_parent": _all(\n            _CHILD_UNDER_18, Not(_CORPORATION)\n        ),'
ALLOWED = 'assert made.fact("place_of_work") in ("united_states", "guam")'
EXAMPLE = """    @example(
        component(
            1987, 20_000_00, place_of_work="northern_mariana_islands"
        )
    )
    def test_every_result_has_a_reason_that_fits_it(self, made):"""
DRAWN = both(
    text(CLF, "    def test_every_result_has_a_reason_that_fits_it(self, made):", EXAMPLE),
    text(CLF, "from hypothesis import given", "from hypothesis import example, given"),
)
FAULTS = {
    "CORRECTION_a_childs_parent_isnt_a_corporation": text(CO, CHILD, OWNER, 2),
    "EXAMPLE_a_clerk_in_the_marianas_1987": DRAWN,
    "EXAMPLE_AND_CORRECTION_the_marianas_are_allowed": both(DRAWN, text(CLF, ALLOWED,
        'inside = {"united_states", "guam"}\n            if made.income_year >= 1987:\n'
        '                inside.add("northern_mariana_islands")\n'
        '            assert made.fact("place_of_work") in inside')),
    "request_of_section_3_does_nothing": text(
        CO, '"deemed_prior_refunded_period", _request("section_3")',
        '"deemed_prior_refunded_period", _request("section_312c")'),
    "request_of_section_105b_isnt_needed": text(
        CO, '"actual_certificate", _request("section_105b")', '"actual_certificate"'),
    "some_later_hires_paid_is_settled": case(
        ("nonprofit_1968_1977",), "deemed_waiver_later_hires_partly_paid", "noncovered"),
    "part_of_pay_of_1977_covered": case(
        ("nonprofit_1968_1977",), "deemed_waiver_k4c_period", "covered_above_threshold"),
    "early_certificate_reaches_nobody_with_a_deemed_one": case(
        ("nonprofit_1978_1983",), "deemed_waiver_reached_employee", "noncovered"),
    "child_on_a_corporate_boat_to_1988_by_the_family": text(
        CO, "    _CHILD,\n    Not(_CORPORATION),\n    _any(", "    _CHILD,\n    _any("),
    "child_of_18_to_1988": text(
        CO, "_all(Younger(18), InYears(1988, 1988))", "_all(Younger(21), InYears(1988, 1988))"),
    "cooperative_settled_from_1978": case(
        ("nonprofit_1978_1983",), "cooperative_521_small_remuneration", "covered_above_threshold"),
    "words_sect_mark_from_1990": text(CL, "InYears(1968, 1988),", "InYears(1968, 1989),"),
    "cooperative_mark_from_1984": text(
        CL, "pay=Every((InYears(1978, 2026), _COOPERATIVES_LOW_PAY))",
        "pay=Every((InYears(1984, 2026), _COOPERATIVES_LOW_PAY))"),
    "farm_home_1994_marked_as_household": text(
        CL, "                InYears(1994, 1994),", "                InYears(1994, 1995),"),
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
        args = ["-k", "not Soundness and (not TestProperties or test_every_result_has)"] if name == "classifier" else []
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
            for file in (CO, CX, CL, LI, FA, CT, J, CLF):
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
    kept = [CO, CX, CL, LI, FA, CT, J, CLF]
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
