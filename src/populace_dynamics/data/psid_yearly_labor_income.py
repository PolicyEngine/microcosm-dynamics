"""Work out a person's yearly labor income from PSID's fields.

PSID use follows the project's data-access record. This module opens no
survey record: the caller passes each field's token as text. The fields
and formulas come from
:mod:`populace_dynamics.data.psid_yearly_labor_income_registry`.

A result holds the dollars that pass, the dollars that are refused with a
reason, and an account that ties both to the fields. The module doesn't
say whether pay is a wage or in kind, or whether Social Security covers it.

Invariants
----------

* **Nothing is lost or repeated.** Passed plus refused dollars equal the
  total plus the dollars beside it, exactly. Each money field passes or is
  refused in one place. A total that equals its parts is accounted for by
  them, and does neither. A joint amount with listed shares does neither
  unless a share has only an added-sample code. Its shares are taken as
  accounting for it, and the two aren't compared.
* **Arithmetic is exact.** Every amount is a field, or a sum or difference
  of the fields it names. All of it is ``Decimal``. No amount is scaled,
  split, annualized or made from a rate or bracket.
* **No mixed amount passes.** A total without dollar parts, a bracket, an
  amount for both people, an amount whose owner isn't settled and an
  added-sample code always end in refusals. What a mixed total hides never
  changes what passes.
* **A top or bottom code never passes as exact.** Its amount says "at
  least" or "at most". A sum or difference takes this from each term that
  has such a code, turned round for a term that it subtracts. If the two
  kinds meet, it says "above or below". A field named only as ``inside`` a
  refusal isn't a term, so its code has no effect there.
* **Some refusals have no dollars.** A bracket, a missing answer and an
  added-sample code give no amount and no bound. That includes a bracket
  whose code says there was none. If such a field lies inside a refused
  total, that refusal names it.
* **An accuracy code is only a flag.** It never changes an amount, a
  refusal or a reason.
* **A fact about an amount holds for every field in it.** Merged amounts
  keep an owner, year, kind or flag only if each one has it. Cautions name
  their variable, so all of them stay.

Rules for a total with dollar parts
-----------------------------------

* If the parts equal the total, they pass.
* If they fall short, they pass and the difference is refused.
* If they exceed the total for certain, none passes and the whole total is
  refused. A top code in the total, or a bottom code in a part, leaves
  this open, so the parts then pass and the signed difference is refused.
* If the total or one of its dollar parts holds an added-sample code, none
  of them passes. Such a code in a field beside the total withholds that
  field alone.
* The 1997 total has cents, so a small difference there has a rule of its
  own, set out below.
* If the entry leaves open whether the total holds a part, that part's
  pay might lie outside the total. Unless the part is zero, the refused
  dollars then say "at least", even when the total equals its parts. If a
  top-coded part is subtracted, they say "above or below". If the whole
  total is refused, no part is subtracted, and they say "at least".

Small differences in 1997
-------------------------

The 1997 total has cents, and its parts are whole dollars. No entry
explains the rounding. A whole-dollar part can differ from the true amount
by less than a dollar, whichever way it was rounded. So parts that exceed
the total by less than a dollar for each part that isn't zero might not
exceed it in truth.

That is a tolerance for the comparison and doesn't explain the difference.
The total also counts lodging, which no part shows, and might leave out
other job pay.

* If the total and its parts differ by less than that, either way, all the
  parts pass. Each has the caution "difference consistent with whole-dollar
  rounding", and the signed difference is refused with that reason. A part
  that is zero has the caution too, because it was compared as well.
* If they don't differ, or differ by that much or more, the rules above
  hold. They also hold if the total or a part has an added-sample, top or
  bottom code.

Two limits of these rules
-------------------------

* **Brackets aren't compared with the total.** From wave 1970 to 1975,
  wages pass even if the bracketed parts show that the total is too small.
* **Only a person's total is compared with its parts.** From wave 1993 the
  table also lists some farm, business, gardening and roomers' amounts both
  whole and in parts. If the two differ, no result says so.

A joint amount and its shares
-----------------------------

In 1997 the added sample has the couple's business income but not each
person's share of it. If a share has the added-sample code, the couple's
result refuses the joint amount, less any share that has dollars. In every
other family this module takes the shares as accounting for it. It has no
effect there, even if the shares add up to another amount.

Every amount is taken as earned in the income year that the wave asks
about, which each amount flags.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from decimal import Context, Decimal, Inexact, localcontext

from populace_dynamics.data.psid_yearly_labor_income_registry import (
    Field,
    Formula,
    LaborIncomeError,
    WaveFields,
    registered_waves,
    verify_wave_setup,
    wave_fields,
)

__all__ = [
    "Account",
    "Amount",
    "Decoded",
    "LaborIncomeError",
    "PersonYear",
    "Refusal",
    "Term",
    "TotalCheck",
    "Unresolved",
    "decode",
    "family_years",
    "merge_amounts",
    "money_fields",
    "person_year",
    "registered_waves",
    "unresolved_pay",
    "verify_wave_setup",
    "wave_fields",
]

REFERENCE_PERSON = "reference person"
SPOUSE = "spouse"
COUPLE = "couple"
#: The owner of an amount whose entry names the reference person, but
#: doesn't settle whether it covers both people. The couple's result has it.
UNSETTLED_OWNER = "reference person or couple"
#: The results that together use each of a wave's money fields once.
ROLES: tuple[str, ...] = (REFERENCE_PERSON, SPOUSE, COUPLE)

# What a token says.
REPORTED = "reported"
TOP_CODE = "top code"
BOTTOM_CODE = "bottom code"
DOLLAR_OR_LESS = "one dollar or less"
MISSING_ANSWER = "missing answer"
ADDED_SAMPLE = "added sample"
WILD_CODE = "wild code"
PLAIN_CODE = "code"

# How an amount relates to the true one.
EXACT = "exact"
AT_LEAST = "at least"
AT_MOST = "at most"
UNBOUNDED = "above or below"

# Why dollars don't pass.
MIXED_TOTAL = "mixed total"
UNEXPLAINED_REMAINDER = "unexplained remainder"
NET_LOSS = "net loss that the total doesn't show"
CODED_REMAINDER = "remainder of a top, bottom or low code"
PARTS_EXCEED_TOTAL = "parts exceed the total"
#: Also the caution on each part that passes beside such a difference. It
#: says what could explain the difference, not what does.
WHOLE_DOLLAR_ROUNDING = "difference consistent with whole-dollar rounding"
COUPLES_AMOUNT = "a couple's amount"
OWNER_NOT_SETTLED = "owner not settled"
BRACKET = "bracket"
OTHER_MEMBER = "other family member"
#: Every reason, in the order that :func:`unresolved_pay` reports them.
REASONS: tuple[str, ...] = (
    MIXED_TOTAL,
    UNEXPLAINED_REMAINDER,
    NET_LOSS,
    CODED_REMAINDER,
    PARTS_EXCEED_TOTAL,
    WHOLE_DOLLAR_ROUNDING,
    COUPLES_AMOUNT,
    OWNER_NOT_SETTLED,
    BRACKET,
    MISSING_ANSWER,
    ADDED_SAMPLE,
    OTHER_MEMBER,
)

# How a total compares with its parts.
NO_DOLLAR_PARTS = "no dollar parts"
EQUAL = "equal"
REMAINDER_REFUSED = "remainder refused"
TOTAL_REFUSED = "total refused"

#: The flag on every amount, because no field says when the work was done.
ASSUMED_EARNED = "assumed earned in the year reported"

_ZERO = Decimal(0)
_WHOLE = re.compile(r"-?[0-9]+")
# Without its decimal point, a number could mean dollars or cents.
_CENTS = re.compile(r"-?[0-9]*\.[0-9]{2}")
_BESIDE = ("beside total", "bracket beside total", "reported bracket")
_FLIPPED = {AT_LEAST: AT_MOST, AT_MOST: AT_LEAST}
_IF_UNSPLIT = "couple if unsplit"


@dataclass(frozen=True, slots=True)
class Decoded:
    """What one token says. ``dollars`` is null unless it's an amount."""

    field: str
    variable: str
    state: str
    code: int | None
    dollars: Decimal | None
    bound: str | None


