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
NOT_STR = "<module name that isn't a str>"
"""Reported in place of a module name that isn't a str."""
_RESERVED = {"__import__", "import_module", "exec", "eval"}
_MACHINERY = {"importlib", "_frozen_importlib", "_frozen_importlib_external"}


class BarredModuleFinder:
    """Refuse a barred lookup while a scope or descendant is on the stack.

    Record (name, first importer outside the import machinery) in attempts
    and raise ImportError naming both. Skip frames whose __name__ isn't a
    str when finding the importer and scope. Leave all other lookups alone.
    Imports satisfied by sys.modules never reach a finder. A finder
    inserted ahead of this one can also handle a lookup first. Use
    barred_attempts as the check of record.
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
            frame = frame.f_back
            if not issubclass(type(name), str):
                continue
            name = str.__str__(name)
            if not importer and name.partition(".")[0] not in _MACHINERY:
                importer = name
            if name in self.scopes or name.startswith(self._prefixes):
                self.attempts.append((fullname, importer))
                raise ImportError(f"{fullname} is barred (from {importer})")
        return None


def install(*scopes):
    """Put a new scoped finder first on sys.meta_path and return it."""
    finder = BarredModuleFinder(scopes)
    sys.meta_path.insert(0, finder)
    return finder


_CHILD = """
_NON_STR = object()

def exact(name):
    # Compare an exact str copy, so a str subclass can't hide a barred
    # name behind its own hash or equality. Any other type is watched.
    if not issubclass(type(name), str):
        return _NON_STR
    return str.__str__(name)

def report(error):
    # sys.stdout now points to stderr. Flush the saved stream explicitly.
    json.dump([sorted(attempts), error], output)
    output.flush()

class Refused(ImportError):
    pass

def refuse(fullname):
    if fullname is _NON_STR:
        fullname = not_str
    importer = None
    try:
        frame = sys._getframe(1).f_back
        while frame:
            name = exact(frame.f_globals.get("__name__", ""))
            frame = frame.f_back
            if name is _NON_STR:
                continue
            if name and name.partition(".")[0] not in machinery:
                importer = name
                break
    except BaseException:
        # A failed frame lookup must not hide a refusal.
        pass
    attempts.setdefault(fullname, importer)
    raise Refused(f"{fullname} is barred (from {importer})", name=fullname)

class Finder:
    def find_spec(self, fullname, path=None, target=None):
        if exact(fullname) in watched:
            refuse(exact(fullname))

def audit(event, args):
    if event == "import" and exact(args[0]) in watched:
        refuse(exact(args[0]))
    if event != "open" or isinstance(args[0], int):
        return
    path = os.path.abspath(os.fsdecode(args[0])).split(os.sep)
    stem, dot, ending = path.pop().partition(".")
    if not dot or not ending:
        return
    if path and path[-1] == "__pycache__":
        path.pop()
    if stem != "__init__":
        path.append(stem)
    for fullname, suffix in parts.items():
        if path[-len(suffix):] == suffix:
            refuse(fullname)

def find_spec(name, *args, **kwargs):
    if exact(name) in watched:
        refuse(exact(name))
    return lookup(name, *args, **kwargs)

def init_spec(self, *args, **kwargs):
    name = args[0] if args else kwargs.get("name")
    if exact(name) in watched:
        refuse(exact(name))
    return init(self, *args, **kwargs)

try:
    import importlib.machinery, importlib.util, json, os, sys, types

    search_path, modules, barred, machinery, not_str = json.load(sys.stdin)
    parts = {name: name.split(".") for name in barred}
    watched = {*parts, _NON_STR}
    attempts = {}

    # importlib.util keeps its own reference to the bootstrap lookup.
    bootstrap = getattr(importlib, "_bootstrap", None)
    lookup = getattr(bootstrap, "_find_spec", None)
    spec_class = getattr(bootstrap, "ModuleSpec", None)
    if (
        type(lookup) is not types.FunctionType
        or getattr(importlib.util, "_find_spec", None) is not lookup
        or spec_class is None
        or getattr(importlib.machinery, "ModuleSpec", None) is not spec_class
    ):
        raise RuntimeError

    init = spec_class.__init__
    bootstrap._find_spec = find_spec
    importlib.util._find_spec = find_spec
    spec_class.__init__ = init_spec
    sys.meta_path.insert(0, Finder())
    sys.addaudithook(audit)
