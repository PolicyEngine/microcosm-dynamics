"""Tests of the H1 keys. Hash values come from another program."""

from __future__ import annotations

import hashlib
import math
from fractions import Fraction

import numpy as np
import pytest

from populace_dynamics.history_attachment import keys

ROOT = "populace_dynamics.history_attachment."
TOP = 2**64


def slow_word(text):
    """The first sixteen hex digits, read as a number."""
    return int(hashlib.sha256(text.encode()).hexdigest()[:16], 16)


def numerator(value):
    """The word whose share is exactly this double."""
    exact = Fraction(value) * TOP
    assert exact.denominator == 1
    return int(exact)


def set_words(monkeypatch, by_name):
    """Make ``word`` return a chosen number for each named prefix."""

    def fake(text):
        for name, value in by_name.items():
            if text.startswith(ROOT + name + ".v1|"):
                return value
        raise AssertionError(text)

    monkeypatch.setattr(keys, "word", fake)


def test_word_matches_published_digest():
    # FIPS 180 example: SHA-256("abc") starts ba7816bf 8f01cfea.
    assert keys.word("abc") == 0xBA7816BF8F01CFEA
    assert type(keys.word("abc")) is int


def test_word_refuses_text_outside_ascii_and_other_types():
    with pytest.raises(ValueError, match="ASCII"):
        keys.word("caf\u00e9")
    with pytest.raises(ValueError, match="text"):
        keys.word(b"abc")


def test_share_divides_by_two_to_the_64():
    assert keys.share("abc") == 0xBA7816BF8F01CFEA / TOP


def test_share_can_round_to_one(monkeypatch):
    monkeypatch.setattr(keys, "word", lambda text: TOP - 1)
    assert keys.share("any") == 1.0


@pytest.mark.parametrize(
    ("key", "expected"),
    [
        ("zero|1001", 0x6B8B2991E06C15E1),
        ("cap|1001", 0x611378E30E455534),
        ("near|1001", 0x8D720821E15F2026),
        ("class|p100|7300|1001", 0x2E186D6BDA7E2173),
    ],
)
def test_hd_word(key, expected):
    assert keys.hd_word(key) == expected


@pytest.mark.parametrize("name", ["zero", "cap", "near"])
def test_hd_words_keep_the_order_of_unsorted_ids(name):
    ids = [1001, 7, 0, 68_001_170, 7]
    expected = [slow_word(f"{ROOT}hd.v1|{name}|{i}") for i in ids]
    for given in (ids, np.array(ids), tuple(ids)):
        words = keys.hd_words(name, given)
        assert words.dtype == np.uint64
        assert words.tolist() == expected
    assert max(expected) > 2**63  # a signed number would have failed


def test_hd_words_of_nobody():
    words = keys.hd_words("zero", [])
    assert words.dtype == np.uint64
    assert words.size == 0


@pytest.mark.parametrize("name", ["tie", "donor", "Zero", "", "zero|1"])
def test_hd_words_refuse_other_names(name):
    with pytest.raises(ValueError, match="zero, cap or near"):
        keys.hd_words(name, [1])


BAD_IDS = [True, np.True_, 1.0, np.float64(1), "1", None, -1]


@pytest.mark.parametrize("bad", BAD_IDS)
def test_ids_must_be_whole_numbers(bad):
    calls = [
        lambda: keys.hd_words("zero", [1, bad]),
        lambda: keys.chain_word("ae", 7300, bad, 1980, "zero"),
        lambda: keys.earnings_file_part(bad),
        lambda: keys.in_fill_gate_test(bad),
        lambda: keys.in_bite_part(bad),
        lambda: keys.bite_fold(bad),
        lambda: keys.is_held_out(bad, 100),
    ]
    for call in calls:
        with pytest.raises(ValueError, match="whole number"):
            call()


