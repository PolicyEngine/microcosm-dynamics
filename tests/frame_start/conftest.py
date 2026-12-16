"""An import guard for the frame-start tests.

Two modules may never load while these tests run:
``populace_dynamics.estimates.adjusted_poverty`` and
``populace_dynamics.uniform_cut_track_u.rows``. A ``sys.meta_path`` finder,
installed when pytest imports this file, raises ``ImportError`` for either
name before any other finder can look for it on disk. Its message names the
module that asked for the import.

It refuses in two cases:

- always, once ``pytest_configure`` sees that every path pytest was given
  lies inside ``tests/frame_start``, as in this package's own runs;
- in any other run, such as a full-suite collection in CI, when frame-start
  code (this folder or ``populace_dynamics.frame_start``) is on the stack
  of the import. Other modules' tests may import the two modules there, and
  the guard leaves them alone.
"""

from __future__ import annotations

import importlib
import sys
from pathlib import Path
from unittest.mock import patch

import pytest

BARRED_MODULES = frozenset(
    {
        "populace_dynamics.estimates.adjusted_poverty",
        "populace_dynamics.uniform_cut_track_u.rows",
    }
)

_HERE = Path(__file__).resolve().parent
_THIS_FILE = Path(__file__).resolve()
_FRAME_START_PACKAGE = "populace_dynamics.frame_start"
_IMPORT_MACHINERY = ("importlib", "_frozen_importlib")


def _module_of(frame) -> str:
    return str(frame.f_globals.get("__name__", "<unknown>"))


def _file_of(frame) -> Path | None:
    filename = frame.f_code.co_filename
    if filename.startswith("<"):
        return None
    return Path(filename).resolve()


def _outer_frames():
    """The stack of the current import, without this file's own frames."""
    frame = sys._getframe(1)
    while frame is not None:
        if _file_of(frame) != _THIS_FILE:
            yield frame
        frame = frame.f_back


def _in_frame_start(frame) -> bool:
    name = _module_of(frame)
    if name == _FRAME_START_PACKAGE or name.startswith(
        _FRAME_START_PACKAGE + "."
    ):
        return True
    path = _file_of(frame)
    return path is not None and path.is_relative_to(_HERE)


def _importer() -> str:
    """The first module on the stack outside the import machinery."""
    for frame in _outer_frames():
        if _module_of(frame).split(".")[0] not in _IMPORT_MACHINERY:
            return _module_of(frame)
    return "<unknown>"


class BarredModuleFinder:
    """A meta path finder that refuses the two barred modules."""

    def __init__(self, barred=BARRED_MODULES) -> None:
        self.strict = False
        self.barred = barred
        self.attempted = None

    def find_spec(self, fullname, path=None, target=None):
        if fullname not in self.barred:
            return None
        if self.strict or any(_in_frame_start(f) for f in _outer_frames()):
            self.attempted = fullname
            raise ImportError(
                f"{fullname} may not load in the frame-start tests "
                f"(imported from {_importer()})",
                name=fullname,
            )
        return None


GUARD = BarredModuleFinder()
sys.meta_path.insert(0, GUARD)


def _inside_this_folder(arg: str, invocation_dir: Path) -> bool:
    path = Path(arg.split("::", 1)[0])
    if not path.is_absolute():
        path = invocation_dir / path
    return path.resolve().is_relative_to(_HERE)


def pytest_configure(config):
    """Refuse the two modules in every case when only this folder runs."""
    args = list(config.args)
    invocation_dir = Path(config.invocation_params.dir)
    GUARD.strict = bool(args) and all(
        _inside_this_folder(arg, invocation_dir) for arg in args
    )


@pytest.fixture
def barred_module_guard():
    """The installed finder, for the test that checks it."""
    return GUARD


class _ReplayFinder(BarredModuleFinder):
    """Stop new external imports before they can attach a child or observer."""

    def __init__(self, root, barred):
        super().__init__(barred)
        self.strict = True
        self.root = root

    def local(self, name):
        return name == self.root or name.startswith(self.root + ".")

    def find_spec(self, fullname, path=None, target=None):
        super().find_spec(fullname, path, target)
        if not self.local(fullname):
            self.attempted = fullname
            raise ImportError(f"new external import during replay: {fullname}")
        return None


def check_imports(package, *extra, barred=BARRED_MODULES):
    """Replay normally imported modules with a fresh local package tree.

    Callers load dependencies first, against the original classes. Never
    evict external modules, which may include single-load extensions.
    Reject new external imports, even if the importer catches ImportError.
    """
    finder = _ReplayFinder(package.partition(".")[0], barred)
    original = {
        name: module
        for name, module in sys.modules.copy().items()
        if finder.local(name)
    }
    try:
        for name in original:
            del sys.modules[name]
        with patch.object(sys, "meta_path", [finder, *sys.meta_path]):
            for name in (package, *extra):
                importlib.import_module(name)
        if finder.attempted:
            raise ImportError(f"caught import of {finder.attempted}")
    finally:
        for name in tuple(sys.modules):
            if finder.local(name):
                del sys.modules[name]
        sys.modules.update(original)