@dataclass(frozen=True, slots=True)
class Term:
    """A field in an amount, with the sign it carries there."""

    field: str
    variable: str
    sign: int


@dataclass(frozen=True, slots=True)
class Amount:
    """Dollars that pass, with the facts that hold for all of them.

    ``cautions`` pairs a variable with a code's meaning, a point from the
    registry or the 1997 rounding caution. ``accuracy`` pairs a variable
    with its accuracy code, or null if the caller didn't pass one.
    """

    owner: str | None
    income_year: int | None
    kind: str | None
    dollars: Decimal
    bound: str
    terms: tuple[Term, ...]
    flags: tuple[str, ...]
    cautions: tuple[tuple[str, str], ...]
    accuracy: tuple[tuple[str, int | None], ...]


@dataclass(frozen=True, slots=True)
class Refusal:
    """Dollars that don't pass, and why.

    ``dollars`` is null where the fields give no amount. ``bound`` says
    whether a code, or a part that the total may leave out, makes the true
    dollars more or less. ``inside`` names fields whose pay lies in the
    refused dollars, or can't be told from them, and that no other amount
    or refusal holds.
    """

    reason: str
    owner: str
    income_year: int
    dollars: Decimal | None
    bound: str | None
    terms: tuple[Term, ...]
    inside: tuple[str, ...]
    cautions: tuple[tuple[str, str], ...]


