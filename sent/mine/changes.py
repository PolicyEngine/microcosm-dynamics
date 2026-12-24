"""Each change: a name, the test files, the edits, the test and its words."""

B = ["test_source_groups.py"]
SG = "src/populace_dynamics/group_breakdowns/source_groups.py"
TB = "tests/group_breakdowns/test_source_groups.py"
SCHEME = "    scheme = table_scheme(register, table_id, choices, rule)\n"
ALL = (
    SG, SCHEME,
    SCHEME + "    if table_id == 'boomers_table_21':\n"
    "        one = scheme.dimensions[0].categories[0]\n"
    "        object.__setattr__(one, 'label', 'All')\n",
)
NAMED = (
    SG, "        table_id=table_id,\n",
    "        table_id=table_id.replace('boomers_table_21',"
    " 'minimum_benefit_table_6_2025'),\n",
)
LABELS = '        labels = {name: total_label(result.provenance["table_id"])}\n'
OWN = (
    TB, LABELS,
    "        table = [t for t in TABLES if {*TABLES[t]['groups']} >= {*rows}][0]\n"
    "        labels = {name: total_label(table)}\n",
)
NAMES = """__eq__ __ne__ __hash__ __bool__ __len__ __iter__ __str__
        __repr__ __format__ __float__ __int__ __index__ __lt__ __le__ __gt__
"""
MORE = (
    TB, NAMES,
    NAMES + "        __pos__ __invert__ __pow__ __rpow__ __divmod__ __rdivmod__\n"
    "        __rmod__ __rtruediv__ __rfloordiv__ __complex__\n",
)
KIND = "    kind = type(x)\n"


def tried(call):
    return (SG, KIND, KIND + f"    try:\n        {call}\n"
            "    except Exception:\n        pass\n")


OTHER = "test_an_object_cell_of_any_other_type"
CHANGES = [
    ("Table 21 says All in its Total", B, [ALL], "test_", "."),
    ("Table 21 says All and is recorded as Table 6", B, [ALL, NAMED], "test_", "."),
    ("the same, the label looked up by the groups", B, [ALL, NAMED, OWN], "test_", "."),
    ("control, the label looked up by the groups", B, [OWN], None, ""),
    ("control, more methods recorded", B, [MORE], None, ""),
]
for call in ("+x", "x ** 1", "divmod(x, 1)", "1 / x", "1 % x"):
    CHANGES.append(
        (f"{call} with more methods recorded", B, [MORE, tried(call)], OTHER, r"\['?__")
    )
SEEDS = []
