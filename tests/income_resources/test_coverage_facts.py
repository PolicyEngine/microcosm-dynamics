"""The classifier's contract: facts, component record, results, settings.

Every component, prior and amount here is INVENTED. No test opens a survey
record or states a share of covered work.
"""

import dataclasses
import inspect
from datetime import date, timedelta
from fractions import Fraction

import pytest
from hypothesis import given
from hypothesis import strategies as st

from populace_dynamics.income_resources.coverage_facts import (
    EXCLUSIONS,
    FACTS,
    MAXIMUM_CENTS,
    PROBABILITY_DENOMINATOR,
    PURPOSES_WITHOUT_A_FACT,
    UNKNOWN,
    UNRESOLVED_REASONS,
    ClassifierSettings,
    ComponentClassification,
    ComponentError,
    CoverageContractError,
    CoverageStatus,
    CreditAndTax,
    EarningsComponent,
    FactKind,
    FactValueError,
    IncomeYearError,
    NoncoveragePrior,
    PriorError,
    PriorRoleError,
    PriorScope,
    PriorTable,
    PriorYearError,
    RareExclusionReading,
    RareExclusionRule,
    Reason,
    ReasonCode,
    RemunerationType,
    ResultError,
    SettingsError,
    SourceRole,
    StatusNumerators,
    Truth,
    UnknownExclusionError,
    UnknownFactError,
    UnknownRemunerationTypeError,
    UnsplitComponentError,
    all_true,
    any_true,
    check_income_year,
    fact_spec,
)
from populace_dynamics.income_resources.coverage_rules import (
    TRIGGER_FACTS,
    CoverageRegistryError,
)

FULL = PROBABILITY_DENOMINATOR


def component(**changes):
    fields = {
        "component_id": "INVENTED-1",
        "income_year": 2000,
        "remuneration_type": "wage",
        "amount_cents": 5_000_00,
        "all_counted_pay_of_one_employer": True,
        "job_months": UNKNOWN,
        "facts": {},
    }
    return EarningsComponent(**{**fields, **changes})


def prior(**changes):
    fields = {
        "prior_id": "INVENTED-prior",
        "source_id": "INVENTED-source",
        "role": SourceRole.PRIOR,
        "first_year": 1990,
        "last_year": 2010,
        "cell": {"government_level": "state"},
        "noncovered_numerator": 1,
        "scope": {"state_local": PriorScope.INCLUDED},
    }
    return NoncoveragePrior(**{**fields, **changes})


def recorded(spec):
    """A strategy for the values of one fact."""
    if spec.kind is FactKind.WHOLE_NUMBER:
        return st.integers(spec.minimum, spec.maximum)
    return st.sampled_from(spec.domain())


some_facts = st.sets(st.sampled_from(sorted(FACTS)), max_size=8).flatmap(
    lambda names: st.fixed_dictionaries(
        {name: recorded(FACTS[name]) for name in names}
    )
)


class TestFactList:
    def test_each_purpose_has_a_fact_or_a_reason(self):
        refined = {p for spec in FACTS.values() for p in spec.purposes}
        assert refined <= TRIGGER_FACTS
        assert not refined & PURPOSES_WITHOUT_A_FACT.keys()
        assert refined | PURPOSES_WITHOUT_A_FACT.keys() == TRIGGER_FACTS
        assert all(text.strip() for text in PURPOSES_WITHOUT_A_FACT.values())

    def test_each_fact_states_its_meaning_and_values(self):
        for name, spec in FACTS.items():
            assert spec.name == name
            assert spec.meaning.endswith(".")
            assert spec.purposes
            if spec.kind is FactKind.CATEGORY:
                assert len(spec.values) >= 2
                assert all(text.strip() for text in spec.values.values())
            else:
                assert not spec.values
            is_number = spec.kind is FactKind.WHOLE_NUMBER
            assert (spec.unit is not None) == is_number

    @pytest.mark.parametrize("name", ["", "Age", "occupations", None, 3])
    def test_a_name_off_the_list_is_an_error(self, name):
        with pytest.raises(UnknownFactError):
            fact_spec(name)

    @pytest.mark.parametrize(
        ("name", "value"),
        [
            ("citizenship", "citizen"),
            ("citizenship", True),
            ("citizenship", None),
            ("citizenship", "unknown"),
            ("tip_income", 1),
            ("tip_income", "yes"),
            ("age", True),
            ("age", -1),
            ("age", 131),
            ("age", 40.0),
            ("days_of_agricultural_work", 367),
        ],
    )
    def test_a_value_outside_the_set_is_an_error(self, name, value):
        with pytest.raises(FactValueError):
            component(facts={name: value})

    def test_a_statutory_fact_carries_the_whole_test(self):
        """Each term that 410(a)(2) and (10)(B) and 26 U.S.C. 3508 ask for."""
        nexus = FACTS["employer_school_nexus"].values["own_school_auxiliary"]
        for term in (
            "509(a)(3)",
            "exclusively for the benefit of that school",
            "to perform its functions or to carry out its purposes",
            "supervised or controlled by the school or in connection with",
        ):
            assert term in nexus
        club = FACTS["college_club_service"].values["local_club_or_chapter"]
        assert "students of the college or persons directly connected" in club
        for name, own_term in (
            ("direct_seller_contract", "consumer products"),
            ("newspaper_distributor_contract", "newspapers or shopping news"),
            ("real_estate_agent_contract", "licensed real estate agent"),
        ):
            meaning = FACTS[name].meaning
            assert own_term in meaning
            assert "Substantially all the pay" in meaning
            assert "written contract" in meaning

    def test_a_number_has_no_short_list_of_values(self):
        with pytest.raises(FactValueError):
            FACTS["age"].domain()
        assert FACTS["tip_income"].domain() == (True, False)


