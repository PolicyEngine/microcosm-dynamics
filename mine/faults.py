MODULE = "src/populace_dynamics/harness/career_change_score.py"
TESTS = ["tests/harness/test_career_change_score.py"]
COPIED = "[year for year in needed if year in sets[side].copied_years]"
COPIED_TEST = {"test_a_copied_start_or_end_year_stops_the_score"}
TIE = "        real[both] = _tied(np.log(pay[both] / levels))\n"
FAULTS = [
    ("only start years are looked up in copied_years",
     [(COPIED, COPIED.replace("in needed", "in starts"))], COPIED_TEST),
    ("the reference's copied_years count for both sets",
     [(COPIED, COPIED.replace("sets[side]", "reference"))], COPIED_TEST),
    ("rounded to 12 decimals again",
     [(TIE, TIE.replace("_tied(", "np.round(").replace("ls))", "ls), 12)"))],
     {"test_equal_real_pay_ties_however_it_was_computed"}),
    ("only start pay ties",
     [(TIE, "        real[both] = np.log(pay[both] / levels)\n"
            "        if years is year:\n"
            "            real[both] = _tied(real[both])\n")],
     {"test_equal_pay_against_the_index_ties_at_the_start_and_at_the_end"}),
    ("a cent on 10 million ties",
     [("_SAME_LOG_PAY = 1e-10", "_SAME_LOG_PAY = 1e-8")],
     {"test_a_cent_on_ten_million_dollars_is_no_tie"}),
    ("an empty source_person_id is a respondent",
     [('source.isna() | source.isin(["", b""])', "source.isna()")],
     {"test_a_missing_respondent_is_refused"}),
    ("only support_clone_index marks copies",
     [('("support_clone_index", "support_channel")',
       '("support_clone_index",)')],
     {"test_copies_of_nobody_known_are_refused"}),
]
