"""Workers of nonprofit employers before and after 1984.

Every worker here is INVENTED. To 1983 a charity's work was excluded unless
a certificate waived the exemption and reached the worker: 42 U.S.C.
410(a)(8)(B) as Public Law 85-840 section 312 and Public Law 94-563 left it.
The "filing quarter" is the one in which the certificate was filed or is
deemed filed. To 1977 a quarter's work for less than $50 was excluded too.
"""

import itertools

import pytest

from populace_dynamics.income_resources.coverage_classifier import (
    CoverageClassifier,
)
from populace_dynamics.income_resources.coverage_conditions import (
    CONDITIONS,
    case_truths,
)
from populace_dynamics.income_resources.coverage_exclusions import (
    EXCLUSION_TABLE,
)
from populace_dynamics.income_resources.coverage_facts import (
    FACTS,
    UNKNOWN,
    ClassifierSettings,
    CoverageStatus,
    EarningsComponent,
    PriorTable,
    RareExclusionRule,
    ReasonCode,
    Truth,
)
from populace_dynamics.income_resources.coverage_rules import load_registry
from tests.income_resources.test_coverage_conditions import ORDINARY

REGISTRY = load_registry()
CLASSIFIER = CoverageClassifier(
    registry=REGISTRY,
    exclusion_table=EXCLUSION_TABLE,
    settings=ClassifierSettings(RareExclusionRule.strict(), PriorTable(())),
)
WAGE = "covered_wage"
NOT = "noncovered"
OPEN = "unresolved"

FILED = "actual_certificate"
DEEMED = "deemed_certificate"
#: 26 U.S.C. 3121(k)(4)(C) takes the pay out of the deemed certificate.
TAKEN_OUT = "deemed_certificate_inapplicable"
#: Its clause (ii), if the charity paid the taxes for some later hires only.
PARTLY_PAID = "deemed_later_hires_partly_paid"
#: Work before a certificate under 3121(k)(5), its taxes refunded.
BEFORE_K5 = "deemed_prior_refunded_period"
NO_CERTIFICATE = "none"
REACHED = "reached"
NOT_REACHED = "not_reached"
LODGE = {"employer_exempt_status": "other_501a"}
COOPERATIVE = {"employer_exempt_status": "section_521_cooperative"}
CHARITY = {"employer_exempt_status": "section_501c3"}


def worker(year, cents=6_000_00, *, months=UNKNOWN, single=True, **facts):
    """An ordinary INVENTED worker with these changes."""
    return EarningsComponent(
        component_id="INVENTED-3",
        income_year=year,
        remuneration_type="wage",
        amount_cents=cents,
        all_counted_pay_of_one_employer=single,
        job_months=months,
        facts={**ORDINARY, **facts},
    )


def at_a_charity(
    year,
    waiver,
    reaches=REACHED,
    request="none",
    cents=6_000_00,
    *,
    months=(2, 3),
    **facts,
):
    """A charity's worker, with the work of one quarter.

    The amount then settles the limit of $50 for a quarter's work.
    """
    return worker(
        year,
        cents,
        months=months,
        **{
            **CHARITY,
            "nonprofit_coverage_waiver": waiver,
            "nonprofit_employee_concurrence": reaches,
            "nonprofit_coverage_request": request,
            **facts,
        },
    )


def answer(made):
    result = CLASSIFIER.classify(made)
    (only,) = [s.value for s in CoverageStatus if result.numerators.of(s)]
    return only


def reasons(made):
    return {reason.code for reason in CLASSIFIER.classify(made).reasons}


