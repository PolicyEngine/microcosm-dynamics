"""Install the import guard for the frame-start package and its tests."""

from tests.barred_imports import install

GUARD = install("populace_dynamics.frame_start", "tests.frame_start")
