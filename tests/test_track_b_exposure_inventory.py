"""B0.2's exposure inventory is generous and free of results. Its committed
lists may be older than the tree.

Each planted case below is one way a file can come to read a source, with
a near twin that must stay off the list, because it reads nothing or because
what it reads is proven. The trees are invented and hold
no data. The test `test_the_lists_agree_with_what_python_loads` checks the
import graph against Python itself and shares no code with the generator.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import track_b_exposure_inventory as inventory  # noqa: E402

PACKAGE = "src/populace_dynamics"
#: The generator's own reviews, which ``no_reviews`` takes away.
REVIEWS = getattr(inventory, "REVIEWED", {})
LOADER = f"{PACKAGE}/data/epuf.py"
SOURCE = "ssa_epuf"
#: ``level_fit`` is computed from the source, and ``plain`` from nothing.
BASE = {
    f"{PACKAGE}/__init__.py": "",
    f"{PACKAGE}/data/__init__.py": "",
    LOADER: "def load(): ...",
    "scripts/make_level_fit.py": (
        "from pathlib import Path\n"
        "from populace_dynamics.data import epuf\n"
        "Path('runs/level_fit_v1.json').write_text(epuf.load())\n"
    ),
    "scripts/make_plain.py": (
        "from pathlib import Path\nPath('runs/plain_v1.json').write_text('')\n"
    ),
}
ARTIFACTS = ["runs/level_fit_v1.json", "runs/plain_v1.json"]
LOOP = (
    "from pathlib import Path\nRUNS = Path('runs')\n"
    "NAMES = {{'first': '{}_v1.json'}}\n"
    "for label, name in NAMES.items():\n    {}\n"
)

#: Case: the reader's text, the reason it must be listed for, its near
#: twin's text, and any other files the two need.
CASES: dict[str, tuple[str, str, str, dict[str, str]]] = {
    "direct import": (
        "from populace_dynamics.data import epuf",
        "loads",
        "# from populace_dynamics.data import epuf",
        {},
    ),
    "import inside a function": (
        "def run():\n    import populace_dynamics.data.epuf",
        "loads",
        "def run():\n    '''import populace_dynamics.data.'''",
        {},
    ),
    "chain of three": (
        "import step_one",
        "imports_reader",
        "import step_one_notes",
        {
            "scripts/step_one.py": "import step_two",
            "scripts/step_two.py": "import populace_dynamics.data.epuf",
            "scripts/step_one_notes.py": "",
        },
    ),
    "re-export through a package": (
        "from populace_dynamics.tools import load",
        "imports_reader",
        "from populace_dynamics.tooling import load",
        {
            f"{PACKAGE}/tools/__init__.py": "from .inner import load",
            f"{PACKAGE}/tools/inner.py": "from ..data.epuf import load",
            f"{PACKAGE}/tooling/__init__.py": "def load(): ...",
        },
    ),
    "file name in pieces": (
        "PATH = 'raw/E' 'P' + 'UF2006.csv'",
        "names_data",
        "PATH = 'raw/E' 'P' + 'OCH2006.csv'",
        {},
    ),
    "glob from os.path.join": (
        "import os\nRUNS = os.path.join('runs', '*.json')",
        "names_artifact",
        "import os\nRUNS = os.path.join('docs', '*.json')",
        {},
    ),
    "path with slashes and an f-string": (
        "from pathlib import Path\nRUNS = Path('runs')\n"
        "def show(kind):\n    return RUNS / f'level_{kind}_v1.json'",
        "names_artifact",
        "from pathlib import Path\nRUNS = Path('runs')\n"
        "def show(kind):\n    return RUNS / f'levels_{kind}_v1.json'",
        {},
    ),
    "artifact named by a glob": (
        "from pathlib import Path\nFILES = Path('runs').glob('level_*.json')",
        "names_artifact",
        "from pathlib import Path\nFILES = Path('runs/plain_v1.json').open()",
        {},
    ),
    "artifact read in a loop over names": (
        LOOP.format("level_fit", "open(RUNS / name)"),
        "names_artifact",
        LOOP.format("plain", "print(name)"),
        {},
    ),
    "start of a name in a file that opens what it finds": (
        "from pathlib import Path\ndef find(folder):\n"
        "    for path in Path(folder).iterdir():\n"
        "        if path.name.startswith('level_f'):\n"
        "            return path.read_text()",
        "unresolved",
        "def label(row):\n    return row['level_f']",
        {},
    ),
    "parser of whatever artifact it is handed": (
        "import json\ndef parse(path):\n    return json.loads(path.read_text())",
        "unresolved",
        "import json\ndef parse(text):\n    return json.loads(text)",
        {},
    ),
    "parser of what it is piped": (
        "import json, sys\nROWS = json.load(sys.stdin)",
        "unresolved",
        "import json, sys\njson.dump({}, sys.stdout)",
        {},
    ),
    "result committed outside the runs folder": (
        "from pathlib import Path\nPath('docs/fit_v1.json').read_text()",
        "names_artifact",
        "from pathlib import Path\nPath('docs/none_v1.json').read_text()",
        {
            "scripts/make_fit.py": (
                "from pathlib import Path\n"
                "from populace_dynamics.data import epuf\n"
                "Path('docs/fit_v1.json').write_text(epuf.load())\n"
            ),
            "scripts/make_none.py": (
                "from pathlib import Path\n"
                "Path('docs/none_v1.json').write_text('')\n"
            ),
        },
    ),
    "reading function under another name": (
        "import pandas as pd\nload = pd.read_csv\ndef get(x):\n    return load(x)",
        "unresolved",
        "import pandas as pd\nload = pd.concat\ndef get(x):\n    return load(x)",
        {},
    ),
    "reading function imported under another name": (
        "from pandas import read_csv as load\ndef get(x):\n    return load(x)",
        "unresolved",
        "from pandas import concat as load\ndef get(x):\n    return load(x)",
        {},
    ),
    "reading function nobody listed": (
        "import pandas as pd\ndef get(x):\n    return pd.read_spss(x)",
        "unresolved",
        "import pandas as pd\ndef get(x):\n    return pd.to_datetime(x)",
        {},
    ),
    "query over a file": (
        "import duckdb\ndef get(x):\n    duckdb.sql(f\"select * from '{x}'\")",
        "unresolved",
        "def get(x):\n    return f\"select * from '{x}'\"",
        {},
    ),
    "plugin that imports a loader": (
        "pytest_plugins = ['plug']",
        "imports_reader",
        "PLUGINS = ['plug']",
        {"scripts/plug.py": "from populace_dynamics.data.epuf import load"},
    ),
    "data file of an unknown name": (
        "import pandas as pd\npd.read_csv('extracts/mystery.csv')",
        "unresolved",
        "import pandas as pd\npd.read_csv('runs/plain_v1.json')",
        {},
    ),
    "import of a named module": (
        "import importlib\nimportlib.import_module('populace_dynamics.data.epuf')",
        "loads",
        "import importlib\nimportlib.import_module('populace_dynamics.data')",
        {},
    ),
    "import of a computed name": (
        "from importlib import import_module\n"
        "def get(name):\n    return import_module(f'populace_dynamics.{name}')",
        "unresolved",
        "def import_modules(name):\n    return f'populace_dynamics.{name}'",
        {},
    ),
    "command runner under another name": (
        "from subprocess import run as start\ndef go(words):\n    start(words)",
        "unresolved",
        "from subprocess import PIPE as pipe\ndef go(words):\n    pipe(words)",
        {},
    ),
    "subprocess that runs a script": (
        "import subprocess, sys\n"
        "subprocess.run([sys.executable, 'scripts/make_level_fit.py'])",
        "imports_reader",
        "import subprocess, sys\n"
        "subprocess.run([sys.executable, 'scripts/make_plain.py'])",
        {},
    ),
    "subprocess that runs an unnamed script": (
        "import subprocess, sys\n"
        "def run(script):\n    subprocess.run([sys.executable, script])",
        "unresolved",
        "import subprocess, sys\n"
        "def run(script):\n    print([sys.executable, script])",
        {},
    ),
    "raw file object": (
        "import io, sys\nTEXT = io.FileIO(sys.argv[1]).read()",
        "unresolved",
        "import io, sys\nTEXT = io.BytesIO(sys.argv[1]).read()",
        {},
    ),
    "descriptor turned into a file": (
        "import os, sys\nTEXT = os.fdopen(int(sys.argv[1])).read()",
        "unresolved",
        "import os, sys\nTEXT = os.fsdecode(sys.argv[1])",
        {},
    ),
    "answer typed at a prompt": (
        "import json\nROWS = json.loads(input('runs/plain_v1.json: '))",
        "unresolved",
        "import json\nROWS = json.loads(str('runs/plain_v1.json: '))",
        {},
    ),
    "file opened to read and append": (
        "import sys\nwith open(sys.argv[1], 'a+') as f:\n"
        "    f.seek(0)\n    print(f.read())",
        "unresolved",
        "import sys\nwith open(sys.argv[1], 'w') as f:\n    f.write('')",
        {},
    ),
    "path opened to write and read": (
        "from pathlib import Path\ndef get(path):\n"
        "    return Path(path).open(mode='w+b')",
        "unresolved",
        "from pathlib import Path\ndef get(path):\n"
        "    return Path(path).open(mode='wb')",
        {},
    ),
    "mode that isn't always to write": (
        "import sys\nMODE = 'w'\nif sys.argv[2:]:\n    MODE = 'r'\n"
        "FILE = open(sys.argv[1], MODE)",
        "unresolved",
        "import sys\nMODE = 'w'\nif sys.argv[2:]:\n    MODE = 'x'\n"
        "FILE = open(sys.argv[1], MODE)",
        {},
    ),
    "answer typed at a prompt spelled in full": (
        "import builtins, json\n"
        "ROWS = json.loads(builtins.input('runs/plain_v1.json'))",
        "unresolved",
        "import builtins, json\n"
        "ROWS = json.loads(builtins.str('runs/plain_v1.json'))",
        {},
    ),
    "prompt function under another name": (
        "from builtins import input as ask\nTEXT = ask('runs/plain_v1.json')",
        "unresolved",
        "from builtins import print as ask\nTEXT = ask('runs/plain_v1.json')",
        {},
    ),
    "name that may fit a committed file": (
        "import sys\nTEXT = open(f'runs/{sys.argv[1]}ain_v1.json').read()",
        "unresolved",
        "import sys\nTEXT = f'runs/{sys.argv[1]}ain_v1.json'",
        {},
    ),
    "name of which only the folder is spelled": (
        "def name(x):\n    return f'runs/{x}'",
        "names_artifact",
        "def name(x):\n    return f'docs/{x}'",
        {},
    ),
    "name of which only the ending is spelled": (
        "def name(x):\n    return f'{x}.json'",
        "names_artifact",
        "def name(x):\n    return f'{x}.toml'",
        {},
    ),
    "name without its ending": (
        "from pathlib import Path\ndef name(x):\n"
        "    return Path('runs/') / f'{x}_v1'",
        "names_artifact",
        "from pathlib import Path\ndef name(x):\n"
        "    return Path('runs/') / f'{x}_v2'",
        {},
    ),
    "pattern that climbs out of its folder": (
        "PATTERN = 'docs/../runs/*.json'",
        "names_artifact",
        "PATTERN = 'runs/../docs/*.json'",
        {},
    ),
    "name with two values": (
        "import sys\nNAME = 'runs/plain_v1.json'\n"
        "if sys.argv[1:]:\n    NAME = sys.argv[1]\nTEXT = open(NAME).read()",
        "unresolved",
        "import sys\nNAME = 'runs/plain_v1.json'\n"
        "if sys.argv[1:]:\n    NAME = 'scripts/twin.py'\n"
        "TEXT = open(NAME).read()",
        {},
    ),
    "file of a value in a table": (
        "NAMES = {'first': 'runs/plain_v1.json'}\n"
        "def get(key):\n    return open(NAMES[key]).read()",
        "unresolved",
        "NAMES = {'first': 'runs/plain_v1.json'}\n"
        "def get(key):\n    return NAMES[key]",
        {},
    ),
    "path from the script's own folder": (
        "from pathlib import Path\nROOT = Path(__file__).resolve().parents[1]\n"
        "TEXT = (ROOT / 'runs' / 'level_fit_v1.json').read_text()",
        "names_artifact",
        "from pathlib import Path\nROOT = Path(__file__).resolve().parents[1]\n"
        "TEXT = (ROOT / 'runs' / 'plain_v1.json').read_text()",
        {},
    ),
    "folder above the ones that are spelled": (
        "from pathlib import Path\nUP = Path(__file__).resolve().parents[2]\n"
        "TEXT = (UP / 'runs/plain_v1.json').read_text()",
        "unresolved",
        "from pathlib import Path\nUP = Path(__file__).resolve().parent.parent\n"
        "TEXT = (UP / 'runs/plain_v1.json').read_text()",
        {},
    ),
    "table added to, not written afresh": (
        "import pandas as pd\ndef add(rows, path):\n"
        "    pd.DataFrame(rows).to_csv(path, mode='a')",
        "unresolved",
        "import pandas as pd\ndef add(rows, path):\n"
        "    pd.DataFrame(rows).to_csv(path, mode='w')",
        {},
    ),
    "module of the package's own folder on the path": (
        "import sys\nsys.path.insert(0, 'src/populace_dynamics/data')\n"
        "import epuf",
        "unresolved",
        "import sys\nsys.path.insert(0, 'src')\nimport epuf",
        {},
    ),
    "one name for two functions": (
        "from json import load as read_csv\nfrom pandas import read_csv\n"
        "def get(x):\n    return read_csv(x)",
        "unresolved",
        "from json import load as read_csv\n"
        "def get(x):\n    return read_csv(x)",
        {},
    ),
    "everything that a module holds": (
        "from helpers import *",
        "unresolved",
        "from helpers import load",
        {},
    ),
    "reading function taken from another file": (
        "from step import load\ndef get(x):\n    return load(x)",
        "imports_reader",
        "from steps import load\ndef get(x):\n    return load(x)",
        {
            "scripts/step.py": "from numpy import load",
            "scripts/steps.py": "from numpy import array as load",
        },
    ),
    "command runner taken from another file": (
        "from step import run\ndef go(words):\n    run(words)",
        "imports_reader",
        "from steps import run\ndef go(words):\n    run(words)",
        {
            "scripts/step.py": "from subprocess import run",
            "scripts/steps.py": "from subprocess import PIPE as run",
        },
    ),
    "command runner handed on": (
        "import subprocess\nstart = subprocess.run",
        "unresolved",
        "import subprocess\nstart = subprocess.PIPE",
        {},
    ),
    "command of another program": (
        "import subprocess\nsubprocess.run(['cat', 'scripts/make_plain.py'])",
        "unresolved",
        "import subprocess\nprint(['cat', 'scripts/make_plain.py'])",
        {},
    ),
    "unknown folder on the path": (
        "import sys\nsys.path.append(sys.argv[1])\nimport thing",
        "unresolved",
        "import sys\nsys.path.append('scripts')\nimport thing",
        {},
    ),
    "text that isn't Python": (
        "def get(:\n    return",
        "unresolved",
        "def get():\n    return",
        {},
    ),
    "folder that is named for a source": (
        "def get(x):\n    return open(f'epuf/{x}').read()",
        "unresolved",
        "def get(x):\n    return f'och/{x}'",
        {},
    ),
    "name that is an argument too": (
        "NAME = 'runs/plain_v1.json'\n"
        "def get(NAME):\n    return open(NAME).read()",
        "unresolved",
        "NAME = 'runs/plain_v1.json'\n"
        "def get(OTHER):\n    return open(NAME).read()",
        {},
    ),
    "name that a loop sets too": (
        "import sys\nNAME = 'runs/plain_v1.json'\n"
        "for NAME in sys.argv[1:]:\n    print(open(NAME).read())",
        "unresolved",
        "import sys\nNAME = 'runs/plain_v1.json'\n"
        "for OTHER in sys.argv[1:]:\n    print(open(NAME).read())",
        {},
    ),
    "folder above a name that isn't spelled": (
        "from pathlib import Path\ndef get(x):\n    folder = Path(f'runs/{x}')\n"
        "    return (folder.parent / 'plain_v1.json').read_text()",
        "unresolved",
        "from pathlib import Path\ndef get(x):\n    folder = Path('runs/x')\n"
        "    return (folder.parent / 'plain_v1.json').read_text()",
        {},
    ),
    "command with something else set for it": (
        "import subprocess, sys\n"
        "subprocess.run([sys.executable, 'scripts/make_plain.py'], cwd='/')",
        "unresolved",
        "import subprocess, sys\n"
        "subprocess.run([sys.executable, 'scripts/make_plain.py'])",
        {},
    ),
    "package run by its name": (
        "import runpy\nrunpy.run_module('populace_dynamics.tool')",
        "imports_reader",
        "import importlib\nimportlib.import_module('populace_dynamics.tool')",
        {
            f"{PACKAGE}/tool/__init__.py": "",
            f"{PACKAGE}/tool/__main__.py": "from ..data import epuf",
        },
    ),
    "reading function that hides the usual one": (
        "from gzip import open\ndef get(x):\n    return open(x)",
        "unresolved",
        "from io import open\nTEXT = open('runs/plain_v1.json').read()",
        {},
    ),
    "name after a part that is filled in": (
        "def name(x):\n    return '%s_epuf.csv' % x",
        "names_data",
        "def name(x):\n    return '%s_och.csv' % x",
        {},
    ),
    "name after a part with a key": (
        "def name(row):\n    return 'data/%(kind)s_epuf.csv' % row",
        "names_data",
        "def name(row):\n    return 'data/%(kind)s_och.csv' % row",
        {},
    ),
    "source after a percentage": (
        "TEXT = 'About 5% epuf rows.'",
        "names_data",
        "TEXT = 'About 5% of the rows.'",
        {},
    ),
    "file that is named like a mode": (
        "FILE = open('w')",
        "unresolved",
        "FILE = open('runs/plain_v1.json', 'w')",
        {},
    ),
}


@pytest.fixture(autouse=True)
def no_reviews(monkeypatch):
    """The planted modules share names with the reviewed ones, and no more."""
    monkeypatch.setattr(inventory, "REVIEWED", {}, raising=False)


def listed(root: Path, files: dict[str, str]) -> dict[str, dict]:
    """The planted tree's readers of ``SOURCE``, those of every source
    included."""
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_text(text)
    texts = {
        str(path.relative_to(root)): path.read_text()
        for path in root.rglob("*.py")
    }
    outside = {"docs/fit_v1.json", "docs/none_v1.json"}
    outside = {p for p in outside if any(p in t for t in texts.values())}
    found, _ = inventory.readers(texts, [*ARTIFACTS, *sorted(outside)])
    return found[inventory.EVERY] | found[SOURCE]


@pytest.mark.parametrize("case", CASES)
def test_a_planted_reader_is_listed_and_its_twin_is_not(tmp_path, case):
    reader, reason, twin, others = CASES[case]
    planted = {"scripts/reader.py": reader, "scripts/twin.py": twin}
    found = listed(tmp_path, BASE | others | planted)
    assert reason in found["scripts/reader.py"]
    assert "scripts/twin.py" not in found


@pytest.mark.parametrize(
    ("body", "own"),
    [
        ("(tmp_path / 'a.json').read_text()", True),
        ("[*tmp_path.iterdir()]", True),
        ("(tmp_path / '..' / 'a.json').read_text()", False),
        ("(tmp_path / str(tmp_path.stat())).read_text()", False),
        ("(tmp_path / '/a.json').read_text()", False),
        ("open(f'{tmp_path}x/a.json')", False),
    ],
)
def test_only_a_tests_own_folder_is_proof(body, own):
    """The folder pytest makes for a test, and nothing outside it."""
    text = f"def test_it(tmp_path):\n    {body}"
    planted = {
        "tests/test_own.py": text,
        "tests/helper.py": text.replace("test_it", "show"),
        "scripts/reader.py": text,
    }
    _, causes = inventory.readers(BASE | planted, ARTIFACTS)
    assert ("tests/test_own.py" not in causes) == own
    assert causes["tests/helper.py"] == causes["scripts/reader.py"] == "path"


def test_a_file_that_could_match_a_named_data_file_is_a_reader():
    """The spelled part names no source, so two rules list the reader."""
    data = "data/external/census_household_size_2023.json"
    opens = "def get(src):\n    return open(f'data/external/{src}_{name}')"
    opens = opens.replace("{name}", "household_size_2023.json")
    planted = {
        "scripts/reader.py": opens,
        "scripts/named.py": f"TEXT = open('{data}').read()",
        "scripts/twin.py": opens.replace("open(", "len("),
    }
    found, causes = inventory.readers(BASE | planted, [*ARTIFACTS, data])
    assert causes == {"scripts/reader.py": "path"}
    assert {"reader", "named", "twin"} <= {
        Path(path).stem for path in found["census_cps_tables"]
    }
    assert "scripts/named.py" not in found[inventory.EVERY]
    assert "scripts/reader.py" in found[inventory.EVERY]


@pytest.mark.parametrize(
    ("opens", "fits", "other"),
    [
        ("open('runs/epuf_gate?.json')", "epuf_gate1.json", "epuf_rate1.json"),
        ("open('runs/epuf_g[a-f]te[0-9].json')", "epuf_gate1.json", "x.json"),
        (
            "Path('runs').glob('epuf_gate[!2-9].json')",
            "epuf_gate1.json",
            "epuf_rate1.json",
        ),
        (
            "open('runs/epuf_%(gate)s_v1.json' % row)",
            "epuf_g1_v1.json",
            "epuf_g1_v2.json",
        ),
        ("open('runs/epuf_%-5s.json' % x)", "epuf_gate1.json", "epuf.json"),
        ("open('runs/epuf_% d.json' % x)", "epuf_ 1.json", "epuf.json"),
        ("open(f'{x}.epuf.{y}')", "a.epuf.json", "a.och.json"),
        ("open('runs/epuf_%ld.json' % x)", "epuf_1.json", "epuf.json"),
        ("pd.read_parquet('runs/epuf')", "epuf/part-0.json", "epuf_2/a.json"),
        ("shutil.copytree('runs/epuf_all', x)", "epuf_all/a/b.json", "b.json"),
        ("pd.read_parquet(f'runs/epuf_{x}')", "epuf_all/a.json", "all/a.json"),
    ],
)
def test_a_path_named_for_a_source_passes_on_what_it_fits(opens, fits, other):
    """The name puts the reader on the source's list. What the path could
    match, or holds as a folder, can put it on every list."""
    planted = {
        "scripts/reader.py": "import shutil\nimport pandas as pd\n"
        f"from pathlib import Path\ndef get(x, y, row):\n    return {opens}"
    }
    for name, every in ((fits, True), (other, False)):
        files = [*ARTIFACTS, f"runs/{name}"]
        found, causes = inventory.readers(BASE | planted, files)
        assert causes == {f"runs/{name}": "no producer"}
        assert "scripts/reader.py" in found[SOURCE]
        assert ("scripts/reader.py" in found[inventory.EVERY]) == every


def test_a_word_that_is_a_folder_too_opens_nothing():
    """Many files say ``epuf`` and mean the source, not the folder."""
    planted = {"scripts/reader.py": "SOURCES = ['epuf', 'data/epuf']"}
    files = [*ARTIFACTS, "data/epuf/part-0.parquet"]
    found, causes = inventory.readers(BASE | planted, files)
    assert causes == {files[-1]: "no producer"}
    assert "scripts/reader.py" in found[SOURCE]
    assert "scripts/reader.py" not in found[inventory.EVERY]


def test_a_text_that_spells_no_folder_names_nothing():
    """A slash and a few marks could fit half the committed files."""
    planted = {
        "scripts/show.py": "def show(a, b):\n    return f'{a}_{b}/{b}_{a}'"
    }
    files = [*ARTIFACTS, "data/epuf_2006/level_a.json"]
    found, causes = inventory.readers(BASE | planted, files)
    assert causes == {files[-1]: "no producer"}
    assert not any("scripts/show.py" in listed for listed in found.values())


def test_a_short_table_name_in_a_pattern_passes_on_what_it_fits():
    text = "def get(x, y):\n    return open(f'{x}hh-4.{y}')"
    for name, every in (("old_hh-4.json", True), ("old_hh-5.json", False)):
        found, _ = inventory.readers(
            BASE | {"scripts/reader.py": text}, [*ARTIFACTS, f"runs/{name}"]
        )
        assert "scripts/reader.py" in found["census_cps_tables"]
        assert ("scripts/reader.py" in found[inventory.EVERY]) == every


@pytest.mark.parametrize(
    ("pattern", "fits"),
    [
        ("*2023*", True),
        ("*_20*", True),
        ("*23*", False),
        ("*_v1", False),
        ("*.csv", True),
        ("*.csv*", True),
        ("*.csv**", False),
        ("*.CSV", False),
        ("*hh-4*", True),
        ("*hh-5*", False),
        ("s_1/*", True),
        ("raw*/*", True),
        ("ra*/*", False),
        ("data/*/*", False),
        ("*1/*", True),
        ("raws-/*", False),
        ("*.a-b", False),
    ],
)
def test_a_pattern_is_matched_by_what_limits_says(pattern, fits):
    """Letters, digits and underscores count alike, three in a row."""
    files = ["data/raws_1/a_2023_v1.csv", "data/raws_1/b_hh-4_hh-5.xls"]
    files += ["data/raws_1/c.CSV", "data/raws-/d.a-b"]
    assert bool(inventory.matcher(files)(pattern)) == fits


@pytest.mark.parametrize(
    ("text", "path", "found"),
    [
        ("a.*", "runs/a.json", True),
        ("r1.*", "runs/r1.json", True),
        ("x_v1.*", "runs/x_v1.json", True),
        ("b.*", "docs/b", True),
        ("a.*", "docs/a.json", False),
        ("a*", "runs/a.json", False),
        ("my table.txt", "docs/my table.txt", False),
    ],
)
def test_a_name_is_looked_up_whatever_a_pattern_must_spell(text, path, found):
    """The lookup comes first. ``limits`` gives the first case as its
    example, and doesn't say that such a pattern is matched with no file."""
    assert inventory.matcher([path])(text) == ({path} if found else set())
    example = "so a.* names runs/a.json. Beyond that, a pattern with a gap"
    assert example in inventory.LIMITS
    assert "matched with no file" not in inventory.LIMITS


