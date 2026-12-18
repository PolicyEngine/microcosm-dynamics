"""Read staged SPSS setups only. Every family in this module is invented."""

import os
import re
from decimal import Decimal
from pathlib import Path

import pytest

from populace_dynamics.data import psid_income_items as reader
from populace_dynamics.data import psid_income_items_registry as reg


def _verified_setup(wave):
    """Return a staged setup's path and record length, or skip."""
    root = Path(
        os.environ.get(
            "POPULACE_DYNAMICS_PSID_DIR", "~/PolicyEngine/psid-data"
        )
    ).expanduser()
    path = root / reg.wave_registry(wave).setup
    assert path.suffix.lower() == ".sps"
    try:
        length = reg.verify_setup(wave, path)
    except reg.ItemError as error:
        if isinstance(error.__cause__, FileNotFoundError):
            pytest.skip(f"PSID {wave} setup metadata is not staged")
        raise
    stated = re.findall(rb"LRECL\s*=\s*([0-9]+)", path.read_bytes())
    assert [int(number) for number in stated] == [length]
    return path, length


def INVENTED_record(source, length):
    """Use the first code in each field that stands for a number."""
    record = bytearray(b" " * length)
    withheld = reg.MISSING | reg.SPECIAL | {"corrected", "unverified"}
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
    path, length = _verified_setup(wave)
    record, expected = INVENTED_record(reg.wave_registry(wave), length)
    result = reader.read_family_items(
        wave, setup_path=path, records=[record], concepts=tuple(expected)
    )
    assert len(result) == 1
    for key, (value, state) in expected.items():
        assert result[key].iat[0] == value, key
        if key != "interview":
            assert result[f"{key}_state"].iat[0] == state, key


def test_2021_reader_reports_only_the_reasons_psid_records():
    """Codes 8 and 9 share one state outside the four corrected P46 items."""
    path, length = _verified_setup(2021)
    source = reg.wave_registry(2021)
    template, _ = INVENTED_record(source, length)
    table = {item.variable: item for item in source.items}
    keys = {
        "ER79341": "head_retirement_pensions_receipt",
        "ER80155": "head_employer_reported",
        "ER80188": "head_1_type",
        "ER80472": "wife_2_type",
    }
    assert {variable: table[variable].key for variable in keys} == keys

    def INVENTED_family(interview, codes):
        record = bytearray(template)
        for variable, value in {"ER78002": interview, **codes}.items():
            item = table[variable]
            token = str(value).encode("ascii").rjust(item.width)
            record[item.start - 1 : item.end] = token
        return bytes(record)

    records = [
        INVENTED_family(
            1, {"ER79341": 8, "ER80155": 9999998, "ER80188": 8, "ER80472": 8}
        ),
        INVENTED_family(
            2, {"ER79341": 9, "ER80155": 9999999, "ER80188": 9, "ER80472": 9}
        ),
    ]
    frame = reader.read_family_items(
        2021, setup_path=path, records=records, concepts=tuple(keys.values())
    )
    assert frame["head_retirement_pensions_receipt_state"].tolist() == [
        "unanswered",
        "unanswered",
    ]
    assert frame["head_employer_reported_state"].tolist() == [
        "unanswered",
        "unanswered",
    ]
    for key in ("head_1_type", "wife_2_type"):
        assert frame[f"{key}_state"].tolist() == ["dont_know", "na_or_refused"]
    for key in keys.values():
        assert frame[key].isna().all(), key