#: One charity's workers, by certificate, kind of worker, dates and request.
#: Pay is $6,000, enough for every limit.
WORKERS = {
    "no_certificate_filed_or_deemed_filed": [
        (at_a_charity(year, NO_CERTIFICATE, reaches), NOT)
        for year in (1968, 1977, 1978, 1983)
        for reaches in (REACHED, NOT_REACHED, UNKNOWN)
    ],
    "work_before_the_certificates_first_day": [
        (at_a_charity(1969, NO_CERTIFICATE, REACHED), NOT),
        (at_a_charity(1969, NO_CERTIFICATE, NOT_REACHED), NOT),
    ],
    "work_after_a_termination_took_effect": [
        (at_a_charity(1982, NO_CERTIFICATE, REACHED), NOT),
    ],
    "on_the_first_list": [
        (at_a_charity(year, FILED, REACHED), WAGE)
        for year in (1968, 1977, 1978, 1983)
    ],
    # Filed on 10 February 1970, in effect from 1967. The list of an
    # employee since 1960 came on 20 or 30 April 1970.
    "on_a_supplement_filed_by_the_end_of_the_next_month": [
        (at_a_charity(1968, FILED, REACHED), WAGE),
        (at_a_charity(1970, FILED, REACHED, months=(1, 2, 3)), WAGE),
    ],
    # The same, on a list of 1 May 1970.
    "on_a_later_supplement_before_its_quarter": [
        (at_a_charity(1968, FILED, NOT_REACHED), NOT),
        (at_a_charity(1970, FILED, NOT_REACHED, months=(1, 2, 3)), NOT),
    ],
    "on_a_later_supplement_from_its_quarter": [
        (at_a_charity(1970, FILED, REACHED, months=(4, 5, 6)), WAGE),
    ],
    # Certificates of 5 February 1979, in effect from January or April, and
    # of February 1970, in effect from 1967.
    "hired_by_the_end_of_the_filing_quarter_and_not_listed": [
        (at_a_charity(1980, FILED, NOT_REACHED), NOT),
        (at_a_charity(1969, FILED, NOT_REACHED), NOT),
        (at_a_charity(1971, FILED, NOT_REACHED), NOT),
    ],
    # Hired in March 1968, gone in December 1969. The certificate of
    # February 1970 is in effect from 1967.
    "gone_on_the_filing_day_with_the_taxes_paid_and_a_request": [
        (at_a_charity(1969, FILED, NOT_REACHED, "section_105b"), WAGE),
    ],
    "gone_on_the_filing_day_without_a_valid_request": [
        (at_a_charity(1969, FILED, NOT_REACHED), NOT),
    ],
    # Hired on 2 April 1979, or gone in 1975 and hired again on 1 May 1979.
    "hired_or_hired_again_after_the_filing_quarter": [
        (at_a_charity(1979, FILED, REACHED, months=(5, 6)), WAGE),
        (at_a_charity(1980, FILED, REACHED), WAGE),
        (at_a_charity(1971, FILED, REACHED), WAGE),
    ],
    "deemed_certificate_with_the_taxes_paid_for_the_worker": [
        (at_a_charity(1975, DEEMED, REACHED), WAGE),
        (at_a_charity(1980, DEEMED, REACHED), WAGE),
        # The period ended on 31 December 1976.
        (at_a_charity(1977, DEEMED, REACHED, months=(2, 3)), WAGE),
        # A period without a break from 1969 on.
        (at_a_charity(1969, DEEMED, REACHED), WAGE),
        (at_a_charity(1972, DEEMED, REACHED), WAGE),
    ],
    # The period ended on 31 December 1975.
    "deemed_certificate_after_payments_ended_before_october_1976": [
        (at_a_charity(1976, TAKEN_OUT, months=(4, 5)), NOT),
        (at_a_charity(1977, TAKEN_OUT, months=(1, 2, 3)), NOT),
        (
            at_a_charity(
                1976, TAKEN_OUT, request="section_312c", months=(4, 5)
            ),
            WAGE,
        ),
    ],
    # Hired in 1975. The charity has paid since January 1974, but never for
    # anybody hired after March 1974.
    "deemed_certificate_and_nothing_paid_for_later_hires": [
        (at_a_charity(1975, TAKEN_OUT), NOT),
        (at_a_charity(1977, TAKEN_OUT, months=(1, 6)), NOT),
        (at_a_charity(1975, TAKEN_OUT, request="section_312c"), WAGE),
    ],
    "deemed_certificate_from_july_1977": [
        (at_a_charity(1977, DEEMED, REACHED, months=(7, 8)), WAGE),
        (at_a_charity(1978, DEEMED, REACHED), WAGE),
        (at_a_charity(1983, DEEMED, REACHED), WAGE),
    ],
    # A janitor since 1960 at a charity that pays from January 1970 and
    # never for him. A typist of 1977 at one whose certificate is deemed
    # filed on 1 April 1978.
    "deemed_certificate_and_an_old_employee_never_paid_for": [
        (at_a_charity(1975, DEEMED, NOT_REACHED), NOT),
        (at_a_charity(1977, DEEMED, NOT_REACHED), NOT),
        (at_a_charity(1980, DEEMED, NOT_REACHED), NOT),
    ],
    # Work of early 1973. The certificate deemed filed on 1 April 1978 is in
    # effect from 1 July 1973 at the earliest.
    "before_a_deemed_certificate_with_the_taxes_refunded": [
        (at_a_charity(1973, BEFORE_K5, request="section_3"), WAGE),
        (at_a_charity(1973, BEFORE_K5), NOT),
    ],
    "deemed_filed_on_1_april_1978_with_the_taxes_once_paid": [
        (at_a_charity(1974, DEEMED, REACHED), WAGE),
        (at_a_charity(1978, DEEMED, REACHED), WAGE),
    ],
    "deemed_filed_on_1_april_1978_and_hired_from_july": [
        (at_a_charity(1978, DEEMED, REACHED, months=(7, 8)), WAGE),
        (at_a_charity(1980, DEEMED, REACHED), WAGE),
    ],
    "from_1984_whatever_the_certificate": [
        (at_a_charity(year, waiver, reaches), WAGE)
        for year in (1984, 2000)
        for waiver in (NO_CERTIFICATE, FILED, DEEMED)
        for reaches in (REACHED, NOT_REACHED)
    ],
}


