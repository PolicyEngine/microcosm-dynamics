FILE = "src/populace_dynamics/baselines/labelled_run.py"
TESTS = ["tests/baselines/test_labelled_run.py", "-k", "names_its_rules"]
CASES = [
    (
        "the record leaves out what the next increase counts from",
        [('            "next_increase_from": _NEXT_INCREASE_FROM,\n', "")],
        ["tr2008_intermediate]", "tr2026_intermediate]", "cbo2026_long_term]"],
    )
]
