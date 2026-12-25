"""Benefits in the reference year under the law's own rules.

The calculator of the 2010 tests (``cola_track_a/benefits.py``) differs
from the law in ways that its finished runs keep.
:class:`CurrentCalculator` is that calculator with the rules of
``benefit_rules``, and :func:`current_benefit_rows` gives rows with the
same columns as ``reference_benefit_rows``. New runs take these.

* **Months.** The cut or the credits go by the month of the claim, which
  the claiming step by months writes (``claim_age_months`` and
  ``claim_at_fra``). A claim before the start of which only the year is
  known counts from the birthday, with the label
  ``CLAIM_AT_BIRTHDAY_MONTH``; so does a death, with
  ``DEATH_AT_BIRTHDAY_MONTH``. An award counts from the birthday in its
  year. Births on 1 January belong to the year before (20 CFR
  404.2(c)(4)), if the state holds ``birth_month`` and ``birth_day``.
* **Pay** comes as a ``Career`` of ``career_coverage``, never as the
  cohort's own careers, in which an unknown year is zero. Without a
  ``Career`` there is no amount. ``known_no_pay`` is a true zero: no
  benefit of their own, and a spouse's or widow's part as usual.
* **Years behind the PIA** follow 42 U.S.C. 415(b)(2)(A), also after a
  disability award and a death before 62. Pay counts to the year before
  the reference year, the year of the award or the year of death.
* **Who is insured** is the caller's function, asked for the month of the
  claim (fully insured), of the award (disability) and of an unclaimed
  worker's death (fully insured). No: no benefit on that record. Unknown:
  no amount. It is asked too for people who were in payment at the start,
  when somebody else's amount rests on their record. Nobody is asked about
  an opening amount, which was observed. Months after full retirement age
  earn credits only from the first insured one on (402(w)(2)(B)(i)).
* **Insured only after the claim.** The caller names what happens then;
  the one rule so far is :data:`CLAIMS_AGAIN_WHEN_INSURED`. The insured
  function is asked month by month, and the claim counts from the first
  yes, because nobody is entitled before it (402(a)). If an unknown month
  comes first, or no birth month dates the first yes, there is no amount.
* **Paid on another record at the start.** Whether these people had claimed
  on their own record too wasn't recorded. Births from 2 January 1954 on
  who got a spouse's benefit from 62 or later claimed both at once
  (402(r)). For the others a widow gets an amount only if it is the same
  without a claim and with one at 62; otherwise ``own_claim_unknown``.
* **An ended disability** leaves no amount on the record, for the worker
  and for a widow (``ended_disability``): its years don't count among the
  elapsed years (415(b)(2)(B)(iii)), and no rule here takes them out.

Every such case is counted once a person; :data:`COUNTED` lists the names.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Mapping
from dataclasses import replace
from fractions import Fraction
from typing import Any

import pandas as pd

from populace_dynamics import scenario_benefits as sb
from populace_dynamics.benefit_rules import (
    CLAIM_AT_BIRTHDAY_MONTH,
    DEATH_AT_BIRTHDAY_MONTH,
    BenefitRuleError,
    InsuredAnswer,
    InsuredFunction,
    InsuredTest,
    ask_insured,
    birthday_month,
    disabled_after_claim_factor,
    retired_factor,
    spouse_excess,
    survivor_span,
    unclaimed_death_factor,
)
from populace_dynamics.career_coverage import (
    Career,
    NoCareer,
    NoCareerReason,
)
from populace_dynamics.cola_track_a.benefits import (
    FIRST_ORACLE_ELIGIBILITY_YEAR,
    BenefitContext,
    PiaRecord,
    StateLookups,
    _Calculator,
)
from populace_dynamics.cola_track_a.config import LevelPolicy, RegisteredRow
from populace_dynamics.engine.loop import ProjectionResult
from populace_dynamics.estimates.ledgers import floor_to_dime
from populace_dynamics.ss import benefits, statutory_aime

__all__ = [
    "CLAIMS_AGAIN_WHEN_INSURED",
    "CLAIMS_MOVED_MONTHS",
    "COUNTED",
    "CREDITS_COUNTED_AT_ONCE",
    "RULES",
    "CurrentCalculator",
    "current_benefit_rows",
]

#: Named in the counters, so nobody takes these rows for the older ones.
RULES = "rules_current_benefits"
#: People who weren't insured at their claim file again in the first month
#: in which they are. An assumption, so the caller has to name it.
CLAIMS_AGAIN_WHEN_INSURED = "claims_again_when_insured"
#: Credits earned in the year of filing are paid from the next January, or
#: at 70 at once (20 CFR 404.313(c)(3)). A yearly amount pays them at once.
CREDITS_COUNTED_AT_ONCE = "CREDITS_COUNTED_AT_ONCE"
#: Beside the counter of moved claims: by how many months, added up.
CLAIMS_MOVED_MONTHS = "claims_moved_months"
#: Counters of people, beside those of the calculator below. The first
#: four are labels: the person has an amount.
COUNTED = (
    CLAIM_AT_BIRTHDAY_MONTH,
    DEATH_AT_BIRTHDAY_MONTH,
    CREDITS_COUNTED_AT_ONCE,
    "claims_moved_to_insured",
    # No benefit: the answer was no.
    "not_insured",
    "not_disability_insured",
    # No amount: the answer was unknown, or no at the claim, and nobody can
    # name the first month with a yes.
    "insured_unknown",
    "insured_only_after_the_claim",
    # No amount: whether or when they claimed isn't known.
    "claim_unknown",
    # No widow's part: it rests on whether the dead had claimed on their
    # own record. Counts the widow or widower.
    "own_claim_unknown",
    # No amount on this record.
    "ended_disability",
    # No career, by reason.
    *(f"no_career_{reason.value}" for reason in NoCareerReason),
)

_MONTHS = 12
_AGE_62 = 62 * _MONTHS
_AGE_70 = 70 * _MONTHS
_CLAIM_COLUMNS = ("claim_age_months", "claim_at_fra")
#: 402(r): births from here on, by :meth:`CurrentCalculator._birth`, claim
#: their own benefit with a spouse's. A birth on 1 January 1954 is older.
_FIRST_DEEMED_BIRTH_YEAR = 1954
_COPY_MARKS = ("support_clone_index", "support_channel")
_SOURCE = "source_person_id"
_AT_START_ON_ANOTHER = ("survivor", "spouse", "other", "unclassified")
_SPOUSE = "spouse"


def _year(value: Any) -> int | None:
    return None if pd.isna(value) else int(value)


def _whole_month(value: Any) -> int | None:
    """A month of age, or ``None``; a part of a month is refused."""
    month = _year(value)
    if month is not None and month != value:
        raise BenefitRuleError(
            "MONTHS_NOT_WHOLE", "claim_age_months must be a whole number"
        )
    return month


class CurrentCalculator(_Calculator):
    """The per-person calculator with the law's rules.

    ``careers`` maps a person to a ``Career`` or a ``NoCareer``;
    ``insured`` answers yes, no or unknown; ``insured_after_claim`` names
    the rule for people insured only later. None has a default.
    """

    def __init__(
        self,
        context: BenefitContext,
        row: RegisteredRow,
        lookups: StateLookups,
        counters: Counter,
        *,
        careers: Mapping[int, Career | NoCareer],
        insured: InsuredFunction,
        insured_after_claim: str,
    ) -> None:
        super().__init__(context, row, lookups, counters, {})
        missing = [c for c in _CLAIM_COLUMNS if c not in lookups.last.columns]
        if missing:
            raise BenefitRuleError(
                "CLAIM_MONTH_MISSING",
                f"the state has no {', '.join(missing)}: claims need the "
                "step that draws months",
            )
        if insured_after_claim != CLAIMS_AGAIN_WHEN_INSURED:
            raise BenefitRuleError(
                "INSURED_AFTER_CLAIM_UNNAMED",
                "insured_after_claim must name a rule: "
                f"{CLAIMS_AGAIN_WHEN_INSURED!r}",
            )
        self._known_careers = careers
        self.insured = insured
        self._counted: set[tuple[str, int]] = set()
        #: The years of claims that count from a later month.
        self._first_claim_years: dict[int, int] = {}

    def _count(self, name: str, person_id: int) -> bool:
        """Count a person once, however often a record is asked for."""
        if (name, person_id) in self._counted:
            return False
        self._counted.add((name, person_id))
        self.counters[name] += 1
        return True

    def _count_moved(self, person_id: int, months: int) -> None:
        if self._count("claims_moved_to_insured", person_id):
            self.counters[CLAIMS_MOVED_MONTHS] += months

    # ---- pay ----------------------------------------------------------
    def _history(self, person_id: int) -> Mapping[int, float]:
        raise BenefitRuleError(
            "CAREER_WITHOUT_RULE",
            "the cohort's careers read an unknown year as zero pay",
        )

    def _career(self, person_id: int) -> Career | NoCareer:
        career = self._known_careers.get(person_id)
        if (
            not isinstance(career, Career | NoCareer)
            or career.person.person_id != person_id
        ):
            raise BenefitRuleError(
                "CAREER_WITHOUT_RULE",
                "each person needs a Career or NoCareer of their own from "
                "career_coverage",
            )
        return career

    def _level(
        self,
        person_id: int,
        tag: str,
        year: int,
        policy: LevelPolicy | None,
        *,
        event: int | None = None,
    ) -> tuple[float | None, str]:
        """The PIA at eligibility in ``year``.

        ``event`` is the year of the disability award or of the death.
        """
        if (
            year < FIRST_ORACLE_ELIGIBILITY_YEAR
            or policy is LevelPolicy.EXCLUDE
        ):
            return super()._level(person_id, tag, year, policy)
        career = self._career(person_id)
        if isinstance(career, NoCareer):
            self._count(f"no_career_{career.reason.value}", person_id)
            if career.reason is NoCareerReason.KNOWN_NO_PAY:
                return 0.0, "known_no_pay"
            return None, career.reason.value
        state = self.lookups.last.loc[person_id]
        if _year(state["di_recovery_year"]) is not None:
            self._count("ended_disability", person_id)
            return None, "ended_disability"
        dates = {}
        # The reference year's own pay counts from the next January.
        last = self.ctx.config.reference_year - 1
        if tag == "di":
            dates, last = {"disability_year": event}, event
        elif tag == "death_before_eligibility":
            dates, last = {"death_year": event}, event
        elif event is not None:
            last = min(last, event)
        key = (person_id, tag, year, event)
        if key not in self.cache:
            # Years to 1950 are no computation base years (415(b)(2)(B)(ii)).
            history = {
                y: pay for y, pay in career.years.items() if 1950 < y <= last
            }
            self.cache[key] = benefits.pia(
                statutory_aime.aime(
                    history,
                    self._birth(person_id),
                    self.ctx.params,
                    **dates,
                ),
                year,
                self.ctx.params,
            )
        return self.cache[key], f"statutory_years_{tag}"

    # ---- months and insured status ------------------------------------
    def _birth(self, person_id: int) -> int:
        """The birth year for the law: 1 January belongs to the year before."""
        birth = int(self.statics.at[person_id, "birth_year"])
        state = self.lookups.last.loc[person_id]
        month, day = state.get("birth_month"), state.get("birth_day")
        on_first = _year(month) == 1 and _year(day) == 1
        return birth - on_first

    def _claim_month(
        self, person_id: int, state: Any, claim_year: int
    ) -> tuple[int, bool]:
        """The month of age at the claim, and whether it came at FRA."""
        birth = self._birth(person_id)
        fra = self.ctx.params.fra_months(birth)
        months, at_fra = (
            _whole_month(state["claim_age_months"]),
            state["claim_at_fra"],
        )
        if months is None and claim_year == _year(state["di_conversion_year"]):
            # The conversion is the claim, and it comes at FRA.
            return fra, True
        before_start = claim_year <= self.ctx.cohort.start_year
        if pd.isna(at_fra) and before_start and months is None:
            at_fra = False
        if pd.isna(at_fra):
            raise BenefitRuleError(
                "CLAIM_MONTH_MISSING", "claim_at_fra is missing for a claim"
            )
        if at_fra:
            if months not in (None, fra):
                raise BenefitRuleError(
                    "AT_FRA_BUT_ANOTHER_MONTH",
                    "a claim at full retirement age has another month",
                )
            return fra, True
        if months is not None:
            return months, False
        if not before_start:
            raise BenefitRuleError(
                "CLAIM_MONTH_MISSING", "a claim of the run has no month"
            )
        self._count(CLAIM_AT_BIRTHDAY_MONTH, person_id)
        return max(_AGE_62, birthday_month(birth, claim_year)), False

    def _ask(
        self, person_id: int, month: int, test: InsuredTest
    ) -> InsuredAnswer:
        answer = ask_insured(self.insured, person_id, month, test)
        if answer is InsuredAnswer.UNKNOWN:
            self._count("insured_unknown", person_id)
        return answer

    @staticmethod
    def _after_answer(record: PiaRecord, answer: InsuredAnswer) -> PiaRecord:
        """No is a PIA of zero, unknown a PIA of none."""
        if answer is InsuredAnswer.NO:
            return replace(
                record, eligibility_pia=0.0, level_basis="not_insured"
            )
        return replace(
            record, eligibility_pia=None, level_basis="insured_unknown"
        )

    # ---- PIA records --------------------------------------------------
    def worker_record(self, person_id: int, state: Any) -> PiaRecord | None:
        """The person's own worker PIA in ``state``, if they have one."""
        opener = self.ctx.cohort.opening.get(person_id)
        status = str(self.statics.at[person_id, "opening_status"])
        birth = self._birth(person_id)
        converted = _year(state["di_conversion_year"]) is not None
        if bool(state["di_entitled"]) or converted:
            if (
                status == "disabled_worker"
                and _year(state["di_recovery_year"]) is None
            ):
                award = (
                    opener.clock_year if opener else self.ctx.cohort.start_year
                )
                entitlement = opener.entitlement_year if opener else award
            else:
                award = entitlement = _year(state["di_award_year"])
                if award is None:
                    raise ValueError(
                        f"person {person_id} is DI-origin without an award "
                        "year"
                    )
            record = self._di_record(person_id, award, entitlement, converted)
            if record is not None:
                return record
        if status in _AT_START_ON_ANOTHER:
            return None
        eligibility = birth + _AGE_62 // _MONTHS
        claim_year = None
        if pd.isna(state["claimed"]):
            # Unknown, unless the person was too young to claim.
            if eligibility > self._last_year(person_id):
                return None
        elif not state["claimed"]:
            return None
        else:
            claim_year = _year(state["claim_year"])
            if claim_year is None and opener is not None:
                claim_year = opener.entitlement_year
        if claim_year is None:
            self._count("claim_unknown", person_id)
            return self._retired(person_id, eligibility, None, 1.0)
        return self._claimed_record(person_id, state, claim_year)

    def _claimed_record(
        self, person_id: int, state: Any, claim_year: int
    ) -> PiaRecord:
        """The old-age record of somebody who claimed in ``claim_year``."""
        birth = self._birth(person_id)
        eligibility = birth + _AGE_62 // _MONTHS
        claim, at_fra = self._claim_month(person_id, state, claim_year)
        claim_year = max(claim_year, eligibility)
        fra = self.ctx.params.fra_months(birth)
        month, answer = self._entitled_from(
            person_id, claim, self._last_month(person_id)
        )
        counted = month
        if month is None:
            counted = claim
            if answer is InsuredAnswer.NO:
                self._count("not_insured", person_id)
        elif month > claim:
            year = self._calendar_year(person_id, month)
            if year is None:
                self._count("insured_only_after_the_claim", person_id)
                answer = InsuredAnswer.UNKNOWN
            else:
                self._count_moved(person_id, month - claim)
                self._first_claim_years[person_id] = claim_year
                claim_year = year
            # Entitled at once, so no month after FRA earns credits.
            counted, at_fra = min(month, fra), False
        elif not at_fra:
            counted = self._credited_until(person_id, month)
            if counted is None:
                counted, answer = month, InsuredAnswer.UNKNOWN
        factor = float(
            retired_factor(
                counted,
                at_fra=at_fra,
                birth_year=birth,
                params=self.ctx.params,
            )
        )
        if answer is not InsuredAnswer.YES:
            return self._after_answer(
                self._retired(person_id, claim_year, None, factor), answer
            )
        if (
            claim_year == self.ctx.config.reference_year
            and fra < counted < _AGE_70
        ):
            self._count(CREDITS_COUNTED_AT_ONCE, person_id)
        pia = self._level(
            person_id,
            "retirement",
            eligibility,
            None,
            event=self.lookups.death_year(person_id),
        )
        return self._retired(person_id, claim_year, pia, factor)

    def _last_year(self, person_id: int) -> int:
        """The year of death, or the reference year."""
        death = self.lookups.death_year(person_id)
        return self.ctx.config.reference_year if death is None else death

    def _last_month(self, person_id: int) -> int:
        """The last month of age that may count.

        That of December of the reference year, or, as elsewhere here, the
        birthday in the year of death.
        """
        birth, last = self._birth(person_id), self._last_year(person_id)
        month = birthday_month(birth, last)
        if self.lookups.death_year(person_id) is not None:
            return month
        return month + _MONTHS - 1 - (self._month_of_birth(person_id) or 0)

    def _month_of_birth(self, person_id: int) -> int | None:
        """0 for January; for the law, 1 January belongs to December."""
        state = self.lookups.last.loc[person_id]
        month, day = _year(state.get("birth_month")), state.get("birth_day")
        if month is None:
            return None
        return (month - 1 - (_year(day) == 1)) % _MONTHS

    def _calendar_year(self, person_id: int, month: int) -> int | None:
        """The year of a month of age, or ``None`` if two are possible."""
        born = self._month_of_birth(person_id)
        years = {
            self._birth(person_id) + (start + month) // _MONTHS
            for start in (range(_MONTHS) if born is None else (born,))
        }
        return years.pop() if len(years) == 1 else None

    def _first_insured(
        self, person_id: int, first: int, last: int
    ) -> tuple[int | None, InsuredAnswer]:
        """The first month with a yes, unless an unknown one comes before."""
        for month in range(first, last + 1):
            answer = ask_insured(
                self.insured, person_id, month, InsuredTest.FULLY
            )
            if answer is not InsuredAnswer.NO:
                known = answer is InsuredAnswer.YES
                return month if known else None, answer
        return None, InsuredAnswer.NO

    def _entitled_from(
        self, person_id: int, claim: int, last: int
    ) -> tuple[int | None, InsuredAnswer]:
        """The month from which a claim counts, up to ``last``."""
        answer = self._ask(person_id, claim, InsuredTest.FULLY)
        if answer is not InsuredAnswer.NO:
            return claim if answer is InsuredAnswer.YES else None, answer
        month, answer = self._first_insured(person_id, claim + 1, last)
        if answer is InsuredAnswer.UNKNOWN:
            self._count("insured_only_after_the_claim", person_id)
        return month, answer

    def _credited_until(self, person_id: int, month: int) -> int | None:
        """``month``, brought forward by the uninsured months after FRA.

        ``None`` if some of these months are unknown.
        """
        fra = self.ctx.params.fra_months(self._birth(person_id))
        end = min(month, _AGE_70)
        if end <= fra:
            return month
        first, answer = self._first_insured(person_id, fra, end)
        if answer is InsuredAnswer.UNKNOWN:
            self._count("insured_unknown", person_id)
            return None
        return fra if first is None else fra + end - first

    def _retired(
        self,
        person_id: int,
        entitlement_year: int,
        level: tuple[float | None, str] | None,
        factor: float,
    ) -> PiaRecord:
        pia, level_basis = level or (None, "claim_unknown")
        return PiaRecord(
            person_id=person_id,
            kind="retired",
            component="retired_worker",
            basis=sb.EligibilityBasis.AGE_62,
            eligibility_year=self._birth(person_id) + _AGE_62 // _MONTHS,
            entitlement_year=entitlement_year,
            eligibility_pia=pia,
            claim_age_factor=factor,
            level_basis=level_basis,
        )

    def _di_record(
        self, person_id: int, onset: int, entitlement: int, converted: bool
    ) -> PiaRecord | None:
        """The disability record, or ``None`` if insured status forbids it.

        The caller then reads the person as if there had been no award.
        """
        birth = self._birth(person_id)
        state = self.lookups.last.loc[person_id]
        month = birthday_month(birth, onset)
        # At 62 or later the PIA already runs from the year of turning 62;
        # the award year stays the entitlement year.
        eligibility = min(onset, birth + _AGE_62 // _MONTHS)
        record = PiaRecord(
            person_id=person_id,
            kind="converted" if converted else "disabled",
            component="retired_worker" if converted else "disabled_worker",
            basis=sb.EligibilityBasis.DI_ONSET,
            eligibility_year=eligibility,
            entitlement_year=entitlement,
            eligibility_pia=None,
            claim_age_factor=1.0,
            level_basis="claim_unknown",
        )
        answer = self._ask(person_id, month, InsuredTest.DISABILITY)
        if answer is InsuredAnswer.NO:
            self._count("not_disability_insured", person_id)
            return None
        if answer is InsuredAnswer.UNKNOWN:
            return self._after_answer(record, answer)
        claimed, claim_year = state["claimed"], _year(state["claim_year"])
        if pd.isna(claimed) or (claimed and claim_year is None):
            self._count("claim_unknown", person_id)
            return record
        claim = None
        if claimed and claim_year <= onset:
            claim = self._claim_month(person_id, state, claim_year)[0]
            if claim < month:
                first, answer = self._entitled_from(
                    person_id, claim, month - 1
                )
                if answer is InsuredAnswer.UNKNOWN:
                    return self._after_answer(record, answer)
                if first is not None and first > claim:
                    self._count_moved(person_id, first - claim)
                claim = first
        pia, level_basis = self._level(
            person_id,
            "di",
            eligibility,
            self.ctx.config.di_benefit_level,
            event=onset,
        )
        factor = disabled_after_claim_factor(
            claim, month, birth_year=birth, params=self.ctx.params
        )
        return replace(
            record,
            eligibility_pia=pia,
            claim_age_factor=float(factor),
            level_basis=level_basis,
        )

    def deceased_records(self, person_id: int) -> tuple[PiaRecord, ...]:
        """The deceased worker's PIA from the last state before death.

        Two records if nobody knows whether the person had claimed: without
        a claim, which leaves most, and after one at 62, which leaves least.
        """
        death = self.lookups.death_year(person_id)
        if death is None:
            raise ValueError(f"person {person_id} is not a projected decedent")
        state = self.lookups.last.loc[person_id]
        record = self.worker_record(person_id, state)
        if record is not None:
            return (record,)
        birth = self._birth(person_id)
        month = birthday_month(birth, death)
        old_enough = month >= _AGE_62
        status = str(self.statics.at[person_id, "opening_status"])
        claim_unknown = old_enough and status in _AT_START_ON_ANOTHER
        if (
            claim_unknown
            and status == _SPOUSE
            and birth >= _FIRST_DEEMED_BIRTH_YEAR
        ):
            start = _year(state["claim_year"])
            # Before 62, with a child in care, 402(r) doesn't apply.
            if start is not None and birthday_month(birth, start) >= _AGE_62:
                return (self._claimed_record(person_id, state, start),)
        record = PiaRecord(
            person_id=person_id,
            kind=(
                "deceased_unentitled"
                if old_enough
                else "deceased_before_eligibility"
            ),
            component="retired_worker",
            basis=(
                sb.EligibilityBasis.AGE_62
                if old_enough
                else sb.EligibilityBasis.DEATH_BEFORE_ELIGIBILITY
            ),
            eligibility_year=min(death, birth + _AGE_62 // _MONTHS),
            entitlement_year=None,
            eligibility_pia=None,
            claim_age_factor=1.0,
            level_basis="claim_unknown",
        )
        answer = self._ask(person_id, month, InsuredTest.FULLY)
        if answer is not InsuredAnswer.YES:
            if answer is InsuredAnswer.NO:
                self._count("not_insured", person_id)
            return (self._after_answer(record, answer),)
        factor = Fraction(1)
        if old_enough:
            self._count(DEATH_AT_BIRTHDAY_MONTH, person_id)
            counted = self._credited_until(person_id, month)
            if counted is None:
                return (self._after_answer(record, InsuredAnswer.UNKNOWN),)
            factor = unclaimed_death_factor(
                counted, birth_year=birth, params=self.ctx.params
            )
        pia, level_basis = self._level(
            person_id,
            "retirement" if old_enough else "death_before_eligibility",
            record.eligibility_year,
            (
                None
                if old_enough
                else self.ctx.config.preeligibility_death_level
            ),
            event=death,
        )
        record = replace(
            record,
            eligibility_pia=pia,
            claim_age_factor=float(factor),
            level_basis=level_basis,
        )
        if not claim_unknown:
            return (record,)
        at_62 = retired_factor(
            _AGE_62, at_fra=False, birth_year=birth, params=self.ctx.params
        )
        return record, replace(record, claim_age_factor=float(at_62))

    def deceased_record(self, person_id: int) -> PiaRecord | None:
        """The one record of :meth:`deceased_records`.

        Without an amount if there are two.
        """
        first, *others = self.deceased_records(person_id)
        if not others:
            return first
        return replace(
            first, eligibility_pia=None, level_basis="own_claim_unknown"
        )

    # ---- people -------------------------------------------------------
    def projected_person(
        self, person_id: int, state: Any
    ) -> tuple[dict[str, tuple[float, float]], int | None]:
        components, count = super().projected_person(person_id, state)
        # A record that pays nothing makes nobody a worker beneficiary.
        return {
            name: value for name, value in components.items() if any(value)
        }, count

    def _spouse_excess(
        self, person_id: int, state: Any, own: PiaRecord
    ) -> tuple[float, float] | None:
        spouse_id = _year(state["spouse_person_id"])
        for name, unlinked in (
            ("spouse_unlinked", spouse_id is None),
            (
                "spouse_outside_roster",
                spouse_id not in self.ctx.cohort.roster_ids,
            ),
            (
                "spouse_rostered_but_absent",
                spouse_id is None or not self.lookups.alive(spouse_id),
            ),
        ):
            if unlinked:
                self.counters[name] += 1
                return None
        worker = self.worker_record(
            spouse_id, self.lookups.final.loc[spouse_id]
        )
        if worker is None:
            return None
        if worker.eligibility_pia is None:
            self.counters["spouse_worker_level_unavailable"] += 1
            return None
        # A spouse's part starts with the first claim, insured or not.
        own_claim = self._first_claim_years.get(
            person_id, self._own_claim_year(own, state)
        )
        if own_claim is None:
            self.counters["spouse_own_claim_year_missing"] += 1
            return None
        birth = self._birth(person_id)
        entitlement = max(own_claim, worker.entitlement_year)
        if entitlement > self.ctx.config.reference_year:
            return None
        # From the own claim, or the birthday in the year in which the
        # worker's entitlement follows it.
        month = (
            self._claim_month(person_id, state, own_claim)[0]
            if entitlement == own_claim
            else birthday_month(birth, entitlement)
        )
        if month < _AGE_62:
            self.counters["spouse_entitlement_before_62"] += 1
            return None
        worker_start = self._exposure_start(worker, entitlement)
        own_start = self._exposure_start(own)
        if worker_start is None or own_start is None:
            return None
        params, year = self.ctx.params, self.payment_year
        early = max(0, params.fra_months(birth) - month)
        amounts = []
        for worker_pia, own_pia in zip(
            self._pia_paths(worker, worker_start),
            self._pia_paths(own, own_start),
            strict=True,
        ):
            paid, without = (
                floor_to_dime(own_pia[year] * factor)
                for factor in (
                    own.claim_age_factor,
                    min(1.0, own.claim_age_factor),
                )
            )
            amounts.append(
                floor_to_dime(
                    spouse_excess(
                        worker_pia[year],
                        own_pia[year],
                        paid,
                        without,
                        early,
                        params,
                    )
                )
            )
        if amounts[0] <= 0:
            return None
        self.counters["spouse_excess_paid"] += 1
        return amounts[0], amounts[1]

    def _widow_excess(
        self,
        person_id: int,
        state: Any,
        own: PiaRecord | None,
        own_paths: tuple[dict[int, float], dict[int, float]] | None,
    ) -> tuple[tuple[float, float], int] | None:
        deceased_id = _year(state["late_spouse_person_id"])
        widowhood = _year(state["widowhood_year"])
        if deceased_id is None or widowhood is None:
            self.counters["widow_without_linked_deceased"] += 1
            return None
        if deceased_id not in self.ctx.cohort.roster_ids:
            self.counters["widow_deceased_outside_roster"] += 1
            return None
        if self.lookups.death_year(deceased_id) != widowhood:
            self.counters["widow_death_year_disagrees_with_roster"] += 1
            return None
        birth, params = self._birth(person_id), self.ctx.params
        first = params.survivor_earliest_claim_age
        entitlement = max(widowhood, birth + first)
        if entitlement > self.ctx.config.reference_year:
            return None
        records = self.deceased_records(deceased_id)
        deceased = records[0]
        if deceased.eligibility_pia is None:
            self.counters["widow_deceased_level_unavailable"] += 1
            return None
        start = self._exposure_start(deceased, entitlement)
        if start is None:
            return None
        # The same cut at 60, spread over the span of this birth year.
        span = survivor_span(birth, params)
        own_span = replace(params, survivor_reduction_period_months=span)
        early = max(0, span - _MONTHS * (entitlement - birth - first))
        year = self.payment_year
        paths = self._pia_paths(deceased, start)
        possible = set()
        for record in records:
            excess = []
            for index, pia in enumerate(paths):
                paid = 0.0 if own_paths is None else own_paths[index][year]
                payable = floor_to_dime(
                    benefits.widow_benefit(
                        paid,
                        pia[year],
                        early,
                        record.claim_age_factor,
                        own_span,
                    )
                )
                excess.append(payable - paid)
            possible.add(tuple(excess))
        if len(possible) > 1:
            self._count("own_claim_unknown", person_id)
            return None
        if excess[0] <= 0:
            return None
        self.counters["aged_widow_excess_paid"] += 1
        return (excess[0], excess[1]), self.reduced_count(
            deceased.eligibility_year, start
        )


def _source_persons(persons: pd.DataFrame) -> pd.Series | None:
    """``source_person_id`` by person, if the start table has it."""
    if _SOURCE not in persons.columns:
        if any(mark in persons.columns for mark in _COPY_MARKS):
            raise BenefitRuleError(
                "SOURCE_PERSON_MISSING",
                "the start table holds copies of respondents and no "
                "source_person_id",
            )
        return None
    if persons[_SOURCE].isna().any():
        raise BenefitRuleError(
            "SOURCE_PERSON_MISSING",
            "source_person_id is missing in some rows of the start table",
        )
    return persons.set_index("person_id")[_SOURCE]


def current_benefit_rows(
    result: ProjectionResult,
    *,
    draw: int,
    row: RegisteredRow,
    context: BenefitContext,
    careers: Mapping[int, Career | NoCareer],
    insured: InsuredFunction,
    insured_after_claim: str,
    lookups: StateLookups | None = None,
) -> tuple[list[dict[str, Any]], Counter]:
    """One row per person alive in the reference year with a benefit.

    The columns are those of ``reference_benefit_rows``, and
    ``source_person_id`` if the start table has it. ``context.cohort``
    gives the people and the opening amounts; its careers aren't read.
    The counters hold :data:`RULES` and count people by :data:`COUNTED`.
    """
    sources = _source_persons(context.cohort.persons)
    if lookups is None:
        lookups = StateLookups(result, context.config.reference_year)
    counters: Counter = Counter({RULES: 1})
    calculator = CurrentCalculator(
        context,
        row,
        lookups,
        counters,
        careers=careers,
        insured=insured,
        insured_after_claim=insured_after_claim,
    )
    rows = []
    for person_id in sorted(int(pid) for pid in lookups.final.index):
        state = lookups.final.loc[person_id]
        statics = context.cohort.persons_by_id.loc[person_id]
        opener = context.cohort.opening.get(person_id)
        receipt = statics["ss_receipt_opening"]
        recovered = _year(state["di_recovery_year"]) is not None
        if opener is None and not pd.isna(receipt) and bool(receipt):
            counters["opening_recipient_without_record"] += 1
        if opener is not None and not (
            opener.status == "disabled_worker" and recovered
        ):
            components, count = calculator.opening_person(opener, state)
            basis = "opening_stock"
        else:
            if opener is not None:
                counters["opening_di_basis_ended_by_recovery"] += 1
            components, count = calculator.projected_person(person_id, state)
            basis = "projected"
        base = sum(value[0] for value in components.values())
        reform = sum(value[1] for value in components.values())
        if base <= 0:
            continue
        if reform <= 0:
            raise ValueError(
                f"person {person_id} has a positive baseline and no reform "
                "benefit; fixed-path membership would differ"
            )
        counters[f"beneficiaries_{basis}"] += 1
        if (
            basis == "opening_stock"
            and opener.entitlement_clamped
            and row.exposure_clock is sb.ExposureClock.ENTITLEMENT
        ):
            counters["beneficiaries_opening_entitlement_clamped"] += 1
        if pd.isna(receipt):
            counters["beneficiaries_ss_opening_year_unobserved"] += 1
        rows.append(
            {
                "draw": int(draw),
                "person_id": person_id,
                "family_unit_id": int(statics["family_unit_id"]),
                "weight": float(state["weight"]),
                "birth_year": int(state["birth_year"]),
                "beneficiary_base": True,
                "beneficiary_reform": True,
                "benefit_base": _MONTHS * base,
                "benefit_reform": _MONTHS * reform,
                "benefit_components": {
                    name: {
                        "base": _MONTHS * value[0],
                        "reform": _MONTHS * value[1],
                    }
                    for name, value in components.items()
                },
                "basis": basis,
                "reduced_increases": count,
            }
        )
        if sources is not None:
            rows[-1]["source_person_id"] = sources.at[person_id]
    return rows, counters
