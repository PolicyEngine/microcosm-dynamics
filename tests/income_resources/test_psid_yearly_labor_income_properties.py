"""Test what must hold for every record. Every record here is invented.

Each property is a check on results. A control then breaks the module or
its table in one way, and the same check must fail.
"""

from dataclasses import replace
from decimal import Decimal
from fractions import Fraction
from types import MappingProxyType

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from populace_dynamics.data import psid_yearly_labor_income as income
from populace_dynamics.data import (
    psid_yearly_labor_income_registry as registry,
)

HEAD, SPOUSE, COUPLE = income.ROLES
WAVES = registry.registered_waves()
SAMPLE_WAVES = (1994, 1995, 1997)
MARK = income.KIND_NOT_SETTLED


def _limits(field):
    """Return the lowest and highest true dollars worth trying."""
    codes = field.codes
    largest = 10**field.width - 1
    if codes.top is not None:
        high = min(codes.top + 500, largest + 500)
    else:
        high = largest - 3
    if not codes.negative:
        low = 0
    elif codes.bottom is not None:
        low = codes.bottom - 500
    else:
        low = -(10 ** (field.width - 1)) + 4
    return low, high


def _token(field, dollars):
    """Write true dollars as the field's codes do."""
    codes = field.codes
    if codes.top is not None and dollars >= codes.top:
        dollars = codes.top
    if codes.bottom is not None and dollars <= codes.bottom:
        dollars = codes.bottom
    text = str(dollars)
    if field.unit == "dollars and cents":
        text = f"{Decimal(dollars):.2f}"
    return text.rjust(field.width)


@st.composite
def _dollars(draw, field, plain=False):
    low, high = _limits(field)
    near = [value for value in (0, 1, 2, 6500) if low <= value <= high]
    if plain:
        return draw(st.integers(max(low, -400), min(high, 5000)))
    return draw(
        st.one_of(
            st.sampled_from([low, high, *near]),
            st.integers(low, high),
            st.integers(max(low, -400), min(high, 5000)),
        )
    )


@st.composite
def families(draw, waves=WAVES, plain=False, surplus=True):
    """Draw a wave, its tokens, and the true dollars behind them.

    True dollars are null for a bracket. A total is what its parts add up
    to, never below zero, plus what the parts leave out.
    """
    wave = draw(st.sampled_from(waves))
    source = registry.wave_fields(wave)
    truth, tokens = {}, {}
    for role in income.ROLES:
        for name in income.money_fields(wave, role):
            field = source.fields[name]
            if field.unit == "bracket code":
                truth[name] = None
                tokens[name] = str(draw(st.integers(0, 9)))
            elif field.use != "total":
                truth[name] = draw(_dollars(field, plain=plain))
                tokens[name] = _token(field, truth[name])
    if wave == 1993:
        # What the shares add up to, and sometimes more or less.
        field = source.fields["couple_business"]
        gap = draw(st.one_of(st.just(0), st.integers(-3000, 3000)))
        true = gap + sum(truth[share] for share in field.shares)
        low, high = _limits(field)
        truth[field.field] = min(max(true, low), high)
        tokens[field.field] = _token(field, truth[field.field])
    for formula in source.formulas.values():
        field = source.fields[formula.total]
        extra = draw(
            st.one_of(st.just(0), st.integers(0, 3000))
            if surplus
            else st.just(0)
        )
        if formula.rule != "parts":
            extra = draw(st.integers(0, 6000))
        if field.unit == "dollars and cents" and surplus:
            extra += Decimal(draw(st.integers(0, 99))) / 100
        total = max(0, sum(truth[part] for part in formula.parts)) + extra
        if field.codes.top is None:
            total = min(total, 10**field.width - 4)
        truth[formula.total] = total
        tokens[formula.total] = _token(field, total)
    return wave, tokens, truth


def _results(wave, tokens):
    return income.family_years(wave, [("invented", tokens)])["invented"]


# This restates which fields pass from their names, apart from the module.
def _passing(wave, role):
    """Name the fields whose dollars pass when the parts fit the total."""
    source = registry.wave_fields(wave)
    own = [
        field.field
        for field in source.fields.values()
        if field.owner == role and field.in_dollars
    ]
    if role == SPOUSE:
        if wave == 1993:
            keep = ("_except_farm_business", "_labor", "_asset")
            return {
                name
                for name in own
                if name != "wife_labor" and name.endswith(keep)
            }
        return {name for name in own if name.startswith("wife_business_")}
    if role == COUPLE or wave == 1969:
        return set()
    return {
        name
        for name in own
        if name != "head_labor"
        and not name.endswith("_whole")
        and not name.startswith(("question_", "head_job"))
    }