class TestTruth:
    def test_a_truth_is_never_a_bool(self):
        for truth in Truth:
            with pytest.raises(TypeError):
                bool(truth)
        with pytest.raises(TypeError):
            bool(UNKNOWN)
        with pytest.raises(TypeError):
            Truth.of(1)

    @given(st.lists(st.sampled_from(Truth), max_size=5))
    def test_combining_agrees_with_every_way_of_filling_unknowns(self, parts):
        def fills(rest):
            if not rest:
                return [()]
            here = (
                (True, False)
                if rest[0] is Truth.UNKNOWN
                else (rest[0] is Truth.TRUE,)
            )
            return [(v, *tail) for v in here for tail in fills(rest[1:])]

        for combine, plain in ((all_true, all), (any_true, any)):
            values = {plain(filled) for filled in fills(parts)}
            expected = (
                Truth.of(values.pop()) if len(values) == 1 else Truth.UNKNOWN
            )
            assert combine(parts) is expected


class TestComponent:
    @given(some_facts)
    def test_it_holds_every_fact_recorded_or_unknown(self, facts):
        made = component(facts=facts)
        assert made.facts.keys() == FACTS.keys()
        for name in FACTS:
            assert made.fact(name) == facts.get(name, UNKNOWN)
        assert component(facts=dict(made.facts)) == made

    def test_unknown_is_never_an_error(self):
        made = component(
            all_counted_pay_of_one_employer=UNKNOWN,
            job_months=UNKNOWN,
            facts={name: UNKNOWN for name in FACTS},
        )
        assert set(made.facts.values()) == {UNKNOWN}

    def test_a_fact_off_the_list_is_an_error_even_if_unknown(self):
        with pytest.raises(UnknownFactError):
            component(facts={"INVENTED_fact": UNKNOWN})
        with pytest.raises(UnknownFactError):
            component().fact("INVENTED_fact")

    def test_it_never_changes(self):
        given_facts = {"age": 40}
        made = component(facts=given_facts)
        given_facts["age"] = 50
        assert made.fact("age") == 40
        with pytest.raises(TypeError):
            made.facts["age"] = 50
        with pytest.raises(dataclasses.FrozenInstanceError):
            made.amount_cents = 1
        changed = made.with_facts({"age": 50, "tip_income": True})
        assert (made.fact("age"), changed.fact("age")) == (40, 50)
        assert changed.with_facts({"age": 40, "tip_income": UNKNOWN}) == made

    def test_mixed_and_unknown_types_are_refused(self):
        with pytest.raises(UnsplitComponentError):
            component(remuneration_type="mixed")
        for value in ("unknown", None, "wages", UNKNOWN):
            with pytest.raises(UnknownRemunerationTypeError):
                component(remuneration_type=value)
        for kind in RemunerationType:
            assert component(remuneration_type=kind).remuneration_type is kind

    @pytest.mark.parametrize("year", [1967, 2027, 2000.0, True, "2000"])
    def test_a_year_outside_the_rules_is_refused(self, year):
        with pytest.raises(IncomeYearError):
            component(income_year=year)
        with pytest.raises(IncomeYearError):
            check_income_year(year)

    @pytest.mark.parametrize(
        "changes",
        [
            {"component_id": " "},
            {"component_id": 7},
            {"amount_cents": 1.0},
            {"amount_cents": True},
            {"amount_cents": MAXIMUM_CENTS + 1},
            {"amount_cents": -1},
            {"all_counted_pay_of_one_employer": None},
            {"all_counted_pay_of_one_employer": 1},
            {"job_months": ()},
            {"job_months": (0,)},
            {"job_months": (13,)},
            {"job_months": (1, 1)},
            {"job_months": (True,)},
            {"job_months": None},
            {"job_months": "1"},
            {"facts": None},
        ],
    )
    def test_malformed_fields_are_refused(self, changes):
        with pytest.raises(ComponentError):
            component(**changes)

    def test_a_loss_is_self_employment_only(self):
        made = component(
            remuneration_type="self_employment", amount_cents=-100
        )
        assert made.amount_cents == -100

    @given(
        st.integers(1968, 2026),
        st.sets(st.integers(1, 12), min_size=1),
    )
    def test_spans_hold_exactly_the_days_of_the_known_months(
        self, year, months
    ):
        made = component(income_year=year, job_months=months)
        assert made.job_months == tuple(sorted(months))
        days = []
        for span in made.service_spans():
            day = span.first_day
            while day <= span.last_day:
                days.append(day)
                day += timedelta(days=1)
        first = date(year, 1, 1)
        year_days = [
            first + timedelta(days=n)
            for n in range((date(year, 12, 31) - first).days + 1)
        ]
        assert days == [day for day in year_days if day.month in months]

    def test_unknown_months_give_the_whole_year(self):
        (span,) = component().service_spans()
        assert span.first_day == date(2000, 1, 1)
        assert span.last_day == date(2000, 12, 31)


