import runpy

_ALL = runpy.run_path("mine/cases.py")
FILE = _ALL["FILE"]
TESTS = _ALL["TESTS"]
CASES = [
    (
        "beside chances at the last birthday, compared with an exact age",
        _ALL["QX"],
        [
            "test_deaths_come_from_the_baseline_named",
            "test_labels_name_the_baseline_that_ran[tr2026_intermediate]",
            "test_labels_name_the_baseline_that_ran[cbo2026_long_term]",
        ],
    )
]