@pytest.mark.parametrize("name", WORKERS)
def test_a_charitys_worker(name):
    for made, expected in WORKERS[name]:
        assert answer(made) == expected, (made.income_year, made.job_months)


def test_the_workers_whom_1984_leaves_to_other_rules():
    """Ministry, an electing church's work, and a nonprofit's worker whom a
    law puts under the Civil Service system. The rows leave the last one to
    those on federal workers, and the answer stays open."""
    minister = at_a_charity(2000, UNKNOWN, ministerial_service="minister")
    church = at_a_charity(
        2000, UNKNOWN, electing_church_service="electing_church"
    )
    service = at_a_charity(2000, UNKNOWN, civil_service_system_required=True)
    assert [answer(made) for made in (minister, church, service)] == [
        "covered_self_employment",
        "covered_self_employment",
        OPEN,
    ]


class TestTheCertificatesReach:
    """410(a)(8)(B)(i)-(iii), 72 Stat. 1035, "(or deemed to have been
    filed)" added by Public Law 94-563 section 1(a)."""

    def test_two_values_and_none_for_the_effective_date(self):
        """A certificate can be in effect long before it's filed. The act
        asks only for the quarter of the filing."""
        spec = FACTS["nonprofit_employee_concurrence"]
        assert set(spec.domain()) == {REACHED, NOT_REACHED}
        meanings = dict(spec.values)
        for words in ("filing quarter", "hired again", "end of the month"):
            assert words in meanings[REACHED]
        assert "end of the filing quarter" in meanings[NOT_REACHED]

    @pytest.mark.parametrize("waiver", [FILED, DEEMED])
    @pytest.mark.parametrize("year", [1968, 1975, 1977, 1978, 1983])
    def test_a_certificate_covers_nobody_it_doesnt_reach(self, year, waiver):
        assert answer(at_a_charity(year, waiver, REACHED)) == WAGE
        assert answer(at_a_charity(year, waiver, NOT_REACHED)) == NOT
        unsaid = at_a_charity(year, waiver, UNKNOWN)
        assert answer(unsaid) == OPEN
        assert ReasonCode.FACT_MISSING in reasons(unsaid)
        assert ReasonCode.LAW_OPEN not in reasons(unsaid)

    def test_a_deemed_certificate_has_a_list(self):
        """3121(k)(4)(A), 90 Stat. 2656: it's deemed accompanied by a list
        of the employees "with respect to whom the taxes ... were paid"."""
        meaning = dict(FACTS["nonprofit_coverage_waiver"].values)[DEEMED]
        assert "nonprofit_employee_concurrence" in meaning
        for row in ("nonprofit_1968_1977", "nonprofit_1978_1983"):
            for case_id, tree in CONDITIONS[row].items():
                if "deemed_certificate" in repr(tree) and "reached" in case_id:
                    assert "nonprofit_employee_concurrence" in tree.facts
            assert "deemed_waiver_unreached_employee" in CONDITIONS[row]