def check_nothing_lost(wave, tokens, results):
    """Passed plus refused is the total plus what lies beside it."""
    source = registry.wave_fields(wave)
    marked = {"head_misc_labor", "head_roomers_labor", "head_roomers_asset"}
    marked |= {"couple_roomers_asset", "head_farm_gardening_roomers_bracket"}
    for part in ("labor", "asset"):
        marked.add(f"head_gardening_and_roomers_{part}")
        marked.add(f"head_gardening_and_roomers_{part}_bracket")
    passed_names, used = [], []
    for result in results:
        expected = {"wife_labor"} if result.role == SPOUSE else set()
        expected |= {"head_labor"} if result.role == HEAD else set()
        parts = set(result.formula.parts) if result.formula else set()
        names = [entry.terms[0].field for entry in result.amounts]
        passed_names += names
        fits = result.check is None or (
            result.check.outcome != income.TOTAL_REFUSED
        )
        allowed = _passing(wave, result.role)
        lost = set() if fits else {n for n in allowed if n in parts}
        assert sorted(names) == sorted(allowed - lost)
        owners = {result.role}
        if result.role == COUPLE:
            owners.add("reference person or couple")
        held = sum(
            Fraction(tokens[name].strip())
            for name in expected
            | {
                field.field
                for field in source.fields.values()
                if field.owner in owners
                and field.in_dollars
                and field.use in ("beside total", "couple")
            }
        )
        if result.joint and result.joint.outcome == income.EQUAL:
            used.append("couple_business")
        elif result.joint and wave == 1993:
            held += sum(
                Fraction(tokens[name])
                * (1 if name == "couple_business" else -1)
                for name in ("couple_business", *result.joint.shares)
            )
        passed = sum(Fraction(entry.dollars) for entry in result.amounts)
        unsettled = sum(
            Fraction(entry.dollars)
            for entry in result.amounts
            if entry.terms[0].field in marked
        )
        for entry in result.amounts:
            assert entry.kind_not_settled == (entry.terms[0].field in marked)
        refused = sum(
            Fraction(entry.dollars)
            for entry in result.refusals
            if entry.dollars is not None
        )
        assert passed + refused == held
        assert result.account.held == held
        account = result.account
        assert account.passed == passed - unsettled
        assert account.kind_not_settled == unsettled
        assert account.refused == refused
        for refusal in result.refusals:
            inside = [t.field for t in refusal.terms if t.sign == 1]
            inside += refusal.inside
            used += inside
            found = [name for name, text in refusal.cautions if text == MARK]
            assert found == [
                source.fields[name].variable
                for name in inside
                if name in marked and Fraction(tokens[name]) != 0
            ]
        if result.check and result.check.outcome == income.EQUAL:
            used.append(result.check.total)
    used += passed_names
    assert len(used) == len(set(used))
    assert set(used) == set(tokens)


def check_exact_arithmetic(wave, tokens, results):
    """Each amount is its named fields, added with their signs."""
    fields = registry.wave_fields(wave).fields
    for result in results:
        for entry in (*result.amounts, *result.refusals):
            assert all(
                fields[term.field].variable == term.variable
                for term in entry.terms
            )
            if entry.dollars is None:
                continue
            assert type(entry.dollars) is Decimal
            assert Fraction(entry.dollars) == sum(
                term.sign * Fraction(tokens[term.field].strip())
                for term in entry.terms
            )


def check_bounds(truth, entries):
    """An exact amount is the true one. Others lie on the side they say."""
    for entry in entries:
        if entry.dollars is None:
            continue
        actual = sum(term.sign * truth[term.field] for term in entry.terms)
        if entry.bound == income.EXACT:
            assert entry.dollars == actual
        elif entry.bound == income.AT_LEAST:
            assert entry.dollars <= actual
        elif entry.bound == income.AT_MOST:
            assert entry.dollars >= actual
        else:
            assert entry.bound == income.UNBOUNDED


def check_no_mixed_amount(wave, results):
    """Only one person's own dollar parts pass."""
    fields = registry.wave_fields(wave).fields
    for result in results:
        for entry in result.amounts:
            (term,) = entry.terms
            assert term.field in _passing(wave, result.role)
            assert fields[term.field].owner == result.role == entry.owner


def _passed(result):
    return [(a.terms, a.dollars, a.bound) for a in result.amounts]


def check_same_but_for_accuracy(first, second):
    """Two results agree on everything except the accuracy codes."""
    for one, other in zip(first, second, strict=True):
        plain = [
            replace(
                result,
                amounts=tuple(
                    replace(entry, accuracy=()) for entry in result.amounts
                ),
            )
            for result in (one, other)
        ]
        assert plain[0] == plain[1]


def check_shared_facts(parts, merged):
    """A merged fact holds for each part, and none that does is lost."""
    for fact in ("owner", "income_year", "kind"):
        values = {getattr(part, fact) for part in parts}
        shared = values.pop() if len(values) == 1 else None
        assert getattr(merged, fact) == shared
    for flag in {flag for part in parts for flag in part.flags}:
        everywhere = all(flag in part.flags for part in parts)
        assert (flag in merged.flags) == everywhere
    assert merged.cautions == tuple(c for p in parts for c in p.cautions)
    assert merged.accuracy == tuple(c for p in parts for c in p.accuracy)
    assert merged.terms == tuple(t for p in parts for t in p.terms)
    assert Fraction(merged.dollars) == sum(Fraction(p.dollars) for p in parts)


