"""Read staged SPSS setups only. Every family in this module is invented."""

import os
from decimal import Decimal
from pathlib import Path

import pytest

from populace_dynamics.data import psid_income_items as reader
from populace_dynamics.data import psid_income_items_registry as reg


def _verified_path(wave):
    root = Path(
        os.environ.get(
            "POPULACE_DYNAMICS_PSID_DIR", "~/PolicyEngine/psid-data"
        )
    ).expanduser()
    path = root / reg.wave_registry(wave).setup
    assert path.suffix.lower() == ".sps"
    try:
        reg.verify_setup(wave, path)
    except reg.ItemError as error:
        if isinstance(error.__cause__, FileNotFoundError):
            pytest.skip(f"PSID {wave} setup metadata is not staged")
        raise
    return path


def INVENTED_record(source):
    """Use the first code in each field that stands for a number."""
    record = bytearray(b" " * max(item.end for item in source.items))
    withheld = reg.MISSING | reg.SPECIAL | {"unverified"}
    expected = {}
    for item in source.items:
        for code in item.codes:
            if code.meaning not in withheld:
                value = code.low
                break
        else:
            continue
        if item.key == "interview":
            assert value > 0
        token = (
            format(value, "f") if type(value) is Decimal else str(value)
        ).encode("ascii")
        width = item.end - item.start + 1
        assert len(token) <= width == item.width
        record[item.start - 1 : item.end] = token.rjust(width)
        expected[item.key] = (float(value), code.meaning)
    return bytes(record), expected


@pytest.mark.parametrize("wave", tuple(reg.REGISTRY))
def test_all_labels_positions_and_invented_tokens(wave):
    path = _verified_path(wave)
    record, expected = INVENTED_record(reg.wave_registry(wave))
    result = reader.read_family_items(
        wave, setup_path=path, records=[record], concepts=tuple(expected)
    )
    assert len(result) == 1
    for key, (value, state) in expected.items():
        assert result[key].iat[0] == value, key
        if key != "interview":
            assert result[f"{key}_state"].iat[0] == state, key
