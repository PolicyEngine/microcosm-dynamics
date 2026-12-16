"""Limit first imports from the PSID readers and their tests by stack scope.

PSID use follows the project's data-access record.

A cached import bypasses a meta path finder. check_imports also replays
each reader and checks the sources of its local dependencies.
"""

from __future__ import annotations

import ast
import importlib.util
import sys
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType

BARRED_MODULES = frozenset(
    {
        "populace_dynamics.estimates.adjusted_poverty",
        "populace_dynamics.uniform_cut_track_u.rows",
    }
)

_IMPORT_MACHINERY = ("importlib", "_frozen_importlib")
READERS = (
    "populace_dynamics.data.psid_setup_verifier",
    "populace_dynamics.data.psid_work_hours",
    "populace_dynamics.data.psid_work_hours_registry",
    "populace_dynamics.data.psid_worker_status",
    "populace_dynamics.data.psid_worker_status_registry",
)


def _in_tree(name, root):
    return name == root or name.startswith(root + ".")


def _guarded_stack(scopes):
    frame = sys._getframe(2)
    while frame is not None:
        name = frame.f_globals.get("__name__", "")
        if any(_in_tree(name, scope) for scope in scopes):
            return True
        frame = frame.f_back
    return False


def _importer() -> str:
    """The first module on the stack outside the import machinery."""
    frame = sys._getframe(2)
    while frame is not None:
        name = frame.f_globals.get("__name__", "")
        if name != __name__ and not name.startswith(_IMPORT_MACHINERY):
            return name
        frame = frame.f_back
    return "<unknown>"


class _BarredModuleFinder:
    """Raise ImportError for a barred module before any finder looks."""

    def __init__(self, barred, scopes):
        self.scopes = tuple(scopes)
        self.barred = barred
        self.attempts = []

    def find_spec(self, fullname, path=None, target=None):
        if fullname in self.barred and _guarded_stack(self.scopes):
            importer = _importer()
            self.attempts.append((fullname, importer))
            raise ImportError(
                f"import guard: {fullname} is barred (imported from "
                f"{importer})"
            )
        return None


GUARD = _BarredModuleFinder(BARRED_MODULES, (*READERS, "tests.psid_readers"))
sys.meta_path.insert(0, GUARD)


def _restore_children(namespace, saved):
    # An import can create a binding, replace a different value, or
    # remove a cached child even if the cache itself ends up unchanged.
    for key, value in tuple(namespace.items()):
        if isinstance(value, ModuleType) and key not in saved:
            del namespace[key]
    for key, value in saved.items():
        if isinstance(value, ModuleType) or isinstance(
            namespace.get(key), ModuleType
        ):
            namespace[key] = value


@contextmanager
def _preserve_imports(*, replay):
    before = sys.modules.copy()
    packages = [
        (vars(module), vars(module).copy())
        for module in before.values()
        if isinstance(module, ModuleType) and "__path__" in vars(module)
    ]
    try:
        yield before
    finally:
        if replay:
            for name in sys.modules.keys() - before.keys():
                del sys.modules[name]
        sys.modules.update(before)
        for namespace, saved in packages:
            _restore_children(namespace, saved)


class _ReplayImports:
    """Block a new external observer before it can retain replay objects."""

    def __init__(self, root):
        self.root = root
        self.unexpected = set()

    def find_spec(self, fullname, path=None, target=None):
        if not _in_tree(fullname, self.root):
            self.unexpected.add(fullname)
            raise ImportError(f"new external import during replay: {fullname}")
        return None


def _import_names(node, parent):
    if isinstance(node, ast.Import):
        return {alias.name for alias in node.names}
    base = importlib.util.resolve_name(
        "." * node.level + (node.module or ""), parent
    )
    return {base} | {f"{base}.{alias.name}" for alias in node.names}


def _check_package_source(name, tree):
    """Check direct uses and aliases introduced by import statements."""
    aliases = {}
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    aliases[alias.asname] = alias.name
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                target = f"{node.module}.{alias.name}"
                assert target != "sys.modules", f"{name} reads sys.modules"
                aliases[alias.asname or alias.name] = target

    def qualified(node):
        if isinstance(node, ast.Name):
            return aliases.get(node.id, node.id)
        if isinstance(node, ast.Attribute):
            return f"{qualified(node.value)}.{node.attr}"
        return ""

    for node in ast.walk(tree):
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            assert node in tree.body, f"{name} has a nested import"
        elif isinstance(node, ast.Call):
            assert qualified(node.func) not in {
                "importlib.import_module",
                "builtins.__import__",
                "__import__",
            }, f"{name} calls a dynamic importer"
        elif isinstance(node, ast.Attribute):
            assert (
                qualified(node) != "sys.modules"
            ), f"{name} reads sys.modules"


def _check_sources(modules, guard):
    barred = guard.barred
    for name, module in modules.items():
        assert name not in barred, f"barred module {name}"
        tree = ast.parse(Path(module.__file__).read_bytes())
        if any(_in_tree(name, scope) for scope in guard.scopes):
            _check_package_source(name, tree)
        else:
            for node in ast.walk(tree):
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    names = _import_names(node, module.__spec__.parent)
                    forbidden = barred.intersection(names)
                    assert not forbidden, f"{name} imports {forbidden}"


def check_imports(package, guard=GUARD):
    """Check imports in three scopes.

    1. Replay with a clean root tree and the barred names set aside.
       Reject direct and transitive attempts, even if ImportError is caught.
    2. In the five reader modules require module-level imports only.
       Reject calls to importlib.import_module or __import__ and reads
       of sys.modules, including aliases introduced by imports.
    3. In other replayed modules under the same root reject absolute or
       relative imports naming a barred module at any depth.

    Source checks exclude names built at run time, indirect imports
    through an unbarred helper imported locally inside a dependency,
    and code outside the root package.
    """
    root = package.partition(".")[0]
    assert any(finder is guard for finder in sys.meta_path)
    start = len(guard.attempts)
    # Warm normal dependencies first. Never unload a newly initialized
    # external extension just to try importing it again in the replay.
    with _preserve_imports(replay=False):
        importlib.import_module(package)
        assert not guard.attempts[start:], guard.attempts[start:]

        replay = _ReplayImports(root)
        with _preserve_imports(replay=True) as before:
            for name in before:
                if _in_tree(name, root) or name in guard.barred:
                    del sys.modules[name]
            for name in guard.barred:
                parent, _, child = name.rpartition(".")
                if parent in sys.modules:
                    vars(sys.modules[parent]).pop(child, None)
            # Let the guard record a barred attempt before the second
            # finder can refuse a new external dependency.
            sys.meta_path.insert(sys.meta_path.index(guard) + 1, replay)
            try:
                importlib.import_module(package)
                assert not guard.attempts[start:], guard.attempts[start:]
                assert not replay.unexpected, replay.unexpected
                assert guard.barred.isdisjoint(sys.modules)
                modules = {
                    name: module
                    for name, module in sys.modules.items()
                    if _in_tree(name, root)
                }
                external = sys.modules.keys() - before.keys() - modules.keys()
                assert not external, external
            finally:
                sys.meta_path.remove(replay)
        _check_sources(modules, guard)
