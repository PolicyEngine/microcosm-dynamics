"""Put each fault into the module, run the named test, take it out again."""

import subprocess
import sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/open_population/gate_scoring.py")
TESTS = "tests/open_population/test_gate_scoring.py"
NAMED = {
    "bounds for one cell only": (
        "_critical(int(gated.sum()), ",
        "_critical(1, ",
        "test_bounds_count_every_gated_cell",
    ),
    "reference variance forgotten": (
        "+ design_variance + reference_variance\n",
        "+ design_variance\n",
        "test_reference_noise_widens_the_bounds",
    ),
    "no limit on simulation error": (
        "simulation_error >= tolerance / SIMULATION_DIVISOR",
        "simulation_error < 0",
        "test_too_few_draws_give_no_verdict",
    ),
    "design repeats set against the mean": (
        "_design_variances(run, ",
        "_design_variances(distance, ",
        "test_design_repeats_belong_to_the_run",
    ),
    "missing allowance read as 0": (
        "given.get((cell, component), math.nan)",
        "given.get((cell, component), 0.0)",
        "test_a_missing_allowance_stops_the_plan",
    ),
}
EXTRA = {
    "divisor n": ("ddof=1", "ddof=0"),
    "one gated outside is not enough": (
        "(outcome == _OUTSIDE).any(",
        "(outcome == _OUTSIDE).all(",
    ),
    "one gated inside is enough": (
        "(outcome == _INSIDE).all(",
        "(outcome == _INSIDE).any(",
    ),
    "a limit on one side": (
        "(lower >= tolerance) | (upper <= -tolerance)",
        "lower >= tolerance",
    ),
    "ceiling ignored": (
        "tolerances[line.cell] > rules[line.measure].ceiling",
        "tolerances[line.cell] > 99 * rules[line.measure].ceiling",
    ),
    "the wrong divisor in the rates": (
        "one_draw / (seed_repeats + 1)",
        "one_draw / 1",
    ),
    "design variance known in the rates": (
        "design * _estimate_ratios(rng, plan.degrees, shape)",
        "design * np.ones(shape)",
    ),
    "seed variance known in the rates": (
        "simulation * _estimate_ratios(rng, seed_repeats, shape)",
        "simulation * np.ones(shape)",
    ),
    "reference noise left out of the errors": (
        "np.sqrt(reference + design + simulation)",
        "np.sqrt(design + simulation)",
    ),
    "a still design in any cell": (
        'for source in ("seed", "design"):\n        if (drawn[source] == '
        'drawn["run"])[gated].all():',
        'for source in ("seed", "design"):\n        if (drawn[source] == '
        'drawn["run"])[gated].all(axis=1).any():',
    ),
    "all cells count for still repeats": (
        'drawn["run"])[gated].all()',
        'drawn["run"]).all()',
    ),
    "a noise of the wrong scale": (
        "np.where(log, noise / reference**2, noise)",
        "np.where(log, noise / reference, noise)",
    ),
    "a proposed plan scored": (
        "if plan.status is ConventionStatus.PROPOSED:",
        "if False:",
    ),
    "a tie below the limit": (
        "simulation_error >= tolerance",
        "simulation_error > tolerance",
    ),
    "copies not handed out": (
        "return self._table.copy()",
        "return self._table",
    ),
}


def failed(*pick):
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"]
        + ["--tb=no", *pick],
        capture_output=True,
        text=True,
    )
    lines = done.stdout.splitlines()
    names = [x.split("::")[1].split(" ")[0] for x in lines if "FAILED" in x]
    return done.returncode, names, lines[-1] if lines else "no output"


text = MODULE.read_text()
bad = 0
for what, (old, new, test) in NAMED.items():
    assert text.count(old) == 1, (what, text.count(old))
    code, names, last = failed(TESTS, "-k", test)
    assert code == 0, (what, last)
    MODULE.write_text(text.replace(old, new))
    try:
        code, names, last = failed(TESTS, "-k", test)
    finally:
        MODULE.write_text(text)
    caught = code == 1 and names and all(n.startswith(test) for n in names)
    bad += not caught
    print("CAUGHT" if caught else "MISSED", what, "|", test, "|", last)
for what, (old, new) in EXTRA.items():
    assert text.count(old) == 1, (what, text.count(old))
    MODULE.write_text(text.replace(old, new))
    try:
        code, names, last = failed(TESTS, "-x")
    finally:
        MODULE.write_text(text)
    bad += code != 1
    short = sorted({name.split("[")[0] for name in names})
    print("extra", "caught" if code == 1 else "MISSED", what, "|", short[:3])
print("faults not caught:", bad)
sys.exit(bool(bad))