@pytest.mark.parametrize(
    ("path", "every"),
    [
        ("docs/notes.md", False),
        ("docs/notes.txt", True),
        ("docs/epuf_table.csv", True),
        ("data/notes.md", True),
        ("data/raw/epuf_table.csv", False),
        ("data/epuf/table.csv", True),
        ("src/tool/data/epuf.md", False),
        ("runs/data/epuf_table.csv", True),
        ("runs/notes.md", True),
    ],
)
def test_which_files_that_nothing_writes_count_for_every_source(path, every):
    """As ``limits`` says. One that names a gate or an artifact always does,
    and a Python file isn't among them."""
    for telling, counts in (([], every), ([path], True)):
        _, causes = inventory.readers(BASE, [*ARTIFACTS, path], telling)
        assert causes == ({path: "no producer"} if counts else {})


@pytest.mark.parametrize(
    ("text", "counts"),
    [
        ("NAME = 'epuf'", True),
        ("'''The epuf rows, as in runs/level_fit_v1.json.'''", False),
        ("NAME = 'a/{epuf}.csv'", False),
        ("NAME = 'a/%(epuf)s.csv'", False),
        ("NAME = 'a/{epuf:>{width}}.csv'", True),
        ("NAME = 'a/%(epuf.total)s.csv'", True),
        ("NAME = 'a/%(epuf) s.csv'", True),
        ("""NAME = '{"source": "epuf"}'""", False),
        ("""NAME = '{"epuf": {"rows": 1}}'""", True),
        ("NAME = f'a/{epuf:>{width}}.csv'", False),
        ("""NAME = f"a/{'epuf'}.csv\"""", True),
        ("NAME = 'a/{ep' + 'uf}.csv'", True),
        ("NAME = b'epuf'", False),
        ("'epuf'", False),
        ("f'epuf'", True),
        ("open('runs/level_fit_v1.json')", True),
        ("open('scripts/make_level_fit.py')", False),
    ],
)
def test_which_words_make_a_reader(text, counts):
    """As ``reader_rule`` says: words in braces or in a percent format can
    count or not. A Python file that is read as text passes nothing on."""
    found, _ = inventory.readers(BASE | {"scripts/it.py": text}, ARTIFACTS)
    rows = found[SOURCE] | found[inventory.EVERY]
    assert ("scripts/it.py" in rows) == counts


