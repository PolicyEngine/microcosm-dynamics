"""Check the hours and worker-status registries against PSID setup files.

PSID use follows the project's data-access record.

For every registered wave, these tests open that wave's family setup
file (``FAM<wave>ER.sps``) and no record file.  They check the file's
SHA-256 and each registered item's label and columns, and that each
label names exactly one variable.  They look only in the folder that the
``POPULACE_DYNAMICS_PSID_SETUP_DIR`` environment variable names: without
it they skip, and they fail when the folder holds no such file.  Neither
``POPULACE_DYNAMICS_PSID_DIR`` nor the ``psid`` module's default folder
makes them open a real file.
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path

import pytest

from populace_dynamics.data import (
    psid,
    psid_work_hours,
    psid_work_hours_registry,
    psid_worker_status,
    psid_worker_status_registry,
)
from populace_dynamics.data.psid_setup_verifier import (
    SetupMismatch,
    _parse_setup,
    verify_setup,
)
from tests.psid_readers import invented

SETUP_DIR = "POPULACE_DYNAMICS_PSID_SETUP_DIR"
REGISTRIES = {
    "hours": (psid_work_hours_registry.REGISTRY, psid_work_hours),
    "worker_status": (
        psid_worker_status_registry.REGISTRY,
        psid_worker_status,
    ),
}


def _setup_path(wave: int) -> Path:
    folder = os.environ.get(SETUP_DIR)
    if not folder:
        pytest.skip(f"{SETUP_DIR} names no folder")
    path = Path(folder).expanduser() / f"family/{wave}/FAM{wave}ER.sps"
    if not path.is_file():
        pytest.fail(f"{SETUP_DIR} names a folder without {path.name}")
    return path


def _variables(reader, wave: int) -> dict[str, tuple[str, str, int, int]]:
    if reader is psid_work_hours:
        return psid_work_hours.hours_variables(wave)
    return psid_worker_status.worker_status_variables(wave)


CASES = [
    (name, wave)
    for name, (registry, _) in sorted(REGISTRIES.items())
    for wave in sorted(registry)
]


@pytest.mark.parametrize(("name", "wave"), CASES)
def test_setup_file_hash(name, wave):
    registry, _ = REGISTRIES[name]
    path = _setup_path(wave)
    assert path.name == registry[wave]["setup"]["file"]
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    assert digest == registry[wave]["setup"]["sha256"]


@pytest.mark.parametrize(("name", "wave"), CASES)
def test_labels_and_columns(name, wave):
    registry, reader = REGISTRIES[name]
    path = _setup_path(wave)
    variables = _variables(reader, wave)
    labels = psid.parse_sps_labels(path)
    layout = psid.parse_sps_layout(path).set_index("name")
    for key, (variable, label, start, end) in variables.items():
        assert " ".join(labels[variable].split()) == label, key
        row = layout.loc[variable]
        assert (int(row["start"]), int(row["end"])) == (start, end), key
    verify_setup(
        path,
        sha256=registry[wave]["setup"]["sha256"],
        variables={
            variable: (label, start, end)
            for variable, label, start, end in variables.values()
        },
    )


@pytest.mark.parametrize(("name", "wave"), CASES)
def test_each_label_names_one_variable(name, wave):
    _, reader = REGISTRIES[name]
    path = _setup_path(wave)
    folded: dict[str, list[str]] = {}
    for variable, label in psid.parse_sps_labels(path).items():
        folded.setdefault(" ".join(label.split()), []).append(variable)
    for key, (variable, label, _, _) in _variables(reader, wave).items():
        assert folded[label] == [variable], key


@pytest.mark.parametrize("wave", sorted(psid_work_hours_registry.REGISTRY))
def test_noted_hours_parts_exist(wave):
    path = _setup_path(wave)
    labels = psid.parse_sps_labels(path)
    parts = psid_work_hours_registry.REGISTRY[wave]["notes"]["parts"]
    for role in psid_work_hours.ROLES:
        noted = parts[role]
        for key in ("weeks", "weekly_hours", "overtime_hours"):
            variable, label = noted[key]
            assert " ".join(labels[variable].split()) == label, key
        for variable in (*noted["accuracy"], *noted["raw_items"]):
            assert variable in labels


@pytest.mark.parametrize("wave", sorted(psid_work_hours_registry.REGISTRY))
def test_full_setup_parser_agreement(wave):
    path = _setup_path(wave)
    layout, labels = _parse_setup(path.read_bytes())
    same_layout = layout == list(
        psid.parse_sps_layout(path)
        .iloc[:, :3]
        .itertuples(index=False, name=None)
    )
    same_labels = labels == list(psid.parse_sps_labels(path).items())
    assert same_layout
    assert same_labels


def _refuse_setup(tmp_path, text):
    setup, _, digest = invented.write_family(tmp_path, [], setup=text)
    with pytest.raises(SetupMismatch) as caught:
        verify_setup(setup, sha256=digest, variables={"AA": ("key", 1, 5)})
    assert (caught.value.kind, caught.value.variable) == ("unparsable", None)


@pytest.mark.parametrize("ending", ["", "\n"], ids=["eof", "newline"])
@pytest.mark.parametrize(
    "block",
    [
        'VARIABLE LABELS\nAA "other"',
        "DATA LIST /\nAA 6-10",
        'VARIABLE LABELS\nBB "key"',
        "DATA LIST /\nBB 6-10",
    ],
    ids=["label", "layout", "ambiguous", "disjoint"],
)
def test_second_block(tmp_path, block, ending):
    text = invented.setup_text([("AA", 1, 5, "key")])
    _refuse_setup(tmp_path, text + block + "\n." + ending)


@pytest.mark.parametrize(
    "layout,labels",
    [
        ("AA 1-5", 'AA "key" BB "key"'),
        ("AA 1-5", 'AA "key".'),
        ("AA 1-5.", 'AA "key"'),
        ("AA 1-5 /* BB 6-10 */", 'AA "key"'),
    ],
    ids=["two-labels", "label-period", "layout-period", "comment"],
)
def test_unchecked_declarations(tmp_path, layout, labels):
    _refuse_setup(
        tmp_path, f"DATA LIST /\n{layout}\n.\nVARIABLE LABELS\n{labels}\n.\n"
    )


def _hold_setup(folder: Path) -> Path:
    path = folder / "family/2023/FAM2023ER.sps"
    path.parent.mkdir(parents=True)
    path.write_text("invented")
    return path


@pytest.fixture
def other_folders(tmp_path, monkeypatch):
    """Put an invented setup file where the ``psid`` module looks."""
    folder = tmp_path / "other"
    _hold_setup(folder)
    monkeypatch.setenv("POPULACE_DYNAMICS_PSID_DIR", str(folder))
    monkeypatch.setattr(psid, "_DEFAULT_DATA_DIR", folder)


@pytest.mark.parametrize("named", [None, ""], ids=["unset", "empty"])
def test_other_folders_unread(other_folders, monkeypatch, named):
    if named is None:
        monkeypatch.delenv(SETUP_DIR, raising=False)
    else:
        monkeypatch.setenv(SETUP_DIR, named)
    with pytest.raises(pytest.skip.Exception):
        _setup_path(2023)


def test_named_folder(other_folders, tmp_path, monkeypatch):
    folder = tmp_path / "named"
    monkeypatch.setenv(SETUP_DIR, str(folder))
    # A bare skip here would pass unseen, so catch it and check the kind.
    either = (pytest.fail.Exception, pytest.skip.Exception)
    with pytest.raises(either, match="FAM2023ER.sps") as caught:
        _setup_path(2023)
    assert caught.type is pytest.fail.Exception
    path = _hold_setup(folder)
    assert _setup_path(2023) == path
