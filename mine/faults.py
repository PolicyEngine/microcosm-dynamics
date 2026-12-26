"""Plant one fault in memory and run that module's test file: faults.py LABEL."""
import importlib.util
import os
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

OWN = "own_children"
HIST = "entrant_histories"
KEY = "            key = _key(frame[name])"
RAW = "_vector(frame[name], InvalidOwnChildrenInput)"
NUL = "if key.dtype == object and any("
READ = '        _whole(person, f"{name}: a person"): value'
KINDS = 'return value.dtype.kind in "iuf"'
CITIZEN = "            citizenship is None or citizenship == CITIZEN_BY_BIRTH,"
BORN = "            not dated or entry_year == born,"
CALL = '''    _check_facts(
        who,
        row[ENTRY_KIND_COLUMN],
        facts["birth_year"],
        facts["entry_year"],
        facts["citizenship"],
    )
'''
SELF = '''        _check_facts(
            who,
            self.entry_kind,
            births[0].year,
            self.entry_year,
            self.citizenship,
        )
'''
FAULTS = [
    # Earlier births
    (OWN, KEY, f"            key = {RAW}"),
    (OWN, KEY, f"{KEY} if name == 'household' else {RAW}"),
    (OWN, KEY, f"{KEY} if name != 'household' else {RAW}"),
    (OWN, KEY, f"{KEY} if 'person_id' in frame else {RAW}"),
    (OWN, "except InvalidHousehold as error:", "except KeyError as error:"),
    (OWN, "if index.has_duplicates:", "if False:"),
    (OWN, "    ids = _integers(ids[has_id], InvalidOwnChildrenInput)", "    ids = ids[has_id].astype(np.int64)"),
    (OWN, NUL, 'if name == "household" and key.dtype == object and any('),
    (OWN, NUL, 'if name != "household" and key.dtype == object and any('),
    (OWN, "    if (rows < 0).any():", "    if len(rows) and (rows < 0).all():"),
    (OWN, 'own = people["own_children"].iloc[rows[has_id]]', 'own = people["own_children"].iloc[np.sort(rows[has_id])]'),
    (OWN, "    home, _ = pd.factorize(_keys(persons)[0])", '    home, _ = pd.factorize(_key(persons["household"]))'),
    (OWN, "    known = own.notna().to_numpy()", "    own = own.fillna(0)\n    known = own.notna().to_numpy()"),
    # new: only a NUL at the end is refused
    (OWN, '"\\0" in cell for cell in key', 'cell.endswith("\\0") for cell in key'),
    # The past of people who arrive
    (HIST, READ, "        person: value"),
    (HIST, READ, '        (_whole(person, f"{name}: a person") if name == "pay" else person): value'),
    (HIST, " and not isinstance(value, bool)", ""),
    (HIST, KINDS, 'return value.dtype.kind in "iufb"'),
    (HIST, KINDS, 'return value.dtype.kind in "iufm"'),
    (HIST, KINDS, 'return value.dtype.kind in "iufc"'),
    (HIST, "return isinstance(value, (Real, Decimal)) and", "return True and"),
    (HIST, "isinstance(value, (Real, Decimal))", "isinstance(value, Real)"),
    (HIST, "exact = _number(value) and int(value) == value", "exact = _number(value)"),
    (HIST, "    return int(value)\n", "    return value\n"),
    (HIST, "    if _number(value):\n        try:\n            weight = (", "    if value is not None:\n        try:\n            weight = ("),
    (HIST, "        isinstance(given, Mapping),", "        True,"),
    (HIST, '    _need(len(held) == len(given), f"{name} names a person twice")\n', ""),
    (HIST, "strangers = [person for person in held if person not in known]", "strangers = []"),
    (HIST, "    twice = [person for person in ids if count[person] > 1]", "    twice = [person for person, n in Counter(ids).items() if n > 1]"),
    (HIST, "    _entrants_in(frame)\n    excluded", "    excluded"),
    (HIST, CALL, ""),
    (HIST, CALL, "    if row[ENTRY_KIND_COLUMN] == ENTRY_KIND_BIRTH:\n        " + CALL.strip().replace("\n", "\n    ") + "\n"),
    (HIST, CALL, CALL.replace('facts["citizenship"]', "None")),
    (HIST, SELF, ""),
    (HIST, SELF, SELF.replace("self.citizenship", "None")),
    (HIST, "_need(not dated or entry_year >= born,", "_need(True,"),
    (HIST, "_need(not dated or entry_year >= born,", "_need(not dated or entry_year >= born + (entry_kind == ENTRY_KIND_IMMIGRANT),"),
    (HIST, BORN, "            True,"),
    (HIST, BORN, "            not dated or entry_year <= born + 1,"),
    (HIST, CITIZEN, "            citizenship != NOT_A_CITIZEN,"),
    (HIST, CITIZEN, "            citizenship == CITIZEN_BY_BIRTH,"),
    (HIST, "    dated = born is not None and entry_year is not None\n", "    dated = born is not None and entry_year is not None\n    _need(dated, 'open')\n"),
    (HIST, "    return pd.api.types.is_scalar(value) and bool(pd.isna(value))", "    return value is None"),
    (HIST, "entry_year, citizenship, periods = born, CITIZEN_BY_BIRTH, ()", "entry_year, periods = born, ()"),
    (HIST, "        birth_dates=dates_in(born) if birth_dates is None else birth_dates,", "        birth_dates=dates_in(born),"),
    (HIST, '        _whole(person, "a person_id of the answers")\n        for person in', "        person\n        for person in"),
    (HIST, "own[person, test] = EXCLUDED if state == REFUSED else state", "own[person, test] = state"),
    (HIST, "            _need(\n                (person, test) not in own,", "            _need(\n                True,"),
    (HIST, "        if day == month and way == convention:", "        if way == convention:"),
    # new
    (HIST, '{**row, **_facts(f"person {person}", row)}', '{**_facts(f"person {person}", row), **row}'),
    (HIST, "    return tuple(sorted(entrants, key=lambda entrant: entrant.person_id))", "    return tuple(entrants)"),
    (HIST, "        if day == month and way == convention:", "        if day.year == month.year and way == convention:"),
    (HIST, "        _by_person(name, given, rows)\n", '        _by_person(name, given, {*rows, *frame["person_id"]})\n'),
]


