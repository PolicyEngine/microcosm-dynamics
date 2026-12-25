FILE = "src/populace_dynamics/open_population/alignment.py"
TESTS = ["tests/open_population/test_alignment_controls.py"]
_CHECK = """        if named != list(controls.components()):
"""
_SOURCE = "return cls(targets, controls.source if frozen else categories.source)"
CASES = [
    (
        "the earlier rule, one stratum for each component",
        [
            (_CHECK, "        if not named:\n"),
            (
                "            for category, names in groups.items():\n",
                "            for category, names in (\n"
                "                (n, (n,)) for n in controls.components()\n"
                "            ):\n",
            ),
            (_SOURCE, "return cls(targets, controls.source)"),
        ],
        [
            "test_two_components_of_one_category_are_one_target",
            "test_every_component_stands_in_one_category",
            "test_a_proposed_grouping_keeps_frozen_controls_from_production",
            "test_the_bundle_equals_the_exit_law_s_own_targets",
        ],
    ),
    (
        "the bundle always takes the controls' source",
        [(_SOURCE, "return cls(targets, controls.source)")],
        ["test_a_proposed_grouping_keeps_frozen_controls_from_production"],
    ),
    (
        "a component left out or named twice passes",
        [(_CHECK, "        if not named:\n")],
        ["test_every_component_stands_in_one_category"],
    ),
]
