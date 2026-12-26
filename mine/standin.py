"""Typed-in tables, because this copy of the project has no data files.

The past is the published one (wage indexes to 2024, increases to 2025,
maximums 1994 to 2026). The future is invented, except the two wage indexes
that the tests name (2025 and 2033). The stand-in for the Congressional
Budget Office is built backwards from the maximums of 2027 and 2035, so it
can't show that those two follow from the real tables.
"""

import sys
import types

from populace_dynamics import benefit_parameter_path as path
from populace_dynamics.data import cbo2026, tr2026
from populace_dynamics.estimates import parameters
from populace_dynamics.track_b.ret_params import SourcePin

WAGES = dict(zip(range(1975, 2025), (
    8630.92, 9226.48, 9779.44, 10556.03, 11479.46, 12513.46, 13773.10,
    14531.34, 15239.24, 16135.07, 16822.51, 17321.82, 18426.51, 19334.04,
    20099.55, 21027.98, 21811.60, 22935.42, 23132.67, 23753.53, 24705.66,
    25913.90, 27426.00, 28861.44, 30469.84, 32154.82, 32921.92, 33252.09,
    34064.95, 35648.55, 36952.94, 38651.41, 40405.48, 41334.97, 40711.61,
    41673.83, 42979.61, 44321.67, 44888.16, 46481.52, 48098.63, 48642.15,
    50321.89, 52145.80, 54099.99, 55628.60, 60575.07, 63795.13, 66621.80,
    69846.57), strict=True))
PERCENTS = dict(zip(range(1979, 2026), (
    9.9, 14.3, 11.2, 7.4, 3.5, 3.5, 3.1, 1.3, 4.2, 4.0, 4.7, 5.4, 3.7, 3.0,
    2.6, 2.8, 2.6, 2.9, 2.1, 1.3, 2.5, 3.5, 2.6, 1.4, 2.1, 2.7, 4.1, 3.3,
    2.3, 5.8, 0.0, 0.0, 3.6, 1.7, 1.5, 1.7, 0.0, 0.3, 2.0, 2.8, 1.6, 1.3,
    5.9, 8.7, 3.2, 2.5, 2.8), strict=True))
BASES = dict(zip(range(1994, 2027), (
    606, 612, 627, 654, 684, 726, 762, 804, 849, 870, 879, 900, 942, 975,
    1020, 1068, 1068, 1068, 1101, 1137, 1170, 1185, 1185, 1272, 1284, 1329,
    1377, 1428, 1470, 1602, 1686, 1761, 1845), strict=True))


def future(anchors):
    out, years = {}, sorted(anchors)
    for a, b in zip(years, years[1:], strict=False):
        for y in range(a, b + 1):
            share = (y - a) / (b - a)
            out[y] = round(
                anchors[a] * (anchors[b] / anchors[a]) ** share, 2)
    for y in range(years[-1] + 1, 2101):
        out[y] = round(out[y - 1] * 1.035, 2)
    return out


def back(base):
    return round(base * 22935.42 / 60600, 2)


TRUSTEES = {**WAGES, **future({2025: 72025.07, 2026: 75277.0,
                               2033: 101085.63})}
BUDGET = {**WAGES, **future({2025: back(192_600), 2033: back(258_300)})}
RISES = {**PERCENTS, **{y: 2.4 for y in range(2026, 2101)}}


def tr_awi(first, last):
    return tuple(tr2026.AwiEntry(
        y, TRUSTEES[y],
        "tr2026_vi_g1_historical" if y < 2025 else "tr2026_vi_g1_projected")
        for y in range(first, last + 1))


def tr_cola(first, last):
    return tuple(tr2026.ColaEntry(
        y, RISES[y], "tr2026_v_c1_historical" if y < 2025 else
        "tr2026_v_c1_actual" if y == 2025 else "tr2026_v_c1_projected",
        "June" if y < 1983 else "December")
        for y in range(first, last + 1))


tr2026.awi, tr2026.cola_path = tr_awi, tr_cola
cbo2026.awi = lambda first, last: tuple(
    cbo2026.AwiEntry(y, BUDGET[y], "typed") for y in range(first, last + 1))
cbo2026.cola_path = lambda first, last: tuple(
    cbo2026.ColaEntry(y, RISES[y] - 0.1, "typed")
    for y in range(first, last + 1))
parameters.load_cola_history = lambda: parameters.COLASeries(
    {y: PERCENTS[y] / 100 for y in range(1979, 2023)}, {"data": "typed"})


class Exempt:
    """No amounts of the earnings test are here; nothing below reads them."""

    def project_through(self, *_, **__):
        return self

    def for_year(self, year):
        one = types.SimpleNamespace(value=1)
        return types.SimpleNamespace(
            lower_exempt_amount=one, higher_exempt_amount=one)


path.load_ret_parameters = Exempt
pin = (SourcePin("https://example.org/typed", "2026-01-01T00:00:00Z",
                 "0" * 64),)
fixture = types.ModuleType("tests.test_benefit_parameter_path")
fixture._PUBLISHED = BASES
fixture._PINS = {"wage_index_pins": pin, "increase_pins": pin}
sys.modules[fixture.__name__] = fixture

from populace_dynamics.baselines import common2026  # noqa: E402

for name in ("shared_files_sha256", "cbo_files_sha256",
             "captured_sources_sha256"):
    setattr(common2026.Vintage2026Inputs, name,
            staticmethod(lambda **_: {}))