# Properties.
@settings(deadline=None, max_examples=250)
@given(families())
def test_results_add_up_and_never_overstate(family):
    wave, tokens, truth = family
    results = _results(wave, tokens)
    check_nothing_lost(wave, tokens, results)
    check_exact_arithmetic(wave, tokens, results)
    check_no_mixed_amount(wave, results)
    for result in results:
        check_bounds(truth, result.amounts)
        check_bounds(truth, result.refusals)
        if result.amounts:
            merged = income.merge_amounts(result.amounts)
            asked = income.merge_amounts(result.amounts, include=MARK)
            rest = [] if merged.left_out is None else [merged.left_out]
            check_bounds(truth, [merged, asked, *rest])
            assert sum(row.dollars for row in (merged, *rest)) == asked.dollars
            assert merged.dollars == result.account.passed


@settings(deadline=None, max_examples=150)
@given(families(plain=True, surplus=False))
def test_uncoded_parts_pass_and_a_net_loss_leaves_a_difference(family):
    """Without top or bottom codes, all parts pass, a net loss included.

    A total never goes below zero, so a loss leaves a refused difference.
    """
    wave, tokens, truth = family
    for result in _results(wave, tokens):
        if result.formula is None or not result.formula.parts:
            continue
        names = [entry.terms[0].field for entry in result.amounts]
        assert set(names) == _passing(wave, result.role)
        if result.formula.rule == "parts":
            net = sum(truth[part] for part in result.formula.parts)
            expected = income.EQUAL if net >= 0 else income.REMAINDER_REFUSED
            one = registry.wave_fields(wave).fields[result.formula.total]
            if one.codes.dollar_or_less and net == 1:
                expected = income.REMAINDER_REFUSED
            if any(truth[part] for part in result.formula.open_parts):
                expected = income.REMAINDER_REFUSED
            assert result.check.outcome == expected


def check_refused_pay(truth, other, result):
    """The refused dollars never claim more than the pay left over.

    ``other`` is pay that no field shows. An exact amount is all of it.
    """
    passed = {a.terms[0].field for a in result.amounts}
    parts = set(result.formula.parts)
    left = other + sum(truth[name] for name in parts - passed)
    if result.check.outcome == income.EQUAL:
        assert left == 0
        return
    refusal = result.refusals[0]
    if refusal.bound == income.EXACT:
        assert refusal.dollars == left
    elif refusal.bound == income.AT_LEAST:
        assert refusal.dollars <= left
    elif refusal.bound == income.AT_MOST:
        assert refusal.dollars >= left


def _open_family(data, wave):
    """Draw parts without losses, and a total under one reading of its list.

    Return the tokens, the parts' true dollars and the pay that no field
    shows.
    """
    source = registry.wave_fields(wave)
    formula = source.formulas[HEAD]
    tokens = _family(wave)
    truth = {}
    for name in formula.parts:
        field = source.fields[name]
        high = field.codes.top + 500 if field.codes.top else 9000
        truth[name] = data.draw(
            st.sampled_from((0, 1, 6500))
            | st.integers(0, 5000)
            | st.integers(max(high - 1000, 0), high)
        )
        tokens[name] = _token(field, truth[name])
    other = data.draw(st.just(0) | st.integers(0, 5000))
    inside = set(formula.parts)
    if data.draw(st.booleans()):
        inside -= set(formula.open_parts)
    total = other + sum(truth[name] for name in inside)
    tokens[formula.total] = _token(source.fields[formula.total], total)
    return tokens, truth, other


OPEN_WAVES = (1972, 1973, 1974, 1997)


@settings(deadline=None, max_examples=200)
@given(st.sampled_from(OPEN_WAVES), st.data())
def test_refused_pay_is_never_overstated_under_either_reading(wave, data):
    tokens, truth, other = _open_family(data, wave)
    check_refused_pay(truth, other, _results(wave, tokens)[0])


@pytest.mark.parametrize("wave", OPEN_WAVES)
def test_control_a_total_that_surely_holds_every_part(monkeypatch, wave):
    """The rest then looks exact, and hides the part left out."""
    formula = registry.wave_fields(wave).formulas[HEAD]
    (part,) = formula.open_parts
    tokens = _family(wave)
    truth = {name: Decimal(tokens[name]) for name in formula.parts}
    tokens["head_labor"] = _token(
        registry.wave_fields(wave).fields["head_labor"],
        sum(truth.values()) - truth[part] + 5000,
    )
    check_refused_pay(truth, 5000, _results(wave, tokens)[0])
    _with_formula(monkeypatch, wave, HEAD, open_parts=())
    result = _results(wave, tokens)[0]
    with pytest.raises(AssertionError):
        check_refused_pay(truth, 5000, result)


def check_no_excess_passes(wave, tokens, results):
    """Exact parts above their total never pass, rounding in 1997 aside.

    There, the excess is below a dollar for each part that isn't zero.
    """
    for result in results:
        if not result.formula or not result.formula.parts:
            continue
        total = income.decode(
            wave, result.formula.total, tokens[result.formula.total]
        )
        parts = [
            a
            for a in result.amounts
            if a.terms[0].field in result.formula.parts
        ]
        if total.bound == income.EXACT and all(
            part.bound in (income.EXACT, income.AT_LEAST) for part in parts
        ):
            excess = sum(part.dollars for part in parts) - total.dollars
            limit = sum(part.dollars != 0 for part in parts)
            assert excess <= 0 or (wave == 1997 and excess < limit)