@pytest.mark.parametrize("folder", ["scripts", "tests"])
@pytest.mark.parametrize("name", ["'docs/log.md'", "f'docs/{x}og.md'"])
def test_a_writer_in_the_tests_folder_must_spell_a_path_in_full(folder, name):
    """As ``limits`` says. Anywhere else, a pattern passes on too."""
    rows = "open('runs/level_fit_v1.json').read()"
    planted = {
        "scripts/start.py": "open('docs/log.md', 'w').write('')",
        f"{folder}/test_it.py": f"open({name}, 'a').write({rows})",
        "scripts/last.py": "open('docs/log.md').read()",
    }
    found, _ = inventory.readers(BASE | planted, [*ARTIFACTS, "docs/log.md"])
    listed = "scripts/last.py" in found[SOURCE] | found[inventory.EVERY]
    assert listed == (folder == "scripts" or "{" not in name)


@pytest.mark.parametrize("sign", ["?", "[0-9]", "??", "[a][b]"])
def test_a_pattern_in_a_tests_own_folder_stays_there(sign):
    text = f"def test_it(tmp_path):\n    [*tmp_path.glob('a{sign}.json')]"
    _, causes = inventory.readers(BASE | {"tests/test_a.py": text}, ARTIFACTS)
    assert causes == {}


def test_a_committed_name_with_a_space_in_it_is_passed_on():
    data = "docs/level table.txt"
    planted = {
        "scripts/reader.py": f"TEXT = open('{data}').read()",
        "scripts/names.py": f"NAME = '{data}'",
    }
    found, causes = inventory.readers(BASE | planted, [*ARTIFACTS, data])
    assert causes == {data: "no producer"}
    assert planted.keys() <= found[inventory.EVERY].keys()


@pytest.mark.parametrize(
    ("writer", "origin"),
    [
        ("open('docs/log.md', 'w').write('')", True),
        ("open('docs/log.md', mode='xb').write(b'')", True),
        ("Path('docs/log.md').write_text('')", True),
        ("Path('docs/log.md').open('w').write('')", True),
        ("FRAME.to_csv('docs/log.md')", True),
        ("open('docs/log.md', 'a').write('')", False),
        ("open('docs/log.md', 'a+').read()", False),
        ("open('docs/log.md', 'r+').write('')", False),
        ("open('docs/log.md', 'w+').write('')", False),
        ("open('docs/log.md', MODES[0]).write('')", False),
        ("open(f'docs/{NAME}.md', 'w').write('')", False),
        ("open('docs/log.md', **MODES).write('')", False),
        ("Path('docs/log.md').open('a').write('')", False),
        ("FRAME.to_csv('docs/log.md', mode='a')", False),
        ("FRAME.to_csv('docs/log.md', **OPTIONS)", False),
        ("open('docs/log.md', 'w').write(open('docs/log.md').read())", False),
        ("write_page('docs/log.md')", False),
    ],
)
def test_only_a_script_that_writes_afresh_is_an_origin(writer, origin):
    """An attempt ledger keeps what was in it, so its readers stay listed."""
    planted = {
        "scripts/writer.py": f"from pathlib import Path\n{writer}",
        "scripts/reader.py": "TEXT = open('docs/log.md').read()",
    }
    files = [*ARTIFACTS, "docs/log.md"]
    found, causes = inventory.readers(BASE | planted, files, ["docs/log.md"])
    assert causes == ({} if origin else {"docs/log.md": "no producer"})
    assert ("scripts/reader.py" in found[inventory.EVERY]) != origin


def test_what_a_file_reads_is_in_what_it_adds_to():
    """A file that one script starts and another adds to holds both."""
    planted = {
        "scripts/start.py": "open('docs/log.md', 'w').write('')",
        "scripts/add.py": (
            "from populace_dynamics.data import epuf\n"
            "open('docs/log.md', 'a').write(epuf.load())"
        ),
        "scripts/reader.py": "TEXT = open('docs/log.md').read()",
    }
    files = [*ARTIFACTS, "docs/log.md"]
    found, causes = inventory.readers(BASE | planted, files, ["docs/log.md"])
    assert causes == {}
    assert found[SOURCE]["scripts/reader.py"]["names_artifact"] == files[-1]


@pytest.mark.parametrize(
    ("others", "lost"),
    [
        ({"helper": "def old():\n    return ''"}, set()),
        ({"helper": "def old():\n    return open('docs/log.md')"}, {"log"}),
        (
            {
                "helper": "def old():\n    return open('docs/copy.md')",
                "copy": "TEXT = open('docs/log.md').read()\n"
                "open('docs/copy.md', 'w').write(TEXT)",
            },
            {"log", "copy"},
        ),
    ],
)
def test_a_writer_that_gets_the_file_through_another_is_no_origin(
    others, lost
):
    """What stood in the file before can then be in it still."""
    planted = {f"scripts/{name}.py": text for name, text in others.items()}
    planted["scripts/writer.py"] = (
        "import helper\nopen('docs/log.md', 'w').write(helper.old())"
    )
    told = ["docs/log.md", "docs/copy.md"]
    told = [path for path in told if path[5:-3] in {"log", *others}]
    files = [*ARTIFACTS, *told]
    _, causes = inventory.readers(BASE | planted, files, told)
    assert causes == {f"docs/{name}.md": "no producer" for name in lost}


@pytest.mark.parametrize(
    ("writer", "path", "passed"),
    [
        ("scripts/put.py", "f'docs/{x}og.md'", True),
        ("scripts/put.py", "f'docs/{x}ag.md'", False),
        ("tests/test_put.py", "'docs/log.md'", True),
        ("tests/test_put.py", "'docs/lag.md'", False),
    ],
)
def test_whoever_could_write_a_file_passes_on_what_it_reads(
    writer, path, passed
):
    """Though another script writes the file from nothing."""
    planted = {
        "scripts/start.py": "open('docs/log.md', 'w').write('')",
        "scripts/reader.py": "TEXT = open('docs/log.md').read()",
        writer: "from populace_dynamics.data import epuf\n"
        f"def put(x):\n    open({path}, 'w').write(epuf.load())",
    }
    files = [*ARTIFACTS, "docs/log.md"]
    found, causes = inventory.readers(BASE | planted, files, ["docs/log.md"])
    assert causes == {}
    assert ("scripts/reader.py" in found[SOURCE]) == passed


@pytest.mark.parametrize(
    ("opens", "origin"),
    [
        ("open(f'docs/epuf/{x}_epuf_log.md')", False),
        ("open('docs/epuf/?_epuf_log.md')", False),
        ("open(f'docs/epuf/{x}_epuf_lag.md')", True),
        ("open(f'notes/epuf/{x}_epuf_log.md')", True),
        ("shutil.copytree('docs/epuf', 'docs/old')", False),
        ("shutil.copytree('docs/epuf_2', 'docs/old')", True),
    ],
)
def test_a_script_that_could_read_its_old_output_is_no_origin(opens, origin):
    log = "docs/epuf/a_epuf_log.md"
    text = "import shutil, sys\nx = sys.argv[1]\nT = {}\nopen('{}', 'w')"
    planted = {"scripts/writer.py": text.format(opens, log)}
    planted["scripts/reader.py"] = f"TEXT = open('{log}').read()"
    files = [*ARTIFACTS, log]
    found, causes = inventory.readers(BASE | planted, files, [log])
    assert causes == ({} if origin else {log: "no producer"})
    assert ("scripts/reader.py" in found[inventory.EVERY]) != origin


HANDS = "import keep\nfrom populace_dynamics.data import epuf\n"
HANDS += "keep.keep(epuf.load())"
KEEPS = "def keep(rows):\n    open('docs/log.md', 'w').write(rows)"


@pytest.mark.parametrize(
    ("caller", "others", "passed"),
    [
        (HANDS, {}, True),
        (
            "import subprocess, sys\nfrom populace_dynamics.data import epuf\n"
            "subprocess.run([sys.executable, 'scripts/keep.py', epuf.load()])",
            {},
            True,
        ),
        (HANDS.replace("epuf.load()", "''").replace("epuf", "och"), {}, False),
        (
            HANDS.replace("keep", "kept"),
            {"kept": "def kept(rows): ..."},
            False,
        ),
        (f"{HANDS}\nTEXT = 'docs/log.md'".replace("keep", "kept"), {}, False),
        (
            HANDS.replace("keep", "step"),
            {"step": "import keep\nstep = keep.keep"},
            True,
        ),
        (
            HANDS.replace("keep", "step"),
            {
                "step": "import keep\nstep = keep.keep",
                "keep": f"import step\n{KEEPS}",
            },
            True,
        ),
        (
            HANDS,
            {
                "start": "open('docs/log.md', 'w').write('')",
                "keep": KEEPS.replace("'w'", "'a'"),
            },
            True,
        ),
        (
            HANDS,
            {
                "start": "open('docs/log.md', 'w').write('')",
                "keep": "def keep(rows, x='l'):\n"
                "    open(f'docs/{x}og.md', 'w').write(rows)",
            },
            True,
        ),
    ],
    ids=[
        "imports the writer",
        "starts the writer",
        "reads no source",
        "imports another",
        "only names the file",
        "through a third",
        "imports in a circle",
        "writer that adds",
        "writer of a pattern",
    ],
)
def test_a_file_holds_what_the_callers_of_its_writer_read(
    caller, others, passed
):
    """They can hand it rows, directly or through others."""
    others = {"keep": KEEPS, "caller": caller} | others
    planted = {f"scripts/{name}.py": text for name, text in others.items()}
    planted["scripts/reader.py"] = "TEXT = open('docs/log.md').read()"
    files = [*ARTIFACTS, "docs/log.md"]
    found, causes = inventory.readers(BASE | planted, files, files[-1:])
    assert causes == {}
    assert ("scripts/reader.py" in found[SOURCE]) == passed


