import sys
from pathlib import Path

import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import arm_e_spreads as a


def two_humps(rng):
    return np.concatenate([rng.normal(0, 0.2, 4000), rng.normal(0.9, 0.1, 2500)])


def beside_a_bend(rng):
    """People stand 2.8 times as close just above the median's lower neighbor."""
    x = np.sort(rng.normal(0, 0.5, 6500))
    edge = x[int(0.49 * len(x))]
    return np.where(x > edge, edge + (x - edge) / 2.8, x)


@pytest.mark.parametrize("n", [50, 300, 1000])
@pytest.mark.parametrize("shape", [two_humps, beside_a_bend])
def test_the_short_way_agrees_with_real_resamples(shape, n):
    rng = np.random.default_rng(1)
    L = np.sort(shape(rng))
    drawn = np.sort(L[rng.integers(0, len(L), (20000, n))], 1)
    h = a.PQ * (n - 1)
    i = h.astype(int)
    real = (drawn[:, i] * (1 - (h - i)) + drawn[:, i + 1] * (h - i)).std(0)
    assert np.allclose(a.spread(L, n, 20000, rng), real, rtol=0.04)


def test_a_flat_shape_scales_with_the_square_root():
    L = np.linspace(0, 1, 34000)
    rng = np.random.default_rng(2)
    ratio = a.spread(L, 1000, 20000, rng) / a.spread(L, a.NG, 20000, rng)
    assert np.allclose(ratio, np.sqrt(a.NG / 1000), rtol=0.04)
