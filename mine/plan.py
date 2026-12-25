"""Name what check.py runs for the labor alignment module."""

MODULE = "src/populace_dynamics/labor_alignment.py"
TESTS = ["tests/test_labor_alignment.py"]
FORMER = "mine/former_module.py"
SHIM = ""
FAILS_BEFORE = [
    "test_the_table_has_to_show_the_frames_own_pay",
    "test_each_run_shows_its_own_pay",
    "test_known_pay_that_the_frame_lacks_is_refused",
    "test_refuses_a_malformed_table_target_or_argument",
]
COMPARE = '    if (held != _floats(people["pay_before"], "pay_before")[known]).any():\n'
SIGNATURE = "    draw: _Draw, frame: pd.DataFrame, year: int, targets: LaborTargets\n)"
CHOICE = [
    (SIGNATURE, SIGNATURE[:-2] + ", compare: bool = True\n)"),
    (COMPARE, COMPARE.replace("if (", "if compare and (")),
]
FIRST = "_draw_year(draw, frame, year, untargeted)"
SECOND = "_draw_year(draw, frame, year, targets)"
SHOWS = "test_the_table_has_to_show_the_frames_own_pay"
FAULTS = [
    (
        "only the aligned run is compared",
        [*CHOICE, (FIRST, FIRST[:-1] + ", False)")],
        "test_each_run_shows_its_own_pay[1]",
    ),
    (
        "only the unaligned run is compared",
        [*CHOICE, (SECOND, SECOND[:-1] + ", False)")],
        "test_each_run_shows_its_own_pay[2]",
    ),
    (
        "only a run with targets is compared",
        [
            (
                COMPARE,
                COMPARE.replace("if (", "if (targets.people or targets.pay) and ("),
            )
        ],
        SHOWS,
    ),
    (
        "only even years are compared",
        [(COMPARE, COMPARE.replace("if (", "if year % 2 == 0 and ("))],
        SHOWS + "[_less_for_person_1-2027",
    ),
    (
        "the unknown are compared too",
        [
            (
                '    known = (people["standing"] != "unknown").to_numpy()\n'
                "    held",
                "    known = np.ones(len(people), dtype=bool)\n    held",
            )
        ],
        "test_no_available_cell_gives_no_displacement",
    ),
    (
        "missing pay in the frame passes",
        [
            (
                COMPARE,
                COMPARE.replace("if (", "if (~np.isnan(held) & (").replace(
                    ").any()", ")).any()"
                ),
            )
        ],
        "test_known_pay_that_the_frame_lacks_is_refused",
    ),
]