def test_a_script_that_opens_a_folder_writes_no_file_in_it():
    """How it opens the folder is unknown, but nobody writes to a folder."""
    text = "import os\nfrom populace_dynamics.data import epuf\n"
    text += "def get(flags):\n    return os.open('docs', flags)"
    planted = {
        "scripts/lists.py": text,
        "scripts/writes.py": text.replace("'docs'", "'docs/log.md'"),
        "scripts/reads_plan.py": "TEXT = open('docs/plan.md').read()",
        "scripts/reads_log.py": "TEXT = open('docs/log.md').read()",
    }
    files = [*ARTIFACTS, "docs/plan.md", "docs/log.md"]
    found, causes = inventory.readers(BASE | planted, files)
    assert causes == {"scripts/lists.py": "path"}
    assert "scripts/reads_plan.py" not in found[SOURCE]
    assert "scripts/reads_log.py" in found[SOURCE]


def test_a_reader_of_one_file_hands_nothing_to_the_writer_of_another():
    """One script calls both writers, and only the reader reads a source."""
    planted = {
        "scripts/put_a.py": "open('docs/a.md', 'w').write('')",
        "scripts/put_b.py": "open('docs/b.md', 'w').write('')",
        "scripts/both.py": "import put_a, put_b",
        "scripts/reads_a.py": "from populace_dynamics.data import epuf\n"
        "TEXT = open('docs/a.md').read()",
        "scripts/reads_b.py": "TEXT = open('docs/b.md').read()",
    }
    files = [*ARTIFACTS, "docs/a.md", "docs/b.md"]
    found, causes = inventory.readers(BASE | planted, files, files[2:])
    assert causes == {}
    assert "scripts/reads_a.py" in found[SOURCE]
    assert "scripts/reads_b.py" not in found[SOURCE]


def test_a_script_with_two_outputs_is_the_origin_of_both():
    """Its test opens one of them, and could hand it to the script."""
    both = ["runs/one_v1.json", "runs/two_v1.json"]
    text = "".join(f"open('{path}', 'w').write('')\n" for path in both)
    planted = {
        "scripts/make_both.py": text,
        "tests/test_make_both.py": f"import make_both\nT = open('{both[0]}')",
    }
    _, causes = inventory.readers(BASE | planted, [*ARTIFACTS, *both])
    assert causes == {}


def test_a_test_is_no_origin():
    text = "def test_it():\n    open('runs/lost_v1.json', 'w').write('')"
    files = [*ARTIFACTS, "runs/lost_v1.json"]
    _, causes = inventory.readers(BASE | {"tests/test_it.py": text}, files)
    assert causes == {"runs/lost_v1.json": "no producer"}


def test_a_caller_is_listed_and_what_it_hands_data_to_is_not(tmp_path):
    """The definition: a unit can reach the helper only through a reader."""
    caller = "from populace_dynamics.data import epuf\nimport helper\n"
    planted = {
        "scripts/caller.py": f"{caller}helper.score(epuf.load())",
        "scripts/helper.py": "def score(rows):\n    return sum(rows)",
    }
    found = listed(tmp_path, BASE | planted)
    assert "loads" in found["scripts/caller.py"]
    assert "scripts/helper.py" not in found