class TestPayThatAnActOf1977TakesOut:
    """3121(k)(4)(C), 91 Stat. 1533."""

    @pytest.mark.parametrize("waiver", [TAKEN_OUT, PARTLY_PAID])
    def test_it_ends_with_june_1977(self, waiver):
        june = at_a_charity(1977, waiver, months=(6,))
        assert ReasonCode.FACTS_CONTRADICT not in reasons(june)
        for later in (
            at_a_charity(1977, waiver, months=(7,)),
            at_a_charity(1978, waiver),
            at_a_charity(1983, waiver),
        ):
            assert ReasonCode.FACTS_CONTRADICT in reasons(later)
            assert answer(later) == OPEN

    def test_the_act_dates_the_end_of_the_payments(self):
        """1 October 1976 ends the period, and 19 October 1976 is only the
        day after which a late payment doesn't count."""
        meaning = dict(FACTS["nonprofit_coverage_waiver"].values)[TAKEN_OUT]
        for words in ("1 October 1976", "19 October 1976", "20 December 1977"):
            assert words in meaning

    def test_taxes_paid_for_some_later_hires_leave_two_readings(self):
        """Clause (ii) asks whether the taxes were paid for "individuals who
        became its employees" later, and clause (iv) forgives the unpaid
        ones. No text says whether that goes by the worker."""
        made = at_a_charity(1975, PARTLY_PAID)
        assert answer(made) == OPEN
        assert ReasonCode.LAW_OPEN in reasons(made)
        (row,) = REGISTRY.lookup("nonprofit_service", 1975)
        (case,) = [
            c
            for c in row.cases
            if c["case_id"] == "deemed_waiver_later_hires_partly_paid"
        ]
        assert case["consequence"] == "open"
        assert {each["name"] for each in case["open_alternatives"]} == {
            "worker_by_worker",
            "all_later_hires_together",
        }

    def test_both_readings_agree_on_a_request_and_on_low_pay(self):
        asked = at_a_charity(1975, PARTLY_PAID, request="section_312c")
        assert answer(asked) == WAGE
        low = at_a_charity(1975, PARTLY_PAID, cents=49_99)
        assert answer(low) == NOT
        enough = at_a_charity(1975, PARTLY_PAID, cents=50_00)
        assert answer(enough) == OPEN


class TestRequests:
    #: Which certificate each request belongs to.
    CERTIFICATES = {
        "section_312c": {TAKEN_OUT, PARTLY_PAID},
        "section_3": {BEFORE_K5},
        "section_105b": {FILED},
        "none": {
            FILED,
            DEEMED,
            TAKEN_OUT,
            PARTLY_PAID,
            BEFORE_K5,
            NO_CERTIFICATE,
        },
    }

    def test_a_request_with_another_certificate_contradicts_it(self):
        for (request, fits), waiver in itertools.product(
            self.CERTIFICATES.items(),
            FACTS["nonprofit_coverage_waiver"].domain(),
        ):
            reaches = NOT_REACHED if request == "section_105b" else REACHED
            made = at_a_charity(1973, waiver, reaches, request)
            clash = ReasonCode.FACTS_CONTRADICT in reasons(made)
            assert clash is (waiver not in fits), (request, waiver)
            if clash:
                assert answer(made) == OPEN

    def test_a_worker_whom_the_certificate_reaches_needs_no_request(self):
        """Section 105(b)(1)(A) asks for service that is excepted."""
        made = at_a_charity(1969, FILED, REACHED, "section_105b")
        assert ReasonCode.FACTS_CONTRADICT in reasons(made)

    @pytest.mark.parametrize("waiver", [TAKEN_OUT, PARTLY_PAID])
    def test_what_the_act_takes_out_is_a_reached_workers_pay(self, waiver):
        """Section 312(c)(2): service that "would constitute employment"
        without 3121(k)(4)(C)."""
        made = at_a_charity(1975, waiver, NOT_REACHED)
        assert ReasonCode.FACTS_CONTRADICT in reasons(made)

    def test_a_request_fills_in_the_only_certificate_it_fits(self):
        for request, year in (("section_105b", 1969), ("section_3", 1973)):
            made = at_a_charity(year, UNKNOWN, UNKNOWN, request)
            assert answer(made) == WAGE


