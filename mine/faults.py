"""Put one fault at a time into the new module, run its tests, take it out."""

import re
import subprocess
import sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/harness/career_change_score.py")
TESTS = "tests/harness/test_career_change_score.py"
WHOLE = MODULE.read_text()
SHARES = "test_case_1_shares_take_the_start_weight_and_leave_unknown_pay_out"
GROWTH = "test_case_1_growth_is_measured_against_the_index"
CASE_2 = "test_case_2_difference_is_candidate_minus_reference"
CASE_3 = "test_case_3_band_comes_from_the_age_in_the_start_year"
PEOPLE = "test_case_3_two_pairs_of_one_person_are_one_person"
CASE_4 = "test_case_4_equal_pay_against_the_index_has_no_spread"
MATCH = "test_scores_match_pairs_found_by_dictionary_and_plain_statistics"

LOOKUP = """    end_row = pd.MultiIndex.from_arrays([person, year]).get_indexer(
        pd.MultiIndex.from_arrays([person, end_year])
    )
"""
NEXT_ROW = """    order = np.lexsort((year, person))
    same = np.diff(person.to_numpy()[order]) == 0
    end_row = np.full(len(rows), -1)
    end_row[order[:-1][same]] = order[1:][same]
"""
# Name, old text, new text, the test that must fail.
BRIEF = [
    (
        "the end row's weight",
        '            "weight": rows["weight"],\n',
        '            "weight": np.where(end_row >= 0, rows["weight"].to_numpy()'
        '[end_row], rows["weight"]),\n',
        SHARES,
    ),
    (
        "unknown pay read as zero",
        '"pay": _numbers(rows, "earnings")',
        '"pay": np.nan_to_num(_numbers(rows, "earnings"))',
        SHARES,
    ),
    ("the next row, whatever its year", LOOKUP, NEXT_ROW, SHARES),
    ("no index", "np.log(pay[both] / levels)", "np.log(pay[both])", GROWTH),
    (
        "reference minus candidate",
        "new.value - old.value",
        "old.value - new.value",
        CASE_2,
    ),
]
MORE = [
    (
        "logs not rounded",
        "np.round(np.log(pay[both] / levels), _LOG_DECIMALS)",
        "np.log(pay[both] / levels)",
        CASE_4,
    ),
    (
        "no check of the spread",
        "if (x == x[0]).all() or (y == y[0]).all():",
        "if False:",
        CASE_4,
    ),
    (
        "only the start pay's spread is checked",
        "if (x == x[0]).all() or (y == y[0]).all():",
        "if (x == x[0]).all():",
        "test_no_spread_when_all_start_pay_or_all_end_pay_is_equal",
    ),
    (
        "rows of weight 0 measured",
        'rows[rows["weight"] > 0]',
        'rows[rows["weight"] >= 0]',
        "test_rows_of_weight_zero_enter_the_counts_only",
    ),
    (
        "band by the end age",
        'rows["age"].between(',
        '(rows["age"] + settings.horizon).between(',
        CASE_3,
    ),
    (
        "band without its upper end",
        "between(low, high)",
        'between(low, high, inclusive="left")',
        "test_a_band_holds_both_its_ends",
    ),
    (
        "correlation without weights",
        '(x - start["mean"]) * (y - end["mean"]), weights=weight',
        '(x - start["mean"]) * (y - end["mean"])',
        MATCH,
    ),
    (
        "pairs counted as people",
        'rows["person"].nunique()',
        "len(rows)",
        PEOPLE,
    ),
    (
        "end pay over the start year's index",
        "log_real_pay(end_pay, end_year)",
        "log_real_pay(end_pay, year)",
        GROWTH,
    ),
    (
        "years checked in the reference only",
        "for side, rows in sides.items():\n        covered",
        "for side, rows in list(sides.items())[:1]:\n        covered",
        "test_years_not_covered_stops_the_score",
    ),
    (
        "rows not copied",
        "self.rows.copy()",
        "self.rows",
        "test_a_set_keeps_its_own_copy_and_the_score_changes_nothing",
    ),
    (
        "refusals on the wrong side",
        '"refusal_reference": old.refusal',
        '"refusal_reference": new.refusal',
        "test_too_few_people_refuses_one_side_only",
    ),
    (
        "years outside the start years counted as outside bands",
        "    band[~is_start] = -1\n",
        '    held[band < 0] = "outside_bands"\n    band[~is_start] = -1\n',
        "test_a_band_holds_both_its_ends",
    ),
]
PROBE = """
from tests.harness import test_career_change_score as t
one = t.score_case_1()
start = [20_000, 40_000, 80_000, 160_000]
def men(end):
    rows = [(i, 2010, 40, "male", p, 1) for i, p in enumerate(start)]
    return t.careers(
        rows + [(i, 2011, 41, "male", p, 1) for i, p in enumerate(end)]
    )
two = t.score(
    men([40_000, 20_000, 160_000, 80_000]), men(start), bands=((35, 44),)
)
low = {"band_low": 35, "sex": "male"}
print(
    "stay %.4f start %.4f growth_mean %.4f, case 2 difference %.4f"
    % (
        t.cell(one, "stay")["reference"],
        t.cell(one, "start")["reference"],
        t.cell(one, "growth_mean")["reference"],
        t.cell(two, "persistence", **low)["difference"],
    )
)
"""


def python(*words):
    done = subprocess.run(
        [sys.executable, *words], capture_output=True, text=True
    )
    return done.stdout + done.stderr


def failed():
    text = python("-m", "pytest", "-q", "--tb=no", "-rf", TESTS)
    names = re.findall(r"^FAILED \S+::(\w+)", text, re.M)
    return sorted(set(names)), text.strip().splitlines()[-1]


names, last = failed()
print("as sent:", python("-c", PROBE).strip(), "|", last)
missed = len(names)
try:
    for number, (name, old, new, named) in enumerate([*BRIEF, *MORE], 1):
        assert WHOLE.count(old) == 1, (name, WHOLE.count(old))
        MODULE.write_text(WHOLE.replace(old, new))
        names, last = failed()
        caught = named in names
        missed += not caught
        print(f"{number}. {name}: {'CAUGHT' if caught else 'MISSED'} | {last}")
        print("   named test:", named)
        print("   all that fail:", ", ".join(names) or "none")
        if number <= len(BRIEF):
            print("   values:", python("-c", PROBE).strip()[-300:])
finally:
    MODULE.write_text(WHOLE)
names, last = failed()
print("after taking all out:", last)
print("faults missed:", missed + len(names))
sys.exit(bool(missed or names))
