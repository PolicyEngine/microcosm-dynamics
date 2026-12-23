import pandas as pd

from populace_dynamics.group_breakdowns import compared_tables, source_groups


def test_bands_include_their_limits():
    register = compared_tables.load_register()
    people = pd.DataFrame({"person_id": [1, 2], "age": [61, 62]})
    table = source_groups.assign_table(
        register, "details_matter_figure_2", people, key=["person_id"], choices={}
    )
    long = table.assignment.long
    rows = long.loc[long["dimension"] == "details_matter_age", "category"]
    assert rows.tolist() == ["age_50_61", "age_62_64"]