class TestResults:
    @given(st.lists(st.integers(0, FULL), min_size=3, max_size=3))
    def test_numerators_sum_exactly(self, cuts):
        a, b, c = sorted(cuts)
        parts = dict(
            zip(
                (status.value for status in CoverageStatus),
                (a, b - a, c - b, FULL - c),
                strict=True,
            )
        )
        made = StatusNumerators(**parts)
        assert sum(made.of(status) for status in CoverageStatus) == FULL
        with pytest.raises(ResultError):
            StatusNumerators(**{**parts, "noncovered": c - b + 1})

    def test_numerators_refuse_negatives_and_non_integers(self):
        good = {status.value: 0 for status in CoverageStatus}
        for changes in (
            {"covered_wage": FULL + 1, "noncovered": -1},
            {"covered_wage": float(FULL)},
            {"covered_wage": FULL - 1, "noncovered": True},
        ):
            with pytest.raises(ResultError):
                StatusNumerators(**{**good, **changes})

    def test_certain_puts_everything_on_one_status(self):
        for status in CoverageStatus:
            made = StatusNumerators.certain(status)
            assert made.of(status) == FULL

    @given(st.integers(0, FULL))
    def test_a_prior_divides_covered_and_noncovered(self, numerator):
        made = StatusNumerators.from_prior(numerator)
        assert made.noncovered == numerator
        assert made.covered_wage == FULL - numerator

    @pytest.mark.parametrize("numerator", [-1, FULL + 1, 0.5, True])
    def test_a_prior_outside_the_range_is_refused(self, numerator):
        with pytest.raises(ResultError):
            StatusNumerators.from_prior(numerator)

    def result(self, **changes):
        fields = {
            "component_id": "INVENTED-1",
            "income_year": 2000,
            "remuneration_type": RemunerationType.WAGE,
            "amount_cents": 1_000,
            "numerators": StatusNumerators.certain(CoverageStatus.UNRESOLVED),
            "reasons": (Reason(code=ReasonCode.FACT_MISSING, facts=("age",)),),
            "covered_in_any_case_cents": 0,
            "credit_and_tax": CreditAndTax.NOT_ESTABLISHED,
        }
        return ComponentClassification(**{**fields, **changes})

    def test_an_unresolved_result_says_what_is_missing(self):
        assert self.result().reasons[0].code in UNRESOLVED_REASONS
        done = (Reason(code=ReasonCode.NO_EXCLUSION_APPLIES),)
        with pytest.raises(ResultError):
            self.result(reasons=done)
        with pytest.raises(ResultError):
            self.result(reasons=())
        covered = StatusNumerators.certain(CoverageStatus.COVERED_WAGE)
        assert self.result(numerators=covered, reasons=done)

    def test_only_a_wholly_unresolved_amount_has_a_sure_part(self):
        assert self.result(covered_in_any_case_cents=999)
        for changes in (
            {"covered_in_any_case_cents": 1_000},
            {"covered_in_any_case_cents": -1},
            {"covered_in_any_case_cents": 1.0},
            {
                "covered_in_any_case_cents": 1,
                "numerators": StatusNumerators.certain(
                    CoverageStatus.COVERED_WAGE
                ),
            },
            {
                "covered_in_any_case_cents": 1,
                "numerators": StatusNumerators(
                    covered_wage=1,
                    covered_self_employment=0,
                    noncovered=0,
                    unresolved=FULL - 1,
                ),
            },
        ):
            with pytest.raises(ResultError):
                self.result(**changes)

    def test_a_result_must_say_what_is_known_of_credit_and_tax(self):
        parameter = inspect.signature(ComponentClassification).parameters[
            "credit_and_tax"
        ]
        assert parameter.default is inspect.Parameter.empty
        covered = StatusNumerators.certain(CoverageStatus.COVERED_WAGE)
        out = StatusNumerators.certain(CoverageStatus.NONCOVERED)
        said = (Reason(code=ReasonCode.CREDIT_AND_TAX_PART),)
        plain = (Reason(code=ReasonCode.NO_EXCLUSION_APPLIES),)
        for mark in CreditAndTax:
            parts = mark is not CreditAndTax.NOT_ESTABLISHED
            changes = {"credit_and_tax": mark, "numerators": covered}
            made = self.result(**changes, reasons=said if parts else plain)
            assert made.credit_and_tax is mark
            with pytest.raises(ResultError):
                self.result(**changes, reasons=plain if parts else said)
        with pytest.raises(ResultError):
            self.result(credit_and_tax="not_established")
        taxed = CreditAndTax.TAXED_NOT_CREDITED
        assert self.result(credit_and_tax=taxed, numerators=out, reasons=said)
        with pytest.raises(ResultError):
            self.result(
                credit_and_tax=CreditAndTax.CREDITED_NOT_TAXED,
                numerators=out,
                reasons=said,
            )

    def test_reasons_point_only_to_listed_things(self):
        with pytest.raises(ResultError):
            Reason(code="fact_missing")
        with pytest.raises(UnknownExclusionError):
            Reason(code=ReasonCode.FACT_MISSING, exclusion_id="INVENTED")
        with pytest.raises(UnknownFactError):
            Reason(code=ReasonCode.FACT_MISSING, facts=("INVENTED",))
        with pytest.raises(ResultError):
            Reason(code=ReasonCode.LAW_OPEN, case_id="INVENTED")


