"""Hash keys, splits and seeds of the H1 registration.

Every draw and split hashes an ASCII string with SHA-256 and reads the first
eight bytes as an unsigned big-endian integer. Ids, seeds and years enter the
string in decimal. Draws and ordering keys leave here as whole numbers. The
splits compare shares in double precision.
"""

from __future__ import annotations

import hashlib
import math
import re
from collections.abc import Iterable

import numpy as np

__all__ = [
    "bite_fold",
    "chain_word",
    "earnings_file_part",
    "fit_seed",
    "hd_word",
    "hd_words",
    "in_bite_part",
    "in_fill_gate_test",
    "is_held_out",
    "share",
    "whole_number",
    "word",
]

_ROOT = "populace_dynamics.history_attachment."
_HD = _ROOT + "hd.v1|"
_CHAIN = _ROOT + "chain.v1|"
_SPLIT = _ROOT + "split.v1|"
_BITE = _ROOT + "psid_bite.v1|"
_BITE_FOLD = _ROOT + "psid_bite_fold.v1|"
_PSID_SPLIT = _ROOT + "psid_split.v1|"
#: The earlier fill gate's own split of the earnings file.
_FILL_SPLIT = "populace_dynamics.epuf_fill.split.v1|"

_DRAW_SEEDS = range(7300, 7320)
_SPLIT_SEEDS = range(100, 105)
_FOLDS = range(5)
#: The seeds of each arm code: E, P, the frame, and arm P's bite check.
_FIT_SEEDS = {1: range(1), 2: _SPLIT_SEEDS, 3: range(1), 4: _FOLDS}
#: Arm E deployed and method only, arm P's seeds, its bite folds, the frame.
_CONFIGURATION = re.compile(r"ae|ae0|p10[0-4]|pb[0-4]|f24")


def whole_number(value: int, what: str) -> int:
    """Return ``value`` as an int, if it is a whole number of 0 or more."""
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, np.integer))
        or value < 0
    ):
        raise ValueError(f"The {what} must be a whole number of 0 or more.")
    return int(value)


def word(text: str) -> int:
    """First eight bytes, big-endian, of the SHA-256 of ASCII ``text``."""
    if not isinstance(text, str):
        raise ValueError("A key must be text.")
    if not text.isascii():
        raise ValueError("A key must be ASCII text.")
    digest = hashlib.sha256(text.encode("ascii")).digest()
    return int.from_bytes(digest[:8], "big")


def share(text: str) -> float:
    """``word(text) / 2**64`` in double precision, which can round to 1."""
    return word(text) / 2**64


def hd_word(key: str) -> int:
    """The word of one H-D key, such as ``zero|1001`` ("Uniforms")."""
    return word(f"{_HD}{key}")


def hd_words(name: str, ids: Iterable[int]) -> np.ndarray:
    """The words of ``name|id`` for many ids, in the order given."""
    if name not in ("zero", "cap", "near"):
        raise ValueError("The key's name must be zero, cap or near.")
    start = hashlib.sha256(f"{_HD}{name}|".encode("ascii"))
    words = bytearray()
    for one in ids:
        digest = start.copy()
        digest.update(b"%d" % whole_number(one, "id"))
        words += digest.digest()[:8]
    return np.frombuffer(bytes(words), dtype=">u8").astype(np.uint64)


def chain_word(c: str, s: int, person: int, year: int, use: str) -> int:
    """The numerator of one draw of H-A, H-B, H-C or the strawman.

    ``c`` is the configuration, ``s`` the draw seed, ``year`` the year drawn.
    ``use`` is ``zero``, ``donor`` or ``level``.
    """
    if not isinstance(c, str) or not _CONFIGURATION.fullmatch(c):
        raise ValueError(
            "The configuration must be ae, ae0, p100 to p104, pb0 to pb4 "
            "or f24."
        )
    if whole_number(s, "draw seed") not in _DRAW_SEEDS:
        raise ValueError("The draw seed must be from 7300 to 7319.")
    if use not in ("zero", "donor", "level"):
        raise ValueError("The use must be zero, donor or level.")
    person = whole_number(person, "person id")
    year = whole_number(year, "year")
    return word(f"{_CHAIN}{c}|{int(s)}|{person}|{year}|{use}")


def fit_seed(arm: int, seed: int, component: int) -> int:
    """The integer seed of a fitted component.

    ``arm`` is 1 for E, 2 for P, 3 for the frame and 4 for arm P's bite check.
    ``seed`` is 0 for arm E and the frame, the split seed in arm P, and the
    fold's number in the bite check.
    """
    arm = whole_number(arm, "arm code")
    seed = whole_number(seed, "seed")
    component = whole_number(component, "component code")
    if arm not in _FIT_SEEDS:
        raise ValueError("The arm code must be 1, 2, 3 or 4.")
    if seed not in _FIT_SEEDS[arm]:
        raise ValueError("The seed isn't one that this arm uses.")
    generator = np.random.default_rng([7400, arm, seed, component])
    return int(generator.integers(2**32))


def earnings_file_part(person: int) -> str:
    """``TRAIN``, ``DEV`` or ``TEST`` of H1's own split of the earnings file.

    This is the hash's answer alone. The registration also leaves the people
    in the earlier fill gate's TEST out of DEV and TEST, and the caller has to
    do that.
    """
    u = share(f"{_SPLIT}{whole_number(person, 'person id')}")
    if u < 0.6:
        return "TRAIN"
    return "DEV" if u < 0.8 else "TEST"


def in_fill_gate_test(person: int) -> bool:
    """Whether the earlier fill gate's TEST holds the person.

    It does if the person's share in that gate's own split is 0.8 or more. The
    caller leaves these people out of DEV and TEST.
    """
    return share(f"{_FILL_SPLIT}{whole_number(person, 'person id')}") >= 0.8


def in_bite_part(unit: int) -> bool:
    """Whether a 2023 family unit is in arm P's bite part."""
    return share(f"{_BITE}{whole_number(unit, 'unit')}") < 0.2


def bite_fold(unit: int) -> int:
    """The fold, 0 to 4, of a unit of the bite part: ``floor(5 x h)``.

    The share ``h`` and the product are both taken in double precision. A unit
    whose share rounds to 1 has no fold, and is an error.
    """
    if not in_bite_part(unit):
        raise ValueError("A unit outside the bite part has no fold.")
    h = share(f"{_BITE_FOLD}{int(unit)}")
    if h == 1:
        raise ValueError(
            "A unit whose share rounds to 1 has no fold from 0 to 4."
        )
    return math.floor(5 * h)


def is_held_out(unit: int, seed: int) -> bool:
    """Whether a scored seed, 100 to 104, holds a 2023 family unit out.

    No seed holds out a unit of the bite part.
    """
    if whole_number(seed, "split seed") not in _SPLIT_SEEDS:
        raise ValueError("The split seed must be from 100 to 104.")
    if in_bite_part(unit):
        return False
    return share(f"{_PSID_SPLIT}{int(seed)}|{int(unit)}") < 0.2