@pytest.mark.parametrize(
    ("fields", "expected"),
    [
        (("ae", 7300, 12, 1980, "zero"), 0x71DD6CEFDBA1061F),
        (("pb3", 7319, 4001, 1999, "level"), 0x9EB2F37C89A8D473),
        (("p100", 7300, 5, 2000, "donor"), 0xD22CB41BACC7F8C7),
    ],
)
def test_chain_word(fields, expected):
    assert keys.chain_word(*fields) == expected
    c, s, person, year, use = fields
    from_numpy = keys.chain_word(
        c, np.int64(s), np.int32(person), np.int16(year), use
    )
    assert from_numpy == expected


@pytest.mark.parametrize("c", ["ae", "ae0", "f24", "p100", "p104", "pb0"])
def test_chain_word_takes_every_configuration(c):
    expected = slow_word(f"{ROOT}chain.v1|{c}|7300|1|1980|zero")
    assert keys.chain_word(c, 7300, 1, 1980, "zero") == expected


@pytest.mark.parametrize(
    "fields",
    [
        ("ae", 7300, 1, 1980, "class"),
        ("ae", 7300, 1, 1980, "Zero"),
        ("ae", 7300, 1, 1980, ""),
        ("ae", 7300, 1, 1980, ["zero"]),
        ("ae18", 7300, 1, 1980, "zero"),
        ("pb5", 7300, 1, 1980, "zero"),
        ("p99", 7300, 1, 1980, "zero"),
        ("p100\n", 7300, 1, 1980, "zero"),
        ("ae|7300", 7300, 1, 1980, "zero"),
        (100, 7300, 1, 1980, "zero"),
        ("ae", 7299, 1, 1980, "zero"),
        ("ae", 7320, 1, 1980, "zero"),
        ("ae", 7300.0, 1, 1980, "zero"),
        ("ae", 7300, 1, 1980.0, "zero"),
    ],
)
def test_chain_word_refuses(fields):
    with pytest.raises(ValueError):
        keys.chain_word(*fields)


@pytest.mark.parametrize(
    ("arm", "seed", "component"),
    [(1, 0, 0), (1, 0, 7), (2, 100, 3), (2, 104, 3), (3, 0, 1), (4, 4, 2)],
)
def test_fit_seed_is_the_first_draw(arm, seed, component):
    # NumPy takes a draw below 2**32 from the low half of the first
    # 64 bits of the generator.
    sequence = np.random.SeedSequence([7400, arm, seed, component])
    raw = int(np.random.PCG64(sequence).random_raw())
    found = keys.fit_seed(arm, seed, component)
    assert found == raw % 2**32
    assert type(found) is int


@pytest.mark.parametrize(
    ("arm", "seed", "component"),
    [
        (0, 0, 1),
        (5, 0, 1),
        (1, 100, 1),
        (2, 0, 1),
        (2, 105, 1),
        (3, 1, 1),
        (4, 5, 1),
        (1, 0, -1),
        (1, 0, 1.0),
        (True, 0, 1),
        (1, False, 1),
    ],
)
def test_fit_seed_refuses(arm, seed, component):
    with pytest.raises(ValueError):
        keys.fit_seed(arm, seed, component)


def test_earnings_file_part_by_exact_shares():
    seen = set()
    for person in range(1, 1001):
        n = slow_word(f"{ROOT}split.v1|{person}")
        if 10 * n < 6 * TOP:
            expected = "TRAIN"
        elif 10 * n < 8 * TOP:
            expected = "DEV"
        else:
            expected = "TEST"
        assert keys.earnings_file_part(person) == expected
        seen.add(expected)
    assert seen == {"TRAIN", "DEV", "TEST"}


@pytest.mark.parametrize(
    ("n", "expected"),
    [
        (0, "TRAIN"),
        (numerator(math.nextafter(0.6, 0)), "TRAIN"),
        (numerator(0.6), "DEV"),
        (numerator(math.nextafter(0.8, 0)), "DEV"),
        (numerator(0.8), "TEST"),
        (TOP - 1, "TEST"),  # this share rounds to 1
    ],
)
def test_earnings_file_part_at_its_bounds(monkeypatch, n, expected):
    set_words(monkeypatch, {"split": n})
    assert keys.earnings_file_part(1) == expected