@settings(deadline=None, max_examples=150)
@given(families(), st.data())
def test_a_disagreeing_total_never_lets_too_much_pass(family, data):
    """Whatever the total says, exact parts above it never pass.

    In 1997 they may exceed it by less than the rounding tolerance.
    """
    wave, tokens, _ = family
    source = registry.wave_fields(wave)
    for formula in source.formulas.values():
        field = source.fields[formula.total]
        tokens[formula.total] = _token(field, data.draw(_dollars(field)))
    results = _results(wave, tokens)
    check_nothing_lost(wave, tokens, results)
    check_exact_arithmetic(wave, tokens, results)
    check_no_excess_passes(wave, tokens, results)


def _rounding_family(data):
    """Draw 1997 tokens without a code, and a total near its parts."""
    tokens = _family(1997)
    parts = registry.wave_fields(1997).formulas[HEAD].parts
    for name in parts:
        low = -300 if name == "head_market_gardening" else 0
        tokens[name] = str(data.draw(st.just(0) | st.integers(low, 300)))
    whole = sum(int(tokens[name]) for name in parts)
    gap = Decimal(data.draw(st.integers(-1100, 1100))) / 100
    total = max(Decimal(0), whole + gap)
    tokens["head_labor"] = f"{total:.2f}"
    count = sum(tokens[name] != "0" for name in parts)
    return tokens, total - whole, count


@settings(deadline=None, max_examples=400)
@given(st.data())
def test_without_a_code_the_1997_tolerance_needs_only_gap_and_count(data):
    """The expected outcome comes from those two numbers alone.

    The count is of the parts that aren't zero. No field here has a code.
    """
    tokens, gap, count = _rounding_family(data)
    results = _results(1997, tokens)
    check_nothing_lost(1997, tokens, results)
    check_exact_arithmetic(1997, tokens, results)
    check_no_excess_passes(1997, tokens, results)
    head = results[0]
    parts = set(head.formula.parts)
    own = [a for a in head.amounts if a.terms[0].field in parts]
    reasons = [refusal.reason for refusal in head.refusals]
    rounding = 0 < abs(gap) < count
    assert head.check.difference == gap
    assert (income.WHOLE_DOLLAR_ROUNDING in reasons) == rounding
    assert len(own) == (len(parts) if rounding or gap >= 0 else 0)
    for amount in own:
        caution = (amount.terms[0].variable, income.WHOLE_DOLLAR_ROUNDING)
        assert (caution in amount.cautions) == rounding


@settings(deadline=None, max_examples=150)
@given(families(waves=(1969, *range(1970, 1976))), st.data())
def test_hidden_pay_never_changes_what_passes(family, data):
    """Wages pass alike whatever else the total and brackets hold."""
    wave, tokens, truth = family
    other = dict(tokens)
    fields = registry.wave_fields(wave).fields
    hidden = truth.get("head_wages", 0) + data.draw(st.integers(0, 9000))
    other["head_labor"] = _token(fields["head_labor"], min(hidden, 99998))
    other["wife_labor"] = _token(
        fields["wife_labor"], data.draw(st.integers(0, 99998))
    )
    for name in tokens:
        if fields[name].unit == "bracket code":
            other[name] = str(data.draw(st.integers(0, 9)))
    if tokens.get("head_wages") == "99999":
        other["head_labor"] = tokens["head_labor"]
    for one, two in zip(
        _results(wave, tokens), _results(wave, other), strict=True
    ):
        assert _passed(one) == _passed(two)


def _accuracy(data, wave, tokens):
    fields = registry.wave_fields(wave).fields
    flags = {
        fields[name].accuracy
        for name in tokens
        if fields[name].accuracy is not None
    }
    result = {}
    for flag in sorted(flags):
        codes = fields[flag].codes
        sample = () if codes.sample is None else (codes.sample,)
        choice = data.draw(
            st.sampled_from((None, *codes.listed, *codes.wild, *sample))
        )
        if choice is not None:
            result[flag] = str(choice)
    return result


@settings(deadline=None, max_examples=150)
@given(families(), st.data())
def test_accuracy_codes_are_only_flags(family, data):
    wave, tokens, _ = family
    flags = _accuracy(data, wave, tokens)
    flagged = _results(wave, tokens | flags)
    check_same_but_for_accuracy(_results(wave, tokens), flagged)
    fields = registry.wave_fields(wave).fields
    for result in flagged:
        for entry in result.amounts:
            name = fields[entry.terms[0].field].accuracy
            expected = ()
            if name is not None:
                code = int(flags[name]) if name in flags else None
                expected = ((entry.terms[0].variable, code),)
            assert entry.accuracy == expected


@settings(deadline=None, max_examples=100)
@given(families(waves=SAMPLE_WAVES), st.data())
def test_a_sample_code_is_never_money(family, data):
    """One added-sample code withholds its field and its whole formula."""
    wave, tokens, _ = family
    fields = registry.wave_fields(wave).fields
    coded = [n for n in tokens if fields[n].codes.sample is not None]
    chosen = data.draw(st.sets(st.sampled_from(sorted(coded)), min_size=1))
    if wave == 1997:
        tokens["couple_business"] = "700"
    for name in chosen:
        tokens[name] = str(fields[name].codes.sample)
    check_no_sample_money(wave, chosen, _results(wave, tokens))


