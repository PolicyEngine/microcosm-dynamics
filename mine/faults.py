"""Plant one fault at a time in a copy of the tree, and name what fails."""

import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path.cwd()
PACKAGE = "src/populace_dynamics/open_population/"
N, J = "national_start", "joint_run"
FAULTS = [
    (N, "birth year from the younger of two ages",
     '"birth_year": START_YEAR - age,',
     '"birth_year": START_YEAR - np.minimum(\n                age, persons["age"].reindex(age.index)\n            ),'),
    (N, "true is a person's number", 'allowed = _KINDS["integer"]',
     'allowed = {"integer", "boolean", "mixed-integer"}'),
    (N, "a float is a person's number", 'allowed = _KINDS["integer"]',
     'allowed = _KINDS["floating"]'),
    (N, "text is a person's number", 'allowed = _KINDS["integer"]',
     'allowed = {"integer", "string"}'),
    (N, "doubled names pass", "if odd:",
     "if set(ours) ^ set(theirs):"),
    (N, "origin's shape isn't checked", 'for side in ("roster", "origin"):',
     'for side in ("roster",):'),
    (N, "the start's year isn't checked",
     "if not isinstance(start.year, Integral) or start.year != acs.year:",
     "if False:"),
    (N, "any number of that value is a year",
     "if not isinstance(start.year, Integral) or start.year != acs.year:",
     "if start.year != acs.year:"),
    (N, "a column of missing ties needs its storage",
     'if len(known) else "empty"', 'if True else "empty"'),
    (N, "one stands for true", '    "boolean": {"boolean"},\n', ""),
    (N, "a float is a whole number", '    "integer": {"integer"},\n',
     '    "integer": {"integer", "floating"},\n'),
    (J, "the first survival stays in the record",
     "        survival[year] = self.arrivals.survival(year, leaving)\n", ""),
    (J, "a year without arrivals keeps a survival",
     "            survival[year] = None\n", ""),
    (J, "the record says share one",
     """            record["entry_year_exit_share"] = (
                plan.bridge.timing.entry_year_exit_share
            )
""", ""),
    (J, "entry chances go through annual ones",
     '        """Return the arriving persons that these entry-year chances need."""\n',
     """        h = self.plan.bridge.timing.entry_year_exit_share
        if h > 0:
            leaving = 1 - (1 - (1 - (1 - leaving) ** (1 / h))) ** h
"""),
    (J, "the found weight isn't asked again",
     "        if not _fits(again, needed):", "        if False:"),
    (J, "one percent is close enough", "_SETTLED = 1e-9", "_SETTLED = 1e-2"),
    (J, "a link may change the record",
     "        if name not in linked.provenance or not _same(",
     "        if False and not _same("),
    (J, "a link may add inside an entry",
     "return types == {key: type(key) for key in after} and all(",
     "return types.keys() <= after.keys() and all("),
    (J, "values without their types",
     "    if type(before) is not type(after):\n        return False\n", ""),
    (J, "row labels need one storage",
     "    if isinstance(before, pd.Index) and isinstance(after, pd.Index):",
     "    if type(before) is type(after) and isinstance(before, pd.Index):"),
    (J, "objects of a column without their types",
     "        return before.dtype != object or (", "        return True or ("),
    (J, "the returned schedule isn't copied",
     "    linked = deepcopy(linked)\n", ""),
    (J, "donors aren't checked first",
     "        donors = _donor_snapshot(self.plan.donors)\n",
     "        donors = self.plan.donors\n"),
    (J, "donors stay in the caller's order",
     '        donors = donors.sort_values("person_id", ignore_index=True)\n',
     "        donors = donors.reset_index(drop=True)\n"),
    (J, "units leave one by one",
     "        return self.law.exit_unit_leads(survivors, context)",
     '        return survivors["person_id"].to_numpy().copy()'),
    (J, "survival leaves out deaths",
     "            self.plan.death_chance,\n            lambda donors, year: leaving,",
     "            lambda donors, year: [0.0] * len(donors),\n"
     "            lambda donors, year: leaving,"),
]


def plant(fault):
    module, name, old, new = fault
    path = f"{PACKAGE}{module}.py"
    text = (HERE / path).read_text()
    if text.count(old) != 1:
        return f"{module}: {name}: NOT PLANTED ({text.count(old)})"
    with tempfile.TemporaryDirectory() as folder:
        for item in HERE.iterdir():
            if item.name not in ("src", ".git"):
                os.symlink(item, Path(folder) / item.name)
        shutil.copytree(HERE / "src", Path(folder) / "src")
        (Path(folder) / path).write_text(text.replace(old, new))
        done = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "--tb=no", "-p",
             "no:cacheprovider", "--maxfail=6",
             f"tests/open_population/test_{module}.py"],
            cwd=folder, env=os.environ | {"PYTHONPATH": f"{folder}/src"},
            capture_output=True, text=True, timeout=900,
        )
    caught = re.findall(r"^(?:FAILED|ERROR) \S+?::(\S+)", done.stdout, re.M)
    last = done.stdout.strip().splitlines()[-1]
    return f"{module}: {name}: {caught[:6] or 'SURVIVED'} | {last[:60]}"


with ThreadPoolExecutor(4) as pool:
    for line in pool.map(plant, FAULTS):
        print(line, flush=True)
