"""Price a household for one month, and keep its records with the answer.

``beneficiary_type.py`` and other modules read a household's records together
with what the payment rules in ``track_b/gross_benefits.py`` pay on them. If a
caller could hand over both, records that were changed after the pricing would
get the old amounts. So :class:`PricedHousehold` takes only what the rules
need, and works out their answer itself.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from fractions import Fraction
from types import MappingProxyType

from populace_dynamics.ss.params import SSAParameters
from populace_dynamics.track_b import gross_benefits as g

__all__ = ["PricedHousehold", "PricedHouseholdError"]


class PricedHouseholdError(ValueError):
    """Stop at inputs that describe no legal household.

    The message never names a person. The payment rules' own message can, so
    it isn't printed. It stays in ``__context__``.
    """


@dataclass(frozen=True)
class PricedHousehold:
    """Hold one household's inputs for a month and the rules' answer to them.

    The inputs are those of
    :func:`~populace_dynamics.track_b.gross_benefits.household_benefits_after_deductions`.
    Without deductions, its answer is the one of ``household_benefits``.
    ``worker_deductions`` gives, by family member, what the worker's earnings
    take from that member's benefit. The rules don't take what the earnings
    test withholds from the worker's own benefit, so it isn't here.

    ``outcome`` holds the benefits or the rules' refusal. Nobody can pass it
    in, and ``dataclasses.replace`` prices again.

    The mappings are read-only copies. The parameters are shared with other
    households, so they mustn't change afterwards. Records and family members
    stand in the order of their identifiers, because the rules name the first
    refusal that they meet. This holds against assignment and against
    ``replace``, not against code that writes past a frozen object.

    The month is priced by itself. A total that 42 U.S.C. 403(a)(5) protects
    from an earlier month needs the rules' ``SavingsClauseGuard``, which this
    class doesn't take.
    """

    records: Mapping[str, g.HouseholdRecord]
    payment_month: g.YearMonth
    params: SSAParameters
    deductions: Mapping[str, g.BenefitDeduction] = field(default_factory=dict)
    households: Mapping[str, str] = field(default_factory=dict)
    worker_deductions: Mapping[str, Fraction] = field(default_factory=dict)
    outcome: g.FamilyOutcome = field(init=False)

    def __post_init__(self):
        held = {}
        for name in (
            "records",
            "deductions",
            "households",
            "worker_deductions",
        ):
            value = getattr(self, name)
            if not isinstance(value, Mapping):
                raise PricedHouseholdError(f"{name} must be a mapping")
            held[name] = dict(value)
        held["records"] = _in_order(held["records"])
        for name in held:
            object.__setattr__(self, name, MappingProxyType(held[name]))
        try:
            outcome = g.evaluate_family(
                "household",
                1,
                lambda: g.household_benefits_after_deductions(
                    payment_month=self.payment_month,
                    params=self.params,
                    **held,
                ),
            )
        except g.InvalidFamilyInput:
            raise PricedHouseholdError(
                "the payment rules find these inputs invalid"
            ) from None
        _check_own_benefits(self.records)
        object.__setattr__(self, "outcome", outcome)


def _in_order(records: dict) -> dict:
    """Records and their members, sorted by identifier.

    What isn't a record or an identifier stays, and the rules refuse it.
    """
    ordered = {
        key: (
            replace(
                record,
                beneficiaries=tuple(
                    sorted(
                        record.beneficiaries,
                        key=lambda row: row.beneficiary_id,
                    )
                ),
            )
            if type(record) is g.HouseholdRecord
            and type(record.beneficiaries) is tuple
            and all(
                type(row) is g.Beneficiary and type(row.beneficiary_id) is str
                for row in record.beneficiaries
            )
            else record
        )
        for key, record in records.items()
    }
    if all(type(key) is str for key in ordered):
        return dict(sorted(ordered.items()))
    return ordered


def _check_own_benefits(records: Mapping[str, g.HouseholdRecord]) -> None:
    """Require one own benefit a person, whichever records name them.

    The payment rules compare a member's own benefit only with a record of
    their own. A member on two records gets a refusal, which would keep both
    versions. A record without an own benefit says that there is none, as it
    does to the rules. The rules compare the birth years themselves.
    """
    declared: dict[str, set] = {}
    for record in records.values():
        for member in record.beneficiaries:
            own = member.own_benefit
            declared.setdefault(member.beneficiary_id, set()).add(
                None
                if own is None
                else (
                    own.kind,
                    own.pia,
                    own.reduction_months,
                    own.delayed_credit_months,
                )
            )
    several = sum(len(benefits) > 1 for benefits in declared.values())
    if several:
        raise PricedHouseholdError(
            "people whose own benefit differs between two records: "
            f"{several}"
        )
