"""Exercise the PSID reader guard with invented import trees.

PSID use follows the project's data-access record.
"""

from __future__ import annotations

import importlib
import sys

import pytest

from . import invented
from .conftest import GUARD, _BarredModuleFinder, check_imports

MODULES = (
    "populace_dynamics.data.psid_setup_verifier",
    "populace_dynamics.data.psid_work_hours",
    "populace_dynamics.data.psid_work_hours_registry",
    "populace_dynamics.data.psid_worker_status",
    "populace_dynamics.data.psid_worker_status_registry",
)
READER = "toy_readers.reader"
HIDDEN = "toy_readers.hidden"


@pytest.mark.parametrize("name", MODULES)
def test_reader_imports(name):
    check_imports(name)


def test_guard_identity_and_scopes():
    assert sum(finder is GUARD for finder in sys.meta_path) == 1
    assert GUARD.barred == {
        "populace_dynamics.estimates.adjusted_poverty",
        "populace_dynamics.uniform_cut_track_u.rows",
    }
    assert GUARD.scopes == (*MODULES, "tests.psid_readers")
    probe = _BarredModuleFinder(GUARD.barred, GUARD.scopes)
    for name in GUARD.barred:
        with invented.rejects(ImportError, match=name):
            probe.find_spec(name)
    assert probe.find_spec("toy_readers.unrelated") is None


@pytest.fixture
def tree(tmp_path, monkeypatch):
    """Create two packages and discard only these invented modules."""
    folder = tmp_path / "toy_readers"
    outside = tmp_path / "toy_outside"
    for package in (folder, outside):
        package.mkdir()
        (package / "__init__.py").write_text("")
    (outside / "child.py").write_text("")
    (folder / "hidden.py").write_text("class Hidden: pass")
    (folder / "reader.py").write_text("class Worker: pass")
    (folder / "helper.py").write_text("from . import hidden")
    monkeypatch.syspath_prepend(str(tmp_path))
    try:
        yield folder
    finally:
        for name in tuple(sys.modules):
            if name.partition(".")[0] in {"toy_readers", "toy_outside"}:
                sys.modules.pop(name)


def _install(monkeypatch, barred=HIDDEN):
    guard = _BarredModuleFinder({barred}, (READER,))
    monkeypatch.setattr(sys, "meta_path", [guard, *sys.meta_path])
    return guard


@pytest.mark.parametrize("cached", [False, True])
@pytest.mark.parametrize("transitive", [False, True])
def test_in_scope(tree, monkeypatch, cached, transitive):
    target = "helper" if transitive else "hidden"
    (tree / "reader.py").write_text(f"from . import {target}")
    if cached:
        importlib.import_module(READER)
    guard = _install(monkeypatch)
    with invented.rejects(ImportError, match=HIDDEN):
        check_imports(READER, guard)
    importer = "toy_readers.helper" if transitive else READER
    assert guard.attempts == [(HIDDEN, importer)]


def test_out_of_scope(tree, monkeypatch):
    (tree / "reader_extra.py").write_text("from . import hidden")
    guard = _install(monkeypatch)
    other = importlib.import_module("toy_readers.reader_extra")
    assert other.hidden.__name__ == HIDDEN
    assert not guard.attempts


def test_scoped_descendant(tree, monkeypatch):
    (tree / "reader").mkdir()
    (tree / "reader" / "__init__.py").write_text("")
    (tree / "reader" / "child.py").write_text("import toy_readers.hidden")
    guard = _install(monkeypatch)
    with invented.rejects(ImportError, match=HIDDEN):
        importlib.import_module(READER + ".child")
    assert guard.attempts == [(HIDDEN, READER + ".child")]


@pytest.mark.parametrize("remove", [False, True])
def test_barred_cache(tree, monkeypatch, remove):
    (tree / "reader.py").write_text("from . import hidden")
    hidden = importlib.import_module(HIDDEN)
    assert importlib.import_module(READER).hidden is hidden
    if remove:
        del sys.modules[HIDDEN]
    with invented.rejects(ImportError, match=HIDDEN):
        check_imports(READER, _install(monkeypatch))


def test_swallowed_import(tree, monkeypatch):
    (tree / "reader.py").write_text("from . import helper")
    (tree / "helper.py").write_text(
        "try:\n    from . import hidden\nexcept ImportError:\n    pass"
    )
    guard = _install(monkeypatch)
    with invented.rejects(AssertionError, match=HIDDEN):
        check_imports(READER, guard)
    assert guard.attempts == [(HIDDEN, "toy_readers.helper")]


@pytest.mark.parametrize(
    "source",
    [
        "def get():\n    from . import hidden",
        "def get():\n    from . import helper",
        "import sys\nif 'toy_readers.hidden' in sys.modules:\n"
        "    from . import hidden",
    ],
)
def test_cached_shapes(tree, monkeypatch, source):
    (tree / "reader.py").write_text(source)
    importlib.import_module(HIDDEN)
    importlib.import_module(READER)
    with invented.rejects(AssertionError, match=READER):
        check_imports(READER, _install(monkeypatch))