def digest(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


@pytest.mark.parametrize("module", ["epuf", "life_table"])
def test_a_reviewed_module_is_exempt_only_as_reviewed(monkeypatch, module):
    """``epuf`` loads a source, and ``life_table`` is said to load none. A
    changed module counts even if it opens nothing any more."""
    path = f"{PACKAGE}/data/{module}.py"
    text = "def load(path):\n    return open(path)"
    reviews = {module: digest(text)}
    monkeypatch.setattr(inventory, "REVIEWED", reviews, raising=False)
    user = {"scripts/user.py": f"import populace_dynamics.data.{module}"}
    reads = "import pandas as pd\npd.read_csv('extracts/a.csv')"
    for body in (text, reads, "def load(path): ..."):
        found, causes = inventory.readers(
            BASE | user | {path: body}, ARTIFACTS
        )
        changed = body != text
        assert ("scripts/user.py" in found[inventory.EVERY]) == changed
        assert causes.get(path) == ("changed" if changed else None)


MESSAGE = "raise OSError('see ~/raw/README.md')"


@pytest.mark.parametrize(
    ("body", "texts", "every"),
    [
        (MESSAGE, ["raw/README.md"], False),
        (MESSAGE, [], True),
        (MESSAGE, ["raw/NOTES.md"], True),
        ("return open('docs/README.md').read()", [], True),
        ("return open('docs/README.md').read()", ["docs/README.md"], True),
        ("return open(f'docs/{path}').read()", [], True),
        ("return open(f'docs/{path}').read()", ["docs/*"], True),
        ("return open('docs/plain.md').read()", [], False),
    ],
)
def test_a_reviewed_module_passes_on_all_but_the_texts_its_review_names(
    monkeypatch, body, texts, every
):
    """``README.md`` has no origin and ``plain.md`` holds nothing. A review
    can't take away a file that the module opens."""
    text = f"def load(path):\n    {body}"
    planted = {LOADER: text, "scripts/user.py": "TEXT = 'README.md'"}
    planted["scripts/caller.py"] = "from populace_dynamics.data import epuf"
    files, told = ["docs/README.md", "docs/plain.md"], ["docs/README.md"]
    monkeypatch.setattr(inventory, "REVIEWED", {"epuf": digest(text)})
    given = {"epuf": texts}
    monkeypatch.setattr(inventory, "NOT_OPENED", given, raising=False)
    found, causes = inventory.readers(
        BASE | planted, [*ARTIFACTS, *files], told
    )
    assert causes == {"docs/README.md": "no producer"}
    assert "scripts/user.py" in found[inventory.EVERY]
    assert (LOADER in found[inventory.EVERY]) == every
    assert ("scripts/caller.py" in found[inventory.EVERY]) == every


def test_a_text_that_a_review_names_counts_again_in_a_changed_module(
    monkeypatch,
):
    text = f"def load():\n    {MESSAGE}"
    monkeypatch.setattr(inventory, "REVIEWED", {"epuf": digest("")})
    given = {"epuf": ["README.md"]}
    monkeypatch.setattr(inventory, "NOT_OPENED", given, raising=False)
    files = [*ARTIFACTS, "docs/README.md"]
    found, causes = inventory.readers(BASE | {LOADER: text}, files, files[-1:])
    assert causes[LOADER] == "changed"
    row = found[inventory.EVERY][LOADER]
    assert row["names_artifact"] == "docs/README.md"


def test_no_text_that_a_review_names_is_a_path_the_module_opens():
    """And each one is a text of the module, whose bytes were reviewed."""
    paths = inventory.tracked(ROOT)
    named = inventory.matcher([p for p in paths if not p.endswith(".py")])
    assert inventory.NOT_OPENED.keys() <= REVIEWS.keys()
    for module, given in inventory.NOT_OPENED.items():
        path = f"{PACKAGE}/data/{module}.py"
        text = (ROOT / path).read_text()
        assert digest(text) == REVIEWS[module]
        scan = inventory.Scan(path, text)
        spelled = set().union(*map(named, scan.strings - scan.reads))
        opened = set().union(*map(named, scan.reads))
        for reference in given:
            assert named(reference) & spelled, (module, reference)
            assert not named(reference) & opened, (module, reference)


def test_every_exemption_rests_on_a_review(monkeypatch):
    paths = inventory.tracked(ROOT)
    monkeypatch.setattr(inventory, "REVIEWED", REVIEWS, raising=False)
    assert inventory.table_problems(paths) == []
    exempt = {*inventory.NOT_A_REGISTRY_SOURCE}
    assert exempt <= REVIEWS.keys()
    fewer = {m: h for m, h in REVIEWS.items() if m != "life_table"}
    monkeypatch.setattr(inventory, "REVIEWED", fewer, raising=False)
    assert "life_table" in inventory.table_problems(paths)[0]


def test_a_relative_import_is_followed(tmp_path):
    near, far = f"{PACKAGE}/engine/near.py", f"{PACKAGE}/engine/far.py"
    others = {
        f"{PACKAGE}/engine/__init__.py": "",
        f"{PACKAGE}/engine/epuf.py": "",
        near: "from ..data import epuf",
        far: "from . import epuf",
    }
    found = listed(tmp_path, BASE | others)
    assert "loads" in found[near]
    assert far not in found


def test_a_test_runs_what_the_conftest_above_it_imports():
    planted = {
        "tests/conftest.py": "pytest_plugins = ['plug']",
        "tests/deep/test_it.py": "def test_it(frame): ...",
        "scripts/plug.py": "from populace_dynamics.data import epuf",
        "scripts/twin.py": "def test_it(frame): ...",
    }
    found, _ = inventory.readers(BASE | planted, ARTIFACTS)
    row = found[SOURCE]["tests/deep/test_it.py"]
    assert row == {"imports_reader": "tests/conftest.py"}
    assert "scripts/twin.py" not in found[SOURCE]


@pytest.mark.parametrize(
    ("folder", "above"),
    [
        ("", True),
        ("tests/", True),
        ("tests/deep/", True),
        ("tests/other/", False),
        ("scripts/", False),
    ],
)
def test_a_conftest_counts_for_the_folders_under_it(folder, above):
    planted = {
        f"{folder}conftest.py": "from populace_dynamics.data import epuf",
        "tests/deep/test_it.py": "def test_it(frame): ...",
    }
    found, _ = inventory.readers(BASE | planted, ARTIFACTS)
    assert ("tests/deep/test_it.py" in found[SOURCE]) == above


@pytest.mark.parametrize(
    ("path", "text", "found"),
    [
        ("engine/show.py", "import rows", True),
        ("engine/show.py", "from rows import load", True),
        ("engine/show.py", "import deep.rows", True),
        ("engine/show.py", "from populace_dynamics import rows", False),
        ("engine/show.py", "from .. import rows", False),
        ("engine/deep/show.py", "import rows as r", True),
        ("engine/far/show.py", "import rows", False),
        ("show.py", "import rows", False),
    ],
)
def test_a_script_in_the_package_finds_what_lies_beside_it(path, text, found):
    """An import of the package's own module leads there and nowhere else."""
    reads = "from populace_dynamics.data import epuf"
    planted = {
        f"{PACKAGE}/rows.py": "",
        f"{PACKAGE}/engine/rows.py": reads,
        f"{PACKAGE}/engine/deep/rows.py": reads,
        f"{PACKAGE}/{path}": text,
    }
    listed_now, _ = inventory.readers(BASE | planted, ARTIFACTS)
    assert (f"{PACKAGE}/{path}" in listed_now[SOURCE]) == found


@pytest.mark.parametrize(
    "text",
    [
        "def parse(path):\n    return path.read_text()",
        "def walk(root):\n    return [p.read_text() for p in root.rglob('*')]",
        "import sys\nprint(open(sys.argv[1]).read())",
        "import subprocess\n"
        "def show(path):\n    subprocess.run(['git', 'show', f'HEAD:{path}'])",
        "import subprocess\n"
        "def unpack(commit):\n    subprocess.run(['git', 'archive', commit])",
    ],
)
def test_an_unknown_target_counts_for_every_source(tmp_path, text):
    """Whatever else the file spells, a source or an artifact included."""
    named = (
        f"{text}\nNAMES = ['psid', 'runs/plain_v1.json', 'scripts/twin.py']"
    )
    planted = {
        "scripts/reader.py": named,
        "scripts/user.py": "import reader",
        "scripts/twin.py": "NAMES = ['psid', 'runs/plain_v1.json']",
    }
    found = listed(tmp_path, BASE | planted)
    assert "unresolved" in found["scripts/reader.py"]
    assert found["scripts/user.py"] == {"imports_reader": "scripts/reader.py"}
    assert "scripts/twin.py" not in found


@pytest.mark.parametrize(
    "use",
    [
        "print(TEXT)",
        "Path('docs/page.md').write_text(TEXT)",
        "Path(f'{NAME}.md').write_text(TEXT)",
        "write_page(NAME, 'docs/page.md')",
        "open('docs/page.md', 'w').write(NAME)",
    ],
)
def test_an_artifact_with_no_producer_belongs_to_every_source(use):
    """A file that reads it isn't its producer, whatever else it writes."""
    text = (
        "from pathlib import Path\nNAME = 'runs/{}_v1.json'\n"
        f"TEXT = Path(NAME).read_text()\n{use.replace('{NAME}', '{{NAME}}')}"
    )
    planted = {
        "scripts/lost.py": text.format("lost"),
        "scripts/twin.py": text.format("plain"),
    }
    files = [*ARTIFACTS, "runs/lost_v1.json"]
    found, causes = inventory.readers(BASE | planted, files)
    assert causes == {"runs/lost_v1.json": "no producer"}
    assert "scripts/lost.py" in found[inventory.EVERY]
    assert not any("scripts/twin.py" in rows for rows in found.values())


@pytest.mark.parametrize(
    ("source", "name"),
    [
        ("nchs_natality", "Nat2019PublicUS.c20200506.r20200915.txt"),
        ("census_cps_tables", "hh4.xls"),
        ("census_cps_tables", "cpsmar2014.dat"),
        ("census_cps_tables", "mar19pub.dat.gz"),
        ("psid", "J341234.csv"),
        ("census_acs_pums", "usa_00012.csv.gz"),
    ],
)
def test_a_publishers_own_file_name_is_known(source, name):
    texts = BASE | {"scripts/reader.py": f"NAME = 'extracts/{name}'"}
    found, _ = inventory.readers(texts, ARTIFACTS)
    hits = [s for s, rows in found.items() if "scripts/reader.py" in rows]
    assert hits == [source]


def test_a_census_file_of_unknown_origin_counts_for_each_source_it_fits():
    """Nobody has recorded which Census product these figures are from."""
    name = "data/external/census_multigenerational_2020.json"
    texts = BASE | {"scripts/reader.py": f"NAME = '{name}'"}
    found, _ = inventory.readers(texts, ARTIFACTS)
    hits = {s for s, rows in found.items() if "scripts/reader.py" in rows}
    fits = {"census_acs_pums", "census_cps_tables", "census_decennial_counts"}
    assert hits == fits
    given = json.loads((ROOT / inventory.DISPOSITIONS).read_text())
    asked = [
        [q for q in given["owner_questions"][s] if q["id"] == "census-figures"]
        for s in sorted(fits)
    ]
    assert asked[0] and asked[0] == asked[1] == asked[2]
    named = ("ACS", "CPS", "American Community", "decennial")
    assert not any(word in asked[0][0]["question"] for word in named)


def test_a_unit_key_in_a_reader_gives_its_years(tmp_path):
    text = "KEY = 'ssa_epuf:1951-2006:test_partition'"
    found = listed(tmp_path, BASE | {"scripts/keyed.py": text})
    keys = found["scripts/keyed.py"]["unit_keys"]
    assert keys == ["ssa_epuf:1951-2006:test_partition"]


def test_every_loader_module_must_be_in_the_table(monkeypatch):
    paths = inventory.tracked(ROOT)
    monkeypatch.setattr(inventory, "REVIEWED", REVIEWS, raising=False)
    assert inventory.table_problems(paths) == []
    new = f"{PACKAGE}/data/new_loader.py"
    assert "new_loader" in inventory.table_problems([*paths, new])[0]


def test_a_loader_named_for_the_psid_is_listed_under_it_alone():
    """``table_problems`` passes a loader that is under the wrong source."""
    named = {
        (inventory.full_name(name), source)
        for source, (names, _) in inventory.SOURCE_TABLE.items()
        for name in names.split()
        if inventory.full_name(name).rpartition(".")[2].startswith("psid")
    }
    assert {source for _, source in named} == {"psid"}
    crosswalk = "populace_dynamics.data.psid_job_crosswalk"
    ends = "", "_evidence", "_registry"
    assert {(crosswalk + end, "psid") for end in ends} <= named


def test_a_document_outside_the_design_folder_is_listed():
    gates = inventory.gate_names({"gate_9": {"id": "q9_example"}})
    texts = {
        "README.md": "Gate 9 was scored.",
        "notes/plan.txt": "See runs/level_fit_v1.json.",
        "notes/other.txt": "The gate 90 levels, and levels_fit.",
    }
    assert inventory.documents(texts, gates, ARTIFACTS) == {
        "README.md": {"gates": ["gate_9"], "artifacts": []},
        "notes/plan.txt": {"gates": [], "artifacts": [ARTIFACTS[0]]},
    }


@pytest.mark.parametrize(
    ("path", "named"),
    [
        ("docs/level_fit_v1/notes.md", True),
        ("docs/level_fit_v1_notes.md", True),
        ("docs/our-level-fit-v1.md", True),
        ("docs/level_fitting_v1/notes.md", False),
        ("docs/level_fit_v2/notes.md", False),
        ("docs/ledger/notes.md", False),
    ],
)
def test_a_run_named_anywhere_in_a_path_is_listed(path, named):
    """A run whose name is one plain word needs a file of that name."""
    artifacts = [*ARTIFACTS, "runs/ledger.json"]
    found = inventory.documents({path: ""}, set(), artifacts)
    row = {"gates": [], "artifacts": ARTIFACTS[:1]}
    assert found == ({path: row} if named else {})


#: An invented contract, registry and disposition, for a whole build.
GATES_YAML = """
gates:
  gate_8:
    name: later outputs
  gate_9:
    name: "career-record credibility"
    id: q9_example
    history:
      - id: first-lock-1
      - id: second-lock-2
"""
RUN = '{"gate": "gate_9"}'
REGISTERED = {
    "id": "H009",
    "gate": "gate_9",
    "units": {"tables_named": ["Table A"]},
    "unit_keys": ["ssa_supplement:2023:a1", "psid:2015:earnings"],
}
ALIAS = {"identifier": "7700", "gate": "gate_9", "cites": ["notes.md:1"]}


@pytest.fixture
def build(tmp_path, monkeypatch):
    """A function that writes an invented tree and inventories it. Its
    registry has the gate only if the gate's disposition says so."""
    monkeypatch.setattr(inventory, "table_problems", lambda paths: [])
    monkeypatch.setattr(inventory.registry, "SCORED_RUNS", {})

    def built(files=(), aliases=(), **change):
        entry = ENTRY | {"artifacts": {"runs/a.json": digest(RUN)}} | change
        known = [REGISTERED] * (entry["disposition"] == "registered")
        given = {
            "identity_aliases": [*aliases],
            "gates": [entry],
            "owner_questions": {},
        }
        tree = {
            "gates.yaml": GATES_YAML,
            "notes.md": "One line.",
            "runs/a.json": RUN,
            inventory.REGISTRY_MODULE: "",
            inventory.registry.REGISTRY: json.dumps({"entries": known}),
            inventory.DISPOSITIONS: json.dumps(given),
        } | dict(files)
        for path, text in tree.items():
            (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
            (tmp_path / path).write_text(text)
        return inventory.build(tmp_path, sorted(tree))

    return built


def test_a_document_in_any_folder_is_listed(build):
    naming = {
        "runs/NOTES-later.md": "Gate 9 was scored.",
        "runs/NOTES-gate_9.md": "The mapping.",
        "runs/other.json": '{"rows": [{"note": "after\\ngate 9"}]}',
        "data/notes.md": "See runs/a.json.",
        "data/deep/page.html": "<p>Gate <b>9</b> was scored.</p>",
        "docs/gate9_levels.png": "\0",
        "runs/a.json.env.json": "{}",
        "docs/a-notes/a.json.txt": "Nothing to see.",
    }
    twins = {
        "runs/plain.json": '{"rows": [{"note": "gate 90"}, {"9": "gate"}]}',
        "data/levels.md": "Nothing to see.",
        "docs/levels.png": "\0",
    }
    found = build(naming | twins)["documents"]
    assert naming.keys() <= found.keys()
    assert not twins.keys() & found.keys()
    assert found["runs/a.json.env.json"]["artifacts"] == ["runs/a.json"]
    assert found["runs/a.json"]["artifacts"] == []


@pytest.mark.parametrize(
    ("text", "named"),
    [
        ("The career-record credibility rule.", True),
        ("The career-record\ncredibility rule.", True),
        ("| Career  record: | **credibility** |", True),
        ("# the career-record\n#   credibility rule", True),
        ("Gate:  9", True),
        ("Gate&nbsp;9", True),
        ("Gates 8, 9 and 10", True),
        ("Gate nine", True),
        ("Q-9 example", True),
        ("See comment 7700.", True),
        ("Gate Q-9", True),
        ("The q 9 levels", True),
        ("gate 90, gate 19 and aggregate 9", False),
        ("q 90 and faq 9", False),
        ("A credibility rule for a career record", False),
        ("See comment 77001.", False),
    ],
)
def test_a_gate_is_found_by_any_name_in_any_layout(build, text, named):
    found = build({"docs/page.md": text}, [ALIAS])["documents"]
    assert ("gate_9" in found.get("docs/page.md", {"gates": []})["gates"]) == (
        named
    )


@pytest.mark.parametrize(
    ("text", "every"),
    [
        ("Gate 9, first attempt", True),
        ("The file runs/a.json", True),
        ("Nothing to see.", False),
    ],
)
def test_a_file_that_reads_a_telling_document_is_a_reader(build, text, every):
    files = {
        "docs/ledger.md": text,
        "scripts/reader.py": (
            "from pathlib import Path\nprint(Path('docs/ledger.md').read_text())"
        ),
    }
    found = build(files)["readers"][inventory.EVERY]
    assert ("scripts/reader.py" in found) == every


def test_a_file_that_reads_committed_data_is_a_reader(build):
    """Of every source, unless the data's name says which one it is."""
    files = {
        "data/raw/table.txt": "Nothing to see.",
        "data/raw/epuf_table.txt": "Nothing to see.",
        "scripts/reader.py": "TEXT = open('data/raw/table.txt').read()",
        "scripts/named.py": "TEXT = open('data/raw/epuf_table.txt').read()",
    }
    found = build(files)["readers"]
    assert "scripts/reader.py" in found[inventory.EVERY]
    assert "scripts/named.py" in found[SOURCE]
    assert "scripts/named.py" not in found[inventory.EVERY]


def test_an_alias_gives_a_run_its_gate(build):
    run = '{"registration_id": 7700}'
    artifacts = {"runs/a.json": digest(RUN), "runs/b.json": digest(run)}
    made = build({"runs/b.json": run}, [ALIAS], artifacts=artifacts)
    assert made["dispositions"]["gate_9"]["artifacts"] == artifacts


@pytest.mark.parametrize(
    ("aliases", "problem"),
    [
        ([ALIAS | {"identifier": "gate_8"}], "already names a gate"),
        ([ALIAS | {"identifier": "Gate 8"}], "already names a gate"),
        ([ALIAS | {"identifier": "later outputs"}], "already names a gate"),
        ([ALIAS | {"identifier": "q9"}], "already names a gate"),
        ([ALIAS | {"gate": "gate_7"}], "gate_7 is no gate"),
        ([ALIAS | {"gate": "q9_example"}], "q9_example is no gate"),
        ([ALIAS, ALIAS], "given twice"),
        ([ALIAS, ALIAS | {"gate": "gate_8"}], "given twice"),
        ([ALIAS | {"cites": []}], "needs a line"),
    ],
)
def test_an_alias_that_could_hide_a_gate_is_refused(build, aliases, problem):
    """In each case a run of Gate 8 sits among the artifacts of Gate 9."""
    run = '{"gate": "gate_8"}' if aliases[0]["identifier"] == "gate_8" else RUN
    artifacts = {"runs/a.json": digest(RUN), "runs/b.json": digest(run)}
    with pytest.raises(inventory.InventoryError, match=problem):
        build({"runs/b.json": run}, aliases, artifacts=artifacts)


@pytest.mark.parametrize("place", ["nowhere", "unscored", "another hash"])
def test_a_scored_run_of_the_registry_must_have_its_place(
    build, monkeypatch, place
):
    kept = {"artifacts": {}, "unscored": {"runs/a.json": digest(RUN)}}
    change = kept if place == "unscored" else {}
    name = "runs/gone.json" if place == "nowhere" else "runs/a.json"
    sha = "0" * 64 if place == "another hash" else digest(RUN)
    build(**change)
    pinned = {name: ("gate_9", sha)}
    monkeypatch.setattr(inventory.registry, "SCORED_RUNS", pinned)
    with pytest.raises(inventory.InventoryError, match=f"{name}.*registry"):
        build(**change)


OTHER = {"gate_8": {"id": "x8_other"}, "gate_9": {"id": "q9_example"}}


@pytest.mark.parametrize(
    ("block", "aliases"),
    [
        ({"id": "g3"}, []),
        ({"registration_id": "g3"}, []),
        ({}, [{"identifier": "g3", "gate": "gate_3", "cites": ["a.md:1"]}]),
    ],
)
def test_a_declared_short_name_is_found_at_any_depth(block, aliases):
    """A guess such as ``q9`` can be anything there."""
    table = inventory.gate_names(OTHER | {"gate_3": block}, [], aliases)
    runs = {
        "runs/deep.json": b'{"scored": {"g3": {}}}',
        "runs/value.json": b'{"scored": [["g3"]]}',
        "runs/guess.json": b'{"scored": {"q9": {}}}',
        "runs/named.json": b'{"gate": "q9"}',
    }
    found = inventory.scored_runs(runs, table)
    assert {gate: [*paths] for gate, paths in found.items()} == {
        "gate_3": ["runs/deep.json", "runs/value.json"],
        "gate_9": ["runs/named.json"],
    }


@pytest.mark.parametrize(
    "block",
    [
        {"id": "gate_3"},
        {"name": "gate_3"},
        {"name": "Gate 3"},
        {"registration_id": "GATE-3"},
        {"id": "x", "tranches": [{"gate_4": {"id": "gate_3"}}]},
    ],
)
def test_two_gates_that_declare_one_identifier_stop_it(block):
    gates = {"gate_3": {"name": "levels"}, "gate_5": block}
    with pytest.raises(inventory.InventoryError, match="another gate's"):
        inventory.gate_names(gates)
    entry = {"gate": "gate_5", "gate_identifiers": ["gate_3"]}
    with pytest.raises(inventory.InventoryError, match="another gate's"):
        inventory.gate_names({"gate_3": {}}, [entry])


def test_a_name_that_fits_two_gates_places_no_run():
    """Shared words, a shared guess, and one gate's guess that is another's
    identifier. Documents list every gate that a name could mean."""
    gates = {
        "gate_1": {"id": "k1_early", "name": "shared words"},
        "gate_2": {"id": "k1_late", "name": "shared words"},
        "gate_3": {"id": "k3_early"},
        "gate_4": {"id": "k3"},
    }
    table = inventory.gate_names(gates)
    runs = {
        "runs/words.json": b'{"note": "shared words"}',
        "runs/taken.json": b'{"note": ["k3"], "gate": "k3"}',
    }
    found = inventory.scored_runs(runs, table)
    assert {g: [*p] for g, p in found.items()} == {
        "gate_4": ["runs/taken.json"]
    }
    for name in (b"shared words", b"k1", b"K3"):
        wrong = {"runs/wrong.json": b'{"gate": "' + name + b'"}'}
        with pytest.raises(inventory.InventoryError, match="wrong.*own name"):
            inventory.scored_runs(wrong, table)
    texts = {"words.md": "Shared-words.", "k1.md": "K 1", "k3.md": "K-3"}
    told = inventory.documents(texts, table, [])
    assert {path: row["gates"] for path, row in told.items()} == {
        "words.md": ["gate_1", "gate_2"],
        "k1.md": ["gate_1", "gate_2"],
        "k3.md": ["gate_3", "gate_4"],
    }


def test_a_gate_inside_another_has_its_own_names():
    inner = {"gate_2b": {"id": "2b_levels"}, "gate_rule": {"at": "2b"}}
    inner |= {"gate_2d": {"registration_id": 77}, "gate_2e": {"name": "e2"}}
    gates = {"gate_2": {"tranches": [{"later": inner}], "gate_2c": None}}
    names = {gate for _, gate, _ in inventory.gate_names(gates)}
    assert {"gate_2", "gate_2b", "gate_2d", "gate_2e"} <= names
    assert not {"gate_rule", "gate_2c", "later"} & names


TABLE = {
    "unit_key": "ssa_supplement:2023:a1",
    "roles": [
        {
            "revisions": ["first-lock-1"],
            "cells": "Every cell.",
            "role": "gated",
            "cites": ["notes.md:1"],
        },
        {
            "revisions": ["second-lock-2"],
            "cells": "Every cell.",
            "role": "report_only",
            "cites": ["notes.md:1"],
        },
    ],
}
A1 = TABLE["unit_key"]
FIRST, SECOND = TABLE["roles"]
SPLIT = [FIRST, SECOND, SECOND | {"cells": "Some cells."}]


@pytest.mark.parametrize(
    ("tables", "problem"),
    [
        ([TABLE], None),
        ([], "a1', 'Every cell.', 'first-lock-1'\\) is a role"),
        ([TABLE, TABLE], "given twice"),
        ([TABLE, TABLE | {"unit_key": "psid:2015:earnings"}], "psid:2015"),
        ([TABLE | {"roles": [FIRST]}], "second-lock-2'\\) is a role"),
        ([TABLE | {"roles": [FIRST, FIRST, SECOND]}], "given twice"),
        (
            [TABLE | {"roles": [*TABLE["roles"], FIRST | {"role": "gated"}]}],
            "given twice",
        ),
        ([TABLE | {"roles": SPLIT}], "Some cells."),
        ([TABLE | {"roles": []}], "None, None"),
        (
            [TABLE | {"roles": [FIRST, SECOND, SECOND | {"revisions": []}]}],
            "None\\) is a role",
        ),
        ([TABLE | {"roles": [FIRST, SECOND | {"role": "used"}]}], "used"),
        ([TABLE | {"roles": [FIRST, SECOND | {"cells": " "}]}], "cells in"),
        ([TABLE | {"roles": [FIRST, SECOND | {"cites": []}]}], "no line"),
    ],
)
def test_a_registered_table_has_a_role_at_each_revision(
    build, monkeypatch, tables, problem
):
    monkeypatch.setattr(inventory, "TABLE_CELLS", f"{A1} Every cell.\n")
    entry = {
        "disposition": "registered",
        "registry_entry": "H009",
        "partition": "Everyone.",
        "cites": CITES,
        "tables": tables,
    }
    if problem is None:
        assert build(**entry)["dispositions"]["gate_9"]["tables"] == tables
        return
    with pytest.raises(inventory.InventoryError, match=problem):
        build(**entry)


@pytest.mark.parametrize(
    "change",
    [
        {"disposition": "unsettled", "question": "Which?", "tables": []},
        {"disposition": "holds_nothing_out", "reason": "Nothing."},
        {},
    ],
)
def test_a_gate_in_the_registry_must_be_registered(build, change):
    """No other disposition checks the roles of its published tables."""
    path = inventory.registry.REGISTRY
    other = REGISTERED | {"gate": "gate_8"}
    build({path: json.dumps({"entries": [other]})}, **change)
    with pytest.raises(inventory.InventoryError, match="gate_9: the registry"):
        build({path: json.dumps({"entries": [REGISTERED]})}, **change)


def test_a_table_whose_cells_nobody_grouped_stops_it(build):
    entry = {"disposition": "registered", "registry_entry": "H009"}
    entry |= {"partition": "Everyone.", "cites": CITES, "tables": [TABLE]}
    with pytest.raises(inventory.InventoryError, match=f"{A1} has no cells"):
        build(**entry)


def test_each_group_of_cells_needs_its_own_role(committed):
    """The conversion rows and the claim ages of one table are apart."""
    entries = json.loads((ROOT / inventory.registry.REGISTRY).read_text())
    [item] = [e for e in entries["entries"] if e["id"] == "H005"]
    entry = committed["dispositions"][item["gate"]]
    contract = yaml.safe_load((ROOT / "gates.yaml").read_text())["gates"]
    past = {row["id"] for row in contract[item["gate"]]["history"]}
    assert len(past) > 1
    problems = inventory.table_role_problems
    assert [*problems(entry, item, sorted(past))] == []
    for table in entry["tables"]:
        for cells in {row["cells"] for row in table["roles"]}:
            fewer = [row for row in table["roles"] if row["cells"] != cells]
            others = [t for t in entry["tables"] if t is not table]
            change = {"tables": [*others, table | {"roles": fewer}]}
            found = [*problems(entry | change, item, sorted(past))]
            assert len([p for p in found if cells in p]) == len(past)


@pytest.mark.parametrize(
    "change",
    [
        {"units": [{"unit_key": "psid:2015:earnings", "partition": [""]}]},
        {"units": [{"unit_key": "psid:2015:earnings", "partition": " "}]},
        {"units": {"unit_key": "psid:2015:earnings"}},
        {"units": ["psid:2015:earnings"]},
        {"notes": [{"note": {"text": "Something."}}]},
        {"notes": [{"note": "Something.", "cites": "notes.md:1"}]},
        {"notes": [{"note": "Something.", "cites": [["notes.md:1"]]}]},
        {"cites": ["notes.md:1"]},
        {"reason": True},
        {"gate": ["gate_9"]},
    ],
)
def test_a_field_of_another_kind_stops_it_first(build, monkeypatch, change):
    """Before anything else looks at the dispositions."""
    monkeypatch.setattr(inventory, "gate_names", None)
    with pytest.raises(inventory.InventoryError, match="is no text, list or"):
        build(**change)


@pytest.mark.parametrize("ending", ["", "\n"])
def test_a_citation_past_the_last_line_is_refused(build, ending):
    """A line break ends the last line, and starts none."""
    files = {"docs/two.md": f"One.\nTwo.{ending}"}
    for last, fine in ((2, True), (3, False)):
        notes = [{"note": "Something.", "cites": [f"docs/two.md:{last}"]}]
        if fine:
            assert build(files, notes=notes)["dispositions"]
            continue
        with pytest.raises(inventory.InventoryError, match="nothing to cite"):
            build(files, notes=notes)


def test_a_committed_file_missing_from_the_checkout_stops_it(
    tmp_path, monkeypatch
):
    held = ["kept.py", *inventory.OWN]
    for path in held:
        (tmp_path / path).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / path).write_text("")

    def committed(*names):
        text = "".join(f"{name}\0" for name in names).encode()
        result = subprocess.CompletedProcess([], 0, stdout=text)
        monkeypatch.setattr(
            inventory.subprocess, "run", lambda *a, **k: result
        )

    committed("kept.py", inventory.INVENTORY)
    assert inventory.tracked(tmp_path) == sorted(held)
    committed("kept.py", "gone.py")
    with pytest.raises(inventory.InventoryError, match="gone.py"):
        inventory.tracked(tmp_path)
    (tmp_path / inventory.OWN[0]).unlink()
    committed("kept.py")
    with pytest.raises(inventory.InventoryError, match=inventory.OWN[0]):
        inventory.tracked(tmp_path)


def test_check_fails_without_the_inventory(tmp_path, monkeypatch, capsys):
    """``tracked`` leaves out this one file, and ``--check`` needs it. It
    refuses a stale copy too."""
    monkeypatch.setattr(inventory, "ROOT", tmp_path)
    monkeypatch.setattr(inventory, "tracked", lambda root: [])
    monkeypatch.setattr(inventory, "build", lambda root, paths: {"a": "b"})
    (tmp_path / inventory.INVENTORY).parent.mkdir(parents=True)
    assert inventory.main(["--check"]) == 1
    assert "/a: added" in capsys.readouterr().err
    assert inventory.main([]) == 0
    assert inventory.main(["--check"]) == 0
    monkeypatch.setattr(inventory, "build", lambda root, paths: {"a": "c"})
    assert inventory.main(["--check"]) == 1
    assert "/a: changed" in capsys.readouterr().err


@pytest.mark.parametrize(
    ("name", "content"),
    [
        ("a.json", '{"scored": {"gate_9": 1}, "scored": {"gate_8": 1}}'),
        ("a.json", '{"rows": [[{"gate": "gate_9", "gate": "gate_8"}]]}'),
        ("a.jsonl", '{"at": 1}\n{"a": {"gate_9": 1, "gate_9": 2}}\n'),
    ],
)
def test_a_run_file_that_gives_a_key_twice_stops_it(name, content):
    """The later one would hide the earlier one, and a gate with it."""
    known = {(gate, gate, "id") for gate in ("gate_8", "gate_9")}
    contents = {f"runs/{name}": content.encode()}
    with pytest.raises(inventory.InventoryError, match="a key is given twice"):
        inventory.scored_runs(contents, known)
    apart = b'{"at": 1, "in": {"at": 1}}\n{"at": 1}\n'
    assert inventory.scored_runs({"runs/b.jsonl": apart}, known) == {}


@pytest.mark.parametrize(
    ("value", "outcome"),
    [
        ('"gate_9"', "placed"),
        ("77", "placed"),
        ('["gate_9", 77]', "placed"),
        ("[]", "nothing"),
        ("true", "nothing"),
        ("null", "nothing"),
        ("77.0", "nothing"),
        ("{}", "nothing"),
        ('""', "stops"),
        ("78", "stops"),
        ('["gate_9", "gate_7"]', "stops"),
    ],
)
def test_which_values_of_an_identity_field_are_names(value, outcome):
    """As ``artifact_rule`` says, in each of the three identity fields."""
    known = {("gate_9", "gate_9", "id"), ("77", "gate_9", "id")}
    for start in ('{"gate": ', '{"registration_id": ', '{"gate": {"name": '):
        text = start + value + "}" * start.count("{")
        runs = {"runs/a.json": text.encode()}
        if outcome == "stops":
            with pytest.raises(inventory.InventoryError, match="own name"):
                inventory.scored_runs(runs, known)
            continue
        found = inventory.scored_runs(runs, known)
        assert [*found] == ["gate_9"] * (outcome == "placed")


def test_a_gate_in_another_spelling_is_only_on_the_document_list(build):
    """A Python file isn't even there. A key given twice stops nothing
    outside ``runs``."""
    files = {
        "runs/b.json": '{"GATE_9": ""}',
        "runs/c.md": "Gate 9 was scored.",
        "runs/d.py": "# Gate 9 was scored.",
        "docs/e.json": '{"gate_9": "", "gate_9": ""}',
    }
    made = build(files)
    assert [*made["dispositions"]["gate_9"]["artifacts"]] == ["runs/a.json"]
    assert files.keys() - made["documents"].keys() == {"runs/d.py"}


def test_a_run_that_names_a_gate_is_found_whatever_else_it_holds():
    known = {("gate_9", "gate_9", "id"), ("77", "gate_9", "id")}
    contents = {
        "runs/a.json": b'{"gate": "gate_9", "passed": ""}',
        "runs/b.json": b'{"gate": {"name": "gate_9"}}',
        "runs/c.json": b'{"registration_id": "77"}',
        "runs/d.json": b'{"gate": ["gate_9"]}',
        "runs/e.json": b'[{"gate": "gate_9"}]',
        "runs/f.json": b'{"meta": [{"gate": "gate_9"}]}',
        "runs/g.json": b'{"meta": {"scored": {"gate_9": {"pass": true}}}}',
        "runs/h.json": b'{"meta": {"tranche": "gate_9"}}',
        "runs/i.json": b'{"meta": [[{"registration_id": 77}]]}',
        "runs/rows.jsonl": b'{"at": ""}\n{"gate": "gate_9"}\n',
        "runs/no_gate.json": b'{"verdict": "", "gate": true, "count": 78}',
        "runs/only_told.json": b'{"note": "after gate_9 closed"}',
        "runs/no_json.md": b"gate_9 verdict",
    }
    found = inventory.scored_runs(contents, known)["gate_9"]
    named = [f"{letter}.json" for letter in "abcdefghi"] + ["rows.jsonl"]
    assert [*found] == [f"runs/{name}" for name in named]
    unknown = b'{"gate": "gate_8"}', b'{"meta": [{"gate": "gate_8"}]}'
    for wrong in (b'{"gate": "gate_9",', *unknown):
        with pytest.raises(inventory.InventoryError, match="wrong"):
            inventory.scored_runs({"runs/wrong.json": wrong}, known)


CITES = {name: ["notes.md:1"] for name in ("source", "years", "partition")}
SCORED = {"gate_9": {"runs/a.json": "ab"}}
ENTRY = {
    "gate": "gate_9",
    "disposition": "import_proposed",
    "units": [
        {
            "unit_key": "psid:2015:earnings",
            "partition": "Everyone.",
            "cites": CITES,
        }
    ],
    "artifacts": {"runs/a.json": "ab"},
}


def test_an_owner_question_needs_a_known_source():
    assert inventory.source_rows({"psid": ["why"]})["psid"]["owner_questions"]
    with pytest.raises(KeyError, match="psidd"):
        inventory.source_rows({"psidd": []})


def test_a_checked_disposition_is_kept():
    unscored = ENTRY | {"artifacts": {}, "unscored": {"runs/a.json": "ab"}}
    for entry in (ENTRY, unscored):
        kept = inventory.dispositions({"gates": [entry]}, SCORED, [])
        assert kept == {"gate_9": entry}


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        (None, "has no disposition"),
        ({"artifacts": {"runs/a.json": "ab", "runs/b.json": "ab"}}, "b.json"),
        ({"artifacts": {}}, "a.json is missing, left out or changed"),
        ({"artifacts": {"runs/a.json": "cd"}}, "a.json is missing"),
        ({"gate": "gate_8"}, "gate_8: it has no known disposition"),
        ({"disposition": "cleared"}, "no known disposition"),
        ({"units": []}, "needs units"),
        (
            {"disposition": "registered", "registry_entry": "H999"},
            "no such entry",
        ),
    ],
)
def test_a_wrong_disposition_stops_the_generator(change, problem):
    gates = [] if change is None else [ENTRY | change]
    with pytest.raises(inventory.InventoryError, match=problem):
        inventory.dispositions({"gates": gates}, SCORED, [])


