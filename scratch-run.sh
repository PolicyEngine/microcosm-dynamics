set -u
bad=0
step() { echo; echo "=== $*"; }

step 'the script'"'"'s existing tests, run'
python -m pytest tests/test_count_test_tiers.py -q -p no:cacheprovider --tb=short || bad=1
step 'both test files where populace.fit can be imported'
mkdir -p "$RUNNER_TEMP/fit/populace" && touch "$RUNNER_TEMP/fit/populace/__init__.py" "$RUNNER_TEMP/fit/populace/fit.py"
PYTHONPATH="$RUNNER_TEMP/fit" python -m pytest tests/test_count_test_tiers.py tests/test_tier_policy.py -k 'not given_collected_suite' -q -p no:cacheprovider --tb=short || bad=1
step 'Black and Ruff'
black --check --diff -l 79 scripts/count_test_tiers.py tests/test_tier_policy.py tests/test_count_test_tiers.py || bad=1
ruff check --line-length 79 scripts/count_test_tiers.py tests/test_tier_policy.py tests/test_count_test_tiers.py || bad=1
step help
python scripts/count_test_tiers.py --help || bad=1
step 'new tests'
python -m pytest tests/test_tier_policy.py -k 'not given_collected_suite' -q -p no:cacheprovider --durations=5 || bad=1
step 'old-script: expect 6 failures'
cp scripts/count_test_tiers.py "$RUNNER_TEMP/keep.py"
git apply - <<'PATCH' || bad=1
--- a/scripts/count_test_tiers.py
+++ b/scripts/count_test_tiers.py
@@ -11,23 +11,18 @@
 unless it can count every test that pytest collected.
 
 Run it where populace-fit isn't installed, as on CI. Four modules skip
