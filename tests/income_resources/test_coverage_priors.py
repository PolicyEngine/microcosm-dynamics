"""Prints one letter for the status of each INVENTED worker of some grids,
for these files and for an earlier commit."""

import itertools

from populace_dynamics.income_resources.coverage_facts import (
    UNKNOWN,
    EarningsComponent,
    ReasonCode,
)
from tests.income_resources.test_coverage_classifier import (
    PLAIN,
    SMALL_SETS,
    assignments,
    contradictory,
    small_component,
    status,
)
from tests.income_resources.test_coverage_conditions import ORDINARY

LETTERS = {
    "covered_wage": "W",
    "covered_self_employment": "S",
    "noncovered": "N",
    "unresolved": "U",
}
_BOAT = {"craft_service": "american_craft", "industry": "fishing"}
_FARM = {"agricultural_service": "other_agricultural_labor"}
#: Years, amounts, facts that all have, and the facts that vary.
MORE = {
    "homes of 1994": (
        (1993, 1994, 1995),
        (30_00, 49_99, 100_00, 200_00, 500_00, 999_99, 1_000_00),
        {},
        {
            "work_setting": ("private_home_domestic", "employer_business"),
            "pay_form": ("cash", "noncash"),
            "sect_exemption_1402g": (True, False),
            "age": (16, 40),
        },
    ),
    "farm homes of 1994": (
        (1993, 1994, 1995),
        (30_00, 100_00, 149_99, 200_00, 999_99, 1_400_00),
        _FARM,
        {
            "work_setting": ("farm_home_domestic", "farm_nonbusiness"),
            "farm_employer_payroll_cents": (1_000_00, 2_500_00, 5_000_00),
            "pay_form": ("cash", "noncash"),
        },
    ),
    "crews": (
        (1968, 1975, 1976, 1977, 1980, 1984, 1985, 1986, 1987, 1988, 1989),
        (9_000_00,),
        _BOAT,
        {
            "fishing_catch_share_arrangement": (
                "meets_former_test",
                "meets_current_test_only",
            ),
            "payor_treated_as_fica": (True, False),
            "family_relationship": ("child", "none"),
            "age": (17, 19, 24),
            "incorporation": ("corporation", "not_corporation"),
        },
    ),
    "sects": (
        tuple(range(1983, 1992)),
        (6_000_00,),
        {"employer_exempt_status": "section_501c3"},
        {
            "sect_exemption_1402g": (True, False),
            "electing_church_service": ("electing_church", "none"),
            "employee_status": ("employee", "not_employee"),
        },
    ),
    "islands": (
        (1970, 1978, 1983, 1986, 1987, 1990, 2010),
        (6_000_00,),
        {},
        {
            "country_of_residence": (
                "northern_mariana_islands",
                "guam",
                "united_states",
            ),
            "place_of_work": ("northern_mariana_islands", "guam"),
            "citizenship": ("us_citizen", "not_us_citizen"),
            "nonresident_alien_status": (
                "nonresident_alien",
                "not_nonresident_alien",
            ),
            "ministerial_service": ("minister", "none"),
            "foreign_government_service": ("direct", "none"),
        },
    ),
    "classes": (
        (1970, 1981, 1982, 1983, 1987, 1989, 1990, 1991, 1992, 1995, 2010),
        (6_000_00,),
        {
            "citizenship": "not_us_citizen",
            "nonresident_alien_status": "nonresident_alien",
        },
        {
            "visa_status": ("f1", "j1", "m1", "q1", "other_nonimmigrant"),
            "visa_purpose_service": (True, False),
            "place_of_work": ("united_states", "northern_mariana_islands"),
        },
    ),
    "exempt employers": (
        (1970, 1977, 1978, 1983, 1984, 1988, 1989, 2020),
        (45_00, 99_99, 100_00, 6_000_00),
        {},
        {
            "employer_exempt_status": (
                "section_401a_trust",
                "other_501a",
                "section_521_cooperative",
                "not_exempt",
            ),
            "sect_exemption_1402g": (True, False),
            "tip_income": (True, False),
        },
    ),
    "federal students": (
        (1970, 1975, 1984, 1990, 2020),
        (6_000_00,),
        {"government_level": "federal"},
        {"federal_service_kind": ("hospital_student", "other_civilian")},
    ),
}


