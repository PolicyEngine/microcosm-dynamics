"""Worked examples and error paths for the starting-stock package.

Every number here is invented for the test and stands for no year's
law or data.
"""

from __future__ import annotations

import hashlib
import importlib
import inspect
import math
import numbers
import sys
from dataclasses import replace
from decimal import Decimal
from fractions import Fraction

import numpy as np
import pytest

from populace_dynamics import claiming
from populace_dynamics.starting_stock import (
    benefit_from_pia,
    claim_age_posterior,
    cola_factor,
    disabled_worker_claim_factor,
    draw_claim_age,
    has_all_four_components,
    has_two_reasons,
    infer_pia,
    is_top_coded,
    needs_linked_pia,
    retired_worker_claim_factor,
    rounding_bound,
    single_year_age,
)
from populace_dynamics.starting_stock import pia as pia_module
from populace_dynamics.starting_stock._numbers import ingest

from .conftest import GUARD, _BarredModuleFinder, check_imports

#: Invented December adjustments.
RATES = {2020: 0.02, 2021: 0.05, 2022: 0.03}
PATH = dict(cola_rates=RATES, eligibility_year=2020, payment_year=2023)
EMPTY = dict(cola_rates={}, eligibility_year=2020, payment_year=2020)


def _uniform(prefix: str, seed: int, person_id: int) -> Fraction:
    """The brief's recipe, written out independently of the package."""
    key = f"{prefix}|{seed}|{person_id}".encode("ascii")
    digest = hashlib.sha256(key).digest()
    return Fraction(int.from_bytes(digest[:8], "big"), 2**64)


# --------------------------------------------------------------------------
# The import guard
# --------------------------------------------------------------------------
def test_import_guard_keeps_barred_modules_out():
    """Check the replay and the local sources even with cached dependencies."""
    assert len(GUARD.barred) == 2
    check_imports("populace_dynamics.starting_stock")


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("transitive", [False, True])
def test_guard_catches_invented_imports(
    tmp_path, monkeypatch, cached, transitive
):
    """A cached parent or helper must not hide a forbidden dependency."""
    root = "invented_stock"
    folder = tmp_path / root
    folder.mkdir()
    (folder / "__init__.py").write_text("")
    (folder / "hidden.py").write_text("")
    (folder / "helper.py").write_text("from . import hidden")
    target = "helper" if transitive else "hidden"
    (folder / "stock.py").write_text(f"from . import {target}")
    monkeypatch.syspath_prepend(str(tmp_path))
    package = f"{root}.stock"
    hidden = f"{root}.hidden"
    guard = _BarredModuleFinder({hidden})
    try:
        if cached:
            # This populates the parent attributes and the helper cache.
            original = importlib.import_module(package)
            assert hidden in sys.modules
        monkeypatch.setattr(sys, "meta_path", [guard, *sys.meta_path])
        with pytest.raises(ImportError, match=hidden):
            check_imports(package, guard)
        importer = "helper" if transitive else "stock"
        assert guard.attempts == [(hidden, f"{root}.{importer}")]
        if cached:
            assert sys.modules[package] is original
            assert sys.modules[root].hidden is sys.modules[hidden]
    finally:
        for name in (package, hidden, f"{root}.helper", root):
            sys.modules.pop(name, None)


@pytest.fixture
def invented_stock(tmp_path, monkeypatch):
    """Make an invented import tree and restore its cache after each case."""
    folder = tmp_path / "toy"
    folder.mkdir()
    (folder / "__init__.py").write_text("")
    (folder / "hidden.py").write_text("class Hidden: pass")
    (folder / "helper.py").write_text("from . import hidden")
    (folder / "stock.py").write_text("class Worker: pass")
    monkeypatch.syspath_prepend(str(tmp_path))
    try:
        yield folder
    finally:
        for name in tuple(sys.modules):
            if name in {"toy", "toy_observer"} or name.startswith("toy."):
                sys.modules.pop(name)


def _toy_guard(monkeypatch):
    guard = _BarredModuleFinder({"toy.hidden"})
    monkeypatch.setattr(sys, "meta_path", [guard, *sys.meta_path])
    return guard


@pytest.mark.parametrize(
    "source",
    [
        "def get():\n    from . import hidden\n    return hidden.Hidden",
        "def get():\n    from . import helper\n    return helper.hidden.Hidden",
        "import sys\nif 'toy.hidden' in sys.modules:\n    from . import hidden",
    ],
)
def test_guard_rejects_cached_shapes(invented_stock, monkeypatch, source):
    (invented_stock / "stock.py").write_text(source)
    hidden = importlib.import_module("toy.hidden")
    stock = importlib.import_module("toy.stock")
    if hasattr(stock, "get"):
        assert stock.get() is hidden.Hidden
    else:
        assert stock.hidden is hidden

    guard = _toy_guard(monkeypatch)
    with pytest.raises(AssertionError, match="toy.stock"):
        check_imports("toy.stock", guard)
    assert sys.modules["toy.stock"] is stock
    assert sys.modules["toy"].hidden is hidden


@pytest.mark.parametrize(
    "statement",
    [
        "import toy.hidden",
        "import toy.hidden as other",
        "from toy import hidden",
        "from toy.hidden import Hidden",
        "from . import hidden",
        "from .hidden import Hidden",
    ],
)
def test_guard_checks_local_dependencies_at_any_depth(
    invented_stock, monkeypatch, statement
):
    (invented_stock / "stock.py").write_text("from . import helper")
    (invented_stock / "helper.py").write_text(f"def get():\n    {statement}")
    with pytest.raises(AssertionError, match="toy.hidden"):
        check_imports("toy.stock", _toy_guard(monkeypatch))


@pytest.mark.parametrize(
    "source",
    [
        "class C:\n    import math",
        "if False:\n    import math",
        "try:\n    import math\nexcept ImportError:\n    pass",
        "from contextlib import nullcontext\nwith nullcontext():\n    import math",
        "for i in ():\n    import math",
        "import importlib\ndef get(): return importlib.import_module('math')",
        "from importlib import import_module as load\nload('math')",
        "def get(): return __import__('math')",
        "import sys as system\ncache = system.modules",
        "from sys import modules as cache",
    ],
)
def test_guard_requires_static_package_imports(
    invented_stock, monkeypatch, source
):
    (invented_stock / "stock.py").write_text(source)
    with pytest.raises(AssertionError, match="toy.stock"):
        check_imports("toy.stock", _toy_guard(monkeypatch))