@pytest.mark.parametrize("wave", SAMPLE_WAVES)
def test_any_single_sample_code_is_never_money(wave):
    fields = registry.wave_fields(wave).fields
    tokens = _family(wave)
    more = {"couple_business": "700"} if wave == 1997 else {}
    for name in tokens:
        if fields[name].codes.sample is not None:
            coded = tokens | more | {name: str(fields[name].codes.sample)}
            check_no_sample_money(wave, {name}, _results(wave, coded))


def check_joint_business(tokens, chosen, results):
    """Shares that pass and the joint rest add up to the joint amount.

    The joint amount counts only if a share has the added-sample code.
    """
    shares = [name for name in tokens if "_business_" in name]
    joint = [
        entry
        for result in results
        for entry in (*result.amounts, *result.refusals)
        if entry.terms[0].field == "couple_business"
    ]
    if not chosen & set(shares):
        assert joint == []
        return
    (entry,) = joint
    assert entry.reason == income.COUPLES_AMOUNT
    passed = sum(
        amount.dollars
        for result in results
        for amount in result.amounts
        if amount.terms[0].field in shares
    )
    assert passed + entry.dollars == int(tokens["couple_business"])


@settings(deadline=None, max_examples=150)
@given(families(waves=(1997,)), st.data())
def test_1997_business_income_counts_once(family, data):
    _, tokens, _ = family
    fields = registry.wave_fields(1997).fields
    shares = fields["couple_business"].shares
    joint = st.integers(-99999, 999998)
    tokens["couple_business"] = str(data.draw(joint))
    chosen = data.draw(st.sets(st.sampled_from(shares)))
    for name in chosen:
        tokens[name] = str(fields[name].codes.sample)
    results = _results(1997, tokens)
    check_joint_business(tokens, chosen, results)
    check_exact_arithmetic(1997, tokens, results)
    account = results[2].account
    assert account.passed + account.refused == account.held


def check_joint_difference(tokens, results):
    """Only the couple's result has the 1993 difference, once and by name."""
    *people, couple = results
    fields = registry.wave_fields(1993).fields
    joint = fields["couple_business"]
    rest = int(tokens[joint.field]) - sum(
        int(tokens[share]) for share in joint.shares
    )
    for person in people:
        for entry in (*person.amounts, *person.refusals):
            assert joint.field not in {term.field for term in entry.terms}
    assert couple.joint.difference == couple.account.refused == rest
    coded = any(
        str(getattr(fields[name].codes, code)) == tokens[name].strip()
        for name in (joint.field, *joint.shares)
        for code in ("top", "bottom")
    )
    if rest == 0 and not coded:
        assert (couple.joint.outcome, couple.refusals) == (income.EQUAL, ())
        return
    (refusal,) = couple.refusals
    nonzero = sum(int(tokens[share]) != 0 for share in joint.shares)
    if coded:
        assert refusal.reason == income.CODED_REMAINDER
    elif abs(rest) < nonzero:
        assert refusal.reason == income.WHOLE_DOLLAR_ROUNDING
    else:
        assert refusal.reason == income.SHARES_DIFFER
    assert {(term.field, term.sign) for term in refusal.terms} == {
        (joint.field, 1),
        *((share, -1) for share in joint.shares),
    }


@settings(deadline=None, max_examples=150)
@given(families(waves=(1993,)), st.data())
def test_a_1993_joint_difference_is_refused_once_and_never_spread(
    family, data
):
    wave, tokens, truth = family
    results = _results(wave, tokens)
    check_joint_difference(tokens, results)
    # Another joint amount changes nothing for either person.
    gap = data.draw(st.sampled_from((-5000, -4, -3, -1, 0, 1, 3, 4, 5000)))
    shares = registry.wave_fields(1993).fields["couple_business"].shares
    other = gap + sum(int(tokens[share]) for share in shares)
    if -999999 < other <= 9999999:
        more = _results(wave, tokens | {"couple_business": str(other)})
        assert more[:2] == results[:2]
        check_joint_difference(tokens | {"couple_business": str(other)}, more)


def test_control_a_joint_difference_that_goes_unnoticed(monkeypatch):
    tokens = _family(1993, couple_business="5000")
    check_joint_difference(tokens, _results(1993, tokens))
    field = registry.wave_fields(1993).fields["couple_business"]
    entry = replace(field.shares_entry, stated=False)
    _with_field(monkeypatch, 1993, field.field, shares_entry=entry)
    # The module names the field as used, so the result can't add up.
    with pytest.raises(income.LaborIncomeError, match="no place"):
        _results(1993, tokens)
    _with_field(
        monkeypatch, 1993, field.field, shares_entry=entry, use="repeats parts"
    )
    results = _results(1993, tokens)
    with pytest.raises(AssertionError):
        check_joint_difference(tokens, results)


def test_control_a_joint_amount_that_never_counts(monkeypatch):
    fields = registry.wave_fields(1997).fields
    shares = set(fields["couple_business"].shares)
    coded = {name: str(fields[name].codes.sample) for name in shares}
    tokens = _family(1997, couple_business="700") | coded
    check_joint_business(tokens, shares, _results(1997, tokens))
    _with_field(monkeypatch, 1997, "couple_business", use="repeats parts")
    results = _results(1997, tokens)
    with pytest.raises(ValueError):
        check_joint_business(tokens, shares, results)