@dataclass(frozen=True, slots=True)
class TotalCheck:
    """How a total compares with its parts: total less parts.

    ``bound`` is that of the refused remainder. If the whole total is
    refused, ``bound`` comes from the top and bottom codes alone.
    """

    total: str
    outcome: str
    difference: Decimal | None
    bound: str | None


@dataclass(frozen=True, slots=True)
class Account:
    """What the fields hold, and where it went.

    ``held`` is the total plus the dollars beside it. A joint amount counts
    there without the shares that a person's own result holds.
    ``without_dollars`` names the fields among them that give no amount.
    """

    held: Decimal
    passed: Decimal
    refused: Decimal
    without_dollars: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class PersonYear:
    """One person's labor income in one income year.

    The role "couple" holds what PSID gives only for both people together,
    and an amount whose owner isn't settled. ``left_to_couple`` names those
    fields on each person's own result. In 1997 "couple_business" is among
    them only if one of that person's own shares has the added-sample code.
    """

    wave: int
    income_year: int
    role: str
    record: str | int | None
    formula: Formula | None
    check: TotalCheck | None
    amounts: tuple[Amount, ...]
    refusals: tuple[Refusal, ...]
    left_to_couple: tuple[str, ...]
    account: Account


@dataclass(frozen=True, slots=True)
class Unresolved:
    """Refused dollars for one reason, gains and losses apart.

    ``without_dollars`` counts the refusals that have no amount.
    """

    reason: str
    gains: Decimal
    losses: Decimal
    bound: str
    without_dollars: int


def _listed(source: WaveFields, name: str) -> Field:
    if type(name) is not str or name not in source.fields:
        raise LaborIncomeError(f"PSID {source.wave}: unlisted field")
    return source.fields[name]


def _add(values: Iterable[Decimal]) -> Decimal:
    """Add without rounding, whatever context the caller has set."""

    with localcontext(Context(prec=60, traps=[Inexact])):
        return sum(values, _ZERO)


