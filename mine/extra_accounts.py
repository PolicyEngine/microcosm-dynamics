

def test_a_numpy_year_and_ownership_flag_reach_the_runner_as_plain_ones():
    """The runner takes no NumPy Boolean for a yes."""
    plain = invented_case()
    for yes, year in ((True, np.int64(2026)), (False, np.str_("2026"))):
        household = replace(
            plain.household, resource_ownership_validated=np.bool_(yes)
        )
        case = replace(plain, household=household, period=year)
        valued = value_case(case, {}).case
        assert type(valued.period) in (int, str)
        assert valued.household.resource_ownership_validated is yes
        if yes:
            assert prepare(valued) == prepare(plain)
        else:
            with pytest.raises(ValueError, match="INPUT_CONTRACT_GAP"):
                prepare(valued)


def test_later_changes_to_lists_in_the_case_do_not_reach_the_valued_case():
    case = invented_case(couple=True)
    ids = [person.person_id for person in case.household.people]
    members, taxed = list(ids), list(ids)
    assumptions = list(case.enabled_assumptions)
    (unit,) = case.household.marital_units
    household = replace(
        case.household,
        marital_units=[replace(unit, members=members)],
        tax_units={"INVENTED_T": taxed},
    )
    given = replace(
        case, household=household, enabled_assumptions=assumptions
    )
    valued = value_case(given, {}).case
    assert prepare(valued) == prepare(case)
    for changed in (members, taxed, assumptions):
        changed.append("INVENTED_LATER")
    assert prepare(valued) == prepare(case)