def check_no_sample_money(wave, chosen, results):
    for result in results:
        passed = {entry.terms[0].field for entry in result.amounts}
        assert not passed & set(chosen)
        if result.formula:
            used = {result.formula.total, *result.formula.parts}
            if used & set(chosen):
                assert not passed & used
                assert result.refusals[0].reason == income.ADDED_SAMPLE
        for refusal in result.refusals:
            names = {term.field for term in refusal.terms}
            assert (refusal.dollars is None) == bool(names & set(chosen))


@settings(deadline=None, max_examples=60)
@given(st.lists(families(waves=(1974, 1994)), min_size=2, max_size=4))
def test_neither_order_nor_neighbors_change_a_result(drawn):
    wave = drawn[0][0]
    records = [
        (number, tokens)
        for number, (year, tokens, _) in enumerate(drawn)
        if year == wave
    ]
    forward = income.family_years(wave, records)
    backward = income.family_years(
        wave,
        [
            (number, dict(reversed(tokens.items())))
            for number, tokens in reversed(records)
        ],
    )
    assert forward == backward
    for number, tokens in records:
        alone = income.family_years(wave, [(number, tokens)])
        assert alone[number] == forward[number]


@st.composite
def invented_amounts(draw, marks=False):
    """Draw amounts with varied facts and distinct variables."""
    size = draw(st.integers(1, 5))
    bounds = (income.EXACT, income.AT_LEAST, income.AT_MOST, income.UNBOUNDED)
    result = []
    for number in range(size):
        variable = f"INVENTED{number}"
        cents = draw(st.integers(-(10**9), 10**9))
        result.append(
            income.Amount(
                owner=draw(st.sampled_from((HEAD, SPOUSE))),
                income_year=draw(st.sampled_from((1979, 1980))),
                kind=draw(st.sampled_from(("tips", "overtime"))),
                dollars=Decimal(cents).scaleb(-2),
                bound=draw(st.sampled_from(bounds)),
                terms=(income.Term("field", variable, 1),),
                flags=tuple(
                    draw(
                        st.lists(
                            st.sampled_from(("one", "two", "three")),
                            unique=True,
                        )
                    )
                ),
                cautions=((variable, "caution"),)
                + ((variable, MARK),) * (marks and draw(st.booleans())),
                accuracy=((variable, draw(st.sampled_from((None, 0, 1)))),),
            )
        )
    return result


@settings(deadline=None, max_examples=200)
@given(invented_amounts())
def test_a_merged_fact_holds_for_every_part(parts):
    merged = income.merge_amounts(parts)
    check_shared_facts(parts, merged)
    inexact = {part.bound for part in parts} - {income.EXACT}
    if len(inexact) > 1:
        assert merged.bound == income.UNBOUNDED
    else:
        assert merged.bound == next(iter(inexact), income.EXACT)


def check_mark(parts, plain, asked):
    """Pay with the mark is left out by default, and never loses it."""
    marked = [p for p in parts if (p.terms[0].variable, MARK) in p.cautions]
    settled = [part for part in parts if part not in marked]
    check_shared_facts(settled, plain)
    assert not plain.kind_not_settled
    if marked:
        check_shared_facts(marked, plain.left_out)
        assert plain.left_out.kind_not_settled
        assert asked.kind_not_settled
    else:
        assert plain.left_out is None
    assert asked.left_out is None
    check_shared_facts(sorted(parts, key=marked.__contains__), asked)


@settings(deadline=None, max_examples=200)
@given(invented_amounts(marks=True), st.data())
def test_a_sum_never_hides_pay_of_an_unsettled_kind(parts, data):
    parts.sort(key=lambda part: part.kind_not_settled)
    asked = income.merge_amounts(parts, include=MARK)
    if parts[0].kind_not_settled:
        with pytest.raises(income.LaborIncomeError, match=MARK):
            income.merge_amounts(parts)
        return
    plain = income.merge_amounts(parts)
    check_mark(parts, plain, asked)
    # Sums of sums come to the same, whatever the split.
    settled = sum(not part.kind_not_settled for part in parts)
    cut = data.draw(st.integers(0, settled - 1))
    first, second = parts[:cut], parts[cut:]
    groups = [
        income.merge_amounts(group) for group in (first, second) if group
    ]
    twice = income.merge_amounts(groups)
    assert (twice.dollars, twice.bound) == (plain.dollars, plain.bound)
    assert twice.left_out == plain.left_out


def test_control_a_sum_that_loses_the_mark(monkeypatch):
    parts = income.person_year(1980, HEAD, _family(1980)).amounts
    asked = income.merge_amounts(parts, include=MARK)
    check_mark(parts, income.merge_amounts(parts), asked)
    monkeypatch.setattr(income, "_marked", lambda cautions: set())
    with pytest.raises(AssertionError):
        check_mark(parts, income.merge_amounts(parts), asked)


def test_control_a_field_without_its_mark(monkeypatch):
    tokens = _family(1980)
    check_nothing_lost(1980, tokens, _results(1980, tokens))
    _with_field(monkeypatch, 1980, "head_roomers_labor", points=())
    results = _results(1980, tokens)
    with pytest.raises(AssertionError):
        check_nothing_lost(1980, tokens, results)


