"""Check the PSID readers' imports and the scope of their guard."""

import sys
from pathlib import Path

from tests.barred_imports import barred_attempts, source_faults

from .conftest import GUARD

MODULES = (
    "populace_dynamics.data.psid_completed_schooling",
    "populace_dynamics.data.psid_setup_verifier",
    "populace_dynamics.data.psid_work_hours",
    "populace_dynamics.data.psid_work_hours_registry",
    "populace_dynamics.data.psid_worker_status",
    "populace_dynamics.data.psid_worker_status_registry",
)


def test_reader_imports():
    assert barred_attempts(MODULES) == []


def test_reader_sources():
    src = Path(__file__).resolve().parents[2] / "src"
    sources = {
        name: src.joinpath(*name.split(".")).with_suffix(".py")
        for name in MODULES
    }
    allowed = {
        "__future__",
        "builtins",
        "collections",
        "collections.abc",
        "copy",
        "dataclasses",
        "hashlib",
        "numpy",
        "pandas",
        "pathlib",
        "populace_dynamics.data.psid",
        "re",
        "types",
        "typing",
    }
    assert source_faults(sources, allowed) == []


def test_guard_identity_and_scopes():
    assert sum(finder is GUARD for finder in sys.meta_path) == 1
    assert GUARD.barred == {
        "populace_dynamics.estimates.adjusted_poverty",
        "populace_dynamics.uniform_cut_track_u.rows",
    }
    assert GUARD.scopes == (*MODULES, "tests.psid_readers")