class TestFiftyDollarsForAQuartersWork:
    """Former 410(a)(10)(A), 64 Stat. 497: "Service performed in any calendar
    quarter ... if the remuneration for such service is less than $50"."""

    @pytest.mark.parametrize(
        ("cents", "months", "expected", "sure"),
        [
            # The work of one quarter.
            (600_00, (2, 3), WAGE, 0),
            (50_00, (1, 2, 3), WAGE, 0),
            (50_00, (12,), WAGE, 0),
            (49_99, (1, 2, 3), NOT, 0),
            # Of two: each can hold $49.99.
            (90_00, (3, 4), OPEN, 0),
            (99_98, (3, 4), OPEN, 0),
            (99_99, (3, 4), OPEN, 50_00),
            (600_00, (3, 4), OPEN, 550_01),
            # Of three.
            (149_97, (1, 5, 9), OPEN, 0),
            (149_98, (1, 5, 9), OPEN, 50_00),
            # Of four, or of nobody knows which.
            (600_00, (1, 4, 7, 10), OPEN, 450_03),
            (600_00, UNKNOWN, OPEN, 450_03),
            (199_96, UNKNOWN, OPEN, 0),
            (199_97, UNKNOWN, OPEN, 50_00),
            (49_99, UNKNOWN, NOT, 0),
        ],
    )
    @pytest.mark.parametrize("status", [LODGE, COOPERATIVE])
    def test_a_clerk_of_1970(self, status, cents, months, expected, sure):
        made = worker(1970, cents, months=months, **status)
        assert answer(made) == expected
        found = CLASSIFIER.classify(made)
        assert found.covered_in_any_case_cents == sure

    def test_a_charitys_worker_under_a_certificate(self):
        for months, expected in (((2, 3), WAGE), ((3, 4), OPEN)):
            made = at_a_charity(1970, FILED, cents=90_00, months=months)
            assert answer(made) == expected

    def test_pay_from_the_same_employer_for_other_work(self):
        made = worker(1970, 600_00, months=(2, 3), single=False, **LODGE)
        assert answer(made) == OPEN

    def test_1978_brought_100_dollars_for_the_year(self):
        for cents, expected in ((99_99, NOT), (100_00, WAGE)):
            for months in ((2, 3), (3, 4), UNKNOWN):
                made = worker(1978, cents, months=months, **LODGE)
                assert answer(made) == expected

    def test_other_limits_go_by_the_quarter_of_payment(self):
        """Pay for February's work can come in April."""
        for facts in (
            {"work_setting": "other_nonbusiness"},
            {"work_setting": "private_home_domestic"},
        ):
            made = worker(1970, 600_00, months=(2, 3), **facts)
            found = CLASSIFIER.classify(made)
            assert answer(made) == OPEN
            assert found.covered_in_any_case_cents == 450_03


class TestThePayLimitWhateverTheCertificate:
    """The limit is that of every exempt organization: 64 Stat. 497, and from
    1978 409(a)(14)."""

    @pytest.mark.parametrize(
        ("year", "low", "enough"),
        [(1977, 49_99, 50_00), (1978, 99_99, 100_00)],
    )
    def test_low_pay_needs_no_certificate_on_record(self, year, low, enough):
        for facts in (
            (UNKNOWN, UNKNOWN, UNKNOWN),
            (FILED, UNKNOWN, "none"),
            (DEEMED, UNKNOWN, "none"),
        ):
            assert answer(at_a_charity(year, *facts, low)) == NOT
            made = at_a_charity(year, *facts, enough)
            assert answer(made) == OPEN
            assert ReasonCode.FACT_MISSING in reasons(made)

    def test_the_cases_cover_every_charitys_worker(self):
        """So the rows' residual can't be reached for one."""
        kinds = FACTS["nonprofit_coverage_waiver"].domain()
        for year, kind, reaches, request in itertools.product(
            (1975, 1980),
            kinds,
            (REACHED, NOT_REACHED),
            FACTS["nonprofit_coverage_request"].domain(),
        ):
            made = at_a_charity(year, kind, reaches, request)
            if year == 1980 and kind in (TAKEN_OUT, PARTLY_PAID):
                assert ReasonCode.FACTS_CONTRADICT in reasons(made)
                continue
            (rule,) = REGISTRY.lookup("nonprofit_service", year)
            assert Truth.TRUE in case_truths(rule, made).values()


class TestFarmersCooperatives:
    @pytest.mark.parametrize("year", range(1968, 1978))
    def test_to_1977_the_quarterly_limit_reaches_them(self, year):
        """26 CFR 31.3121(b)(10)-1(a): "or under section 521"."""
        for cents, months, expected in (
            (45_00, UNKNOWN, NOT),
            (49_99, (1, 2, 3), NOT),
            (200_00, (1, 2, 3), WAGE),
            (240_00, UNKNOWN, OPEN),
        ):
            made = worker(year, cents, months=months, **COOPERATIVE)
            assert answer(made) == expected
            assert ReasonCode.LAW_OPEN not in reasons(made)
        made = worker(year, 240_00, **COOPERATIVE)
        found = CLASSIFIER.classify(made)
        assert found.covered_in_any_case_cents == 90_03

    @pytest.mark.parametrize("year", [1978, 1983, 1984, 2023])
    def test_from_1978_pay_under_100_dollars_stays_open(self, year):
        """409(a)(14) names section 501 and 3121(a)(16) section 521 too."""
        for cents, expected in (
            (45_00, OPEN),
            (99_99, OPEN),
            (100_00, WAGE),
            (500_00, WAGE),
        ):
            made = worker(year, cents, **COOPERATIVE)
            assert answer(made) == expected
