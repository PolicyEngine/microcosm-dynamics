"""Check the field table against staged PSID setups. No record is opened.

The POPULACE_DYNAMICS_PSID_DIR override locates the setups. A wave whose
setup is absent skips. Failures never print the file's text.
"""

import os
from dataclasses import replace
from pathlib import Path

import pytest

from populace_dynamics.data import (
    psid_yearly_labor_income_registry as registry,
)
from populace_dynamics.data.psid_setup_verifier import SetupMismatch


def _staged_setup(wave):
    root = Path(
        os.environ.get(
            "POPULACE_DYNAMICS_PSID_DIR", "~/PolicyEngine/psid-data"
        )
    ).expanduser()
    path = root / registry.wave_fields(wave).setup
    assert path.suffix.lower() == ".sps"
    if not path.is_file():
        pytest.skip(f"PSID {wave} setup metadata is not staged")
    return path


@pytest.mark.parametrize("wave", registry.registered_waves())
def test_every_label_and_column_matches_the_setup(wave):
    layout = registry.verify_wave_setup(wave, _staged_setup(wave))
    fields = registry.wave_fields(wave).fields.values()
    assert dict(layout.columns) == {
        field.variable: (field.start, field.end) for field in fields
    }


@pytest.mark.parametrize("change", ["label", "start"])
def test_a_changed_label_or_column_raises(monkeypatch, change):
    path = _staged_setup(1980)
    source = registry.wave_fields(1980)
    wages = source.fields["head_wages"]
    value = "INVENTED" if change == "label" else wages.start - 1
    fields = dict(source.fields)
    fields["head_wages"] = replace(wages, **{change: value})
    monkeypatch.setattr(
        registry, "wave_fields", lambda _: replace(source, fields=fields)
    )
    with pytest.raises(SetupMismatch) as caught:
        registry.verify_wave_setup(1980, path)
    assert caught.value.variable == wages.variable


def test_other_bytes_raise(tmp_path):
    path = tmp_path / "INVENTED.sps"
    path.write_bytes(b"INVENTED")
    with pytest.raises(SetupMismatch, match="sha256"):
        registry.verify_wave_setup(1980, path)