class TestSettings:
    def test_no_required_choice_has_a_default(self):
        for kind in (
            ClassifierSettings,
            RareExclusionRule,
            NoncoveragePrior,
            PriorTable,
        ):
            for parameter in inspect.signature(kind).parameters.values():
                assert parameter.default is inspect.Parameter.empty

    def test_settings_check_their_types(self):
        rule, table = RareExclusionRule.strict(), PriorTable.empty()
        made = ClassifierSettings(rule, table)
        assert made.rare_exclusions.reading is RareExclusionReading.STRICT
        for arguments in ((None, table), (rule, None), (rule, ())):
            with pytest.raises(SettingsError):
                ClassifierSettings(*arguments)

    def test_negligible_needs_an_exact_threshold(self):
        made = RareExclusionRule.negligible(Fraction(1, 1000))
        assert made.threshold == Fraction(1, 1000)
        for bad in (None, 0.001, 0, 1, Fraction(0), Fraction(1)):
            with pytest.raises(SettingsError):
                RareExclusionRule.negligible(bad)
        with pytest.raises(SettingsError):
            RareExclusionRule(RareExclusionReading.STRICT, Fraction(1, 2))
        with pytest.raises(SettingsError):
            RareExclusionRule("strict", None)


class TestPriors:
    def test_a_prior_needs_a_role_and_never_comes_from_a_check(self):
        for role in (None, "prior", SourceRole.CHECK):
            with pytest.raises(PriorRoleError):
                prior(role=role)

    def test_a_prior_needs_its_years(self):
        for years in ((None, 2000), (1967, 2000), (2000, 1990), (1990, 2027)):
            with pytest.raises(PriorYearError):
                prior(first_year=years[0], last_year=years[1])

    @pytest.mark.parametrize(
        ("changes", "error"),
        [
            ({"prior_id": ""}, PriorError),
            ({"source_id": None}, PriorError),
            ({"cell": {}}, PriorError),
            ({"cell": {"INVENTED": 1}}, UnknownFactError),
            ({"cell": {"government_level": UNKNOWN}}, FactValueError),
            ({"noncovered_numerator": FULL + 1}, PriorError),
            ({"noncovered_numerator": 0.5}, PriorError),
            ({"scope": {}}, PriorError),
            ({"scope": {"state_local": True}}, PriorError),
            ({"scope": {"state_local": PriorScope.NOT_STATED}}, PriorError),
            ({"scope": {"x": PriorScope.INCLUDED}}, UnknownExclusionError),
        ],
    )
    def test_malformed_priors_are_refused(self, changes, error):
        with pytest.raises(error):
            prior(**changes)

    def test_an_unnamed_exclusion_is_not_stated(self):
        made = prior(
            scope={
                "state_local": PriorScope.INCLUDED,
                "students": PriorScope.NOT_INCLUDED,
            }
        )
        assert made.scope_of("state_local") is PriorScope.INCLUDED
        assert made.scope_of("students") is PriorScope.NOT_INCLUDED
        for name in EXCLUSIONS.keys() - {"state_local", "students"}:
            assert made.scope_of(name) is PriorScope.NOT_STATED
        with pytest.raises(UnknownExclusionError):
            made.scope_of("INVENTED")

    def test_a_year_outside_the_prior_is_an_error(self):
        made = prior()
        assert made.numerator_for(1990) == made.numerator_for(2010) == 1
        for year in (1989, 2011):
            with pytest.raises(PriorYearError):
                made.numerator_for(year)

    def test_find_matches_recorded_facts_and_years(self):
        early = prior(prior_id="early", first_year=1980, last_year=1989)
        table = PriorTable((early, prior()))
        worker = component(facts={"government_level": "state"})
        assert table.find(worker).prior_id == "INVENTED-prior"
        assert (
            table.find(dataclasses.replace(worker, income_year=1985)) is early
        )
        assert table.find(component()) is None
        assert (
            table.find(component(facts={"government_level": "local"})) is None
        )
        with pytest.raises(PriorYearError):
            table.find(dataclasses.replace(worker, income_year=2011))
        assert PriorTable.empty().find(worker) is None

    def test_a_table_refuses_two_priors_for_one_component(self):
        teacher = prior(
            prior_id="teachers",
            cell={"occupation": "school_teacher"},
        )
        with pytest.raises(PriorError):
            PriorTable((prior(), teacher))
        with pytest.raises(PriorError):
            PriorTable((prior(), prior()))
        with pytest.raises(PriorError):
            PriorTable([prior()])
        local = prior(prior_id="local", cell={"government_level": "local"})
        assert len(PriorTable((prior(), local)).priors) == 2


