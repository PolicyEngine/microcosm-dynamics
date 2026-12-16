"""Check first lookups, fresh imports and sources for barred imports."""

import ast
import json
import subprocess
import sys
import tokenize
import unicodedata
from importlib.machinery import PathFinder
from importlib.util import resolve_name
from io import BytesIO
from pathlib import Path

BARRED_MODULES = frozenset(
    {
        "populace_dynamics.estimates.adjusted_poverty",
        "populace_dynamics.uniform_cut_track_u.rows",
    }
)
"""Fully qualified module names refused by default."""
_RESERVED = {"__import__", "import_module", "exec", "eval"}
_MACHINERY = {"importlib", "_frozen_importlib", "_frozen_importlib_external"}


class BarredModuleFinder:
    """Refuse a barred lookup while a scope or descendant is on the stack.

    Record (name, first importer outside the import machinery) in attempts
    and raise ImportError naming both. Leave all other lookups alone.
    Imports satisfied by sys.modules never reach a finder.
    """

    def __init__(self, scopes, barred=BARRED_MODULES):
        self.scopes = tuple(scopes)
        self._prefixes = tuple(scope + "." for scope in self.scopes)
        self.barred = frozenset(barred)
        self.attempts = []

    def find_spec(self, fullname, path=None, target=None):
        if fullname not in self.barred:
            return None
        importer = None
        frame = sys._getframe(1)
        while frame:
            name = frame.f_globals.get("__name__", "")
            if not importer and name.partition(".")[0] not in _MACHINERY:
                importer = name
            if name in self.scopes or name.startswith(self._prefixes):
                self.attempts.append((fullname, importer))
                raise ImportError(f"{fullname} is barred (from {importer})")
            frame = frame.f_back
        return None


def install(*scopes):
    """Put a new scoped finder first on sys.meta_path and return it."""
    finder = BarredModuleFinder(scopes)
    sys.meta_path.insert(0, finder)
    return finder


_CHILD = """
import importlib, json, sys

sys.path[:], modules, barred = json.load(sys.stdin)
output, sys.stdout = sys.stdout, sys.stderr
attempts = set()

class Refused(ImportError):
    pass

class Finder:
    def find_spec(self, fullname, path=None, target=None):
        if fullname in barred:
            attempts.add(fullname)
            raise Refused(fullname, name=fullname)

sys.meta_path.insert(0, Finder())
error = None
for module in modules:
    try:
        importlib.import_module(module)
    except Refused:
        pass
    except BaseException as exc:
        error = f"{module}: {type(exc).__name__}"
        break
json.dump([sorted(attempts), error], output)
"""


def barred_attempts(modules, barred=BARRED_MODULES):
    """Return sorted barred names requested while importing modules.

    A fresh interpreter uses our search path. Its first finder refuses
    barred lookups before any file can run, even if the caller cached the
    module or a dependency catches ImportError. Other failures raise
    RuntimeError with the requested module and exception class.
    Caller modules, package attributes, path and finders stay untouched.
    Only import-time lookups count. This excludes modules already cached
    at child startup and later calls into the imported modules.
    """
    result = subprocess.check_output(
        [sys.executable, "-I", "-B", "-c", _CHILD],
        input=json.dumps([sys.path, list(modules), list(barred)]).encode(),
        stderr=subprocess.PIPE,
    )
    attempts, error = json.loads(result)
    if error:
        raise RuntimeError(error)
    return attempts


def source_faults(sources, allowed):
    """List module, line and offending import or identifier, without source.

    Imports at any depth must be listed in allowed or sources. For a
    from-import the resolved base or its member suffices. Resolve relative
    names from the containing package (the module itself for __init__.py).
    Listing importlib permits importing it. The identifiers __import__,
    import_module, exec and eval are forbidden even as attributes, imported
    names, function names or parameters, in any spelling that Python's
    NFKC normalization reads as one of them.
    String lookups and code outside these files are beyond this check.
    Before Python 3.12 tokenize keeps an f-string whole, so names inside
    one go unchecked there.
    """
    permitted = set(allowed) | set(sources)
    faults = []
    for module, file in sources.items():
        file = Path(file)
        package = module
        if file.name != "__init__.py":
            package = module.rpartition(".")[0]
        source = file.read_bytes()
        for node in ast.walk(ast.parse(source)):
            if not isinstance(node, (ast.Import, ast.ImportFrom)):
                continue
            prefix = ""
            if isinstance(node, ast.ImportFrom):
                base = "." * node.level + (node.module or "")
                try:
                    base = resolve_name(base, package)
                except ImportError:
                    pass  # An import above the root keeps its leading dots.
                if base in permitted:
                    continue
                prefix = base if base.endswith(".") else base + "."
            for alias in node.names:
                name = prefix + alias.name
                if name not in permitted:
                    faults.append(f"{module}:{alias.lineno}: import {name}")
        for token in tokenize.tokenize(BytesIO(source).readline):
            if token.type != tokenize.NAME:
                continue
            name = unicodedata.normalize("NFKC", token.string)
            if name in _RESERVED:
                faults.append(f"{module}:{token.start[0]}: {name}")
    return faults


def package_sources(package):
    """Map every .py under a dotted package on disk, ignoring sys.modules."""
    folders = None
    for part in package.split("."):
        spec = PathFinder.find_spec(part, folders)
        if not spec or spec.submodule_search_locations is None:
            raise ModuleNotFoundError(package)
        folders = spec.submodule_search_locations

    sources = {}
    for folder in folders:
        for path in sorted(Path(folder).rglob("*.py")):
            parts = path.relative_to(folder).with_suffix("").parts
            if parts[-1] == "__init__":
                parts = parts[:-1]
            sources[".".join((package, *parts))] = path
    return sources
