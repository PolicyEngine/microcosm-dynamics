"""What comes out of each expected failure, in short."""

import json
import os
import re
import sys

import pytest

sys.path.insert(0, os.getcwd())

from tests.known_answers import feed  # noqa: E402

LAST = []
FOUND = {}
near = feed.near


def seen(*given, **named):
    LAST.append(near(*given, **named))
    return LAST[-1]


feed.near = seen


FAILS = {
    check["id"]
    for path in feed.CASES.glob("*.json")
    for case in json.loads(path.read_text())["cases"]
    for check in case["checks"]
    if check["today"] == "fail"
}


class Causes:
    def pytest_collection_modifyitems(self, items):
        items[:] = [
            item
            for item in items
            if hasattr(item, "callspec") and item.callspec.id in FAILS
        ]

    @pytest.hookimpl(tryfirst=True)
    def pytest_runtest_call(self, item):
        LAST.clear()

    @pytest.hookimpl(hookwrapper=True)
    def pytest_runtest_makereport(self, item, call):
        yield
        if call.when != "call" or not hasattr(item, "callspec"):
            return
        check = item.callspec.id
        if not call.excinfo:
            FOUND[check] = None
            return
        error = call.excinfo.value
        line = call.excinfo.traceback[-1].lineno + 1
        text = str(error)
        if LAST and not LAST[-1]:
            parts = LAST[-1].differences
            text = f"{len(parts)}: " + "; ".join(
                re.sub(
                    r"got ([^,;]+), expected ([^ ;]+)( within ([^ ;]+))?",
                    lambda m: f"{m[1]}|{m[2]}"
                    + (f"~{m[4]}" if m[4] else ""),
                    part,
                )
                for part in parts
            )
        kind = type(error).__name__[:12]
        reason = getattr(error, "reason", "")
        FOUND[check] = f"{kind} L{line} {reason or ''} {text}"


folder = "tests/known_answers"
pytest.main(
    [folder, "-q", "--runxfail", "--tb=no", "-p", "no:cacheprovider"]
    + ["--ignore", f"{folder}/test_feed.py", "--no-header", "-rN"],
    plugins=[Causes()],
)
print("##")
wide = int(sys.argv[1])
for check, text in FOUND.items():
    if text:
        print(check, re.sub(r"\s+", " ", text)[:wide])
