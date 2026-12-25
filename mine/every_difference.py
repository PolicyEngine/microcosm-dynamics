"""Print every difference of some checks, not only the first three."""

import sys

import pytest

sys.path.insert(0, ".")
from tests.known_answers import feed  # noqa: E402

compare = feed.near


def near(*arguments, **more):
    found = compare(*arguments, **more)
    if found.differences:
        print("   ", " ;; ".join(found.differences)[:2400])
    return found


feed.near = near


class Only:
    def pytest_collection_modifyitems(self, items):
        items[:] = [
            item
            for item in items
            if any(f"[{name}]" in item.name for name in sys.argv[1:])
        ]

    def pytest_runtest_call(self, item):
        print(item.name)


pytest.main(
    ["tests/known_answers", "--runxfail", "-q", "-s", "--tb=no"]
    + ["-p", "no:cacheprovider"],
    plugins=[Only()],
)