@pytest.mark.parametrize(
    ("change", "problem"),
    [
        ({"unit_key": None}, "no valid unit_key"),
        ({"unit_key": "psid"}, "no valid unit_key"),
        ({"unit_key": "invented:2015:earnings"}, "no registered source"),
        ({"unit_key": "psid:undated"}, "no years"),
        ({"partition": None}, "a partition"),
        ({"partition": "  "}, "a partition"),
        ({"cites": None}, "a line for its source, years and partition"),
        ({"cites": CITES | {"source": []}}, "a line for its source"),
        ({"cites": CITES | {"years": []}}, "a line for its source, years"),
        ({"cites": CITES | {"partition": None}}, "a line for its source"),
        ({"cites": CITES | {"years": ["notes.md"]}}, "a line for its source"),
        ({"cites": CITES | {"years": "notes.md:1"}}, "a line for its source"),
        ({"cites": CITES | {"when": ["notes.md:1"]}}, "a line for its source"),
    ],
)
def test_an_incomplete_proposed_import_stops_the_generator(change, problem):
    """``None`` leaves the part out."""
    unit = ENTRY["units"][0] | change
    unit = {part: given for part, given in unit.items() if given is not None}
    entry = ENTRY | {"units": [*ENTRY["units"], unit]}
    with pytest.raises(inventory.InventoryError, match=problem):
        inventory.dispositions({"gates": [entry]}, SCORED, [])