@settings(deadline=None, max_examples=60)
@given(st.lists(families(), min_size=1, max_size=4))
def test_unresolved_pay_is_the_refused_pay(drawn):
    results = [
        result
        for number, (wave, tokens, _) in enumerate(drawn)
        for result in income.family_years(wave, [(number, tokens)])[number]
    ]
    others = [Decimal("12.50"), Decimal(-3)]
    found = income.unresolved_pay(results, others)
    assert sum(item.gains + item.losses for item in found) == sum(
        result.account.refused for result in results
    ) + sum(others)
    assert sum(item.without_dollars for item in found) == sum(
        refusal.dollars is None
        for result in results
        for refusal in result.refusals
    )
    assert all(item.losses <= 0 <= item.gains for item in found)
    assert sum(item.count for item in found) == len(others) + sum(
        len(result.refusals) for result in results
    )
    couples = [result for result in results if result.joint is not None]
    checks = income.joint_checks(results)
    assert sum(item.families for item in checks) == len(couples)
    assert {wave for item in checks for wave in item.waves} == {
        result.wave for result in couples
    }


# Controls: each breaks one thing, and the check that guards it must fail.
def _family(wave, **changes):
    """Return a plain invented family whose parts equal their totals."""
    source = registry.wave_fields(wave)
    tokens = {}
    for role in income.ROLES:
        for number, name in enumerate(income.money_fields(wave, role)):
            field = source.fields[name]
            if field.unit == "bracket code":
                tokens[name] = "3"
            elif field.use != "total":
                tokens[name] = str(100 + number)
    if wave == 1993:
        shares = source.fields["couple_business"].shares
        tokens["couple_business"] = str(sum(int(tokens[s]) for s in shares))
    for formula in source.formulas.values():
        total = sum(int(tokens[part]) for part in formula.parts)
        field = source.fields[formula.total]
        tokens[formula.total] = _token(field, total or 500).strip()
    return tokens | changes


def _install(monkeypatch, wave, **changes):
    broken = replace(registry.wave_fields(wave), **changes)
    monkeypatch.setattr(income, "wave_fields", lambda _: broken)


def _with_formula(monkeypatch, wave, role, **changes):
    formulas = dict(registry.wave_fields(wave).formulas)
    formulas[role] = replace(formulas[role], **changes)
    _install(monkeypatch, wave, formulas=MappingProxyType(formulas))


def _with_field(monkeypatch, wave, name, **changes):
    fields = dict(registry.wave_fields(wave).fields)
    fields[name] = replace(fields[name], **changes)
    _install(monkeypatch, wave, fields=MappingProxyType(fields))


@pytest.mark.parametrize("wave", WAVES)
def test_the_control_families_pass_every_check(wave):
    tokens = _family(wave)
    results = _results(wave, tokens)
    check_nothing_lost(wave, tokens, results)
    check_exact_arithmetic(wave, tokens, results)
    check_no_mixed_amount(wave, results)


@pytest.mark.parametrize("wave", [y for y in WAVES if y >= 1970])
def test_control_a_dropped_part(monkeypatch, wave):
    formula = registry.wave_fields(wave).formulas[HEAD]
    tokens = _family(wave)
    for part in formula.parts:
        parts, sure = (
            tuple(name for name in names if name != part)
            for names in (formula.parts, formula.open_parts)
        )
        _with_formula(monkeypatch, wave, HEAD, parts=parts, open_parts=sure)
        results = _results(wave, tokens)
        with pytest.raises(AssertionError):
            check_nothing_lost(wave, tokens, results)


@pytest.mark.parametrize("wave", [y for y in WAVES if y >= 1970])
def test_control_a_doubled_part(monkeypatch, wave):
    formula = registry.wave_fields(wave).formulas[HEAD]
    tokens = _family(wave)
    total = registry.wave_fields(wave).fields["head_labor"]
    tokens["head_labor"] = _token(total, Decimal(tokens["head_labor"]) + 5000)
    for part in formula.parts:
        parts = (*formula.parts, part)
        _with_formula(monkeypatch, wave, HEAD, parts=parts)
        with pytest.raises(income.LaborIncomeError, match="more than one"):
            _results(wave, tokens)


@pytest.mark.parametrize("wave", [y for y in WAVES if y >= 1970])
def test_control_swapped_roles(monkeypatch, wave):
    formulas = registry.wave_fields(wave).formulas
    tokens = _family(wave)
    swapped = {
        HEAD: replace(formulas[SPOUSE], role=HEAD),
        SPOUSE: replace(formulas[HEAD], role=SPOUSE),
    }
    _install(monkeypatch, wave, formulas=MappingProxyType(swapped))
    results = _results(wave, tokens)
    with pytest.raises(AssertionError):
        check_no_mixed_amount(wave, results)