def _joint_bound(bounds: Iterable[str]) -> str:
    """Return how a sum relates to the true one, from its terms' bounds."""

    inexact = set(bounds) - {EXACT}
    if not inexact:
        return EXACT
    return inexact.pop() if len(inexact) == 1 else UNBOUNDED


def _signed(dollars: Decimal, bound: str, sign: int) -> tuple[Decimal, str]:
    if sign == 1:
        return dollars, bound
    return dollars.copy_negate(), _FLIPPED.get(bound, bound)


def _decode(wave: int, item: Field, token: str) -> Decoded:
    where = f"PSID {wave}, {item.field}"
    codes = item.codes
    if not item.in_dollars and not (codes.listed or codes.missing):
        raise LaborIncomeError(f"{where}: the table lists no codes for it")
    if type(token) is not str:
        raise LaborIncomeError(f"{where}: a token must be text")
    if len(token) > item.width:
        raise LaborIncomeError(f"{where}: the token is wider than its columns")
    text = token.strip(" ")
    pattern = _CENTS if item.unit == "dollars and cents" else _WHOLE
    if not pattern.fullmatch(text):
        raise LaborIncomeError(f"{where}: blank or malformed token")
    value = Decimal(text)

    def result(state, dollars=None, bound=None, code=None):
        return Decoded(item.field, item.variable, state, code, dollars, bound)

    undocumented = value in codes.unprinted or (
        value == 0 and text.startswith("-")
    )
    if not undocumented:
        for state, listed in (
            (WILD_CODE, codes.wild),
            (MISSING_ANSWER, codes.missing),
            (ADDED_SAMPLE, (codes.sample,)),
        ):
            if value in listed:
                return result(state, code=int(value))
    if item.in_dollars:
        if value == codes.top:
            return result(TOP_CODE, value, AT_LEAST)
        if value == codes.bottom:
            return result(BOTTOM_CODE, value, AT_MOST)
        if value == codes.dollar_or_less:
            return result(DOLLAR_OR_LESS, value, AT_MOST)
        undocumented = (
            undocumented
            or (value < 0 and not codes.negative)
            or (codes.top is not None and value > codes.top)
            or (codes.bottom is not None and value < codes.bottom)
        )
        if not undocumented:
            return result(REPORTED, value, EXACT)
    elif not undocumented and value in codes.listed:
        return result(PLAIN_CODE, code=int(value))
    raise LaborIncomeError(f"{where}: undocumented code")


def decode(wave: int, field: str, token: str) -> Decoded:
    """Say what one field's token means.

    ``token`` is the text in the field's columns, with or without its
    padding spaces. A blank, a token that isn't a plain number, and a code
    that the table doesn't document all raise. So does an amount without
    its two decimals, in a field with cents, and any answer to a question or
    count whose codes the table doesn't list.

    An amount that fits the columns, lies within the top and bottom codes
    and has an allowed sign reads as exact. That is an assumption where the
    entry shows no such amount, as with large losses in a field that has no
    lowest code.

    Raises:
        LaborIncomeError: If the wave, field or token isn't allowed.
    """

    source = wave_fields(wave)
    return _decode(wave, _listed(source, field), token)


def _role(role: str) -> str:
    if type(role) is not str or role not in ROLES:
        raise LaborIncomeError("the role must be one of the listed ones")
    return role


def money_fields(wave: int, role: str) -> tuple[str, ...]:
    """Name the fields that :func:`person_year` needs for one role.

    In 1997 the couple's result also needs both people's business fields,
    and "couple_business" if one of them has an added-sample code. This
    function doesn't name them.
    """

    source = wave_fields(wave)
    if _role(role) == COUPLE:
        return tuple(
            field.field
            for field in source.fields.values()
            if field.owner in (COUPLE, "family", UNSETTLED_OWNER)
            and field.use in ("couple", "reported bracket")
        )
    formula = source.formulas[role]
    return (
        formula.total,
        *formula.parts,
        *formula.bracketed_parts,
        *(
            field.field
            for field in source.fields.values()
            if field.owner == role and field.use in _BESIDE
        ),
    )


