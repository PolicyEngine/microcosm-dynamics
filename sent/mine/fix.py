"""The smallest fixes that I propose, applied to the copy that runs here."""
from pathlib import Path

S, T = Path("src/populace_dynamics/from_2024"), Path("tests/from_2024")


def change(path, *pairs):
    text = path.read_text()
    for old, new in pairs:
        assert text.count(old) == 1, (path.name, text.count(old), old)
        text = text.replace(old, new)
    path.write_text(text)


change(
    S / "runner.py",
    (
        "- Nobody claims a worker's benefit, gets a new disability award, marries,\n"
        "  divorces, is born, arrives, leaves or moves. Earnings stay the same.\n",
        "- Nobody claims a worker's, a spouse's or a child's benefit, gets a new\n"
        "  disability award, marries, divorces, is born, arrives, leaves or moves.\n"
        "  Earnings stay the same.\n",
    ),
)
change(
    S / "start_invented.py",
    (
        "    found = stock.persons\n",
        "    found = stock.persons\n"
        '    if not found["person_id"].equals(persons["person_id"]):\n'
        '        raise ValueError("the stock has other people or another order")\n',
    ),
    ("ends a spouse's benefit at a\n#: divorce, not at a separation.", "ends a spouse's benefit at\n#: some divorces, never at a separation."),
)
change(
    T / "test_start_invented.py",
    (
        "def test_disabled_people_past_full",
        '''def test_cells_that_the_file_gives():
    persons = reader_rows({"household_id": 8}, {"household_id": 9}).assign(
        is_female=[True, False],
        source_year=[2022, 2023],
        support_clone_index=[0, 3],
        cps_ss_reason_1=1,
        cps_ss_reason_2=[0, 2],
    )
    table, _ = start(persons)
    assert table["sex"].tolist() == ["female", "male"]
    assert table["household_id"].tolist() == [8, 9]
    assert table["source_year"].tolist() == [2022, 2023]
    assert table["support_clone_index"].tolist() == [0, 3]
    assert table["two_benefits_possible"].tolist() == [False, True]


def test_the_stock_has_to_be_in_the_order_of_the_people():
    persons = reader_rows({"age": 40}, {"age": 75})
    turned = persons[::-1].reset_index(drop=True)
    stock = SimpleNamespace(
        persons=turned.assign(single_year_age=turned["age"])
    )
    with pytest.raises(ValueError, match="another order"):
        first_table(persons, stock, LAW.fra_months)


def test_disabled_people_past_full''',
    ),
    ("from __future__ import annotations\n\n", "from __future__ import annotations\n\nfrom types import SimpleNamespace\n\n"),
)
change(
    T / "test_runner.py",
    (
        '''    put("Leo", di_entitled=True)
''',
        '''    put("Leo", di_entitled=True, age=16, birth_year=2008)
    # Not counted: Hilda is from 2022 and unpaid, and Fay is a carer. Frank,
    # disabled and 49, has 60 as a survivor: too young in 2024 only.
    put("Hilda", source_year=2022)
    put("Fay", monthly_survivors=40.0)
    put("Frank", monthly_survivors=60.0, family_role="adult")
    put("Frank", reports_disability=True)
''',
    ),
    ("Leo, 14, has\n", "Leo, 16, has\n"),
    (
        '''    first.loc[102, ["full_benefit", "claim_factor"]] = np.nan
''',
        '''    first.loc[102, ["full_benefit", "claim_factor"]] = np.nan
    first.loc[102, ["monthly_survivors", "family_role"]] = 10.0, "adult"
    # Mary lives with Hugo, and Neil with Finn, with 20 as a dependent. Nora
    # never married either, and has 5 as a dependent.
    first.loc[101, "household_id"] = first.loc[NUMBERS["Hugo"], "household_id"]
    first.loc[104, "household_id"] = first.loc[NUMBERS["Finn"], "household_id"]
    first.loc[104, "monthly_dependents"] = 20.0
    first.loc[[103, 104], "marital_status"] = "never_married"
    first.loc[103, ["monthly_dependents", "family_role"]] = 5.0, "adult_child"
''',
    ),
    ('lost a paid worker", 2026): (1, 10, 4000)', 'lost a paid worker", 2026): (2, 11, 4020)'),
    ('lost a paid worker", 2027): (1, 10, 4000)', 'lost a paid worker", 2027): (2, 11, 4020)'),
    ('("own amounts under 18", 2026): (1, 10, 500),', '("own amounts under 18", 2025): (1, 10, 500),\n        ("own amounts under 18", 2026): (0, 0, 0),'),
    ('of adults too young", 2024): (1, 10, 8000)', 'of adults too young", 2024): (2, 20, 8600)'),
    ('("survivors, waiting", 2025): (2, 20, 0)', '("survivors, waiting", 2025): (2, 20, 600)'),
    ('    for word in ("July", "family maximum"', '    assert "Nobody claims a worker\'s, a spouse\'s or a child\'s" in printed\n    for word in ("July", "family maximum"'),
)
