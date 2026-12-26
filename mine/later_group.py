"""Another piece adds a group to the roster: do these tests still pass? OLD puts tuple(ROSTER) back as the file loads."""
import contextlib, io, sys
from importlib.machinery import SourceFileLoader
import pytest
from populace_dynamics.joined import yearly_table
yearly_table.ROSTER["later"] = {"later_column": "float64"}
real = SourceFileLoader.get_data
def get_data(self, path):
    data = real(self, path)
    if sys.argv[1] == "OLD" and path.endswith("test_pay_start_2024.py"):
        assert data.count(b'groups=(*STAGE_1, "pay_memory")') == 2
        data = data.replace(b'groups=(*STAGE_1, "pay_memory")', b"groups=tuple(ROSTER)")
    return data
SourceFileLoader.get_data = get_data
sys.exit(pytest.main(["-q", "-p", "no:cacheprovider", "-p", "no:xdist", "-p", "no:warnings", "--tb=line", "tests/joined/test_pay_start_2024.py", "-k", "start_without or (ada_by_hand and nothing)"]))