class _Answers:
    """One role's decoded fields, and the results built from them."""

    def __init__(
        self, source: WaveFields, role: str, answers: Mapping[str, str]
    ) -> None:
        if not isinstance(answers, Mapping):
            raise LaborIncomeError("answers must map field names to tokens")
        for name in answers:
            _listed(source, name)
        self.source = source
        self.names = money_fields(source.wave, role)
        # The couple's result needs every share of a joint amount. A
        # person's result reads that person's own shares and no others.
        joint = {
            item.field: [
                share
                for share in item.shares
                if role == COUPLE or share in self.names
            ]
            for item in source.fields.values()
            if item.use == _IF_UNSPLIT
        }
        shares = [share for read in joint.values() for share in read]
        self._need((*self.names, *shares), answers)
        self.decoded = {
            share: _decode(source.wave, source.fields[share], answers[share])
            for share in shares
        }
        #: Joint amounts that count because a share has only a code.
        self.unsplit = tuple(
            name
            for name, read in joint.items()
            if ADDED_SAMPLE in {self.decoded[share].state for share in read}
        )
        if role == COUPLE:
            self._need(self.unsplit, answers)
            self.names += self.unsplit
        self.accuracy: dict[str, int | None] = {}
        for name in self.names:
            item = source.fields[name]
            self.decoded[name] = _decode(source.wave, item, answers[name])
            if item.accuracy is not None:
                flag = source.fields[item.accuracy]
                self.accuracy[name] = (
                    _decode(source.wave, flag, answers[flag.field]).code
                    if flag.field in answers
                    else None
                )

    def _need(self, names: Iterable[str], answers: Mapping[str, str]) -> None:
        absent = [name for name in names if name not in answers]
        if absent:
            raise LaborIncomeError(
                f"PSID {self.source.wave}: no token for {', '.join(absent)}"
            )

    def term(self, name: str, sign: int = 1) -> Term:
        return Term(name, self.source.fields[name].variable, sign)

    def combined(
        self, terms: Sequence[Term]
    ) -> tuple[Decimal | None, str | None]:
        """Add the terms' dollars, or return null if one has none."""

        read = [self.decoded[term.field] for term in terms]
        if any(item.dollars is None for item in read):
            return None, None
        signed = [
            _signed(item.dollars, item.bound, term.sign)
            for item, term in zip(read, terms, strict=True)
        ]
        return (
            _add(dollars for dollars, _ in signed),
            _joint_bound(bound for _, bound in signed),
        )

    def cautions(
        self, names: Iterable[str], points: tuple[str, ...] = ()
    ) -> tuple[tuple[str, str], ...]:
        result = []
        for name in names:
            item, read = self.source.fields[name], self.decoded[name]
            if read.bound not in (EXACT, None):
                result.append((item.variable, read.state))
            result += [(item.variable, p) for p in (*item.points, *points)]
        return tuple(result)

    def amount(self, name: str, points: tuple[str, ...] = ()) -> Amount:
        item, read = self.source.fields[name], self.decoded[name]
        accuracy = ()
        if name in self.accuracy:
            accuracy = ((item.variable, self.accuracy[name]),)
        return Amount(
            owner=item.owner,
            income_year=self.source.income_year,
            kind=item.kind,
            dollars=read.dollars,
            bound=read.bound,
            terms=(self.term(name),),
            flags=(ASSUMED_EARNED,),
            cautions=self.cautions([name], points),
            accuracy=accuracy,
        )

    def may_leave_out(self, formula: Formula) -> bool:
        """Say whether some part's pay might lie outside the total."""

        return any(
            self.decoded[name].dollars != 0 for name in formula.open_parts
        )

    def refusal(
        self,
        reason: str,
        terms: Sequence[Term],
        inside: tuple[str, ...] = (),
        formula: Formula | None = None,
    ) -> Refusal:
        dollars, bound = self.combined(terms)
        points = ()
        if formula is not None:
            points = formula.points
            if dollars is not None and self.may_leave_out(formula):
                bound = _joint_bound((bound, AT_LEAST))
        first = terms[0].field
        return Refusal(
            reason=reason,
            owner=self.source.fields[first].owner,
            income_year=self.source.income_year,
            dollars=dollars,
            bound=bound,
            terms=tuple(terms),
            inside=inside,
            cautions=(
                *self.cautions([first], points),
                *self.cautions([term.field for term in terms[1:]]),
            ),
        )


