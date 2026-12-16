"""Check imports across the frame-start package and its guard's scope."""

import sys

from tests.barred_imports import (
    barred_attempts,
    package_sources,
    source_faults,
)

from .conftest import GUARD

SOURCES = package_sources("populace_dynamics.frame_start")


def test_package_imports_attempt_no_barred_modules():
    assert barred_attempts(SOURCES) == []


def test_package_sources_use_only_allowed_imports():
    allowed = {
        "__future__",
        "builtins",
        "collections.abc",
        "dataclasses",
        "functools",
        "h5py",
        "hashlib",
        "hmac",
        "io",
        "numpy",
        "os",
        "pandas",
        "secrets",
        "stat",
        "types",
        "typing",
    }
    assert source_faults(SOURCES, allowed) == []


def test_guard_installed_once_for_package_and_tests():
    assert sys.meta_path.count(GUARD) == 1
    assert GUARD.barred == {
        "populace_dynamics.estimates.adjusted_poverty",
        "populace_dynamics.uniform_cut_track_u.rows",
    }
    assert GUARD.scopes == (
        "populace_dynamics.frame_start",
        "tests.frame_start",
    )