FILL = "populace_dynamics.epuf_fill.split.v1|"


def test_fill_gate_test_by_exact_shares():
    seen = set()
    for person in range(1, 1001):
        expected = 10 * slow_word(f"{FILL}{person}") >= 8 * TOP
        assert keys.in_fill_gate_test(person) is expected
        assert keys.in_fill_gate_test(np.int64(person)) is expected
        seen.add((keys.earnings_file_part(person), expected))
    # The two splits are different, so every pair of answers turns up.
    assert len(seen) == 6


@pytest.mark.parametrize(
    ("n", "expected"),
    [
        (0, False),
        (numerator(math.nextafter(0.8, 0)), False),
        # Just under four fifths, and it rounds to the double 0.8.
        (numerator(0.8) - 1000, True),
        (numerator(0.8), True),
        (numerator(math.nextafter(0.8, 1)), True),
        (TOP - 1, True),  # this share rounds to 1
    ],
)
def test_fill_gate_test_at_its_bound(monkeypatch, n, expected):
    monkeypatch.setattr(keys, "word", {f"{FILL}12": n}.__getitem__)
    assert keys.in_fill_gate_test(12) is expected


def test_bite_part_folds_and_held_out_units():
    folds, held = set(), 0
    for unit in range(1, 1001):
        in_bite = 5 * slow_word(f"{ROOT}psid_bite.v1|{unit}") < TOP
        assert keys.in_bite_part(unit) is in_bite
        if in_bite:
            n = slow_word(f"{ROOT}psid_bite_fold.v1|{unit}")
            assert keys.bite_fold(unit) == 5 * n // TOP
            folds.add(5 * n // TOP)
        else:
            with pytest.raises(ValueError, match="outside the bite part"):
                keys.bite_fold(unit)
        for seed in range(100, 105):
            n = slow_word(f"{ROOT}psid_split.v1|{seed}|{unit}")
            expected = not in_bite and 5 * n < TOP
            assert keys.is_held_out(unit, seed) is expected
            held += expected
    assert folds == {0, 1, 2, 3, 4}
    assert held > 0


def test_a_bite_unit_is_never_held_out(monkeypatch):
    set_words(monkeypatch, {"psid_bite": 0, "psid_split": 0})
    assert not any(keys.is_held_out(1, seed) for seed in range(100, 105))
    set_words(monkeypatch, {"psid_bite": TOP - 1, "psid_split": 0})
    assert all(keys.is_held_out(1, seed) for seed in range(100, 105))


def test_the_bound_of_a_fifth(monkeypatch):
    below, at = numerator(math.nextafter(0.2, 0)), numerator(0.2)
    set_words(monkeypatch, {"psid_bite": below})
    assert keys.in_bite_part(1)
    set_words(monkeypatch, {"psid_bite": at, "psid_split": below})
    assert not keys.in_bite_part(1)
    assert keys.is_held_out(1, 100)
    set_words(monkeypatch, {"psid_bite": at, "psid_split": at})
    assert not keys.is_held_out(1, 100)


def test_the_fold_takes_the_product_in_doubles(monkeypatch):
    # The double 0.6 lies just under three fifths, but five times it rounds to 3.
    at = numerator(0.6)
    assert 5 * at < 3 * TOP
    set_words(monkeypatch, {"psid_bite": 0, "psid_bite_fold": at})
    assert keys.bite_fold(1) == 3


def test_no_fold_for_a_share_that_rounds_to_one(monkeypatch):
    last = numerator(math.nextafter(1.0, 0))
    set_words(monkeypatch, {"psid_bite": 0, "psid_bite_fold": last})
    assert keys.bite_fold(1) == 4
    set_words(monkeypatch, {"psid_bite": 0, "psid_bite_fold": TOP - 1})
    with pytest.raises(ValueError, match="rounds to 1"):
        keys.bite_fold(1)


@pytest.mark.parametrize("seed", [99, 105, 0, 100.0, True])
def test_is_held_out_refuses_other_seeds(seed):
    with pytest.raises(ValueError):
        keys.is_held_out(1, seed)