def _apply_formula(
    read: _Answers, formula: Formula
) -> tuple[TotalCheck, list[Amount], list[Refusal]]:
    """Pass or refuse a total and its parts by the wave's rule."""

    total, parts = formula.total, formula.parts
    whole = [read.term(total)]
    inside = (*parts, *formula.bracketed_parts)
    states = {read.decoded[name].state for name in (total, *parts)}
    if ADDED_SAMPLE in states:
        refusal = read.refusal(ADDED_SAMPLE, whole, inside, formula)
        check = TotalCheck(total, TOTAL_REFUSED, None, None)
        return check, [], [refusal]
    if not parts:
        refusal = read.refusal(MIXED_TOTAL, whole, inside, formula)
        check = TotalCheck(total, NO_DOLLAR_PARTS, None, None)
        return check, [], [refusal]

    remainder = whole + [read.term(name, -1) for name in parts]
    difference, bound = read.combined(remainder)
    nonzero = sum(read.decoded[name].dollars != 0 for name in parts)
    # Only the 1997 total has cents.
    rounded = (
        read.source.fields[total].unit == "dollars and cents"
        and bound == EXACT
        and 0 < difference.copy_abs() < nonzero
    )
    if difference < 0 and bound in (EXACT, AT_MOST) and not rounded:
        refusal = read.refusal(PARTS_EXCEED_TOTAL, whole, inside, formula)
        check = TotalCheck(total, TOTAL_REFUSED, difference, bound)
        return check, [], [refusal]

    points = formula.points + (WHOLE_DOLLAR_ROUNDING,) * rounded
    amounts = [read.amount(name, points) for name in parts]
    if rounded:
        reason = WHOLE_DOLLAR_ROUNDING
    elif formula.bracketed_parts:
        reason = MIXED_TOTAL
    elif bound != EXACT:
        reason = CODED_REMAINDER
    elif difference == 0 and not read.may_leave_out(formula):
        return TotalCheck(total, EQUAL, difference, bound), amounts, []
    elif difference > 0 and read.decoded[total].dollars == 0:
        # The parts add up to a loss, and the total has no code below zero.
        reason = NET_LOSS
    else:
        reason = UNEXPLAINED_REMAINDER
    refusal = read.refusal(reason, remainder, formula.bracketed_parts, formula)
    check = TotalCheck(total, REMAINDER_REFUSED, difference, refusal.bound)
    return check, amounts, [refusal]


def _alone(read: _Answers, name: str) -> Amount | Refusal:
    """Pass or refuse a field that no formula holds."""

    item, state = read.source.fields[name], read.decoded[name].state
    if state in (ADDED_SAMPLE, MISSING_ANSWER):
        return read.refusal(state, [read.term(name)])
    if not item.in_dollars:
        return read.refusal(BRACKET, [read.term(name)])
    if item.use == "couple":
        settled = item.owner != UNSETTLED_OWNER
        reason = COUPLES_AMOUNT if settled else OWNER_NOT_SETTLED
        return read.refusal(reason, [read.term(name)])
    if item.use == _IF_UNSPLIT:
        shown = [share for share in item.shares if read.decoded[share].dollars]
        rest = [read.term(share, -1) for share in shown]
        return read.refusal(COUPLES_AMOUNT, [read.term(name), *rest])
    return read.amount(name)


