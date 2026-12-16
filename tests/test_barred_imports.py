"""Exercise the import checks using only temporary, invented packages."""

import sys
from importlib import import_module

import pytest

from tests.barred_imports import (
    BarredModuleFinder,
    barred_attempts,
    package_sources,
    source_faults,
)

BARRED = {"toy_hidden"}


@pytest.fixture
def tree(tmp_path, monkeypatch):
    """Write a temporary package and return its stand-in's marker path."""
    monkeypatch.setattr(sys, "path", [str(tmp_path), *sys.path])
    monkeypatch.setattr(sys, "meta_path", sys.meta_path.copy())
    monkeypatch.setattr(sys, "modules", sys.modules.copy())
    marker = tmp_path / "ran"
    hidden = f"from pathlib import Path\nPath({str(marker)!r}).touch()"

    def write(files):
        for name, source in {"toy_hidden.py": hidden, **files}.items():
            path = tmp_path / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(source, encoding="utf-8")
        return marker

    return write


@pytest.mark.parametrize(
    "source,cached",
    [
        pytest.param("import toy_hidden", False, id="direct"),
        pytest.param("from . import helper", False, id="helper"),
        pytest.param(
            "try: import toy_hidden\nexcept ImportError: pass",
            False,
            id="caught",
        ),
        pytest.param("import toy_hidden", True, id="cached"),
    ],
)
def test_barred_attempts(tree, source, cached):
    marker = tree(
        {
            "toy_pkg/__init__.py": source,
            "toy_pkg/helper.py": "import toy_hidden",
        }
    )
    if cached:
        import_module("toy_hidden")
        marker.unlink()  # Only a second execution could recreate it.
    assert barred_attempts(["toy_pkg"], BARRED) == ["toy_hidden"]
    assert not marker.exists()


_PLUGINS = """
import sys
from importlib.machinery import PathFinder

class Plugins:
    @staticmethod
    def find_spec(fullname, path=None, target=None):
        if fullname.startswith("toy_vault."):
            return PathFinder.find_spec(fullname, path, target)

sys.meta_path.insert(0, Plugins())
"""

_DYNAMIC = 'import importlib\nimportlib.import_module("toy_vault.blocked")'
_RUNPY = 'import runpy\nrunpy.run_module("toy_vault.blocked")'
_ALIAS = """
from importlib.util import module_from_spec, spec_from_file_location
spec = spec_from_file_location("toy_alias", "toy_vault/blocked.py")
spec.loader.exec_module(module_from_spec(spec))
"""


@pytest.mark.parametrize(
    "source,entry",
    [
        pytest.param("import toy_vault.blocked", ".", id="direct"),
        pytest.param(_DYNAMIC, ".", id="dynamic"),
        pytest.param(_RUNPY, ".", id="runpy"),
        pytest.param(_ALIAS, ".", id="alias"),
        pytest.param(_DYNAMIC, "", id="empty"),
        pytest.param(_DYNAMIC, "plugins", id="relative"),
    ],
)
def test_finder_ahead(tree, tmp_path, source, entry):
    prefix = "plugins/" if entry == "plugins" else ""
    marker = tree(
        {
            "toy_client.py": (
                "import os, sys\n"
                f"os.chdir({str(tmp_path)!r})\nsys.path[0] = {entry!r}\n"
                "import toy_dependency\n"
            ),
            prefix + "toy_dependency.py": _PLUGINS + source,
            prefix + "toy_vault/__init__.py": "",
            prefix
            + "toy_vault/blocked.py": (
                f"open({str(tmp_path / 'ran')!r}, 'w').close()"
            ),
        }
    )
    assert barred_attempts(["toy_client"], {"toy_vault.blocked"}) == [
        "toy_vault.blocked"
    ]
    assert not marker.exists()


@pytest.mark.parametrize(
    "suffix",
    [
        "blocked.py",
        "blocked.extension.so",
        "blocked/__init__.py",
        "__pycache__/blocked.cpython-314.pyc",
        "blocked/__pycache__/__init__.cpython-314.pyc",
    ],
)
def test_open_barred_path(tree, tmp_path, suffix):
    path = "other/toy_vault/" + suffix
    marker = tree(
        {
            path: "never read",
            "toy_client.py": (
                f"open({bytes(tmp_path / path)!r}, 'rb').close()\n"
                f"open({str(tmp_path / 'ran')!r}, 'w').close()"
            ),
        }
    )
    assert barred_attempts(["toy_client"], {"toy_vault.blocked"}) == [
        "toy_vault.blocked"
    ]
    assert not marker.exists()


def test_import_event_precedes_finders(tree, tmp_path):
    marker = tree(
        {
            "toy_client.py": (
                "import sys\n"
                "class Plugins:\n"
                "    def find_spec(self, fullname, path=None, target=None):\n"
                "        if fullname == 'toy_hidden':\n"
                f"            open({str(tmp_path / 'ran')!r}, 'w').close()\n"
                "sys.meta_path.insert(0, Plugins())\n"
                "import toy_hidden"
            ),
        }
    )
    assert barred_attempts(["toy_client"], BARRED) == ["toy_hidden"]
    assert not marker.exists()


