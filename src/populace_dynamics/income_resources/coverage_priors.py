"""Reading the prior table, and saying when a prior may stand in.

A prior is a sourced probability that a wage in one cell isn't covered. It
stands in for facts that nobody recorded, never for a fact that somebody
did, and never for a question of law. ``coverage_facts`` defines the types;
this module reads them from records and applies them. It holds no prior and
names no source: every prior is the caller's.

Reading
-------

``read_prior_table`` takes plain records, such as parsed JSON. A record
gives every field of ``PRIOR_FIELDS`` and no other, and its ``scope`` says
of every exclusion whether the source's noncovered share includes it:
``included``, ``not_included`` or ``not_stated``. Nothing has a default, so
an exclusion that nobody looked up can't pass for one that the source
leaves out.

Applying
--------

``use_prior`` takes the standing of every exclusion under the component's
own facts and the law. In order:

1. An established exclusion decides. No prior is applied.
2. If every exclusion is ruled out, nothing is open and no prior is needed.
3. An exclusion with a question that no prior can answer keeps the
   component unresolved: an open question of law, a missing rule, a disputed
   date, or pay that isn't recorded by period or by employer. The caller
   says so even if a fact is missing too.
4. The one prior whose cell the component records is looked up. With none,
   the component stays unresolved.
5. The prior is applied only if it includes every exclusion that's still
   open. One that it doesn't include, or doesn't state, keeps the component
   unresolved.
6. The prior is kept out if it includes an exclusion that the facts rule
   out. Its share counts workers whom that exclusion takes out, so it's too
   large for this one. No rule here makes it smaller.

Invariants (property tests in ``tests/income_resources``):

* A record with a missing, extra or malformed field is refused, and so are
  a source marked as a check, years outside 1968-2026, two priors that can
  fit one component, and a numerator that isn't an integer over 2**20.
* A prior is applied only if no exclusion is established, at least one is
  open, and the prior includes each open one and none that's ruled out.
  Then, and only then, the result has numerators.
* A component whose cell has priors, none of them for its income year, is
  an error if a prior is needed and no error otherwise.
* Raising a prior's noncovered numerator never raises the covered one.
* The order of the exclusions never changes the outcome.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from enum import Enum
from typing import Any

from populace_dynamics.income_resources.coverage_facts import (
    EXCLUSIONS,
    PROBABILITY_DENOMINATOR,
    ComponentError,
    EarningsComponent,
    NoncoveragePrior,
    PriorError,
    PriorRoleError,
    PriorScope,
    PriorTable,
    PriorYearError,
    Reason,
    ReasonCode,
    RemunerationType,
    SettingsError,
    SourceRole,
    StatusNumerators,
    UnknownExclusionError,
)

#: The fields of a prior's record. All are required. The denominator is
#: there so that a numerator over anything but 2**20 can't pass for one.
PRIOR_FIELDS = (
    "prior_id",
    "source_id",
    "role",
    "first_year",
    "last_year",
    "cell",
    "noncovered_numerator",
    "probability_denominator",
    "scope",
)


def _scope(prior_id: object, raw: object) -> dict[str, PriorScope]:
    if not isinstance(raw, Mapping):
        raise PriorError(f"{prior_id}: scope must be an object")
    unknown = [name for name in raw if name not in EXCLUSIONS]
    if unknown:
        raise UnknownExclusionError(
            f"{prior_id}: not listed exclusions: {unknown!r}"
        )
    missing = [name for name in EXCLUSIONS if name not in raw]
    if missing:
        raise PriorError(
            f"{prior_id}: say of each exclusion whether it's included: "
            f"{', '.join(missing)}"
        )
    allowed = {scope.value: scope for scope in PriorScope}
    for name, value in raw.items():
        if type(value) is not str or value not in allowed:
            raise PriorError(f"{prior_id}: {name}: not a scope: {value!r}")
    return {name: allowed[raw[name]] for name in EXCLUSIONS}


def read_prior(record: Mapping[str, Any]) -> NoncoveragePrior:
    """Read one prior from a record that gives every field."""
    if not isinstance(record, Mapping):
        raise PriorError("a prior's record must be an object")
    prior_id = record.get("prior_id")
    if "role" not in record:
        raise PriorRoleError(f"{prior_id}: a prior needs a role")
    if not {"first_year", "last_year"} <= record.keys():
        raise PriorYearError(f"{prior_id}: a prior needs its years")
    if record.keys() != set(PRIOR_FIELDS):
        wrong = sorted(map(str, record.keys() ^ set(PRIOR_FIELDS)))
        raise PriorError(
            f"{prior_id}: missing or unknown fields: {', '.join(wrong)}"
        )
    roles = {role.value: role for role in SourceRole}
    role = record["role"]
    if type(role) is not str or role not in roles:
        raise PriorRoleError(f"{prior_id}: not a role: {role!r}")
    denominator = record["probability_denominator"]
    if type(denominator) is not int or denominator != PROBABILITY_DENOMINATOR:
        raise PriorError(f"{prior_id}: probabilities are over 2**20")
    return NoncoveragePrior(
        prior_id=record["prior_id"],
        source_id=record["source_id"],
        role=roles[role],
        first_year=record["first_year"],
        last_year=record["last_year"],
        cell=record["cell"],
        noncovered_numerator=record["noncovered_numerator"],
        scope=_scope(prior_id, record["scope"]),
    )


def read_prior_table(records: Iterable[Mapping[str, Any]]) -> PriorTable:
    """Read a prior table. An empty one takes an explicit empty list."""
    if isinstance(records, (str, bytes, Mapping)) or not isinstance(
        records, Iterable
    ):
        raise PriorError("a prior table is a list of records")
    return PriorTable(tuple(read_prior(record) for record in records))


class ExclusionStanding(str, Enum):
    """Where one exclusion stands before any prior is looked at.

    The caller applies the rare-exclusion rule first and gives its reason.
    """

    #: The facts establish that it applies.
    ESTABLISHED = "established"
    #: The facts or the law show that it doesn't.
    RULED_OUT = "ruled_out"
    #: The caller's rule for rare exclusions treats it as not applying. The
    #: facts don't rule it out, so a prior may still include it.
    SET_ASIDE = "set_aside"
    #: The facts make it rare but don't rule it out.
    UNLIKELY = "unlikely"
    #: A fact that decides it isn't recorded.
    UNKNOWN = "unknown"
    #: It has a question that no prior can answer, or would have one for some
    #: value of an unrecorded fact: the registry leaves the law open or has
    #: no rule, the rules of the year disagree, or the pay of a period or of
    #: an employer isn't recorded. A prior measures a share of workers.
    LAW_OPEN = "law_open"


class PriorOutcome(str, Enum):
    """What a prior did for a component."""

    EXCLUSION_ESTABLISHED = "exclusion_established"
    NOTHING_OPEN = "nothing_open"
    APPLIED = "applied"
    UNRESOLVED = "unresolved"


@dataclass(frozen=True, kw_only=True)
class PriorUse:
    """The outcome, the prior looked up, its numerators and the reasons.

    ``prior`` is the prior whose cell fits, whether or not it could be
    applied, and None if none was looked up or none fits. ``numerators`` is
    None unless the prior was applied.
    """

    outcome: PriorOutcome
    prior: NoncoveragePrior | None
    numerators: StatusNumerators | None
    reasons: tuple[Reason, ...]


def _check_standings(
    standings: Mapping[str, ExclusionStanding],
) -> dict[str, ExclusionStanding]:
    if not isinstance(standings, Mapping):
        raise SettingsError("give the standing of every exclusion")
    unknown = [name for name in standings if name not in EXCLUSIONS]
    if unknown:
        raise UnknownExclusionError(f"not listed exclusions: {unknown!r}")
    missing = [name for name in EXCLUSIONS if name not in standings]
    if missing:
        raise SettingsError(f"no standing for {', '.join(missing)}")
    for name, value in standings.items():
        if type(value) is not ExclusionStanding:
            raise SettingsError(f"{name}: not a standing: {value!r}")
    return {name: standings[name] for name in EXCLUSIONS}


def _reason(
    code: ReasonCode, exclusion_id: str, detail: str | None = None
) -> Reason:
    return Reason(
        code=code,
        exclusion_id=exclusion_id,
        clause=EXCLUSIONS[exclusion_id].clause,
        detail=detail,
    )


_OPEN_CODES = {
    ExclusionStanding.UNLIKELY: ReasonCode.EXCLUSION_NOT_RULED_OUT,
    ExclusionStanding.UNKNOWN: ReasonCode.FACT_MISSING,
}


def use_prior(
    table: PriorTable,
    component: EarningsComponent,
    standings: Mapping[str, ExclusionStanding],
) -> PriorUse:
    """Say whether a prior decides a wage, and which one.

    ``standings`` must name every exclusion. Reasons come in the order of
    ``EXCLUSIONS``. A prior that would be needed but whose years leave out
    the component's raises ``PriorYearError``.

    The prior's numerator is used as it stands or not at all: if the facts
    rule out one of the exclusions that it includes, the outcome is
    ``UNRESOLVED`` with ``PRIOR_INCLUDES_RULED_OUT``. The
    noncovered share goes to ``noncovered`` as the source gives it: whether
    excluded pay is covered as self-employment is the caller's question.
    """
    if type(table) is not PriorTable:
        raise PriorError("give a PriorTable; an empty one must be explicit")
    if component.remuneration_type is not RemunerationType.WAGE:
        raise ComponentError("a prior applies to a wage")
    checked = _check_standings(standings)

    def named(*wanted: ExclusionStanding) -> list[str]:
        return [name for name, value in checked.items() if value in wanted]

    def unresolved(
        reasons: Iterable[Reason], prior: NoncoveragePrior | None = None
    ) -> PriorUse:
        return PriorUse(
            outcome=PriorOutcome.UNRESOLVED,
            prior=prior,
            numerators=None,
            reasons=tuple(reasons),
        )

    established = named(ExclusionStanding.ESTABLISHED)
    if established:
        return PriorUse(
            outcome=PriorOutcome.EXCLUSION_ESTABLISHED,
            prior=None,
            numerators=None,
            reasons=tuple(
                _reason(ReasonCode.EXCLUSION_ESTABLISHED, name)
                for name in established
            ),
        )
    law_open = named(ExclusionStanding.LAW_OPEN)
    if law_open:
        return unresolved(
            _reason(ReasonCode.LAW_OPEN, name) for name in law_open
        )
    waiting = named(ExclusionStanding.UNLIKELY, ExclusionStanding.UNKNOWN)
    if not waiting:
        return PriorUse(
            outcome=PriorOutcome.NOTHING_OPEN,
            prior=None,
            numerators=None,
            reasons=(Reason(code=ReasonCode.NO_EXCLUSION_APPLIES),),
        )
    prior = table.find(component)
    if prior is None:
        return unresolved(
            _reason(ReasonCode.NO_PRIOR_FITS, name) for name in waiting
        )
    blocked = []
    for name in waiting:
        scope = prior.scope_of(name)
        if scope is PriorScope.NOT_STATED:
            code = ReasonCode.PRIOR_SCOPE_NOT_STATED
        elif scope is PriorScope.NOT_INCLUDED:
            code = _OPEN_CODES[checked[name]]
        else:
            continue
        blocked.append(
            _reason(code, name, f"Prior {prior.prior_id}: {scope.value}.")
        )
    blocked += [
        _reason(
            ReasonCode.PRIOR_INCLUDES_RULED_OUT,
            name,
            f"Prior {prior.prior_id} includes it, and the facts rule it out.",
        )
        for name in named(ExclusionStanding.RULED_OUT)
        if prior.scope_of(name) is PriorScope.INCLUDED
    ]
    if blocked:
        return unresolved(blocked, prior)
    return PriorUse(
        outcome=PriorOutcome.APPLIED,
        prior=prior,
        numerators=StatusNumerators.from_prior(
            prior.numerator_for(component.income_year)
        ),
        reasons=tuple(
            _reason(ReasonCode.PRIOR_APPLIED, name, f"Prior {prior.prior_id}.")
            for name in waiting
        ),
    )