@pytest.mark.parametrize(
    "text",
    [
        "The gap was 0.3.",
        "It held for 4 of the seeds.",
        "About half, or 50%, moved.",
        "Candidate two passed.",
        "The unit is in notes.md:9.",
        "The hash was abc123.",
        7,
    ],
)
def test_a_number_or_a_result_in_the_dispositions_is_refused(text):
    with pytest.raises(inventory.InventoryError):
        inventory.check_text({"reason": [text]}, {"gate_9"}, {"notes.md": 3})


def test_known_ids_years_and_real_citations_are_allowed():
    text = "The gate_9 unit psid:1999-2023:earnings (notes.md:2-3) ends 2023."
    inventory.check_text(text, {"gate_9"}, {"notes.md": 3})


def stale_parts(text: str, fresh: dict) -> list[str]:
    """What to regenerate the inventory for: anything but older lists."""
    copy = json.loads(text)
    lists = {name: copy.get(name) for name in inventory.LISTS}
    wrong = [name for name in lists if not isinstance(lists[name], dict)]
    if wrong or text == inventory.render(fresh | lists):
        return wrong
    return [*inventory.differences(copy, fresh | lists), "or the layout"]


def test_only_the_lists_of_a_committed_copy_may_be_older(committed):
    lists = "readers", "every_source_causes", "documents"
    assert inventory.LISTS == lists
    assert all(name in inventory.COMMIT_RULE for name in lists)
    assert stale_parts(inventory.render(committed), committed) == []
    for name in committed:
        older = inventory.render(committed | {name: {"older": True}})
        found = stale_parts(older, committed)
        assert (found == []) is (name in inventory.LISTS), name
        rest = {key: committed[key] for key in committed if key != name}
        assert stale_parts(inventory.render(rest), committed), name


@pytest.mark.parametrize(
    "change",
    [
        lambda d: d | {"extra": None},
        lambda d: d | {"complete": 1},
        lambda d: d | {"readers/more": {}},
        lambda d: d | {"readers": []},
        lambda d: d | {"documents": None},
        lambda d: dict(reversed(d.items())),
    ],
)
def test_a_copy_that_differs_elsewhere_is_stale(committed, change):
    copy = change(committed)
    assert stale_parts(inventory.render(copy), committed)
    text = inventory.render(committed)
    assert stale_parts(text + "\n", committed)
    assert stale_parts(text.replace("{", '{"complete": true,', 1), committed)


def test_check_refuses_a_copy_whose_lists_are_older(
    committed, tmp_path, monkeypatch, capsys
):
    """The suite lets such a copy pass, so ``--check`` has to refuse it."""
    monkeypatch.setattr(inventory, "ROOT", tmp_path)
    monkeypatch.setattr(inventory, "tracked", lambda root: [])
    monkeypatch.setattr(inventory, "build", lambda root, paths: committed)
    output = tmp_path / inventory.INVENTORY
    output.parent.mkdir(parents=True)
    for name in inventory.LISTS:
        text = inventory.render(committed | {name: {}})
        output.write_text(text, encoding="utf-8")
        assert stale_parts(text, committed) == []
        assert inventory.main(["--check"]) == 1, name
        assert f"/{name}/" in capsys.readouterr().err
    output.write_text(inventory.render(committed), encoding="utf-8")
    assert inventory.main(["--check"]) == 0


@pytest.fixture(scope="module")
def committed() -> dict:
    """The inventory as this tree makes it. The committed copy may have older
    lists, as ``commit_rule`` says, but nothing else in it may differ."""
    text = (ROOT / inventory.INVENTORY).read_text(encoding="utf-8")
    fresh = inventory.build(ROOT, inventory.tracked(ROOT))
    assert stale_parts(text, fresh) == [], "regenerate the inventory"
    return fresh


def test_the_rebuilt_inventory_is_complete(committed):
    assert committed["complete"] is True
    assert set(committed["dispositions"]) >= {
        gate for gate, _ in inventory.registry.SCORED_RUNS.values()
    }
    listed_runs = {
        path
        for entry in committed["dispositions"].values()
        for path in entry["artifacts"]
    }
    assert listed_runs >= set(inventory.registry.SCORED_RUNS)


def test_a_reviewed_module_that_opens_committed_data_is_on_every_list(
    committed,
):
    """Each one's review settles its calls, and not what the files hold."""
    opens = {
        "cbo2026": "data/external/cbo2026/",
        "psid_missing_reason_authority": "data/external/amendment_11_",
        "tr2008": "data/external/",
        "tr2026": "data/external/",
        "u2_source_registry": "data/external/track_u2/",
        "ukhls": "data/external/ukhls_",
    }
    for module, folder in opens.items():
        row = committed["readers"][inventory.EVERY][
            f"{PACKAGE}/data/{module}.py"
        ]
        assert row["names_artifact"].startswith(folder)
        assert "unresolved" not in row
    for module in ("psid", "epuf", "sipp_income_registry"):
        path = f"{PACKAGE}/data/{module}.py"
        assert path not in committed["readers"][inventory.EVERY]


def test_a_gate_in_the_registry_has_its_entry_in_the_dispositions(committed):
    document = json.loads((ROOT / inventory.registry.REGISTRY).read_text())
    entries = {entry["gate"]: entry["id"] for entry in document["entries"]}
    named = {
        gate: entry.get("registry_entry")
        for gate, entry in committed["dispositions"].items()
        if gate in entries or entry["disposition"] == "registered"
    }
    assert "gate_w1" in named
    assert named == {gate: entries[gate] for gate in named}