def _account(
    read: _Answers,
    check: TotalCheck | None,
    parts: tuple[str, ...],
    amounts: Sequence[Amount],
    refusals: Sequence[Refusal],
) -> Account:
    """Tie the result to the fields, or raise."""

    places = Counter(
        term.field
        for entry in (*amounts, *refusals)
        for term in entry.terms
        if term.sign == 1
    )
    places.update(name for refusal in refusals for name in refusal.inside)
    if check is not None and check.outcome == EQUAL:
        places[check.total] += 1
    if places != Counter(set(read.names)):
        raise LaborIncomeError("a field has no place, or more than one")
    beside = [name for name in read.names if name not in parts]
    found = {name: read.decoded[name].dollars for name in beside}
    bracketed = [
        name
        for name in beside
        if read.source.fields[name].use == "bracketed part"
    ]
    # Shares of a joint amount, which a person's own result holds.
    elsewhere = [
        read.decoded[term.field].dollars.copy_negate()
        for refusal in refusals
        for term in refusal.terms
        if term.field not in read.names
    ]
    held = _add(
        value for value in (*found.values(), *elsewhere) if value is not None
    )
    passed = _add(amount.dollars for amount in amounts)
    refused = _add(
        refusal.dollars for refusal in refusals if refusal.dollars is not None
    )
    if _add((passed, refused)) != held:
        raise LaborIncomeError("the result doesn't add up to its fields")
    return Account(
        held=held,
        passed=passed,
        refused=refused,
        without_dollars=tuple(
            name
            for name, value in found.items()
            if value is None and name not in bracketed
        ),
    )


def person_year(
    wave: int,
    role: str,
    answers: Mapping[str, str],
    *,
    record: str | int | None = None,
) -> PersonYear:
    """Work out one person's labor income in the wave's income year.

    Args:
        wave: The interview wave. The income year is the wave less one.
        role: "reference person", "spouse", or "couple" for what PSID
            gives only for both people together.
        answers: Field name to token. Every field that
            :func:`money_fields` names must be there. For the couple in
            1997, so must the fields that decide whether their business
            income counts. Accuracy codes are optional. Other listed fields
            have no effect, whatever they hold.
        record: The caller's name for the family, kept on the result.

    Raises:
        LaborIncomeError: If the wave, role, a field or a token isn't
            allowed, or a needed field is absent.
    """

    source = wave_fields(wave)
    _role(role)
    if record is not None and type(record) not in (str, int):
        raise LaborIncomeError("a record's name must be text or an integer")
    read = _Answers(source, role, answers)
    formula = source.formulas.get(role)
    check, amounts, refusals = None, [], []
    used = ()
    if formula is not None:
        check, amounts, refusals = _apply_formula(read, formula)
        used = (formula.total, *formula.parts, *formula.bracketed_parts)
    for name in read.names:
        if name not in used:
            entry = _alone(read, name)
            (amounts if isinstance(entry, Amount) else refusals).append(entry)
    return PersonYear(
        wave=wave,
        income_year=source.income_year,
        role=role,
        record=record,
        formula=formula,
        check=check,
        amounts=tuple(amounts),
        refusals=tuple(refusals),
        left_to_couple=(
            () if role == COUPLE else money_fields(wave, COUPLE) + read.unsplit
        ),
        account=_account(
            read,
            check,
            formula.parts if formula is not None else (),
            amounts,
            refusals,
        ),
    )


