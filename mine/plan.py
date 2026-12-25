"""Name what check.py runs for the gate scoring module."""

MODULE = "src/populace_dynamics/open_population/gate_scoring.py"
TESTS = ["tests/open_population/test_gate_scoring.py"]
FORMER = "mine/former_module.py"
# The former plan_gate has no cell_rules, so it can't look at them.
SHIM = """

_former_plan_gate = plan_gate


def plan_gate(cells, *, cell_rules, **others):
    return _former_plan_gate(cells, **others)
"""
FAILS_BEFORE = [
    "test_one_proposed_rule_behind_the_cells_stops_the_score",
    "test_the_weakest_source_sets_the_status[cell_rules]",
    "test_a_plan_keeps_the_rules_behind_its_cells",
    "test_repeats_that_only_round_leave_a_cell_without_spread",
    "test_repeats_that_all_round_to_the_run_are_refused",
    "test_a_billionth_of_run_or_reference_is_rounding",
]
RUN = 'source: _unmoved(drawn["run"], drawn[source], reference)'
FAULTS = [
    (
        "cell_rules kept but left out of the status",
        "            *made_by.values(),\n",
        "",
        "test_one_proposed_rule_behind_the_cells_stops_the_score",
    ),
    (
        "the rounding rule for seeds only",
        RUN,
        RUN + ' if source == "seed" else drawn[source] == drawn["run"]',
        "test_repeats_that_only_round_leave_a_cell_without_spread",
    ),
    (
        "the rounding rule for design repeats only",
        RUN,
        RUN + ' if source == "design" else drawn[source] == drawn["run"]',
        "test_repeats_that_all_round_to_the_run_are_refused",
    ),
    (
        "a still cell keeps its tiny variance",
        '        unmoved["design"].all(axis=1),\n        0.0,\n',
        "        np.zeros(len(run), dtype=bool),\n        0.0,\n",
        "test_repeats_that_only_round_leave_a_cell_without_spread",
    ),
    (
        "rounding measured by the run alone",
        "np.maximum(np.abs(run), np.abs(reference)[:, None])",
        "np.abs(run)",
        "test_a_billionth_of_run_or_reference_is_rounding",
    ),
    (
        "rounding measured by the reference alone",
        "np.maximum(np.abs(run), np.abs(reference)[:, None])",
        "np.abs(reference)[:, None]",
        "test_a_billionth_of_run_or_reference_is_rounding",
    ),
    (
        "an infinite run counts as unmoved",
        " & np.isfinite(room)",
        "",
        "test_a_gated_value_is_a_number_its_measure_allows",
    ),
]