def test_redirected_name(tree):
    marker = tree(
        {
            "toy_client.py": """
import importlib.util, sys
class Redirect:
    def find_spec(self, fullname, path=None, target=None):
        if fullname == "toy_hidden":
            return importlib.util.spec_from_file_location(
                fullname, sys.path[0] + "/toy_replacement.py"
            )
sys.meta_path.insert(0, Redirect())
importlib.import_module("toy_hidden")
""",
            "toy_replacement.py": "value = 42",
        }
    )
    assert barred_attempts(["toy_client"], BARRED) == ["toy_hidden"]
    assert not marker.exists()


@pytest.mark.parametrize(
    "source",
    [
        pytest.param(
            "try: import toy_hidden\nexcept ImportError: raise ValueError",
            id="wrapped",
        ),
        pytest.param(
            "import runpy\nrunpy.run_module('toy_hidden')", id="runpy"
        ),
    ],
)
def test_wrapped_refusal(tree, source):
    marker = tree({"toy_client.py": source})
    assert barred_attempts(["toy_client"], BARRED) == ["toy_hidden"]
    assert not marker.exists()


@pytest.mark.parametrize(
    "ending", [b"\r", b"\n", b"\r\n"], ids=["cr", "lf", "crlf"]
)
@pytest.mark.parametrize(
    "source,expected",
    [
        (b"# header\nexec(x)\n", ["toy_client:2: exec"]),
        (b's="# eval"\n# exec\npass\n', []),
        ('"a"\n# extra\nval=ｅｖａｌ\n'.encode(), ["toy_client:3: eval"]),
    ],
    ids=["exec", "comments", "fullwidth"],
)
def test_source_newlines(tree, tmp_path, ending, source, expected):
    tree({})
    path = tmp_path / "toy_client.py"
    path.write_bytes(source.replace(b"\n", ending))
    assert source_faults({"toy_client": path}, set()) == expected


def test_colliding_sources(tree, tmp_path):
    module = "toy_pkg/unit.py"
    package = "toy_pkg/unit/__init__.py"
    tree(
        {
            "toy_pkg/__init__.py": "",
            module: "value = 1",
            package: "def later():\n    import never_allowed",
        }
    )
    with pytest.raises(ValueError) as caught:
        package_sources("toy_pkg")
    for path in (module, package):
        assert str(tmp_path / path) in str(caught.value)


def test_attempts_sorted_once(tree):
    marker = tree(
        {
            "toy_a.py": "import toy_hidden",
            "toy_b.py": "import toy_forbidden",
            "toy_forbidden.py": "raise AssertionError",
        }
    )
    assert barred_attempts(
        ["toy_a", "toy_b", "toy_a"], BARRED | {"toy_forbidden"}
    ) == ["toy_forbidden", "toy_hidden"]
    assert not marker.exists()


@pytest.mark.parametrize("error", ["ImportError", "ModuleNotFoundError"])
def test_optional_dependency(tree, error):
    marker = tree(
        {
            "toy_pkg/__init__.py": "from . import helper",
            "toy_pkg/helper.py": (
                f"try: import toy_absent_optional\nexcept {error}: pass"
            ),
        }
    )
    assert barred_attempts(["toy_pkg"], BARRED) == []
    assert not marker.exists()


def test_namespace_dependency(tree):
    marker = tree(
        {
            "toy_root/client/__init__.py": "from toy_root.shared import item",
            "toy_root/shared/item.py": "",
        }
    )
    assert barred_attempts(["toy_root.client"], BARRED) == []
    assert not marker.exists()


def test_import_error_details(tree):
    marker = tree({"toy_broken.py": "raise ValueError"})
    with pytest.raises(RuntimeError, match="toy_broken.*ValueError"):
        barred_attempts(["toy_broken"], BARRED)
    assert not marker.exists()


def test_caller_unchanged(tree):
    marker = tree(
        {
            "toy_outside/__init__.py": "alias = object()",
            "toy_pkg/__init__.py": "from . import helper",
            "toy_pkg/helper.py": (
                "import sys, toy_outside\n"
                "toy_outside.alias = sys.modules[__name__]\n"
                "sys.modules['toy_outside.alias'] = toy_outside.alias\n"
                "print('imported helper')\n"
                "import toy_hidden"
            ),
        }
    )
    outside = import_module("toy_outside")
    attrs = vars(outside).copy()
    modules = sys.modules.copy()
    path, finders = sys.path.copy(), sys.meta_path.copy()
    assert barred_attempts(["toy_pkg"], BARRED) == ["toy_hidden"]
    assert sys.modules.keys() == modules.keys()
    assert all(sys.modules[k] is v for k, v in modules.items())
    assert vars(outside) == attrs
    assert sys.path == path
    assert sys.meta_path == finders
    assert not marker.exists()


