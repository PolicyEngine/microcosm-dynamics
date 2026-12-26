"""Plant one fault at a time in a copy; print which tests fail."""
import re, shutil, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE, REL = Path.cwd(), "src/populace_dynamics/joined/year_store.py"
FAULTS = {
    "a trial with the first schedule": [("        year = self._ready()\n        self._check_owed(year)\n        old = self._run", "        year = self._ready()\n        old = self._run")],
    "two newborns the other way round": [("            if flow.kind is PopulationEventKind.BIRTH\n        )", "            if flow.kind is PopulationEventKind.BIRTH\n        )[::-1]")],
    "a new record passes": [('for name in (str(year), "record")', "for name in (str(year),)")],
    "past years always have draw 0": [('        run["draw_index"], periods\n', "        0, periods\n")],
    "the next number isn't compared": [('        if said[0]["next_number"] != said[1]["next_number"]:', "        if False:")],
    "the first table is prepared again": [("        self._modules = replace(modules, initialize=None)\n        record =", "        self._modules = modules\n        record =")],
    "a trial leaves its log entries": [("                log.clear()\n                log.update(before)\n", "                log.update(before)\n")],
    "an answer of nan for None": [('    if cell is None:\n        return ["none"]\n', '    if cell is None:\n        return ["nan"]\n')],
}


def one(item):
    number, (name, edits) = item
    top = Path(f"/tmp/fault{number}")
    shutil.copytree(HERE, top)
    text = (top / REL).read_text()
    for old, new in edits:
        if text.count(old) != 1:
            return f"{name}: NOT PLANTED"
        text = text.replace(old, new)
    (top / REL).write_text(text)
    env = {"PATH": __import__("os").environ["PATH"], "PYTHONPATH": f"{top}/src:{top}", "OMP_NUM_THREADS": "1"}
    done = subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", "-W", "ignore", "-rfE", "tests/joined/test_year_store.py", "-k", "not test_drawn_villages[ and not every_kind"], cwd=top, env=env, capture_output=True, text=True).stdout
    failed = re.findall(r"^(?:FAILED|ERROR) \S+::(\S+)", done, re.M)
    return f"{name}: {len(failed)} failed: {', '.join(failed)[:330]} | {done.strip().splitlines()[-1]}"


with ThreadPoolExecutor(4) as pool:
    for line in pool.map(one, enumerate([("no fault", []), *[(k, v) for k, v in FAULTS.items() if "next number" in k or "prepared again" in k or "first schedule" in k]])):
        print(line, flush=True)