-themselves there, and the policy test expects the file without them. Where it
-is installed, the script stops at once, unless you ask for --totals.
+themselves there, and the policy test expects the file without them.
 """
 
 from __future__ import annotations
 
-import argparse
 import json
 import os
 import sys
 from collections import Counter
-from importlib.util import find_spec
 from pathlib import Path
-from typing import TYPE_CHECKING
 
-if TYPE_CHECKING:
-    import pytest
+import pytest
 
 ROOT = Path(__file__).resolve().parents[1]
 MANIFEST = ROOT / "tests/tier_counts.json"
@@ -88,34 +83,7 @@
     return head + ",\n".join(rows) + "\n  }\n}\n"
 
 
-def fit_installed() -> bool:
-    """Whether Python finds populace.fit, the module in populace-fit."""
-    try:
-        return find_spec("populace.fit") is not None
-    except ModuleNotFoundError:
-        return False
-
-
 def main() -> int:
-    parser = argparse.ArgumentParser(
-        description=__doc__,
-        formatter_class=argparse.RawDescriptionHelpFormatter,
-        allow_abbrev=False,
-    )
-    parser.add_argument(
-        "--totals", action="store_true", help="print totals, write nothing"
-    )
-    args = parser.parse_args()
-    if not args.totals and fit_installed():
-        print(
-            "Nothing written: populace-fit is installed. Run this where it "
-            "isn't, as on CI.",
-            file=sys.stderr,
-        )
-        return 1
-
-    import pytest
-
     os.chdir(ROOT)
     os.environ.pop("PYTEST_ADDOPTS", None)
     os.environ.pop("PYTEST_PLUGINS", None)
@@ -130,7 +98,7 @@
     if recorder.problems:
         print("Nothing written:", *recorder.problems[:20], sep="\n  ")
         return 1
-    if not args.totals:
+    if "--totals" not in sys.argv[1:]:
         MANIFEST.write_text(render(recorder.counts), encoding="utf-8")
     for module in recorder.skipped:
         print(f"skipped while collecting, so not counted: {module}")
PATCH
python -m pytest tests/test_tier_policy.py -k 'not given_collected_suite' -q -p no:cacheprovider --tb=no > "$RUNNER_TEMP/fault.txt" 2>&1
tail -25 "$RUNNER_TEMP/fault.txt"
grep -qE '^6 failed' "$RUNNER_TEMP/fault.txt" || { echo UNEXPECTED; bad=1; }
cp "$RUNNER_TEMP/keep.py" scripts/count_test_tiers.py
step 'old-policy: expect 2 failures'
cp tests/test_tier_policy.py "$RUNNER_TEMP/keep.py"
git apply - <<'PATCH' || bad=1
--- a/tests/test_tier_policy.py
+++ b/tests/test_tier_policy.py
@@ -39,8 +39,8 @@
     committed = manifest["modules"]
     drift = {
         module: {
-            "collected": collected.get(module, "missing"),
-            "committed": committed.get(module, "missing"),
+            "collected": collected.get(module),
+            "committed": committed.get(module),
         }
         for module in sorted(collected.keys() | committed.keys())
         if module not in collected
@@ -48,8 +48,8 @@
     }
     assert not drift, (
         "If you meant to add, move or drop these tests, run "
-        "scripts/count_test_tiers.py. Run it and this test where "
-        f"populace-fit isn't installed, as on CI: {drift}"
+        "scripts/count_test_tiers.py where populace-fit isn't installed, "
+        f"as on CI: {drift}"
     )
     assert {markers[0] for _, markers in inventory} == set(tier_names)
 
PATCH
python -m pytest tests/test_tier_policy.py -k 'not given_collected_suite' -q -p no:cacheprovider --tb=no > "$RUNNER_TEMP/fault.txt" 2>&1
tail -25 "$RUNNER_TEMP/fault.txt"
grep -qE '^2 failed' "$RUNNER_TEMP/fault.txt" || { echo UNEXPECTED; bad=1; }
cp "$RUNNER_TEMP/keep.py" tests/test_tier_policy.py
step 'old-message: expect 1 failures'
cp tests/test_tier_policy.py "$RUNNER_TEMP/keep.py"
git apply - <<'PATCH' || bad=1
--- a/tests/test_tier_policy.py
+++ b/tests/test_tier_policy.py
@@ -48,8 +48,8 @@
     }
     assert not drift, (
         "If you meant to add, move or drop these tests, run "
-        "scripts/count_test_tiers.py. Run it and this test where "
-        f"populace-fit isn't installed, as on CI: {drift}"
+        "scripts/count_test_tiers.py where populace-fit isn't installed, "
+        f"as on CI: {drift}"
     )
     assert {markers[0] for _, markers in inventory} == set(tier_names)
 
PATCH
python -m pytest tests/test_tier_policy.py -k 'not given_collected_suite' -q -p no:cacheprovider --tb=no > "$RUNNER_TEMP/fault.txt" 2>&1
tail -25 "$RUNNER_TEMP/fault.txt"
grep -qE '^1 failed' "$RUNNER_TEMP/fault.txt" || { echo UNEXPECTED; bad=1; }
cp "$RUNNER_TEMP/keep.py" tests/test_tier_policy.py
step 'none-for-missing: expect 2 failures'
cp tests/test_tier_policy.py "$RUNNER_TEMP/keep.py"
git apply - <<'PATCH' || bad=1
--- a/tests/test_tier_policy.py
+++ b/tests/test_tier_policy.py
@@ -39,8 +39,8 @@
     committed = manifest["modules"]
     drift = {
         module: {
-            "collected": collected.get(module, "missing"),
-            "committed": committed.get(module, "missing"),
+            "collected": collected.get(module),
+            "committed": committed.get(module),
         }
         for module in sorted(collected.keys() | committed.keys())
         if module not in collected
PATCH
python -m pytest tests/test_tier_policy.py -k 'not given_collected_suite' -q -p no:cacheprovider --tb=no > "$RUNNER_TEMP/fault.txt" 2>&1
tail -25 "$RUNNER_TEMP/fault.txt"
grep -qE '^2 failed' "$RUNNER_TEMP/fault.txt" || { echo UNEXPECTED; bad=1; }
cp "$RUNNER_TEMP/keep.py" tests/test_tier_policy.py
step 'options-can-be-shortened: expect 1 failures'
cp scripts/count_test_tiers.py "$RUNNER_TEMP/keep.py"
git apply - <<'PATCH' || bad=1
--- a/scripts/count_test_tiers.py
+++ b/scripts/count_test_tiers.py
@@ -100,7 +100,6 @@
     parser = argparse.ArgumentParser(
         description=__doc__,
         formatter_class=argparse.RawDescriptionHelpFormatter,
-        allow_abbrev=False,
     )
     parser.add_argument(
         "--totals", action="store_true", help="print totals, write nothing"
PATCH
python -m pytest tests/test_tier_policy.py -k 'not given_collected_suite' -q -p no:cacheprovider --tb=no > "$RUNNER_TEMP/fault.txt" 2>&1
tail -25 "$RUNNER_TEMP/fault.txt"
grep -qE '^1 failed' "$RUNNER_TEMP/fault.txt" || { echo UNEXPECTED; bad=1; }
cp "$RUNNER_TEMP/keep.py" scripts/count_test_tiers.py
step 'no-empty-tier-check: expect 1 failures'
cp tests/test_tier_policy.py "$RUNNER_TEMP/keep.py"
git apply - <<'PATCH' || bad=1
--- a/tests/test_tier_policy.py
+++ b/tests/test_tier_policy.py
@@ -51,7 +51,6 @@
         "scripts/count_test_tiers.py. Run it and this test where "
         f"populace-fit isn't installed, as on CI: {drift}"
     )
-    assert {markers[0] for _, markers in inventory} == set(tier_names)
 
     replay_module = "replay_amendment11" + "_no_movement.py"
     replay_markers = {
PATCH
python -m pytest tests/test_tier_policy.py -k 'not given_collected_suite' -q -p no:cacheprovider --tb=no > "$RUNNER_TEMP/fault.txt" 2>&1
tail -25 "$RUNNER_TEMP/fault.txt"
grep -qE '^1 failed' "$RUNNER_TEMP/fault.txt" || { echo UNEXPECTED; bad=1; }
cp "$RUNNER_TEMP/keep.py" tests/test_tier_policy.py
step 'files restored'
git status --short; git diff --quiet || bad=1
step 'whole count'
cp tests/tier_counts.json "$RUNNER_TEMP/counts.json"
time python scripts/count_test_tiers.py > "$RUNNER_TEMP/count.txt" 2>&1; code=$?
echo "exit $code"; [ $code = 0 ] || bad=1; tail -30 "$RUNNER_TEMP/count.txt"
step 'the counts that changed'
diff "$RUNNER_TEMP/counts.json" tests/tier_counts.json && echo none || bad=1
step 'policy test on the whole suite'
time python -m pytest tests -k test__given_collected_suite__then_tiers_match -q -p no:cacheprovider > "$RUNNER_TEMP/policy.txt" 2>&1; code=$?
echo "exit $code"; [ $code = 0 ] || bad=1; tail -15 "$RUNNER_TEMP/policy.txt"
step 'every file that names these files'
git grep -lE 'count_test_tiers|tier_counts|README-tiers|test_tier_policy'
step 'the other tests that name these files'
timeout 660 python -m pytest $(git grep -lE 'count_test_tiers|tier_counts|README-tiers|test_tier_policy' -- 'tests/test_*.py' | grep -vE 'test_(tier_policy|count_test_tiers).py') -q -p no:cacheprovider --tb=line > "$RUNNER_TEMP/named.txt" 2>&1 || bad=1
tail -5 "$RUNNER_TEMP/named.txt"
step done
echo "bad=$bad"
exit $bad