except BaseException:
    # Even json or sys might be unavailable.
    print('''[[], "guard couldn't be installed"]''', flush=True)
    raise SystemExit(0)

output, sys.stdout = sys.stdout, sys.stderr
sys.path[:] = search_path
error = None
for module in modules:
    try:
        importlib.import_module(module)
    except Refused:
        pass
    except BaseException as exc:
        error = f"{module}: {type(exc).__name__}"
        break
for key in list(sys.modules):
    name = exact(key)
    if name in watched:
        attempts.setdefault(not_str if name is _NON_STR else name, None)
if (
    getattr(bootstrap, "_find_spec", None) is not find_spec
    or getattr(importlib.util, "_find_spec", None) is not find_spec
    or getattr(bootstrap, "ModuleSpec", None) is not spec_class
    or getattr(importlib.machinery, "ModuleSpec", None) is not spec_class
    or spec_class.__init__ is not init_spec
):
    error = "guard was removed"
report(error)
"""


def barred_attempts(modules, barred=BARRED_MODULES):
    """Return sorted barred names requested while importing modules.

    A fresh interpreter uses our search path. It refuses barred names at
    importlib lookup before any finder and at ModuleSpec construction.
    Its audit hook also refuses opens of a barred file under any name.
    A matching path suffix under any root counts, including package
    initializers and bytecode. The child counts barred names left in
    sys.modules at the end. Each check compares an exact str copy of the
    name, so a str subclass can't hide a barred name behind its own hash
    or equality. A module name that isn't a str is refused or counted,
    and reported as NOT_STR. The string stored in NOT_STR is an ordinary
    module name. A refusal is recorded even if importer attribution fails.

    Code can run under a barred name without an importlib lookup or a
    ModuleSpec built for that name. Examples include a hand-built module
    executing another file's source, runpy.run_path(other_file, run_name=key)
    and a spec-like object passed to module_from_spec and exec_module.
    A hand-written sys.modules entry removed before the end also escapes
    the final check. These examples leave the barred file unopened and
    the list is open. Code that edits the child's own functions, records
    or builtins can defeat any of these checks.

    The hooks use CPython internals. If required internals are missing
    before or after the child's own imports, the child fails closed before
    importing any requested module. Installation failures raise RuntimeError
    in the caller. The child checks the hooks again at the end, so a
    replacement escapes that check only if restored before then.
    Return recorded attempts even after import failure or hook removal.
    With no attempts, either raises RuntimeError. Import failures name
    the module and exception class. Caller modules, package attributes,
    path and finders stay untouched.
    """
    result = subprocess.check_output(
        [sys.executable, "-I", "-B", "-c", _CHILD],
        input=json.dumps(
            [sys.path, list(modules), list(barred), list(_MACHINERY), NOT_STR]
        ).encode(),
        stderr=subprocess.PIPE,
    )
    attempts, error = json.loads(result)
    if error and not attempts:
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
        # BytesIO.readline splits only on LF. Match the compiler's lines.
        source = source.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
        for token in tokenize.tokenize(BytesIO(source).readline):
            if token.type != tokenize.NAME:
                continue
            name = unicodedata.normalize("NFKC", token.string)
            if name in _RESERVED:
                faults.append(f"{module}:{token.start[0]}: {name}")
    return faults


def package_sources(package):
    """Map .py files on disk, raising ValueError for a dotted-name clash."""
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
            name = ".".join((package, *parts))
            if name in sources and sources[name] != path:
                raise ValueError(f"{name}: {sources[name]} and {path}")
            sources[name] = path
    return sources
