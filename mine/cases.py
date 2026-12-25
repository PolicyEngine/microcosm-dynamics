FILE = "src/populace_dynamics/aligned_run.py"
TESTS = ["tests/test_aligned_run.py"]
_KNOWN = "known = {(t.margin, t.year) for t in bundle.targets if t.total is not None}"
_COUNTED = [
    "test_without_a_target_the_changed_label_is_counted",
    "test_a_target_of_another_year_leaves_the_change_counted",
    "test_a_target_of_another_margin_leaves_the_change_counted",
    "test_an_unavailable_target_leaves_the_change_counted",
]
CASES = [
    (
        "the module as it was",
        "mine/old_module.py",
        [
            *_COUNTED,
            "test_labels_that_stay_leave_an_empty_table",
            "test_every_birth_by_parity_is_one_counted_change[0]",
            "test_targets_are_frozen_unless_the_sources_are_invented[False-ConventionStatus.INVENTED]",
            "test_targets_are_frozen_unless_the_sources_are_invented[False-ConventionStatus.PROPOSED]",
        ],
    ),
    (
        "known holds years without their margin",
        [
            (_KNOWN, "known = {t.year for t in bundle.targets if t.total is not None}"),
            ("if (margin, year) in known:", "if year in known:"),
        ],
        ["test_a_target_of_another_margin_leaves_the_change_counted"],
    ),
    (
        "an unavailable target refuses the change",
        [(_KNOWN, "known = {(t.margin, t.year) for t in bundle.targets}")],
        ["test_an_unavailable_target_leaves_the_change_counted"],
    ),
    (
        "a chosen event that the run lacks passes",
        [
            (
                "            if finished is None:\n",
                "            if finished is None:\n                continue\n"
                "            if finished is None:\n",
            )
        ],
        ["test_a_chosen_event_that_the_run_lacks_is_refused_in_every_year"],
    ),
    (
        "a changed label in a targeted year is counted too",
        [("if (margin, year) in known:", "if False:")],
        ["test_a_birth_rule_by_parity_changes_the_label"],
    ),
    (
        "frozen targets are asked for after the runs",
        [
            (
                "    if bundle.targets and not first.invented_sources:\n"
                "        bundle.require_frozen()\n",
                "",
            ),
            (
                "    read = _readout(aligned, entrants, rules)\n",
                "    if bundle.targets and not first.invented_sources:\n"
                "        bundle.require_frozen()\n"
                "    read = _readout(aligned, entrants, rules)\n",
            ),
        ],
        ["test_targets_are_frozen_unless_the_sources_are_invented"],
    ),
]