@pytest.mark.parametrize(
    "statement",
    [
        "import toy_readers.hidden",
        "import toy_readers.hidden as other",
        "from toy_readers import hidden",
        "from toy_readers.hidden import Hidden",
        "from . import hidden",
        "from .hidden import Hidden",
    ],
)
def test_dependency_imports(tree, monkeypatch, statement):
    (tree / "reader.py").write_text("from . import helper")
    (tree / "helper.py").write_text(f"def get():\n    {statement}")
    with invented.rejects(AssertionError, match=HIDDEN):
        check_imports(READER, _install(monkeypatch))


@pytest.mark.parametrize(
    "source",
    [
        "class C:\n    import math",
        "if False:\n    import math",
        "try:\n    import math\nexcept ImportError:\n    pass",
        "from contextlib import nullcontext\nwith nullcontext():\n"
        "    import math",
        "for i in ():\n    import math",
        "import importlib\ndef get(): return importlib.import_module('math')",
        "from importlib import import_module as load\nload('math')",
        "def get(): return __import__('math')",
        "import builtins as b\nb.__import__('math')",
        "import sys as system\ncache = system.modules",
        "from sys import modules as cache",
    ],
)
def test_static_imports(tree, monkeypatch, source):
    (tree / "reader.py").write_text(source)
    with invented.rejects(AssertionError, match=READER):
        check_imports(READER, _install(monkeypatch))


def test_earlier_attempt_and_unrelated_imports(tree, monkeypatch):
    (tree / "unrelated.py").write_text("from . import hidden")
    (tree / "reader.py").write_text("from . import helper")
    (tree / "helper.py").write_text("def get():\n    import math")
    guard = _install(monkeypatch)
    guard.attempts.append((HIDDEN, READER))
    other = importlib.import_module("toy_readers.unrelated")
    check_imports(READER, guard)
    assert other.hidden.__name__ == HIDDEN
    assert guard.attempts == [(HIDDEN, READER)]


@pytest.mark.parametrize("fail", [False, True])
def test_observer_identity(tree, monkeypatch, fail):
    if fail:
        (tree / "reader.py").write_text(
            "class Worker: pass\nfrom . import hidden"
        )
    (tree.parent / "toy_outside" / "observer.py").write_text(
        "from toy_readers.reader import Worker"
    )
    observer = importlib.import_module("toy_outside.observer")
    worker = observer.Worker
    before = sys.modules.copy()
    guard = _install(monkeypatch)
    if fail:
        with invented.rejects(ImportError, match=HIDDEN):
            check_imports(READER, guard)
    else:
        check_imports(READER, guard)
    assert all(sys.modules[name] is obj for name, obj in before.items())
    assert observer.Worker is worker is sys.modules[READER].Worker
    assert sys.modules["toy_readers"].reader is before[READER]
    assert sys.modules["toy_outside"].observer is observer


@pytest.mark.parametrize("fail", [False, True])
def test_existing_packages_keep_children(tree, monkeypatch, fail):
    inside = importlib.import_module("toy_readers")
    outside = importlib.import_module("toy_outside")
    old = importlib.import_module("toy_outside.child")
    (tree / "reader.py").write_text(
        "import toy_outside\nfrom . import new_child\n"
        "vars(toy_outside).pop('child', None)\n"
        "toy_outside.alias = new_child\n"
        + ("from . import hidden" if fail else "")
    )
    (tree / "new_child.py").write_text("")
    guard = _install(monkeypatch)
    if fail:
        with invented.rejects(ImportError, match=HIDDEN):
            check_imports(READER, guard)
    else:
        check_imports(READER, guard)
    assert "reader" not in vars(inside)
    assert "new_child" not in vars(inside)
    assert "alias" not in vars(outside)
    assert outside.child is old


@pytest.mark.parametrize("fallback", [False, True])
def test_replay_restores_outside_child(tree, monkeypatch, fallback):
    outside = importlib.import_module("toy_outside")
    (tree / "reader.py").write_text("from . import helper")
    # The helper is cached on the normal import. Only replay executes it.
    (tree / "helper.py").write_text(
        "import toy_outside\nimport sys\n"
        "try:\n    import toy_outside.child\n"
        "except ImportError:\n"
        + (
            "    toy_outside.child = sys.modules[__name__]\n"
            "    sys.modules['toy_outside.child'] = toy_outside.child\n"
            if fallback
            else "    raise\n"
        )
    )
    monkeypatch.setitem(sys.modules, "toy_readers.helper", outside)
    importlib.import_module(READER)
    before = sys.modules.copy()
    guard = _install(monkeypatch)
    error = AssertionError if fallback else ImportError
    with invented.rejects(error, match="toy_outside.child"):
        check_imports(READER, guard)
    assert "child" not in vars(outside)
    assert "toy_outside.child" not in sys.modules
    assert sys.modules.keys() == before.keys()
    assert all(sys.modules[name] is obj for name, obj in before.items())


def test_observer_external_barred_cache(tree, monkeypatch):
    (tree / "reader.py").write_text("from toy_outside import child")
    outside = importlib.import_module("toy_outside")
    original = importlib.import_module("toy_outside.child")
    reader = importlib.import_module(READER)
    guard = _install(monkeypatch, "toy_outside.child")
    with invented.rejects(ImportError, match="toy_outside.child"):
        check_imports(READER, guard)
    assert guard.attempts == [("toy_outside.child", READER)]
    assert outside.child is reader.child is original
    assert sys.modules["toy_outside.child"] is original