def test_guard_records_swallowed_attempt(invented_stock, monkeypatch):
    (invented_stock / "stock.py").write_text("from . import helper")
    (invented_stock / "helper.py").write_text(
        "try:\n    from . import hidden\nexcept ImportError:\n    pass"
    )
    guard = _toy_guard(monkeypatch)
    with pytest.raises(AssertionError, match="toy.hidden"):
        check_imports("toy.stock", guard)
    assert guard.attempts


@pytest.mark.parametrize("preload", [False, True])
def test_guard_ignores_unrelated_imports(invented_stock, monkeypatch, preload):
    (invented_stock / "unrelated.py").write_text("from . import hidden")
    (invented_stock / "stock.py").write_text("from . import helper")
    (invented_stock / "helper.py").write_text("def get():\n    import math")
    if preload:
        unrelated = importlib.import_module("toy.unrelated")
    check_imports("toy.stock", _toy_guard(monkeypatch))
    if preload:
        assert sys.modules["toy"].unrelated is unrelated
        assert unrelated.hidden is sys.modules["toy.hidden"]


@pytest.mark.parametrize("replay_only", [False, True])
def test_guard_preserves_observer_identity(
    invented_stock, monkeypatch, replay_only
):
    (invented_stock / "stock.py").write_text(
        "class Worker: pass\nimport toy_observer"
    )
    (invented_stock.parent / "toy_observer.py").write_text(
        "from toy.stock import Worker"
    )
    if replay_only:
        stock = importlib.import_module("toy.stock")
        del sys.modules["toy_observer"]
    before = sys.modules.copy()
    guard = _toy_guard(monkeypatch)
    if replay_only:
        with pytest.raises(ImportError, match="toy_observer"):
            check_imports("toy.stock", guard)
        assert "toy_observer" not in sys.modules
        assert sys.modules["toy.stock"] is stock
    else:
        check_imports("toy.stock", guard)
    assert all(sys.modules[name] is obj for name, obj in before.items())
    observer = importlib.import_module("toy_observer")
    assert observer.Worker is sys.modules["toy"].stock.Worker


# --------------------------------------------------------------------------
# Numeric inputs
# --------------------------------------------------------------------------
def _numpy_fraction(a, b):
    return Fraction(np.int64(a), np.int64(b))


class _FractionSubclass(Fraction):
    pass


@numbers.Rational.register
class _OtherRational:
    def __init__(self, value):
        self.numerator = np.int64(value)
        self.denominator = np.int64(1)


class _IndexOnly:
    def __index__(self):
        return 1


def _check_scalar(call, n, kind):
    """Try every representation at one position, holding the others fixed."""
    expected = call(n)
    for value in (int(n), np.int32(n), np.int64(n), np.uint64(n)):
        if kind == "flag":
            with pytest.raises(TypeError):
                call(value)
        else:
            assert call(value) == expected, (kind, value)

    for value in (
        float(n),
        np.float64(n),
        Fraction(n),
        _FractionSubclass(n),
        _numpy_fraction(n, 1),
        _OtherRational(n),
        Decimal(n),
    ):
        if kind == "number":
            assert call(value) == expected, (kind, value)
        else:
            with pytest.raises(TypeError):
                call(value)

    for value in (True, False):
        if kind == "flag":
            call(value)
        else:
            with pytest.raises(TypeError):
                call(value)
    for value in (
        np.bool_(True),
        np.float16(n),
        np.float32(n),
        np.longdouble(n),
        complex(n),
        "false",
        None,
        object(),
        _IndexOnly(),
    ):
        with pytest.raises(TypeError, match=type(value).__name__):
            call(value)

    for value in (math.nan, math.inf, -math.inf):
        error = ValueError if kind in {"number", "code"} else TypeError
        if kind == "months":
            error = ValueError if math.isnan(value) else OverflowError
        with pytest.raises(error):
            call(value)


_ONE_COLA = dict(cola_rates={1: 1}, eligibility_year=1, payment_year=2)
_CLAIM = dict(
    age=62, birth_year=1960, sex="male", award_shares=lambda s, y: {62: 1}
)
_KEY = dict(person_id=0, seed=0)
_INTEGER_FIELDS = {
    "age",
    "birth_year",
    "eligibility_year",
    "payment_year",
    "person_id",
    "seed",
}


@pytest.mark.parametrize(
    "function, inputs",
    [
        (cola_factor, _ONE_COLA),
        (
            benefit_from_pia,
            dict(**_ONE_COLA, pia=1, claim_factor=1, statutory_rounding=True),
        ),
        (infer_pia, dict(**_ONE_COLA, monthly_benefit=1, claim_factor=1)),
        (rounding_bound, dict(**_ONE_COLA, monthly_benefit=1, claim_factor=1)),
        (
            retired_worker_claim_factor,
            dict(claim_age_months=744, birth_year=1960),
        ),
        (disabled_worker_claim_factor, {}),
        (claim_age_posterior, _CLAIM),
        (draw_claim_age, dict(**_CLAIM, **_KEY)),
        (
            single_year_age,
            dict(
                **_KEY,
                age_top_code=80,
                sex="male",
                age_shares=lambda c, s: {80: 1},
            ),
        ),
        (has_two_reasons, dict(reason_1=1, reason_2=1)),
        (
            has_all_four_components,
            dict(retirement=1, disability=1, survivors=1, dependents=1),
        ),
        (is_top_coded, dict(age_top_code=80)),
        (needs_linked_pia, dict(survivors=1, dependents=1)),
    ],
)
def test_public_numeric_inputs(function, inputs, invented_ssa_parameters):
    if function is retired_worker_claim_factor:
        inputs = dict(inputs, params=invented_ssa_parameters)
    assert set(inputs) == set(inspect.signature(function).parameters)
    for field, default in inputs.items():
        if field in {"sex", "params"}:
            continue

        def call(value, field=field):
            return function(**{**inputs, field: value})

        if field == "cola_rates":
            _check_scalar(lambda year: call({year: 1}), 1, "integer")
            _check_scalar(lambda rate: call({1: rate}), 1, "number")
        elif field in {"award_shares", "age_shares"}:
            first = 62 if field == "award_shares" else 80
            _check_scalar(
                lambda age: call(lambda *_: {age: 1}), first, "integer"
            )
            _check_scalar(
                lambda w, age=first: call(lambda *_: {age: w}), 1, "number"
            )
        elif field == "statutory_rounding":
            _check_scalar(call, True, "flag")
            with pytest.raises(TypeError):
                call(0)
        elif field == "claim_age_months":
            _check_scalar(call, default, "months")
        elif field == "age_top_code":
            _check_scalar(call, default, "code")
        else:
            kind = "integer" if field in _INTEGER_FIELDS else "number"
            _check_scalar(call, default, kind)


