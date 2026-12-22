"""For tests and timing only: the scan inside this process, and an invented reading of the free disk.

usage: stand_in.py SCRIPT.py ARGUMENT...    run a script's command line with both in place
"""
import collections
import contextlib
import importlib.util
import io
import pathlib
import runpy
import shutil
import subprocess
import sys

HERE = pathlib.Path(__file__).resolve().parent
SCAN = HERE.parent / "tool" / "scan_values.py"
Usage = collections.namedtuple("Usage", "total used free")

spec = importlib.util.spec_from_file_location("scan_values", SCAN)
scan_values = importlib.util.module_from_spec(spec)
spec.loader.exec_module(scan_values)  # once, for every scan


def plenty(path):
    """In place of shutil.disk_usage."""
    return Usage(9e12, 1e12, 8e12)


def inside(command, *, cwd, pass_fds, capture_output, text, check):
    """In place of subprocess.run in run_scan.py: the same arguments, and the report to the same pipe."""
    assert command[:2] == [sys.executable, SCAN] and capture_output and text and not check
    assert command[-1:] == [f"/dev/fd/{end}" for end in pass_fds]  # a real program gets no other pipe
    out, err = io.StringIO(), io.StringIO()
    with contextlib.chdir(cwd), contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = scan_values.main(command[2:])
        except SystemExit as stop:
            if stop.code != 2:  # the scan's own errors end with 2. Anything else is a signal's.
                raise
            code = 2
    return subprocess.CompletedProcess(command, code, out.getvalue(), err.getvalue())


if __name__ == "__main__":
    shutil.disk_usage, subprocess.run = plenty, inside
    sys.argv[:] = [str(HERE / sys.argv[1]), *sys.argv[2:]]
    runpy.run_path(sys.argv[0], run_name="__main__")
