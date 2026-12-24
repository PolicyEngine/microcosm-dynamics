"""Count one new test module's tiers with the repository's own recorder and writer, and print the whole new file's added line."""
import importlib.util, json, os, sys
from collections import Counter
from pathlib import Path
import pytest
name = sys.argv[1]
spec = importlib.util.spec_from_file_location("count_test_tiers", "scripts/count_test_tiers.py")
c = importlib.util.module_from_spec(spec); spec.loader.exec_module(c)
os.environ.pop("PYTEST_ADDOPTS", None); os.environ.pop("PYTEST_PLUGINS", None)
r = c.Recorder()
code = pytest.main(["--collect-only", "-qq", "-p", "no:cacheprovider", "-o", "addopts=", name], plugins=[r])
assert code == 0 and not r.problems and not r.skipped and list(r.counts) == [name], (code, r.problems, r.skipped, list(r.counts))
text = Path("tests/tier_counts.json").read_text(); counts = {k: Counter(v) for k, v in json.loads(text)["modules"].items()}
assert c.render(counts) == text, "the file isn't what its own writer writes"
assert name not in counts
a, b = text.splitlines(), c.render({**counts, **r.counts}).splitlines()
print("COUNT added:", [x for x in b if x not in a], "gone:", [x for x in a if x not in b], len(a), "->", len(b))