@pytest.mark.parametrize("wave", SAMPLE_WAVES)
def test_control_a_sample_code_read_as_money(monkeypatch, wave):
    field = registry.wave_fields(wave).fields["head_business_labor"]
    tokens = _family(wave, head_business_labor=str(field.codes.sample))
    if wave == 1997:
        tokens["couple_business"] = "700"
    check_no_sample_money(
        wave, {"head_business_labor"}, _results(wave, tokens)
    )
    _with_field(
        monkeypatch,
        wave,
        "head_business_labor",
        codes=replace(field.codes, sample=None),
    )
    results = _results(wave, tokens)
    with pytest.raises(AssertionError):
        check_no_sample_money(wave, {"head_business_labor"}, results)


def test_control_a_couples_amount_that_passes(monkeypatch):
    tokens = _family(1994)
    _with_field(
        monkeypatch, 1994, "couple_farm", owner=HEAD, use="beside total"
    )
    results = _results(1994, tokens)
    with pytest.raises(AssertionError):
        check_no_mixed_amount(1994, results)


def test_control_a_mixed_total_that_passes(monkeypatch):
    def pass_it(read, formula):
        check = income.TotalCheck(formula.total, "passed", None, None)
        return check, [read.amount(formula.total)], []

    monkeypatch.setattr(income, "_apply_formula", pass_it)
    results = _results(1969, _family(1969))
    with pytest.raises(AssertionError):
        check_no_mixed_amount(1969, results)


def test_control_rounded_cents(monkeypatch):
    tokens = _family(1997)
    tokens["head_labor"] = str(Decimal(tokens["head_labor"]) + Decimal("0.25"))
    check_nothing_lost(1997, tokens, _results(1997, tokens))
    monkeypatch.setattr(income, "_add", lambda v: Decimal(round(sum(v))))
    results = _results(1997, tokens)
    with pytest.raises(AssertionError):
        check_nothing_lost(1997, tokens, results)


def test_control_the_1997_limit_in_1996(monkeypatch):
    """A total in cents lets the parts exceed it, which only 1997 allows."""
    tokens = _family(1996)
    tokens["head_labor"] = str(int(tokens["head_labor"]) - 1)
    check_no_excess_passes(1996, tokens, _results(1996, tokens))
    _with_field(monkeypatch, 1996, "head_labor", unit="dollars and cents")
    tokens["head_labor"] += ".00"
    results = _results(1996, tokens)
    with pytest.raises(AssertionError):
        check_no_excess_passes(1996, tokens, results)


def test_control_a_wrong_sign(monkeypatch):
    tokens = _family(1974, head_labor="5000")
    check_exact_arithmetic(1974, tokens, _results(1974, tokens))
    monkeypatch.setattr(income, "_signed", lambda d, bound, sign: (d, bound))
    monkeypatch.setattr(income, "_account", lambda *_: None)
    results = _results(1974, tokens)
    with pytest.raises(AssertionError):
        check_exact_arithmetic(1974, tokens, results)


@pytest.mark.parametrize(
    ("name", "broken"),
    [
        ("_joint_bound", lambda bounds: income.EXACT),
        ("_signed", lambda d, bound, sign: (d * sign, bound)),
    ],
)
def test_control_a_lost_bound(monkeypatch, name, broken):
    """Gardening paid 20,000 and reads as at least 9,999."""
    tokens = _family(1980, head_market_gardening_labor="9999")
    parts = registry.wave_fields(1980).formulas[HEAD].parts
    truth = {name: Decimal(token) for name, token in tokens.items()}
    truth["head_market_gardening_labor"] = Decimal(20000)
    truth["head_labor"] = sum(truth[part] for part in parts)
    tokens["head_labor"] = str(truth["head_labor"])
    check_bounds(truth, _results(1980, tokens)[0].refusals)
    monkeypatch.setattr(income, name, broken)
    refusals = _results(1980, tokens)[0].refusals
    with pytest.raises(AssertionError):
        check_bounds(truth, refusals)


def test_control_an_accuracy_code_that_changes_a_bound(monkeypatch):
    whole = income._Answers.amount

    def lowered(read, name, points=()):
        entry = whole(read, name, points)
        imputed = any(code for _, code in entry.accuracy)
        return replace(entry, bound=income.AT_MOST) if imputed else entry

    tokens = _family(1980)
    flagged = tokens | {"head_wages_acc": "1"}
    check_same_but_for_accuracy(
        _results(1980, tokens), _results(1980, flagged)
    )
    monkeypatch.setattr(income._Answers, "amount", lowered)
    results = _results(1980, tokens), _results(1980, flagged)
    with pytest.raises(AssertionError):
        check_same_but_for_accuracy(*results)


def test_control_a_merge_that_keeps_the_first_fact(monkeypatch):
    first, second = income.person_year(1980, HEAD, _family(1980)).amounts[:2]
    check_shared_facts([first, second], income.merge_amounts([first, second]))
    monkeypatch.setattr(income, "_common", lambda values: next(iter(values)))
    merged = income.merge_amounts([first, second])
    with pytest.raises(AssertionError):
        check_shared_facts([first, second], merged)


def test_control_a_merge_that_keeps_an_unshared_flag():
    first, second = income.person_year(1980, HEAD, _family(1980)).amounts[:2]
    first = replace(first, flags=(*first.flags, "extra"))
    merged = income.merge_amounts([first, second])
    check_shared_facts([first, second], merged)
    with pytest.raises(AssertionError):
        check_shared_facts([first, second], replace(merged, flags=first.flags))