#: Every file that an input to the gate's scored calculation comes from.
INPUTS = {
    "gate_1": {"family_earnings", "ind2023er:demographics"},
    "gate_2": {
        "mh85_23",
        "cah85_23",
        "ind2023er:demographics",
        "ind2023er:death_censoring",
    },
    "gate_2b": {
        "mx23rel",
        "mh85_23",
        "cah85_23",
        "ind2023er:demographics",
        "ind2023er:sex_and_death",
    },
    "gate_2c": {
        "mh85_23",
        "family_earnings",
        "ind2023er:demographics",
        "ind2023er:death_censoring",
    },
}


def test_a_proposed_import_names_every_file_its_score_reads(committed):
    entries = committed["dispositions"].values()
    proposed = {
        entry["gate"]: {
            unit["unit_key"].split(":", 2)[2] for unit in entry["units"]
        }
        for entry in entries
        if entry["disposition"] == "import_proposed"
    }
    assert proposed == INPUTS
    supply = committed["dispositions"]["gate_2c"]["units"]
    assert all("on both sides" in unit["partition"] for unit in supply)


def test_a_proposed_import_says_who_supplies_each_input(committed):
    """Two uses with their own weights, and two groups with their own part."""
    words = {
        ("gate_2", "demographics"): [
            "each person's latest weight above zero",
            "each wave's own age and own weight",
            "the latest weight has no part in it",
            "scripts/build_mortality_floors.py",
        ],
        ("gate_2", "death_censoring"): [
            "a death year ends a history",
            "the sexes and the death years from the death records",
            "scripts/build_mortality_floors.py",
        ],
        ("gate_2c", "family_earnings"): [
            "they come from different people",
            "the pools of spouse values come from everyone admitted to the "
            "earnings axis",
            "The placebo drift deflators come from every history that "
            "qualifies for the placebo, admitted to the axis or not",
            "src/populace_dynamics/data/couple_earnings.py",
        ],
    }
    for (gate, name), phrases in words.items():
        units = committed["dispositions"][gate]["units"]
        [unit] = [u for u in units if u["unit_key"].endswith(f":{name}")]
        cited = " ".join(sum(unit["cites"].values(), []))
        for phrase in phrases:
            assert phrase in f"{unit['partition']} {cited}"


def test_the_selectors_question_cites_their_output_streams(committed):
    """Its records are what each selector sent to the two streams."""
    asked = committed["sources"]["psid"]["owner_questions"]
    [row] = [q for q in asked if q["id"] == "rho.log"]
    both = Counter()
    for cite in row["cites"]:
        path, start, end = inventory.CITED_RX.fullmatch(cite).groups()
        lines = (ROOT / path).read_text().split("\n")
        passage = " ".join(lines[int(start) - 1 : int(end or start)])
        both[path] += "stdout" in passage and "stderr" in passage
    assert {path for path, n in both.items() if n} == {*row["selectors"]}
    assert both["scripts/select_m6_rhostar_train_only.py"] == 2


#: What each fixed text must say, whatever else changes in it.
FIXED = {
    "nomination_rule": [
        "a reviewer who is blind to the gate's candidate results",
        "follows what each reader passes on",
        "opens each committed Python file that is on neither list, at the "
        "commit that the nomination names,",
        "If one file or document can't be cleared, or one question has no "
        "answer, the unit stays exposed",
        "The registry entry cites the check, and the check cites the commit",
    ],
    "reader_rule": [
        "spells one of the source's patterns in those words of a string that "
        "count",
        "names a committed non-Python file holding either",
        "imports or runs a reader",
        "They skip bytes and any string constant that stands alone",
        "an f-string that stands alone can count even when it has no fields",
        "can be skipped or counted, so a file that spells a source only there "
        "may be missing from its list",
        "Within what limits says, a pattern names each file",
        "clears every module they hand it to",
        "only by a review of its very bytes, any other file by a proof",
        "passes on what it names, but for the files that a text under "
        "names_not_opened could mean and no path it opens could",
        "every path it opens to read, list or add to is Python source",
        "as after a star import, leaves no proof",
    ],
    "commit_rule": [
        "may be older than that commit",
        "refuses a copy only when another part of it is stale",
        "used only from a commit whose copy passes",
        "a nomination check cites such a commit",
        "exception is this inventory itself",
    ],
    "limits": [
        "is a list: the ways of opening, listing, writing and running files",
        "A way that isn't on it is the pull request reviewer's to notice",
        "sys.path changed without a call",
        "copy method",
        "configparser",
        "typed after a command",
        "tmp_path replaced",
        "A name of letters, digits and the marks . * _ and - is looked up as "
        "it stands",
        "three letters, digits or underscores in a row",
        "by a letter, digit or underscore at the end of its name",
        "an ending of such characters",
        "one star after it",
        "Question marks",
        "a committed file's only as the next sentence says",
        "A committed file that isn't Python counts for every source",
        "writes it by its full path, from nothing,",
        "lies in a data folder under a file name that gives its source or is "
        "prose (.md, .qmd or .rst) elsewhere",
        "A writer in the tests folder passes on what it reads only to "
        "committed files whose paths it spells in full",
        "hands its old contents to a separate writer",
    ],
    "artifact_rule": [
        "stands by itself in it, in that exact spelling",
        "in such a file, does a JSON object that gives the same key twice",
        "An empty list, true, null or a number with a decimal point is no "
        "name there",
        "The generator checks this only for runs that the registry pins",
        "mentions a gate and isn't Python is only on the document list, some "
        "floors files",
        "None of this frees a unit: every unit stays exposed unless a "
        "nomination check frees it",
    ],
}


#: The SHA-256 of each fixed text as it was last read against the code. To
#: change a text, read it again and replace its hash.
TEXTS = {
    "default": "0fad4e51055176ac17a4e4e6a69cfba28f30899f142cbe79254b663fd16a2cdd",
    "nomination_rule": "c856b6aabf30d3dea47ec9139d52aaddef349c792740400face55d514053ccbc",
    "reader_rule": "60d1092f0e739a51afb8b2ace9572a83460baf8d9e4034cb1aae03d3caf12c52",
    "commit_rule": "80e9c3b0d42239e0b051725fb0853782a2c546254206670c0247e4ae6f8dd26f",
    "limits": "07f55caec30252ff443b0618c5b1af6d4722500606881fa8aea085701af97cb7",
    "artifact_rule": "7f5f50393a859c7fa73b951e350d0768c2c5218be57b9260ea6cab254be2124e",
}


def test_nothing_drops_out_of_a_fixed_text_unnoticed(committed):
    found = {
        name: inventory.digest(committed[name].encode()) for name in TEXTS
    }
    assert found == TEXTS


def test_the_fixed_text_says_what_the_lists_cannot_show(committed):
    """And that no list frees a unit."""
    for name, phrases in FIXED.items():
        for phrase in phrases:
            assert phrase in committed[name], (name, phrase)
    defaults = [row["default"] for row in committed["sources"].values()]
    assert {*defaults} == {"exposed"}
    assert committed["names_not_opened"] == inventory.NOT_OPENED


def test_a_run_file_that_only_mentions_its_gate_is_on_the_document_list(
    committed,
):
    """The case that ``artifact_rule`` describes, floors files included."""
    placed = {
        gate: {*entry["artifacts"], *entry.get("unscored", {})}
        for gate, entry in committed["dispositions"].items()
    }
    only_told = {
        path
        for path, told in committed["documents"].items()
        for gate in told["gates"]
        if path.startswith("runs/") and path not in placed.get(gate, {path})
    }
    assert any("floors" in path for path in only_told)


def test_an_entry_says_what_no_scored_cell_uses(committed):
    """Published tables shown but never gated, and a file loaded in vain."""
    words = {
        "gate_2": ["Report-only", "fertility", "marriage and divorce"],
        "gate_2b": [
            "Report-only",
            "census_cps_tables:2023:hh-4",
            "census_cps_tables:2023:ad-3",
            "multigenerational",
        ],
        "gate_2c": [
            "psid:1985-2023:cah85_23",
            "no scored cell uses",
            "Report-only",
            "the correlation of spouses' earnings from the CPS, for 1967-2005",
            "the sorting of spouses by education from the Census and the ACS, "
            "for 1960-2005",
        ],
    }
    for gate, phrases in words.items():
        [note] = committed["dispositions"][gate]["notes"]
        assert all(phrase in note["note"] for phrase in phrases)
        assert inventory.are_lines(note["cites"])
    [note] = committed["dispositions"]["gate_2c"]["notes"]
    anchors = "scripts/gate2c_anchor_decomposition.py:"
    assert any(cite.startswith(anchors) for cite in note["cites"])
    units = committed["dispositions"]["gate_2"]["units"]
    [ages] = [u for u in units if u["unit_key"].endswith(":demographics")]
    assert "ages in the mortality fit" in ages["partition"]


def test_the_tolerance_rule_question_is_answered(committed):
    """The earlier years behind gate W1's tolerances need no key."""
    for source in ("ssa_supplement", "ssa_di_asr"):
        asked = committed["sources"][source]["owner_questions"]
        [row] = [q for q in asked if q["id"] == "tolerance-years"]
        assert row["answer"].startswith("No:")
        assert inventory.are_lines(row["cites"])


def test_a_missing_source_or_disposition_is_not_complete(committed):
    gates = list(committed["dispositions"])
    assert inventory.is_complete(committed, gates)
    assert not inventory.is_complete(committed, [*gates, "gate_9"])
    for part in ("sources", "readers"):
        fewer = {k: v for k, v in committed[part].items() if k != SOURCE}
        assert not inventory.is_complete(committed | {part: fewer}, gates)


#: Run in a process of its own: import each module as if it were the first
#: and print what of this package that loaded.
PROBE = """
import importlib, json, sys
for name in sys.argv[1:]:
    for loaded in [m for m in sys.modules if m.startswith("populace_dynamics")]:
        del sys.modules[loaded]
    try:
        importlib.import_module(name)
    except BaseException:
        continue
    found = [m for m in sys.modules if m.startswith("populace_dynamics")]
    print(json.dumps([name, found]))
"""


def test_the_lists_agree_with_what_python_loads(committed):
    files = sorted((ROOT / PACKAGE).rglob("*.py"))
    files = [path for path in files if path.name != "__init__.py"]
    modules = {
        ".".join(path.relative_to(ROOT / "src").with_suffix("").parts): str(
            path.relative_to(ROOT)
        )
        for path in files[:: len(files) // 60 + 1]
    }
    result = subprocess.run(
        [sys.executable, "-c", PROBE, *modules],
        cwd=ROOT,
        env={"PYTHONPATH": str(ROOT / "src"), "PATH": "/usr/bin:/bin"},
        capture_output=True,
        text=True,
        check=True,
    )
    lines = [line for line in result.stdout.splitlines() if line[:2] == '["']
    assert len(lines) > len(modules) // 2
    missed = []
    for name, loaded in map(json.loads, lines):
        for source, entry in committed["sources"].items():
            for loader in entry["loaders"]:
                full = loader if "." in loader else f"{inventory.DATA}{loader}"
                readers = committed["readers"][source]
                if full in loaded and modules[name] not in readers:
                    missed.append((source, loader, name))
    assert missed == []


def test_what_python_loads_is_held_against_the_rebuilt_lists(
    committed, tmp_path, monkeypatch
):
    """The saved copy may have older lists, so they settle nothing."""
    files = sorted((ROOT / PACKAGE).rglob("*.py"))
    files = [path for path in files if path.name != "__init__.py"]
    importer = str(files[0].relative_to(ROOT))
    loader = inventory.full_name(committed["sources"][SOURCE]["loaders"][0])

    def probe(command, **_):
        first, *rest = command[3:]
        lines = [[first, [loader]], *([name, []] for name in rest)]
        return SimpleNamespace(stdout="\n".join(map(json.dumps, lines)))

    lists = committed["readers"].items()
    listed = {source: rows | {importer: {}} for source, rows in lists}
    unlisted = {
        source: {path: row for path, row in rows.items() if path != importer}
        for source, rows in lists
    }
    saved = tmp_path / "saved.json"
    monkeypatch.setattr(inventory, "INVENTORY", str(saved))
    monkeypatch.setattr(subprocess, "run", probe)
    saved.write_text(inventory.render(committed | {"readers": unlisted}))
    test_the_lists_agree_with_what_python_loads(
        committed | {"readers": listed}
    )
    saved.write_text(inventory.render(committed | {"readers": listed}))
    with pytest.raises(AssertionError):
        test_the_lists_agree_with_what_python_loads(
            committed | {"readers": unlisted}
        )