def test_schedule_inputs_are_normalized(invented_ssa_parameters):
    def factor(**changes):
        params = replace(invented_ssa_parameters, **changes)
        return tuple(
            retired_worker_claim_factor(age, 1960, params)
            for age in (744, 840)
        )

    _check_scalar(
        lambda y: factor(fra_months_by_birth_year=[(y, 798)]), 1900, "integer"
    )
    _check_scalar(
        lambda n: factor(fra_months_by_birth_year=[(1900, n)]), 798, "integer"
    )
    _check_scalar(
        lambda n: factor(early_first_bracket_months=n), 30, "integer"
    )
    _check_scalar(lambda r: factor(early_monthly_rates=(r, 0)), 1, "number")
    _check_scalar(lambda r: factor(early_monthly_rates=(0, r)), 1, "number")
    _check_scalar(lambda n: factor(max_delayed_months=n), 48, "integer")
    _check_scalar(
        lambda y: factor(delayed_credit_by_birth_year=[(y, 1)]),
        1900,
        "integer",
    )
    _check_scalar(
        lambda r: factor(delayed_credit_by_birth_year=[(1900, r)]), 1, "number"
    )


@pytest.mark.parametrize("value", [Decimal("NaN"), Decimal("Infinity")])
def test_nonfinite_decimal_errors(value):
    with pytest.raises(ValueError):
        infer_pia(value, **EMPTY, claim_factor=1)
    with pytest.raises(TypeError):
        has_two_reasons(1, value)
    with pytest.raises(TypeError):
        claim_age_posterior(
            62, 1960, "male", award_shares=lambda *_: {62: value}
        )


def test_numpy_duration_is_not_an_integer():
    duration = np.timedelta64(1, "D")
    assert isinstance(duration, numbers.Integral)
    with pytest.raises(TypeError):
        has_two_reasons(1, duration)


def test_ingest_returns_plain_scalars():
    assert type(ingest("n", np.int64(1))) is int
    assert type(ingest("f", np.float64(0.7))) is float
    for value in (
        _numpy_fraction(2, 3),
        _FractionSubclass(1),
        _OtherRational(2),
    ):
        q = ingest("q", value)
        assert type(q) is Fraction
        assert type(q.numerator) is type(q.denominator) is int


def test_deliberate_float_conversion_can_change_dollars():
    def paid(factor):
        return benefit_from_pia(
            1000, **EMPTY, claim_factor=factor, statutory_rounding=True
        )

    assert paid(np.float64(0.7)) == paid(0.7) == 700
    assert paid(float(np.float32(0.7))) == 699
    with pytest.raises(TypeError, match="float32"):
        paid(np.float32(0.7))


def test_numpy_fraction_payment():
    paid = benefit_from_pia(
        2001,
        eligibility_year=0,
        payment_year=1,
        cola_rates={0: _numpy_fraction(1, 1_000_000_000_000_003)},
        claim_factor=1,
        statutory_rounding=True,
    )
    assert paid == 2001, paid


@pytest.mark.parametrize(
    "years, numerator, denominator, expected",
    [(3, 1, 1, 1.306041), (40, 1, 1, 7.040200), (0, 212, 213, 1.000000599)],
)
def test_numpy_fraction_bound(years, numerator, denominator, expected):
    def path(fraction):
        return dict(
            eligibility_year=0,
            payment_year=years,
            cola_rates=dict.fromkeys(range(years), fraction(1, 50)),
            claim_factor=fraction(numerator, denominator),
        )

    inputs = path(_numpy_fraction)
    plain = path(Fraction)
    bound = rounding_bound(1000, **inputs)
    assert bound == rounding_bound(1000, **plain)
    assert bound == pytest.approx(expected, abs=5e-7 if years else 5e-10)
    inferred = infer_pia(1000, **inputs)
    assert inferred == infer_pia(1000, **plain)
    back = benefit_from_pia(inferred, **inputs, statutory_rounding=True)
    assert abs(back - 1000) <= bound
    if not years:
        assert (
            benefit_from_pia(1005, **inputs, statutory_rounding=True) == 1000
        )


def test_numpy_fraction_draws():
    half = _numpy_fraction(1, 2)
    assert (
        draw_claim_age(
            0,
            63,
            1960,
            "male",
            award_shares=lambda s, y: {62: half, 63: half},
            seed=0,
        )
        == 63
    )
    assert (
        single_year_age(
            0, 80, "male", age_shares=lambda c, s: {80: half, 81: half}, seed=0
        )
        == 80
    )


# --------------------------------------------------------------------------
# cola_factor
# --------------------------------------------------------------------------
def test_cola_factor_worked_example():
    assert cola_factor(RATES, 2020, 2023) == pytest.approx(1.02 * 1.05 * 1.03)
    assert cola_factor(RATES, 2020, 2022) == pytest.approx(1.071)
    # The eligibility year's own adjustment applies; the payment year's
    # doesn't.
    assert cola_factor(RATES, 2022, 2023) == pytest.approx(1.03)
    assert cola_factor(RATES, 2020, 2020) == 1.0


def test_cola_factor_missing_year():
    with pytest.raises(KeyError, match="2023"):
        cola_factor(RATES, 2020, 2024)


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf])
def test_cola_factor_non_finite_rate(bad):
    with pytest.raises(ValueError, match="finite"):
        cola_factor({2020: 0.02, 2021: bad}, 2020, 2022)


def test_cola_factor_payment_before_eligibility():
    with pytest.raises(ValueError, match="before"):
        cola_factor(RATES, 2021, 2020)


@pytest.mark.parametrize("bad", [-1.0, -1.5])
def test_cola_factor_rate_of_minus_one_or_less(bad):
    with pytest.raises(ValueError, match="COLA"):
        cola_factor({2020: bad}, 2020, 2021)


@pytest.mark.parametrize("year", [2020.0, "2020", True])
def test_cola_factor_non_integer_year(year):
    with pytest.raises(TypeError, match="integer"):
        cola_factor(RATES, year, 2023)


def test_cola_factor_non_numeric_rate():
    with pytest.raises(TypeError, match="real number"):
        cola_factor({2020: "0.02"}, 2020, 2021)