MARKS = {
    None: "-",
    "not_established": ".",
    "credited_not_taxed": "c",
    "taxed_not_credited": "t",
    "not_credited_tax_not_established": "n",
}


def said_of(made):
    """The status in a letter, and the mark on credit and tax in another."""
    found = PLAIN.classify(made)
    mark = getattr(found, "credit_and_tax", None)
    mark = MARKS[mark if mark is None else mark.value]
    if contradictory(found):
        return "!", mark
    sure = found.covered_in_any_case_cents
    if sure:
        return f"({sure})", mark
    letter = LETTERS[status(found)]
    if letter == "U" and any(
        reason.code is ReasonCode.LAW_OPEN for reason in found.reasons
    ):
        letter = "L"
    return letter, mark


def workers():
    """Each grid's workers, a list to a line."""
    for name, (years, cents, base, choices) in SMALL_SETS.items():
        names = sorted(choices)
        every = {n: (*choices[n], UNKNOWN) for n in names}
        for kind, year in itertools.product(
            ("wage", "self_employment"), years
        ):
            for single, months in (
                (True, (3,)),
                (True, UNKNOWN),
                (UNKNOWN, (11,)),
            ):
                yield (
                    f"{name}|{kind}|{year}|{months}",
                    [
                        small_component(
                            kind, year, cents, base, single, months, facts
                        )
                        for facts in assignments(names, every)
                    ],
                )
    for name, (years, amounts, base, choices) in MORE.items():
        names = sorted(choices)
        every = {n: (*choices[n], UNKNOWN) for n in names}
        for kind, year, cents in itertools.product(
            ("wage", "self_employment"), years, amounts
        ):
            status_of = (
                {"employee_status": "not_employee"}
                if kind == "self_employment"
                else {}
            )
            for months in ((3,), (11,), UNKNOWN):
                yield (
                    f"{name}|{kind}|{year}|{cents}|{months}",
                    [
                        EarningsComponent(
                            component_id="INVENTED-6",
                            income_year=year,
                            remuneration_type=kind,
                            amount_cents=cents,
                            all_counted_pay_of_one_employer=True,
                            job_months=months,
                            facts={
                                **ORDINARY,
                                "common_law_employee": UNKNOWN,
                                **status_of,
                                **base,
                                **facts,
                            },
                        )
                        for facts in assignments(names, every)
                    ],
                )


def show():
    for name, made in workers():
        said = [said_of(each) for each in made]
        print("GRID", name, "".join(letter for letter, _ in said))
        marks = "".join(mark for _, mark in said)
        if set(marks) - {".", "-"}:
            print("MARK", name, marks)
    print("END")


EARLIER = "54596d1f11083d98d0aad65a32da12afaee6362d"


def test_print_the_grids():
    import os
    import subprocess
    import sys
    from pathlib import Path

    here = Path(__file__).resolve().parents[2]
    there = here.parent / "earlier"

    def git(*words):
        subprocess.run(["git", "-C", str(here), *words], check=True)

    git("fetch", "-q", "--depth", "1", "origin", EARLIER)
    git("worktree", "add", "-q", "--detach", str(there), EARLIER)
    for name, tree in (("old", there), ("new", here)):
        file = tree / "tests/income_resources/print_grids.py"
        file.write_text(Path(__file__).read_text())
        env = {**os.environ, "PYTHONPATH": f"{tree}/src:{tree}"}
        done = subprocess.run(
            [sys.executable, str(file)],
            cwd=tree,
            env=env,
            capture_output=True,
            text=True,
        )
        print("TREE", name, done.returncode, done.stderr[-2000:])
        print(done.stdout)
    raise AssertionError("printed")


if __name__ == "__main__":
    import populace_dynamics.income_resources.coverage_facts as facts

    print("FROM", facts.__file__)
    show()
