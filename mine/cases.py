FILE = "src/populace_dynamics/baselines/labelled_run.py"
TESTS = [
    "tests/baselines/test_labelled_run.py",
    "-k",
    "death or chance or record or rule or labels",
]
_OWN = "        own = baseline.population_mortality(range(year, year + 1))\n"
_ASKED = "            own.probabilities_for_year(frame, year),\n"
QX = [
    (_OWN, "        own = baseline.qx(year)\n"),
    (_ASKED, "            np.concatenate([own[sex] for sex in SEXES]),\n"),
]
CASES = [
    (
        "the module as it was",
        "mine/old_module.py",
        [
            f"test_the_record_names_its_rules_under_every_baseline[{name}]"
            for name in (
                "tr2008_intermediate",
                "tr2026_intermediate",
                "cbo2026_long_term",
            )
        ],
    ),
    (
        "deaths are compared with the chances at an exact age",
        QX,
        ["test_deaths_are_compared_with_the_baselines_own_model"],
    ),
    (
        "the year after is compared",
        [
            (_OWN, _OWN.replace("(year, year + 1)", "(year + 1, year + 2)")),
            (_ASKED, _ASKED.replace("year)", "year + 1)")),
        ],
        [
            "test_deaths_come_from_the_baseline_named",
            "test_deaths_are_compared_with_the_baselines_own_model",
        ],
    ),
    (
        "another claiming rule goes to the projection and the record",
        [('_CLAIMING = "old_whole_ages"', '_CLAIMING = "by_month"')],
        [
            "test_the_record_names_its_rules_under_every_baseline",
            "test_the_run_passes_its_claiming_rule",
        ],
    ),
]