# --------------------------------------------------------------------------
# benefit_from_pia
# --------------------------------------------------------------------------
def test_benefit_from_pia_worked_example_unrounded():
    benefit = benefit_from_pia(
        1500.0, **PATH, claim_factor=0.8, statutory_rounding=False
    )
    assert benefit == pytest.approx(1500.0 * 1.10313 * 0.8)


def test_benefit_from_pia_worked_example_rounded():
    # 1500.00 x 1.02 = 1530.000 -> 1530.0
    # 1530.00 x 1.05 = 1606.500 -> 1606.5
    # 1606.50 x 1.03 = 1654.695 -> 1654.6 (down to the dime)
    # 1654.60 x 0.80 = 1323.680 -> 1323   (down to the dollar)
    benefit = benefit_from_pia(
        1500.0, **PATH, claim_factor=0.8, statutory_rounding=True
    )
    assert benefit == 1323.0


def test_benefit_from_pia_no_adjustment_skips_the_dime():
    # No adjustment, so no dime floor: 1234.56 x 0.75 = 925.92 -> 925.
    benefit = benefit_from_pia(
        1234.56,
        cola_rates={},
        eligibility_year=2024,
        payment_year=2024,
        claim_factor=0.75,
        statutory_rounding=True,
    )
    assert benefit == 925.0


def test_statutory_floors_never_raise_a_nearby_amount():
    for amount, rates in (
        (999.99999999995, {2020: 0.0}),
        (999.9999999995, {}),
        (999.9999999999999, {}),
    ):
        paid = benefit_from_pia(
            amount,
            cola_rates=rates,
            eligibility_year=2020,
            payment_year=2020 + len(rates),
            claim_factor=1.0,
            statutory_rounding=True,
        )
        assert paid == 999, (amount, paid)


@pytest.mark.parametrize(
    "factor, expected",
    [
        (Fraction(11, 15), 1100),
        (11 / 15, 1100),
        (math.nextafter(11 / 15, 0), 1100),
        (Decimal("0.7333333333333333"), 1099),
        (Fraction("0.7333333333333333"), 1099),
        (0.73333333333333, 1099),
        (1, 1500),
    ],
)
def test_claim_factor_reconstruction_is_only_for_close_floats(
    factor, expected
):
    assert (
        benefit_from_pia(
            1500, **EMPTY, claim_factor=factor, statutory_rounding=True
        )
        == expected
    )


@pytest.mark.parametrize(
    "factor, expected",
    [
        (1 - 3 * 2**-52, 1000),
        (
            1 - 2**-50,
            1000,
        ),  # Inclusive relative to q = 1, outside relative to f.
        (math.nextafter(1 - 2**-50, 0), 999),
    ],
)
def test_reconstruction_threshold_relative_to_q(factor, expected):
    paid = benefit_from_pia(
        1000, **EMPTY, claim_factor=factor, statutory_rounding=True
    )
    assert paid == expected


@pytest.mark.parametrize(
    "amount, exact, float_payment, exact_payment",
    [
        (1500, Decimal("0.9999999999999999"), 1500, 1499),
        (12_000_000, Fraction(12_030_001, 12_000_000), 12_030_000, 12_030_001),
    ],
)
def test_float_claim_recovery_limits(
    amount, exact, float_payment, exact_payment
):
    def paid(factor):
        return benefit_from_pia(
            amount, **EMPTY, claim_factor=factor, statutory_rounding=True
        )

    assert paid(float(exact)) == float_payment
    assert paid(exact) == exact_payment


def test_exact_values_survive_the_cola_chain():
    assert (
        benefit_from_pia(
            Decimal("999.9999999999999999999"),
            **EMPTY,
            claim_factor=1,
            statutory_rounding=True,
        )
        == 999
    )
    for rate in (
        Decimal("0.0999999999999999999999"),
        Fraction(1, 10) - Fraction(1, 10**25),
    ):
        assert (
            benefit_from_pia(
                Fraction(1000),
                cola_rates={2020: rate, 2021: 0},
                eligibility_year=2020,
                payment_year=2022,
                claim_factor=10,
                statutory_rounding=True,
            )
            == 10999
        )


def test_rounding_provisions_document_the_three_steps():
    doc = pia_module.__doc__
    assert "415(a)(1)(A)" in doc
    assert "415(i)(2)(A)(ii)" in doc
    assert "415(g)" in doc
    for provision in ("403(a)", "424a", "403(b)", "1395s(a)(1)"):
        assert provision in doc
    assert (
        benefit_from_pia(
            1000.25, **EMPTY, claim_factor=1, statutory_rounding=True
        )
        == 1000
    )


def test_benefit_from_pia_zero_pia():
    for rounding in (False, True):
        assert (
            benefit_from_pia(
                0.0, **PATH, claim_factor=0.8, statutory_rounding=rounding
            )
            == 0.0
        )


@pytest.mark.parametrize("bad", [-0.01, math.nan, math.inf])
def test_benefit_from_pia_bad_pia(bad):
    with pytest.raises(ValueError):
        benefit_from_pia(
            bad, **PATH, claim_factor=0.8, statutory_rounding=True
        )


@pytest.mark.parametrize("bad", [0.0, -0.5, math.nan, math.inf])
def test_benefit_from_pia_bad_claim_factor(bad):
    with pytest.raises(ValueError):
        benefit_from_pia(
            1500.0, **PATH, claim_factor=bad, statutory_rounding=True
        )


def test_benefit_from_pia_non_numeric_pia():
    with pytest.raises(TypeError, match="real number"):
        benefit_from_pia(
            "1500", **PATH, claim_factor=0.8, statutory_rounding=True
        )


def test_benefit_from_pia_passes_cola_errors_through():
    with pytest.raises(KeyError):
        benefit_from_pia(
            1500.0,
            cola_rates=RATES,
            eligibility_year=2020,
            payment_year=2025,
            claim_factor=0.8,
            statutory_rounding=False,
        )


# --------------------------------------------------------------------------
# infer_pia
# --------------------------------------------------------------------------
def test_infer_pia_worked_example():
    benefit = 1500.0 * 1.10313 * 0.8
    assert infer_pia(benefit, **PATH, claim_factor=0.8) == pytest.approx(
        1500.0
    )
    # A rounded benefit infers an unrounded PIA: 1323 / (1.10313 x 0.8).
    assert infer_pia(1323.0, **PATH, claim_factor=0.8) == pytest.approx(
        1323.0 / 0.882504
    )


