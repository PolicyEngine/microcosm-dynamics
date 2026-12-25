MODULE = "src/populace_dynamics/award_share_score.py"
TESTS = ["tests/test_award_share_score.py"]
FAULTS = [
    (
        "the default comes back as the last three years of the outcome",
        [
            (
                "    years: Iterable[int],\n) -> ShareScore:",
                "    years: Iterable[int] | None = None,\n) -> ShareScore:",
            ),
            (
                "    years = _checked_years(years)\n"
                "    if forecast.last_year_used",
                "    if years is None:\n"
                "        years = outcome.years()[-3:]\n"
                "    years = _checked_years(years)\n"
                "    if forecast.last_year_used",
            ),
        ],
        {"test_the_years_to_score_have_to_be_named"},
    ),
]