@pytest.mark.parametrize(
    "source,fault",
    [
        pytest.param(
            "load = importlib.import_module", "import_module", id="attribute"
        ),
        ("load = __import__", "__import__"),
        ("from importlib import *", "import importlib.*"),
        ("from sys import *", "import sys.*"),
        ("def f(load=importlib.import_module): pass", "import_module"),
        ("import sys\ncache = sys.modules\nimport math as sys", "import sys"),
        ("def __import__(): pass", "__import__"),
        ("def f(exec): pass", "exec"),
        ("import math as eval", "eval"),
        pytest.param("ｅｘｅｃ('1')", "exec", id="fullwidth"),
        pytest.param("\U0001d452val('1')", "eval", id="italic"),
    ],
)
def test_source_faults(tree, source, fault):
    tree({"toy_pkg/__init__.py": source})
    faults = source_faults(package_sources("toy_pkg"), {"math"})
    assert faults == [f"toy_pkg:1: {fault}"]


def test_reexport(tree):
    tree(
        {
            "toy_pkg/__init__.py": "from .helper import load",
            "toy_pkg/helper.py": "from importlib import import_module as load",
        }
    )
    assert source_faults(package_sources("toy_pkg"), {"importlib"}) == [
        "toy_pkg.helper:1: import_module"
    ]


def test_late_relative_import(tree):
    tree(
        {
            "toy_root/__init__.py": "",
            "toy_root/readers/__init__.py": "raise AssertionError",
            "toy_root/readers/late.py": "def f():\n    from .. import secret",
        }
    )
    sources = package_sources("toy_root.readers")
    assert source_faults(sources, set()) == [
        "toy_root.readers.late:2: import toy_root.secret"
    ]
    assert source_faults(sources, {"toy_root.secret"}) == []


def test_allowed_sources(tree):
    tree(
        {
            "toy_pkg/__init__.py": "from .sys import modules",
            "toy_pkg/sys.py": "modules = {}",
            "toy_pkg/sub/reader.py": (
                "def f(sys): return sys.modules\n"
                "def g(): import math\n"
                "from ..sys import modules\n"
                "from importlib import util\n"
                "text = 'exec eval'  # __import__"
            ),
        }
    )
    sources = package_sources("toy_pkg")
    assert set(sources) == {"toy_pkg", "toy_pkg.sys", "toy_pkg.sub.reader"}
    assert source_faults(sources, {"math", "importlib"}) == []


def test_dotted_imports(tree):
    tree({"toy_pkg/__init__.py": "import toy_lib.part as part"})
    sources = package_sources("toy_pkg")
    assert source_faults(sources, {"toy_lib"}) == [
        "toy_pkg:1: import toy_lib.part"
    ]
    assert source_faults(sources, {"toy_lib.part"}) == []


@pytest.mark.parametrize(
    "module,importer",
    [
        ("toy_pkg.reader", "toy_pkg.reader"),
        ("toy_pkg.reader.child", "toy_pkg.reader.child"),
        ("toy_pkg.reader.indirect", "toy_helper"),
    ],
)
def test_finder_refuses(tree, module, importer):
    source = "import toy_hidden"
    marker = tree(
        {
            "toy_pkg/__init__.py": "",
            "toy_pkg/reader/__init__.py": (
                source if module == "toy_pkg.reader" else ""
            ),
            "toy_pkg/reader/child.py": source,
            "toy_pkg/reader/indirect.py": "import toy_helper",
            "toy_helper.py": source,
        }
    )
    finder = BarredModuleFinder(["toy_pkg.reader"], BARRED)
    sys.meta_path.insert(0, finder)
    with pytest.raises(ImportError) as caught:
        import_module(module)
    assert "toy_hidden" in str(caught.value)
    assert importer in str(caught.value)
    assert finder.attempts == [("toy_hidden", importer)]
    assert not marker.exists()


@pytest.mark.parametrize("module", ["toy_pkg.reader_extra", "toy_outside"])
def test_finder_outside_scope(tree, module):
    marker = tree(
        {
            "toy_pkg/__init__.py": "",
            "toy_pkg/reader_extra.py": "import toy_hidden",
            "toy_outside.py": "import toy_hidden",
        }
    )
    finder = BarredModuleFinder(["toy_pkg.reader"], BARRED)
    sys.meta_path.insert(0, finder)
    assert import_module(module).toy_hidden is sys.modules["toy_hidden"]
    assert marker.exists()
    assert finder.attempts == []


def test_finder_cached(tree):
    marker = tree({"toy_reader.py": "import toy_hidden"})
    hidden = import_module("toy_hidden")
    marker.unlink()
    finder = BarredModuleFinder(["toy_reader"], BARRED)
    sys.meta_path.insert(0, finder)
    assert import_module("toy_reader").toy_hidden is hidden
    assert finder.attempts == []
    assert not marker.exists()
