"""Integration checks read staged setup metadata and invented records only.

POPULACE_DYNAMICS_PSID_DIR locates metadata. Each wave skips cleanly when its
setup is absent. These tests open no codebook, archive or family data file.
Every record and token submitted to the reader is invented, using registered
column coordinates whose exact labels and positions the setup verifies.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from populace_dynamics.data.psid_job_crosswalk import (
    read_family_job_context_raw,
)
from populace_dynamics.data.psid_job_crosswalk_registry import (
    registered_waves,
    verify_setup,
    wave_registry,
)

INVENTED_PROPERTY_SETTINGS = settings(deadline=None, max_examples=12)


def _staged_setup(wave: int) -> tuple[dict, Path]:
    registry = wave_registry(wave)
    root = Path(
        os.environ.get(
            "POPULACE_DYNAMICS_PSID_DIR", "~/PolicyEngine/psid-data"
        )
    ).expanduser()
    path = root / registry["setup"]["relative_path"]
    assert path.suffix.lower() == ".sps"
    if not path.is_file():
        pytest.skip(f"PSID {wave} setup metadata is not staged")
    return registry, path


def _invented_record(registry: dict, family: int, seed: bytes) -> bytes:
    """Create an entirely invented record at registered column positions.

    We vary the bytes by position and check each slice against the
    registry's coordinates.
    """

    record = bytearray(
        (position * 7 + position // 251) % 256
        for position in range(registry["record_width"])
    )
    for row in registry["rows"]:
        for position in range(row["start"] - 1, row["end"]):
            shift = seed[position % len(seed)] if seed else 0
            record[position] = (record[position] + shift) % 256
    interview = registry["interview"]
    width = interview["end"] - interview["start"] + 1
    INVENTED_family = f"{family:0{width}d}".encode("ascii")
    assert len(INVENTED_family) == width
    record[interview["start"] - 1 : interview["end"]] = INVENTED_family
    return bytes(record)


@pytest.mark.parametrize("wave", registered_waves())
def test_each_registered_label_position_and_pin_matches_staged_setup(wave):
    registry, path = _staged_setup(wave)
    verify_setup(registry, path)


@pytest.mark.parametrize("wave", registered_waves())
@INVENTED_PROPERTY_SETTINGS
@given(INVENTED_seed=st.binary(max_size=32))
def test_invented_tokens_follow_real_column_specifications(
    wave, INVENTED_seed
):
    registry, path = _staged_setup(wave)
    INVENTED_record = _invented_record(registry, 1, INVENTED_seed)
    result = read_family_job_context_raw(
        wave, setup_path=path, records=[INVENTED_record]
    )
    assert len(result) == len(registry["rows"])
    # Take each slice from the registry, never from the reader's own answer.
    specs = {row["row_id"]: row for row in registry["rows"]}
    assert {raw.row_id for raw in result} == set(specs)
    for raw in result:
        spec = specs[raw.row_id]
        assert (raw.variable, raw.start, raw.end) == (
            spec["variable"],
            spec["start"],
            spec["end"],
        )
        assert (
            raw.raw_token == INVENTED_record[spec["start"] - 1 : spec["end"]]
        )


@pytest.mark.parametrize("wave", registered_waves())
@INVENTED_PROPERTY_SETTINGS
@given(INVENTED_family_count=st.integers(min_value=1, max_value=5))
def test_invented_families_and_slots_are_deterministic_and_complete(
    wave, INVENTED_family_count
):
    registry, path = _staged_setup(wave)
    # The seed shifts every job byte, so no two families share a token.
    INVENTED_records = [
        _invented_record(registry, family, bytes([family]))
        for family in range(1, INVENTED_family_count + 1)
    ]
    interview = slice(
        registry["interview"]["start"] - 1, registry["interview"]["end"]
    )
    expected = {
        (record[interview], row["row_id"]): record[
            row["start"] - 1 : row["end"]
        ]
        for record in INVENTED_records
        for row in registry["rows"]
    }
    for order in (INVENTED_records, INVENTED_records[::-1]):
        read = read_family_job_context_raw(
            wave, setup_path=path, records=order
        )
        assert {
            (raw.family_interview_raw_token, raw.row_id): raw.raw_token
            for raw in read
        } == expected
    result = read_family_job_context_raw(
        wave, setup_path=path, records=INVENTED_records
    )
    assert result == read_family_job_context_raw(
        wave, setup_path=path, records=reversed(INVENTED_records)
    )
    assert result == read_family_job_context_raw(
        wave, setup_path=path, records=INVENTED_records
    )
    keys = [(raw.family_interview_raw_token, raw.row_id) for raw in result]
    assert len(keys) == len(set(keys))
    assert len(result) == INVENTED_family_count * len(registry["rows"])
    assert len({raw.family_interview_raw_token for raw in result}) == (
        INVENTED_family_count
    )
