"""B0.2's exposure inventory is current, generous and free of results.

Each planted case below is one way a file can come to read a source, with
a near twin that must stay off the list. The trees are invented and hold
no data. The last test checks the import graph against Python itself and
shares no code with the generator.
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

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
    "for label, name in NAMES.items():\n    {}(RUNS / name)\n"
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
        "from pathlib import Path\nFILES = Path('runs').glob('plain_*.json')",
        {},
    ),
    "artifact read in a loop over names": (
        LOOP.format("level_fit", "open"),
        "names_artifact",
        LOOP.format("plain", "print"),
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
        "import sys\nwith open(sys.argv[1], 'a') as f:\n    f.write('')",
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
    """``epuf`` loads a source, and ``life_table`` is said to load none."""
    path = f"{PACKAGE}/data/{module}.py"
    text = "def load(path):\n    return open(path)"
    reviews = {module: digest(text)}
    monkeypatch.setattr(inventory, "REVIEWED", reviews, raising=False)
    user = {"scripts/user.py": f"import populace_dynamics.data.{module}"}
    for body in (text, "import pandas as pd\npd.read_csv('extracts/a.csv')"):
        found, causes = inventory.readers(
            BASE | user | {path: body}, ARTIFACTS
        )
        changed = body != text
        assert ("scripts/user.py" in found[inventory.EVERY]) == changed
        assert causes.get(path) == ("changed" if changed else None)


def test_a_reviewed_module_may_name_a_document_in_a_message(monkeypatch):
    text = "def load():\n    raise OSError('see ~/raw/README.md')"
    planted = {LOADER: text, "scripts/reader.py": "TEXT = 'README.md'"}
    told = ["docs/README.md"]
    monkeypatch.setattr(inventory, "REVIEWED", {"epuf": digest(text)})
    found, _ = inventory.readers(BASE | planted, [*ARTIFACTS, *told], told)
    assert LOADER not in found[inventory.EVERY]
    assert "scripts/reader.py" in found[inventory.EVERY]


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
    """A function that writes an invented tree and inventories it."""
    monkeypatch.setattr(inventory, "table_problems", lambda paths: [])
    monkeypatch.setattr(inventory.registry, "SCORED_RUNS", {})

    def built(files=(), aliases=(), **change):
        entry = ENTRY | {"artifacts": {"runs/a.json": digest(RUN)}} | change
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
            inventory.registry.REGISTRY: json.dumps({"entries": [REGISTERED]}),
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
    }
    twins = {
        "runs/plain.json": '{"rows": [{"note": "gate 90"}, {"9": "gate"}]}',
        "data/plain.md": "Nothing to see.",
        "docs/levels.png": "\0",
    }
    found = build(naming | twins)["documents"]
    assert naming.keys() <= found.keys()
    assert not twins.keys() & found.keys()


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
        ("gate 90, gate 19 and aggregate 9", False),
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
FIRST, SECOND = TABLE["roles"]


@pytest.mark.parametrize(
    ("tables", "problem"),
    [
        ([TABLE], None),
        ([], "ssa_supplement:2023:a1 is missing"),
        ([TABLE, TABLE], "given twice"),
        ([TABLE, TABLE | {"unit_key": "psid:2015:earnings"}], "psid:2015"),
        ([TABLE | {"roles": [FIRST]}], "a role at every revision"),
        (
            [TABLE | {"roles": [FIRST, SECOND, SECOND | {"revisions": []}]}],
            "names no revision",
        ),
        ([TABLE | {"roles": [FIRST, SECOND | {"role": "used"}]}], "used"),
        ([TABLE | {"roles": [FIRST, SECOND | {"cells": " "}]}], "its cells"),
        ([TABLE | {"roles": [FIRST, SECOND | {"cites": []}]}], "a line"),
    ],
)
def test_a_registered_table_has_a_role_at_each_revision(
    build, tables, problem
):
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


def test_a_run_that_names_a_gate_is_found_whatever_else_it_holds():
    known = {"gate_9": "gate_9", "77": "gate_9"}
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


@pytest.fixture(scope="module")
def committed() -> dict:
    text = (ROOT / inventory.INVENTORY).read_text(encoding="utf-8")
    fresh = inventory.build(ROOT, inventory.tracked(ROOT))
    assert text == inventory.render(fresh), "regenerate the inventory"
    return fresh


def test_the_committed_inventory_is_current_and_complete(committed):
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


def test_the_fixed_text_says_what_the_lists_cannot_show(committed):
    """The rules that the second ruling asks the inventory to state."""
    words = {
        "reader_rule": "clears every module they hand it to",
        "nomination_rule": "follows what each reader passes on",
        "commit_rule": "the copy in a commit describes that commit",
        "limits": "is the pull request reviewer's to notice",
        "artifact_rule": "only on the document list, some floors files",
    }
    for name, phrase in words.items():
        assert phrase in committed[name]
    assert "cites the commit" in committed["commit_rule"]
    assert "every unit stays exposed unless" in committed["artifact_rule"]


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
        "gate_2c": ["psid:1985-2023:cah85_23", "no scored cell uses"],
    }
    for gate, phrases in words.items():
        [note] = committed["dispositions"][gate]["notes"]
        assert all(phrase in note["note"] for phrase in phrases)
        assert inventory.are_lines(note["cites"])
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


def test_the_lists_agree_with_what_python_loads():
    document = json.loads((ROOT / inventory.INVENTORY).read_text())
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
        for source, entry in document["sources"].items():
            for loader in entry["loaders"]:
                full = loader if "." in loader else f"{inventory.DATA}{loader}"
                readers = document["readers"][source]
                if full in loaded and modules[name] not in readers:
                    missed.append((source, loader, name))
    assert missed == []