def test_infer_pia_zero_benefit_returns_zero():
    for zero in (0.0, -0.0, 0):
        result = infer_pia(zero, **PATH, claim_factor=0.8)
        assert result == 0.0
        assert math.copysign(1.0, result) == 1.0


@pytest.mark.parametrize("bad", [-1.0, math.nan, math.inf, -math.inf])
def test_infer_pia_bad_benefit(bad):
    with pytest.raises(ValueError):
        infer_pia(bad, **PATH, claim_factor=0.8)


@pytest.mark.parametrize("bad", [0.0, -0.8, math.nan, math.inf])
def test_infer_pia_bad_claim_factor(bad):
    with pytest.raises(ValueError):
        infer_pia(1000.0, **PATH, claim_factor=bad)


def test_bound_rejects_overflowing_rates():
    with pytest.raises(ValueError):
        rounding_bound(
            cola_rates={2020: 1e200, 2021: 1e200},
            eligibility_year=2020,
            payment_year=2022,
            claim_factor=1,
        )


@pytest.mark.parametrize(
    "rates",
    [
        [1e200] * 2,
        [math.nextafter(-0.5, -1)],
        [math.nextafter(1.0, 2)],
        [0] * 101,
        [Decimal("1e-500")],
        [Decimal("NaN")],
        [Decimal("1.00000000000000001")],
    ],
)
def test_all_paths_refuse_invalid_adjustments(rates):
    path = dict(
        cola_rates=dict(enumerate(rates)),
        eligibility_year=0,
        payment_year=len(rates),
    )
    with pytest.raises(ValueError):
        cola_factor(**path)
    for rounding in (False, True):
        with pytest.raises(ValueError):
            benefit_from_pia(
                1, **path, claim_factor=1, statutory_rounding=rounding
            )
    with pytest.raises(ValueError):
        infer_pia(1, **path, claim_factor=1)
    with pytest.raises(ValueError):
        rounding_bound(**path, claim_factor=1)


@pytest.mark.parametrize(
    "factor",
    [5e-324, math.nextafter(0.001, 0), math.nextafter(10, 11), 10**400],
)
def test_claim_factor_limits(factor):
    for rounding in (False, True):
        with pytest.raises(ValueError):
            benefit_from_pia(
                1, **EMPTY, claim_factor=factor, statutory_rounding=rounding
            )
    with pytest.raises(ValueError):
        infer_pia(1, **EMPTY, claim_factor=factor)
    with pytest.raises(ValueError):
        rounding_bound(**EMPTY, claim_factor=factor)


@pytest.mark.parametrize(
    "amount, factor",
    [
        (47058020596197840.0, 1.53125),
        (72057594037927936.0, 1.53125),
        (5e-324, 0.5),
        (math.nextafter(1e-6, 0), 1),
        (math.nextafter(1e9, math.inf), 1),
        (Decimal("1000000000.00000000001"), 1),
        (Fraction(1, 10**400), 1),
    ],
)
def test_amount_limits(amount, factor):
    for rounding in (False, True):
        with pytest.raises(ValueError):
            benefit_from_pia(
                amount,
                **EMPTY,
                claim_factor=factor,
                statutory_rounding=rounding,
            )
    with pytest.raises(ValueError):
        infer_pia(amount, **EMPTY, claim_factor=factor)
    with pytest.raises(ValueError):
        rounding_bound(amount, **EMPTY, claim_factor=factor)


@pytest.mark.parametrize("amount, factor", [(1e-6, 2), (1e9, 0.5)])
def test_amount_limits_also_apply_to_results(amount, factor):
    with pytest.raises(ValueError):
        infer_pia(amount, **EMPTY, claim_factor=factor)
    with pytest.raises(ValueError):
        rounding_bound(amount, **EMPTY, claim_factor=factor)
    with pytest.raises(ValueError):
        benefit_from_pia(
            amount, **EMPTY, claim_factor=1 / factor, statutory_rounding=False
        )
    with pytest.raises(ValueError):
        benefit_from_pia(1e9, **EMPTY, claim_factor=2, statutory_rounding=True)


@pytest.mark.parametrize(
    "amount", [0, 1e-6, 999.9, math.nextafter(999.9, 0), 1e9]
)
def test_amount_edges_and_dime_neighbors(amount):
    path = dict(
        cola_rates={2020: 0},
        eligibility_year=2020,
        payment_year=2021,
        claim_factor=1,
    )
    assert infer_pia(amount, **path) == amount
    assert benefit_from_pia(amount, **path, statutory_rounding=False) == amount
    paid = benefit_from_pia(amount, **path, statutory_rounding=True)
    assert paid == math.floor(amount)
    for benefit in (amount, paid):
        inferred = infer_pia(benefit, **path)
        back = benefit_from_pia(inferred, **path, statutory_rounding=True)
        assert abs(benefit - back) <= rounding_bound(benefit, **path)


@pytest.mark.parametrize("factor", [0.001, 10])
def test_factor_and_rate_endpoints(factor):
    path = dict(
        cola_rates=dict(enumerate([1, -0.5] * 50)),
        eligibility_year=0,
        payment_year=100,
    )
    assert cola_factor(**path) == 1
    paid = benefit_from_pia(
        1000, **path, claim_factor=factor, statutory_rounding=True
    )
    assert paid == 1000 * factor
    assert infer_pia(paid, **path, claim_factor=factor) == 1000
    assert math.isfinite(rounding_bound(paid, **path, claim_factor=factor))

    for rate in (-0.5, 1):
        path["cola_rates"] = dict.fromkeys(range(100), rate)
        assert cola_factor(**path) == (1 + rate) ** 100
        assert math.isfinite(rounding_bound(**path, claim_factor=factor))


def test_dime_boundary_and_the_float_immediately_below():
    path = dict(
        cola_rates={2020: 0},
        eligibility_year=2020,
        payment_year=2021,
        claim_factor=10,
        statutory_rounding=True,
    )
    assert benefit_from_pia(999.9, **path) == 9999
    assert benefit_from_pia(math.nextafter(999.9, 0), **path) == 9998


def test_infer_pia_non_numeric_benefit():
    with pytest.raises(TypeError, match="real number"):
        infer_pia(None, **PATH, claim_factor=0.8)


def test_infer_pia_passes_cola_errors_through():
    with pytest.raises(ValueError, match="before"):
        infer_pia(
            1000.0,
            cola_rates=RATES,
            eligibility_year=2023,
            payment_year=2020,
            claim_factor=0.8,
        )