class TestWordsThatCarryARule:
    """Whoever records a fact reads only its meaning."""

    @pytest.mark.parametrize(
        ("name", "value", "words"),
        [
            # 26 U.S.C. 3121(k)(4)(C)(ii) and (iii).
            (
                "nonprofit_coverage_waiver",
                "deemed_certificate_inapplicable",
                (
                    "ended before 1 October 1976, and the pay came after it",
                    "or the worker was hired after the filing quarter",
                    "paid the taxes in that period for nobody hired after it",
                ),
            ),
            # 5 U.S.C. 5351(2).
            (
                "federal_service_kind",
                "hospital_student",
                (
                    "student nurse, dietitian, physical therapist or "
                    "occupational therapist",
                    "hospital, clinic, or medical or dental laboratory",
                    "whom the head of the agency designated",
                    "intern or resident isn't one",
                ),
            ),
            # Public Law 97-116 sections 2(a) and 21(b)(1).
            (
                "visa_status",
                "f1",
                ("To 31 May 1982 it held vocational students too",),
            ),
            ("visa_status", "m1", ("begins on 1 June 1982",)),
            # 42 U.S.C. 418(b)(5).
            (
                "government_level",
                "federal",
                ("National Guard technician", "record state"),
            ),
        ],
    )
    def test_the_meaning_states_it(self, name, value, words):
        meaning = FACTS[name].values[value]
        for each in words:
            assert each in meaning


class TestExclusions:
    def test_steps_run_in_order_with_a_clause_each(self):
        steps = [row.step for row in EXCLUSIONS.values()]
        assert steps == sorted(steps)
        assert set(steps) == set(range(1, 8))
        for name, row in EXCLUSIONS.items():
            assert row.exclusion_id == name
            assert "42 U.S.C." in row.clause
            assert row.families and row.summary


def test_errors_are_caller_errors():
    assert not issubclass(CoverageContractError, CoverageRegistryError)
    assert issubclass(UnknownFactError, LookupError)
    for error in (FactValueError, ComponentError, IncomeYearError):
        assert issubclass(error, ValueError)
        assert issubclass(error, CoverageContractError)
