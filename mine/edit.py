"""The repairs for the further cases. Run once, after their tests have failed."""
from pathlib import Path



def change(name, pairs):
    path = Path("src/populace_dynamics") / name
    text = path.read_text(encoding="utf-8")
    for old, new in pairs:
        assert text.count(old) == 1, (name, text.count(old), old[:60])
        text = text.replace(old, new)
    path.write_text(text, encoding="utf-8")


change("two_ratio_mortality_check.py", [
    ('_TOLERANCE = 1e-9\n',
     '#: What ``float`` would convert, though it isn\'t a number.\n'
     '_NO_NUMBER = (str, bytes, bool, np.bool_, np.datetime64, np.timedelta64)\n'
     '_TOLERANCE = 1e-9\n'),
    ('    A text or a true/false value isn\'t one, though Python would convert it.\n',
     '    A text, a true/false value or a time of numpy isn\'t one, though Python\n'
     '    would convert it.\n'),
    ('''    if value is np.ma.masked or isinstance(
        value, (str, bytes, bool, np.bool_)
    ):
''', '''    if value is np.ma.masked or isinstance(value, _NO_NUMBER):
'''),
    ('''        ("age_repeated", ages[ages.duplicated()].tolist(), "two rows for"),
        ("age_unknown", ages[~ages.isin(_AGES)].tolist(), "a row for"),
''', '''        ("age_unknown", ages[~ages.isin(_AGES)].tolist(), "a row for"),
        ("age_repeated", ages[ages.duplicated()].tolist(), "two rows for"),
'''),
])
change("survey_exposure.py", [
    ('''    A category or a text counts by its number. A date isn't a number, nor is
    a missing date or a true/false value, though pandas would convert them.
    """
''', '''    A category or a text counts by its number. A date isn't a number, nor is
    a missing date, a length of time or a true/false value, though numpy or
    pandas would convert them.
    """
    no_number = (bool, np.bool_, np.datetime64, np.timedelta64)
'''),
    ('''        found.append(
            math.nan if isinstance(value, (bool, np.bool_)) else number
        )
''', '''        found.append(math.nan if isinstance(value, no_number) else number)
'''),
])
change("banded_mortality.py", [
    ('''    refusal = "an age isn't a whole number"
    if values.dtype.kind in "mMc" or (
        values.dtype.kind == "f" and not np.isfinite(values).all()
    ):
        raise ValueError(refusal)
''', '''    refusal = "an age isn't a whole number"
    kind, times = values.dtype.kind, (np.datetime64, np.timedelta64)
    if (
        kind in "mMc"
        or (kind == "f" and not np.isfinite(values).all())
        or (kind == "O" and any(isinstance(age, times) for age in values))
    ):
        raise ValueError(refusal)
'''),
])