# --------------------------------------------------------------------------
# rounding_bound
# --------------------------------------------------------------------------
def test_rounding_bound_worked_example():
    # S_1 = 1, S_2 = 1 x 1.05 + 1 = 2.05, S_3 = 2.05 x 1.03 + 1 = 3.1115;
    # Floors contribute 0.1 x 0.8 x 3.1115 + 1 = 1.24892.
    bound = rounding_bound(**PATH, claim_factor=0.8)
    assert 1.24892 < bound < 1.248922
    # The round trip from 1323 opens a one-dollar gap, inside the bound:
    # 1499.143... -> 1529.1 -> 1605.5 -> 1653.6 -> 1322.88 -> 1322.
    pia = infer_pia(1323.0, **PATH, claim_factor=0.8)
    back = benefit_from_pia(
        pia, **PATH, claim_factor=0.8, statutory_rounding=True
    )
    assert back == 1322.0
    assert abs(back - 1323.0) <= bound


def test_rounding_bound_without_adjustment_includes_float_error():
    bound = rounding_bound(
        cola_rates={},
        eligibility_year=2024,
        payment_year=2024,
        claim_factor=0.7,
    )
    assert 1.0 < bound < 1.000001, bound


def test_bound_covers_reconstruction_and_division():
    factor = math.nextafter(1, 0)
    ratio = 1 / Fraction(factor)
    exact = 1 + 10**9 * (abs(ratio - 1) + 5 * ratio / 2**53)
    bound = rounding_bound(**EMPTY, claim_factor=factor)
    assert Fraction(bound) >= exact
    assert bound == math.nextafter(float(exact), math.inf)


@pytest.mark.parametrize("bad", [0.0, -1.0, math.nan])
def test_rounding_bound_bad_claim_factor(bad):
    with pytest.raises(ValueError):
        rounding_bound(**PATH, claim_factor=bad)


def test_rounding_bound_passes_cola_errors_through():
    with pytest.raises(KeyError):
        rounding_bound(
            cola_rates=RATES,
            eligibility_year=2019,
            payment_year=2023,
            claim_factor=0.8,
        )


# --------------------------------------------------------------------------
# Claim factors
# --------------------------------------------------------------------------
def test_retired_worker_claim_factor_worked_example(invented_ssa_parameters):
    params = invented_ssa_parameters
    # Born 1960: the INVENTED full retirement age is 798 months.
    # At 62 (744 months), 54 months early: 30 x 0.006 + 24 x 0.004 = 0.276.
    assert retired_worker_claim_factor(744, 1960, params) == pytest.approx(
        0.724
    )
    assert retired_worker_claim_factor(798, 1960, params) == 1.0
    # At 70 (840 months), 42 months late at 0.07 a year: + 0.245.
    assert retired_worker_claim_factor(840, 1960, params) == pytest.approx(
        1.245
    )
    for months in (744, 770, 798, 820, 840):
        assert retired_worker_claim_factor(
            months, 1960, params
        ) == claiming.benefit_factor(months, 1960, params)


@pytest.fixture
def claim_schedule(invented_ssa_parameters):
    return replace(
        invented_ssa_parameters,
        fra_months_by_birth_year=[(1900, 792)],
        early_first_bracket_months=36,
    )


@pytest.mark.parametrize(
    "months, rate, pia, expected",
    [
        (759, Fraction(29, 1000), 1000, 43),
        (758, Fraction(4503, 1_000_000), Fraction(500_000_000, 423_449), 1000),
    ],
)
def test_fractional_claim_payment(claim_schedule, months, rate, pia, expected):
    params = replace(claim_schedule, early_monthly_rates=(rate, rate))
    oracle = claiming.benefit_factor(months, 1960, params)
    factor = retired_worker_claim_factor(months, 1960, params)

    def paid(claim):
        return benefit_from_pia(
            pia, **EMPTY, claim_factor=claim, statutory_rounding=True
        )

    assert (factor, paid(factor)) == (oracle, paid(oracle))
    assert paid(oracle) == expected


@pytest.mark.parametrize("rate", [_numpy_fraction(29, 1000), Decimal("0.029")])
def test_exact_claim_rate_equivalence(claim_schedule, rate):
    exact = Fraction(29, 1000)
    reference = replace(claim_schedule, early_monthly_rates=(exact, exact))
    params = replace(claim_schedule, early_monthly_rates=(rate, rate))
    assert retired_worker_claim_factor(
        759, 1960, params
    ) == claiming.benefit_factor(759, 1960, reference)


def test_oracle_receives_plain_rates(claim_schedule, monkeypatch):
    oracle = claiming.benefit_factor

    def check_rates(months, birth, params):
        first, second = params.early_monthly_rates
        assert type(first) is int
        assert type(second) is float
        credits = [rate for _, rate in params.delayed_credit_by_birth_year]
        assert credits == [Fraction(1, 7), Fraction(3, 40), Fraction(2)]
        for rate in credits:
            assert type(rate) is Fraction
            assert type(rate.numerator) is type(rate.denominator) is int
        return oracle(months, birth, params)

    monkeypatch.setattr(claiming, "benefit_factor", check_rates)
    params = replace(
        claim_schedule,
        early_monthly_rates=(0, 0.005),
        delayed_credit_by_birth_year=[
            (1900, _numpy_fraction(1, 7)),
            (1950, Decimal("0.075")),
            (1970, _OtherRational(2)),
        ],
    )
    retired_worker_claim_factor(836, 1960, params)


@pytest.mark.parametrize(
    "huge", [Decimal("1e309"), 10**309, Fraction(10**309)]
)
def test_unused_early_rate_is_harmless(claim_schedule, huge):
    params = replace(claim_schedule, early_monthly_rates=(0.005, huge))
    small = replace(claim_schedule, early_monthly_rates=(0.005, 0.001))
    assert retired_worker_claim_factor(
        778, 1960, params
    ) == retired_worker_claim_factor(778, 1960, small)


@pytest.mark.parametrize(
    "rate", [Decimal("1e309"), 10**309, Fraction(10**309), 1e308]
)
def test_nonfinite_claim_factor_raises(claim_schedule, rate):
    params = replace(
        claim_schedule, delayed_credit_by_birth_year=[(1900, rate)]
    )
    with pytest.raises(
        ValueError, match="^claim factor must be finite$"
    ) as err:
        retired_worker_claim_factor(836, 1960, params)
    assert err.value.__context__ is None
    assert err.value.__cause__ is None


