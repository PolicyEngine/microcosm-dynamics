"""One more test for the bite check's tests: every byte of a saved file, cut, changed or lost."""
import pytest
from test_run_gate_h1_bite import *  # noqa
from test_run_gate_h1_bite import in_memory, pages, world, stop_before, scored, LONG_P, bite  # noqa


@pytest.mark.parametrize("stop", [f"cell {LONG_P[-1]}:", "check:"])
@pytest.mark.parametrize("name", ["START", "CELLS", "VERDICT"])
@pytest.mark.parametrize("fault", ["cut", "bit", "lost"])
def test_every_byte(world, in_memory, name, stop, fault):
    world.set_long("P", 0.0)
    failed = stop_before(world, stop)
    path = failed.folder / getattr(bite, f"{name}_FILE")
    whole, passed = path.read_bytes(), []
    for at in range(len(whole)):
        if fault == "cut":
            content = whole[:at]
        elif fault == "bit":
            content = whole[:at] + bytes([whole[at] ^ 1]) + whole[at + 1 :]
        else:
            content = whole[:at] + whole[at + 1 :]
        in_memory[path] = content
        try:
            still = "P" in bite.read_folder(failed.folder).failed
        except bite.Refusal:
            still = True
        if not still:
            passed.append(at)
            assert fault == "cut" and name == "CELLS" and stop != "check:"
            assert whole.startswith(content.removesuffix(b"\n") + b"\n")
    print("EVERY", name, stop, fault, len(whole), "passed:", len(passed))
