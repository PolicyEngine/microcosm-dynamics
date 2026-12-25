"""Plant one fault at a time, run the named tests, and put the file back.

    python mine/plant.py CASES.py

CASES.py holds FILE, TESTS and CASES. A case is a name, a list of
(old text, new text) pairs or the path of a whole module, and the tests
that have to fail.
"""

import pathlib
import re
import runpy
import subprocess
import sys


def failures(tests):
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-rfE", "--tb=no"]
        + ["-p", "no:cacheprovider", *tests],
        capture_output=True,
        text=True,
        timeout=600,
    )
    lines = done.stdout.splitlines()
    found = [x for x in lines if re.match("(FAILED|ERROR) ", x)]
    return found, (lines or [done.stderr[-300:]])[-1]


def main():
    given = runpy.run_path(sys.argv[1])
    file, tests = pathlib.Path(given["FILE"]), given["TESTS"]
    clean = file.read_text()
    found, last = failures(tests)
    print("CLEAN:", last)
    if found:
        print(*found, sep="\n")
        return 1
    bad = 0
    for name, change, expected in given["CASES"]:
        text = clean
        if isinstance(change, str):
            text = pathlib.Path(change).read_text()
        else:
            for old, new in change:
                if text.count(old) != 1:
                    print("NOT PLANTED:", name, text.count(old))
                    bad += 1
                text = text.replace(old, new)
        try:
            file.write_text(text)
            found, last = failures(tests)
        finally:
            file.write_text(clean)
        missed = [e for e in expected if not any(e in x for x in found)]
        bad += bool(missed)
        print(f"\nFAULT: {name}: {last}")
        print("  as expected" if not missed else f"  NOT SEEN: {missed}")
        for line in found:
            print("  " + line[:230])
    return bad


sys.exit(main())