def test_retired_worker_claim_factor_uncovered_birth_year(
    invented_ssa_parameters,
):
    with pytest.raises(KeyError):
        retired_worker_claim_factor(744, 1850, invented_ssa_parameters)


def test_disabled_worker_claim_factor_is_one():
    assert disabled_worker_claim_factor() == 1.0
    # So a disabled worker's PIA is the benefit over the COLA factor.
    assert infer_pia(
        1103.13, **PATH, claim_factor=disabled_worker_claim_factor()
    ) == pytest.approx(1000.0)


# --------------------------------------------------------------------------
# claim_age_posterior
# --------------------------------------------------------------------------
#: Invented award shares by (entitlement year, claim age), in percent.
_TABLE = {
    "female": {(2022, 62): 40.0, (2023, 63): 20.0, (2024, 64): 40.0},
    "male": {(2022, 62): 10.0, (2023, 63): 30.0, (2024, 64): 60.0},
}


class _Shares:
    """Invented award shares that record how they were called."""

    def __init__(self, table=None):
        self.table = _TABLE if table is None else table
        self.calls = []

    def __call__(self, sex, year):
        self.calls.append((sex, year))
        return {
            age: self.table[sex].get((year, age), 0.0)
            for age in claiming.CLAIM_AGES
        }


def test_claim_age_posterior_worked_example():
    shares = _Shares()
    # Aged 64, born 1960: claim ages 62, 63 and 64, entitled in 2022,
    # 2023 and 2024.
    posterior = claim_age_posterior(64, 1960, "female", award_shares=shares)
    assert posterior == pytest.approx({62: 0.4, 63: 0.2, 64: 0.4})
    assert list(posterior) == [62, 63, 64]
    assert shares.calls == [
        ("female", 2022),
        ("female", 2023),
        ("female", 2024),
    ]
    male = claim_age_posterior(64, 1960, "male", award_shares=_Shares())
    assert male == pytest.approx({62: 0.1, 63: 0.3, 64: 0.6})


def test_claim_age_posterior_stops_at_seventy():
    def flat(sex, year):
        return {age: 1.0 for age in claiming.CLAIM_AGES}

    posterior = claim_age_posterior(83, 1940, "male", award_shares=flat)
    assert list(posterior) == list(range(62, 71))
    assert posterior[70] == pytest.approx(1 / 9)


def test_claim_age_posterior_under_62():
    with pytest.raises(ValueError, match="no claim age"):
        claim_age_posterior(61, 1963, "female", award_shares=_Shares())


def test_claim_age_posterior_all_zero():
    # Born 1950, aged 70: the table holds no share for 2012 to 2020.
    with pytest.raises(ValueError, match="every weight is zero"):
        claim_age_posterior(70, 1950, "female", award_shares=_Shares())


@pytest.mark.parametrize("bad", [-5.0, math.nan, math.inf])
def test_claim_age_posterior_bad_share(bad):
    table = {"female": {(2022, 62): 40.0, (2023, 63): bad}}
    with pytest.raises(ValueError):
        claim_age_posterior(64, 1960, "female", award_shares=_Shares(table))


def test_claim_age_posterior_missing_age():
    def partial(sex, year):
        return {62: 1.0}

    with pytest.raises(KeyError, match="claim age 63"):
        claim_age_posterior(63, 1960, "male", award_shares=partial)


def test_claim_age_posterior_non_integer_age():
    with pytest.raises(TypeError, match="integer"):
        claim_age_posterior(64.5, 1960, "female", award_shares=_Shares())


# --------------------------------------------------------------------------
# draw_claim_age
# --------------------------------------------------------------------------
def test_draw_claim_age_worked_example():
    u = _uniform("populace_dynamics.starting_stock.claim_age.v1", 7, 12345)
    assert 0.0 <= u < 1.0
    # Walk 62 (0.4), 63 (0.6 cumulative), 64 (1.0).
    expected = 62 if u < 0.4 else 63 if u < 0.6 else 64
    drawn = draw_claim_age(
        12345, 64, 1960, "female", award_shares=_Shares(), seed=7
    )
    assert drawn == expected
    # The uniform for this key is 0.1836..., so the draw is 62.
    assert u == pytest.approx(0.18360, abs=1e-5)
    assert drawn == 62


def test_draw_claim_age_at_float_boundary():
    first = 0.18360277571728784
    shares = {62: first, 63: 1 - first}
    drawn = draw_claim_age(
        12345, 63, 1960, "female", award_shares=lambda s, y: shares, seed=7
    )
    assert drawn == 62


@pytest.mark.parametrize("extra", [0, 1])
def test_draws_resolve_one_hash_word(extra):
    # Equality advances past the first weight. One more unit selects it.
    claim = 0x2F00976D291B6305 + extra
    year = 0xD824060E2F6E6FFD + extra
    shares = {63: 2**64 - claim, 62: claim}
    assert (
        draw_claim_age(
            12345, 63, 1960, "female", award_shares=lambda s, y: shares, seed=7
        )
        == 63 - extra
    )
    band = {82: 0, 81: 2**64 - year, 80: year}
    assert (
        single_year_age(
            12345, 80, "female", age_shares=lambda c, s: band, seed=7
        )
        == 81 - extra
    )
    fractions = {age: Fraction(w, 2**64) for age, w in band.items()}
    assert (
        single_year_age(
            12345, 80, "female", age_shares=lambda c, s: fractions, seed=7
        )
        == 81 - extra
    )


def test_draw_and_posterior_handle_integer_counts_beyond_float_range():
    def counts(sex, year):
        return {62: 10**400, 63: 3 * 10**400}

    posterior = claim_age_posterior(63, 1960, "male", award_shares=counts)
    assert posterior == {62: 0.25, 63: 0.75}
    assert all(isinstance(p, float) for p in posterior.values())
    assert (
        draw_claim_age(12345, 63, 1960, "male", award_shares=counts, seed=7)
        == 62
    )


def test_display_can_lose_a_weight_kept_by_the_draw(monkeypatch):
    def shares(sex, year):
        return {62: 1, 63: 10**400}

    assert claim_age_posterior(63, 1960, "male", award_shares=shares) == {
        62: 0.0,
        63: 1.0,
    }
    # Only the first point of the 64-bit grid can hit this tiny first bin.
    monkeypatch.setattr(
        "populace_dynamics.starting_stock.claim_age._hash_word",
        lambda *args: 0,
    )
    assert (
        draw_claim_age(0, 63, 1960, "male", award_shares=shares, seed=0) == 62
    )