def one(number):
    import pytest

    short, old, new = FAULTS[number] if number >= 0 else ((OWN, HIST)[-1 - number], None, None)
    name = f"populace_dynamics.open_population.{short}"
    spec = importlib.util.find_spec(name)
    text = Path(spec.origin).read_text()
    if old is not None:
        if text.count(old) != 1:
            print("NOT PLANTED: found", text.count(old), "times")
            return 9
        text = text.replace(old, new)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    exec(compile(text, spec.origin, "exec"), module.__dict__)
    return pytest.main(["-q", "-x", "-p", "no:cacheprovider", "-p", "no:warnings", "--tb=no", "-rfE", f"tests/open_population/test_{short}.py"])


def run(number):
    done = subprocess.run([sys.executable, "-B", __file__, str(number)], capture_output=True, text=True, env=os.environ)
    found = re.findall(r"(?:FAILED|ERROR) \S*?::(\S+)|(NOT PLANTED.*)", done.stdout)
    return number, done.returncode, " ".join(a or b for a, b in found)[:110], done.stdout.strip().splitlines()[-1:]


if len(sys.argv) > 1:
    sys.exit(one(int(sys.argv[1])))
with ThreadPoolExecutor(os.cpu_count() or 2) as pool:
    results = list(pool.map(run, [-1, -2, *range(len(FAULTS))]))
caught = {OWN: 0, HIST: 0}
for number, code, test, last in results:
    if number < 0:
        print("no fault:", "exit", code, last)
    elif code == 1 and test and "NOT PLANTED" not in test:
        caught[FAULTS[number][0]] += 1
        print(number, FAULTS[number][0][:3], test)
    else:
        print(number, "SURVIVES OR BROKEN: exit", code, test, last)
print("CAUGHT", caught, "of", {k: sum(f[0] == k for f in FAULTS) for k in caught})
