"""A test file that puts another copy of the code first."""

import os
import sys

sys.path.insert(0, os.environ["OTHER_COPY"])
from populace_dynamics.group_breakdowns import compared_tables


def test_loads():
    assert compared_tables.load_register()