def family_years(
    wave: int, records: Iterable[tuple[str | int, Mapping[str, str]]]
) -> dict[str | int, tuple[PersonYear, PersonYear, PersonYear]]:
    """Work out each family's three results: both people and the couple.

    ``records`` pairs each family's name with its answers. Together the
    three results use each of the wave's money fields once.

    Raises:
        LaborIncomeError: As :func:`person_year` does, or if two records
            share a name. An unregistered wave raises without records too.
    """

    wave_fields(wave)
    result = {}
    for record, answers in records:
        if type(record) not in (str, int):
            raise LaborIncomeError("each record needs a text or integer name")
        if record in result:
            raise LaborIncomeError(f"PSID {wave}: a repeated record")
        result[record] = tuple(
            person_year(wave, role, answers, record=record) for role in ROLES
        )
    return result


def _common(values: Iterable[object]) -> object | None:
    distinct = set(values)
    return distinct.pop() if len(distinct) == 1 else None


def merge_amounts(amounts: Sequence[Amount]) -> Amount:
    """Add amounts into one that keeps only the facts true of them all.

    An owner, income year, kind or flag stays only if every amount has it.
    Terms, cautions and accuracy codes name their variable, so all stay.

    Raises:
        LaborIncomeError: If there is nothing to add, or a variable would
            count twice.
    """

    amounts = tuple(amounts)
    if not amounts or any(type(item) is not Amount for item in amounts):
        raise LaborIncomeError("merging needs at least one amount")
    terms = tuple(term for item in amounts for term in item.terms)
    if len({term.variable for term in terms}) != len(terms):
        raise LaborIncomeError("a variable would count twice")
    return Amount(
        owner=_common(item.owner for item in amounts),
        income_year=_common(item.income_year for item in amounts),
        kind=_common(item.kind for item in amounts),
        dollars=_add(item.dollars for item in amounts),
        bound=_joint_bound(item.bound for item in amounts),
        terms=terms,
        flags=tuple(
            flag
            for flag in amounts[0].flags
            if all(flag in item.flags for item in amounts)
        ),
        cautions=tuple(pair for item in amounts for pair in item.cautions),
        accuracy=tuple(pair for item in amounts for pair in item.accuracy),
    )


def unresolved_pay(
    results: Iterable[PersonYear], other_members: Iterable[Decimal] = ()
) -> tuple[Unresolved, ...]:
    """Add up refused dollars by reason.

    ``other_members`` holds the pay of family members other than the
    reference person and spouse, as the caller read it. All of it counts
    as unresolved. Reasons without a refusal are left out.

    Raises:
        LaborIncomeError: If a result comes twice, if a person's result
            comes without the couple's result that holds the rest, or if
            another member's pay isn't a finite ``Decimal``.
    """

    results = tuple(results)
    if any(type(result) is not PersonYear for result in results):
        raise LaborIncomeError("each result must be a PersonYear")
    keys = {(item.wave, item.record, item.role) for item in results}
    if len(keys) != len(results):
        raise LaborIncomeError("a repeated record")
    for item in results:
        if item.left_to_couple and (
            (item.wave, item.record, COUPLE) not in keys
        ):
            raise LaborIncomeError("the couple's result is absent")
    found: dict[str, list[tuple[Decimal | None, str | None]]] = {}
    for item in results:
        for refusal in item.refusals:
            found.setdefault(refusal.reason, []).append(
                (refusal.dollars, refusal.bound)
            )
    for dollars in other_members:
        if type(dollars) is not Decimal or not dollars.is_finite():
            raise LaborIncomeError("other members' pay must be finite")
        found.setdefault(OTHER_MEMBER, []).append((dollars, EXACT))
    return tuple(
        Unresolved(
            reason=reason,
            gains=_add(d for d, _ in found[reason] if d is not None and d > 0),
            losses=_add(
                d for d, _ in found[reason] if d is not None and d < 0
            ),
            bound=_joint_bound(b for _, b in found[reason] if b is not None),
            without_dollars=sum(d is None for d, _ in found[reason]),
        )
        for reason in REASONS
        if reason in found
    )
