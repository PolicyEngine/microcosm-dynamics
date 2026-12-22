"""Check imports across the starting-stock package."""

import sys

from tests.barred_imports import (
    barred_attempts,
    package_sources,
    source_faults,
)

from .conftest import GUARD

SOURCES = package_sources("populace_dynamics.starting_stock")


def test_barred_attempts():
    assert barred_attempts(SOURCES) == []


def test_source_faults():
    allowed = {
        "__future__",
        "collections.abc",
        "dataclasses",
        "decimal",
        "fractions",
        "hashlib",
        "math",
        "numbers",
        "operator",
        "pandas",
        "populace_dynamics.claiming",
        "populace_dynamics.frame_start.columns",
        "populace_dynamics.ss.params",
        "types",
        "typing",
    }
    assert source_faults(SOURCES, allowed) == []


def test_guard_installed_once():
    assert sys.meta_path.count(GUARD) == 1
    assert GUARD.barred == {
        "populace_dynamics.estimates.adjusted_poverty",
        "populace_dynamics.uniform_cut_track_u.rows",
    }
    assert GUARD.scopes == (
        "populace_dynamics.starting_stock",
        "tests.starting_stock",
    )
