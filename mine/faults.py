"""Plant one fault at a time, and name the tests that fail for it.

The scientific packages load once here; each fault runs in a fork.
"""
import io, json, os, sys, time
from contextlib import redirect_stdout, redirect_stderr
from pathlib import Path
import numpy, pandas, pytest, yaml  # noqa
try:
    import scipy.stats, scipy.optimize, scipy.special  # noqa
except ImportError:
    pass
sys.path.insert(0, os.getcwd())
S = "src/populace_dynamics/"
P, C, Q = S + "benefit_parameter_path.py", S + "track_b/insured_career.py", S + "track_b/quarter_amounts.py"
T = {P: "tests/test_benefit_parameter_path.py", C: "tests/test_track_b_insured_career.py", Q: "tests/test_track_b_quarter_amounts.py"}
FAULTS = json.load(open("mine/faults.json"))

class Seen:
    def __init__(self): self.failed = []
    def pytest_runtest_logreport(self, report):
        if report.failed: self.failed.append(report.nodeid)
    def pytest_collectreport(self, report):
        if report.failed: self.failed.append("COLLECT " + report.nodeid)

def run(*args):
    """Run pytest in a fork. Returns the failed tests and the seconds."""
    out, into = os.pipe()
    start = time.time()
    child = os.fork()
    if not child:
        os.close(out)
        seen = Seen()
        with redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
            pytest.main([*args, "-q", "-p", "no:cacheprovider", "--tb=no"], plugins=[seen])
        os.write(into, json.dumps(seen.failed[:400]).encode()); os._exit(0)
    os.close(into)
    text = b""
    while part := os.read(out, 65536): text += part
    os.waitpid(child, 0)
    return json.loads(text), time.time() - start

for name, key, old, new in FAULTS:
    path = {"P": P, "C": C, "Q": Q}[key]
    text = Path(path).read_text()
    if text.count(old) != 1:
        print(name, "| NOT PLANTED", text.count(old)); continue
    Path(path).write_text(text.replace(old, new))
    failed, all_seconds = run(T[path])
    if failed:
        again, seconds = run(failed[0].removeprefix("COLLECT "))
        tests = list(dict.fromkeys(f.split("::")[-1].split("[")[0] for f in failed))
        print(f"{name} | {len(failed)} fail in {all_seconds:.0f} s | alone {seconds:.1f} s, {len(again)} fails |", ", ".join(tests[:3]), f"(+{len(tests) - 3})" if len(tests) > 3 else "", flush=True)
    else:
        print(f"{name} | SURVIVED ({all_seconds:.0f} s)", flush=True)
    Path(path).write_text(text)