def test_draw_claim_age_follows_the_key():
    a = draw_claim_age(5, 66, 1958, "male", award_shares=_flat, seed=11)
    b = draw_claim_age(5, 66, 1958, "male", award_shares=_flat, seed=11)
    assert a == b
    seen = {
        draw_claim_age(pid, 66, 1958, "male", award_shares=_flat, seed=11)
        for pid in range(200)
    }
    assert seen == {62, 63, 64, 65, 66}


def _flat(sex, year):
    return {age: 1.0 for age in claiming.CLAIM_AGES}


@pytest.mark.parametrize("bad", [1.5, "7", True, None])
def test_draw_claim_age_bad_seed(bad):
    with pytest.raises(TypeError):
        draw_claim_age(1, 66, 1958, "male", award_shares=_flat, seed=bad)


@pytest.mark.parametrize("bad", [2.0, "12", False])
def test_draw_claim_age_bad_person_id(bad):
    with pytest.raises(TypeError):
        draw_claim_age(bad, 66, 1958, "male", award_shares=_flat, seed=1)


def test_draw_claim_age_passes_posterior_errors_through():
    with pytest.raises(ValueError, match="no claim age"):
        draw_claim_age(1, 60, 1964, "male", award_shares=_flat, seed=1)


# --------------------------------------------------------------------------
# single_year_age
# --------------------------------------------------------------------------
def _band_shares(top_code, sex):
    if top_code == 80:
        return {80: 1.0, 81: 1.0, 82: 1.0, 83: 1.0, 84: 1.0}
    return {85: 4.0, 86: 3.0, 87: 2.0, 88: 1.0}


def test_single_year_age_worked_example():
    u = _uniform(
        "populace_dynamics.starting_stock.single_year_age.v1", 7, 12345
    )
    drawn = single_year_age(
        12345, 80, "female", age_shares=_band_shares, seed=7
    )
    # The uniform for this key is 0.8443..., the fifth of five ages.
    assert u == pytest.approx(0.84430, abs=1e-5)
    assert drawn == 80 + int(u * 5)
    assert drawn == 84
    # The single-year key is not the claim-age key, so the two uniforms
    # differ for the same seed and person.
    assert u != _uniform(
        "populace_dynamics.starting_stock.claim_age.v1", 7, 12345
    )
    upper = single_year_age(
        12345, 85, "female", age_shares=_band_shares, seed=7
    )
    cumulative = [0.4, 0.7, 0.9, 1.0]
    assert upper == 85 + next(i for i, c in enumerate(cumulative) if c > u)
    assert upper == 87


@pytest.mark.parametrize("code", [79, 81, 84, 86])
def test_single_year_age_not_a_top_code(code):
    with pytest.raises(ValueError, match="not a top code"):
        single_year_age(1, code, "male", age_shares=_band_shares, seed=1)


@pytest.mark.parametrize(
    "code, shares",
    [(80, {80: 1.0, 85: 1.0}), (85, {84: 1.0, 85: 1.0})],
)
def test_single_year_age_share_outside_the_band(code, shares):
    with pytest.raises(ValueError, match="outside"):
        single_year_age(
            1, code, "male", age_shares=lambda c, s: shares, seed=1
        )


@pytest.mark.parametrize(
    "shares",
    [{80: -1.0, 81: 2.0}, {80: math.nan}, {80: 0.0, 81: 0.0}, {}],
)
def test_single_year_age_bad_shares(shares):
    with pytest.raises(ValueError):
        single_year_age(1, 80, "male", age_shares=lambda c, s: shares, seed=1)


def test_decimal_digit_limit_on_draw_keys_and_award_year():
    limit = sys.get_int_max_str_digits()
    if not limit:
        pytest.skip("Python's decimal digit limit is disabled")
    oversized = 10**limit
    message = "integer string conversion"
    with pytest.raises(ValueError, match=message):
        draw_claim_age(oversized, **_CLAIM, seed=0)
    with pytest.raises(ValueError, match=message):
        single_year_age(1, 80, "male", age_shares=_band_shares, seed=oversized)
    with pytest.raises(ValueError, match=message):
        claim_age_posterior(62, oversized, "male", award_shares=_flat)


def test_single_year_age_bad_seed():
    with pytest.raises(TypeError):
        single_year_age(1, 80, "male", age_shares=_band_shares, seed=0.5)


# --------------------------------------------------------------------------
# limits
# --------------------------------------------------------------------------
def test_has_two_reasons_worked_example():
    assert has_two_reasons(1, 3) is True
    assert has_two_reasons(1, 0) is False
    assert has_two_reasons(0, 0) is False


def test_has_all_four_components_worked_example():
    assert has_all_four_components(900.0, 50.0, 25.0, 10.0) is True
    assert has_all_four_components(900.0, 0.0, 25.0, 10.0) is False


def test_is_top_coded_worked_example():
    assert is_top_coded(80) is True
    assert is_top_coded(85) is True
    assert is_top_coded(79) is False
    assert is_top_coded(84) is False


def test_needs_linked_pia_worked_example():
    assert needs_linked_pia(300.0, 0.0) is True
    assert needs_linked_pia(0.0, 120.0) is True
    assert needs_linked_pia(0.0, 0.0) is False


@pytest.mark.parametrize(
    "call",
    [
        lambda: has_two_reasons(math.nan, 1),
        lambda: has_two_reasons(0, math.nan),
        lambda: has_all_four_components(0, 1, 2, math.nan),
        lambda: needs_linked_pia(1, math.inf),
        lambda: has_all_four_components(1.0, 1.0, 1.0, math.inf),
        lambda: is_top_coded(math.nan),
        lambda: needs_linked_pia(math.nan, 0.0),
    ],
)
def test_limits_refuse_non_finite_values(call):
    with pytest.raises(ValueError, match="finite"):
        call()


@pytest.mark.parametrize(
    "call",
    [
        lambda: has_two_reasons("1", 1),
        lambda: has_all_four_components(1.0, 1.0, None, 1.0),
        lambda: is_top_coded(True),
        lambda: needs_linked_pia(0.0, "5"),
    ],
)
def test_limits_refuse_non_numbers(call):
    with pytest.raises(TypeError, match="real number|integer"):
        call()


@pytest.mark.parametrize("code", [80.0, 85.0, True])
def test_top_code_flag_and_draw_require_integers(code):
    with pytest.raises(TypeError, match="integer"):
        is_top_coded(code)
    with pytest.raises(TypeError, match="integer"):
        single_year_age(1, code, "male", age_shares=_band_shares, seed=1)
