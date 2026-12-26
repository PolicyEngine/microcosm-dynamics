"""The expectations that the tables of the next draft need: their checks find these first."""
from pathlib import Path
T = Path("tests/joined/test_lives_book.py")
t = T.read_text()
for old, new in (
    ('(("divorce", 2025, 1, 2), "MARRIAGES_DISAGREE"),', '(("divorce", 2025, 1, 2), "MARRIED_WITHOUT_AN_EVENT"),'),
    ('            "EVENT_DISAGREES",\n            [("birth", 9, 5)],\n            *(9, {"entry_kind"', '            "ENTRY_DISAGREES",\n            [("birth", 9, 5)],\n            *(9, {"entry_kind"'),
    ('        refused("MARRIAGES_DISAGREE", book.close_year, cells)\n', '        code = "WIDOWHOOD" if {*wrong} == {"widowhood_year"} else "MARRIAGES"\n        refused(f"{code}_DISAGREE" + "S" * (code == "WIDOWHOOD"), book.close_year, cells)\n'),
):
    print(t.count(old), "place(s)"); t = t.replace(old, new)
T.write_text(t)
