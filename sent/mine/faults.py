"""Plant one fault at a time in a copy, and see the named test fail.

A fault counts as caught when the named test fails for the named reason, in
every named case. Each entry has a name, a file, the old and the new text, a
test, the reason as a pattern, and pieces of the names of the cases.
"""

import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

CT = "src/populace_dynamics/group_breakdowns/compared_tables.py"
SG = "src/populace_dynamics/group_breakdowns/source_groups.py"
GB = "src/populace_dynamics/estimates/group_breakdown.py"
DATA = "data/external/compared_table_groups_v1.json"
OF_CT = "tests/group_breakdowns/test_compared_tables.py"
OF_SG = "tests/group_breakdowns/test_source_groups.py"
NO_RAISE = "DID NOT RAISE"
DECODE = """        return tuple(
            _decode(v, item, f"{path}[{i}]") for i, v in enumerate(value)"""
SAID = '                for name in ("statistic", "unit", "population"):'
COLUMNS = (
    "    columns = [_numbers(frame, c, whole=True) for c in spec.inputs]"
)
AGES = 'parts.append(f"ages_{a}_{b}" + (f"_share_{p}" if p else ""))'
AMOUNT = 'choices["labor_force_year"].removeprefix("LFE_POSITIVE_").lower()'
CHECKED = (
    "_require((kind is int or kind is float) and -(2**51) <= x <= 2**51, "
)
IDS = '            return data.to_numpy(dtype=dtype.kind + "8").tolist()'
RANKER = "group, gb.weighted_quintile_ranks, values[indices], mass"
FLOOR = "        _require((present == np.floor(present)).all(), error)"
STORED = "    if numeric or type(dtype) in _NULLABLE:"
MATCHED = "positions = [where.get(k, -1) for k in rows]"
FIRST = "data = frame.get(name) if frame.columns.nlevels == 1 else None"
PLAIN = "            return data.to_numpy(dtype=float, na_value=np.nan)"
# The counts and the ranks that the code itself built keep their blanks.
MASKED = """            if numeric or name.endswith(("_low", "_high", "_fifth")):
                return data.to_numpy(dtype=float, na_value=np.nan)
            raw = data.array._data.astype(float)"""

VALUE = "                    value = _spaces(getattr(item, name))"
QUOTES = "            for q in item.quotes:"
CAUGHT = """PLACEtry:
PLACE    str(x)
PLACEexcept RuntimeError:
PLACE    pass"""
SCHEME = "    scheme = table_scheme(register, table_id, choices, rule)"
ANOTHER = """
    if table_id == "boomers_table_21":
        from dataclasses import replace

        total, *others = scheme.dimensions
        one = replace(total.categories[0], label="All")
        total = replace(total, label="All", categories=(one,))
        scheme = replace(scheme, dimensions=(total, *others))"""
FAULTS = [
    (
        "one table's Total has another's label, and its name with it",
        SG,
        SCHEME,
        SCHEME + ANOTHER + '\n        table_id = "minimum_benefit_table_6_2025"',
        "test_each_person_is_in_the_row_that_the_register_gives",
        "assert 'minimum_benefit_table_6_2025' == 'boomers_table_21'",
        ["[boomers_table_21"],
    ),
    (
        "one table's Total has another's label",
        SG,
        SCHEME,
        SCHEME + ANOTHER,
        "test_each_person_is_in_the_row_that_the_register_gives",
        r"assert \['All'",
        ["[boomers_table_21"],
    ),
    (
        "one table is recorded as another",
        SG,
        "        table_id=table_id,",
        '        table_id=table_id.replace("21", "19"),',
        "test_each_person_is_in_the_row_that_the_register_gives",
        "assert 'boomers_table_19' == 'boomers_table_21'",
        ["[boomers_table_21"],
    ),
    (
        "one table gets another's scheme",
        SG,
        SCHEME,
        SCHEME.replace("table_id", 'table_id.replace("21", "19")'),
        "test_each_person_is_in_the_row_that_the_register_gives",
        r"assert \{'scheme_id'",
        ["[boomers_table_21"],
    ),
    (
        "one table's people are assigned by another's scheme",
        SG,
        "        scheme,\n        columns,",
        '        table_scheme(register, table_id.replace("21", "19"),\n'
        "            choices, rule),\n        columns,",
        "test_each_person_is_in_the_row_that_the_register_gives",
        r"assert \{'scheme_id'",
        ["[boomers_table_21"],
    ),
    *(
        (
            f"a cell is used in {used}, and its error is caught",
            SG,
            "def _number(x, error):",
            "def _number(x, error):\n    try:\n"
            f"        {used}\n    except Exception:\n        pass",
            "test_an_object_cell_of_any_other_type_is_refused",
            rf"AssertionError: \['__{name}__'",
            ["-people-age]", "-history-year]", "-population-weight]"],
        )
        for used, name in {
            "+x": "pos",
            "~x": "invert",
            "x ** 1": "pow",
            "1 ** x": "rpow",
            "divmod(x, 1)": "divmod",
            "divmod(1, x)": "rdivmod",
            "1 / x": "rtruediv",
            "1 // x": "rfloordiv",
            "1 % x": "rmod",
            "complex(x)": "complex",
            "x @ x": "matmul",
            "1 | x": "ror",
            "x << 1": "lshift",
        }.items()
    ),
    (
        "a statement that tables share is skipped",
        CT,
        VALUE,
        "                    same = [getattr(t, name, None) for t in\n"
        "                        register.tables.values()]\n"
        "                    if same.count(getattr(item, name)) > 1:\n"
        "                        continue\n" + VALUE,
        "test_a_statement_that_tables_share_is_missed_in_the_first",
        NO_RAISE,
        [
            "[details_matter_figure_2]",
            "[details_matter_figure_3]",
            "[boomers_table_19]",
            "[boomers_table_21]",
        ],
    ),
    (
        "a quote that entries share is skipped",
        CT,
        QUOTES,
        QUOTES + "\n                every = (*register.tables.values(),\n"
        "                    *register.groups.values())\n"
        "                if sum(q in i.quotes for i in every) > 1:\n"
        "                    continue",
        "test_a_line_of_quotes_beside_its_place_is_missed_in_the_first",
        NO_RAISE,
        ["[details_matter_2010--1]", "[details_matter_2010-1]"],
    ),
    (
        "what isn't covered is in mappings",
        CT,
        "    _validate(register, raw)\n",
        "    _validate(register, raw)\n"
        "    rows = [MappingProxyType(vars(r)) for r in register.not_covered]\n"
        '    object.__setattr__(register, "not_covered", tuple(rows))\n',
        "test_the_register_keeps_every_word_of_its_file_and_cannot_change",
        r"AssertionError: (mappingproxy\()?\{'table'",
        [],
    ),
    *(
        (
            f"the citations are a list, in {test}",
            GB,
            'object.__setattr__(self, "citations", citations)',
            'object.__setattr__(self, "citations", [*citations])',
            test,
            r"assert \{<class '.*\} == \{<class 'tuple'>\}",
            [],
        )
        for test in (
            "test_each_scheme_says_what_the_register_says",
            "test_a_rule_is_recorded_as_plain_whole_numbers",
        )
    ),
    (
        "a scheme's labels are a list",
        GB,
        "return tuple(c.label for c in self.categories)",
        "return [c.label for c in self.categories]",
        "test_each_scheme_says_what_the_register_says",
        r"assert \{<class '.*\} == \{<class 'tuple'>\}",
        [],
    ),
    (
        "the refusal of a column's storage tells a value",
        SG,
        '        _require(text or (native and dtype.kind == "O"), error)',
        '        good = text or (native and dtype.kind == "O")\n'
        "        told = [x for x in data if isinstance(x, str)]\n"
        '        _require(good, f"{error}: {told[0]}" if told else error)',
        "test_a_column_stored_in_any_other_way_is_refused",
        r"\('[^']+', 'Invalid sex: \w+'\)",
        ["-people-sex]", "-people-marital_status]"],
    ),
    (
        "the refusal of a column that is there twice tells a value",
        SG,
        '    _require(isinstance(data, pd.Series), f"Check column {name}")',
        "    twice = isinstance(data, pd.DataFrame)\n"
        '    tells = f": {[*data.iloc[:, 0].dropna()][0]}" if twice else ""\n'
        "    good = isinstance(data, pd.Series)\n"
        '    _require(good, f"Check column {name}{tells}")',
        "test_a_column_that_is_read_stands_there_once",
        r"\('\w+', 'Check column sex: \w+'\)",
        ["-people-sex]", "-people-marital_status]"],
    ),
    (
        "a value is told inside a longer word",
        SG,
        CHECKED + "error)",
        CHECKED + 'error + (f": value{x}" if kind is bool else ""))',
        "test_an_object_cell_of_any_other_type_is_refused",
        r"\('(True|False)', 'Invalid age: value(True|False)'\)",
        ["-people-age]", "-people-education_years]"],
    ),
    *(
        (
            f"a cell's str is called and its error is caught, for {what}",
            SG,
            old,
            old + more + "\n" + CAUGHT.replace("PLACE", place),
            test,
            r"AssertionError: \['__str__'",
            cases,
        )
        for what, old, more, place, test, cases in (
            (
                "numbers",
                "def _number(x, error):",
                "",
                "    ",
                "test_an_object_cell_of_any_other_type_is_refused",
                ["-people-age]", "-history-year]", "-population-weight]"],
            ),
            (
                "codes that are refused",
                '    for x in _column(frame, column, "code"):',
                "",
                "        ",
                "test_an_object_cell_of_any_other_type_is_refused",
                ["-people-sex]", "-people-marital_status]"],
            ),
            (
                "codes that are taken",
                '    for x in _column(frame, column, "code"):',
                "",
                "        ",
                "test_an_object_cell_may_have_each_allowed_type",
                ["-people-sex]", "-people-marital_status]"],
            ),
            (
                "identifiers",
                "def _identifiers(values, column):",
                "\n    for x in values:",
                "        ",
                "test_an_object_cell_of_any_other_type_is_refused",
                ["-people-person_id]", "-history-person_id]"],
            ),
        )
    ),
    (
        "a sparse column of codes is taken",
        SG,
        '_require(text or (native and dtype.kind == "O"), error)',
        "text = text or type(dtype) is pd.SparseDtype\n"
        '        _require(text or (native and dtype.kind == "O"), error)',
        "test_a_column_stored_in_any_other_way_is_refused",
        NO_RAISE,
        [
            "[boomers_table_19-people-sex]",
            "[minimum_benefit_table_6_2025-people-sex]",
            "-people-marital_status]",
            "-people-race_ethnicity_report4]",
        ],
    ),
    (
        "a sample in which nobody has a value is refused",
        SG,
        "    ranks = pd.array([None] * len(population)",
        '    _require(partitions, f"{group} needs a value")\n'
        "    ranks = pd.array([None] * len(population)",
        "test_fifths_are_cut_by_exact_weights",
        "SourceGroupError: details_matter_shared_earnings needs a value",
        [],
    ),
    (
        "each person's label is the row's name",
        GB,
        '"label": [label_of[c] for c in codes.tolist()]',
        '"label": codes.tolist()',
        "test_each_person_is_in_the_row_that_the_register_gives",
        r"assert \['total'",
        ["[details_matter_figure_2]", "[minimum_benefit_table_6_2025]"],
    ),
    (
        "everybody is called classified",
        GB,
        '"classified": classified,',
        '"classified": np.ones(n, dtype=bool),',
        "test_each_person_is_in_the_row_that_the_register_gives",
        r"assert \[True",
        ["[details_matter_figure_2]", "[minimum_benefit_table_6_2025]"],
    ),
    (
        "a row counts one person too many",
        GB,
        "c.key: int((codes == c.key).sum())",
        "c.key: int((codes == c.key).sum()) + 1",
        "test_each_person_is_in_the_row_that_the_register_gives",
        r"assert \{'total': 151\} == \{'total': 150\}",
        ["[details_matter_figure_2]", "[minimum_benefit_table_6_2025]"],
    ),
    (
        "rows are a list",
        CT,
        DECODE,
        DECODE.replace(
            "return tuple(",
            'return (list if path.endswith(".rows") else tuple)(',
        ),
        "test_the_register_keeps_every_word_of_its_file_and_cannot_change",
        r"AssertionError: \[Row\(",
        [],
    ),
    (
        "two tables' statements are not checked",
        CT,
        SAID,
        SAID[:-1]
        + '[\n                    : 0 if key in ("details_matter_figure_3", '
        '"boomers_table_21") else 3\n                ]:',
        "test_a_statement_that_the_extract_lacks_is_refused",
        NO_RAISE,
        [
            f"[{table}-{name}]"
            for table in ("details_matter_figure_3", "boomers_table_21")
            for name in ("statistic", "unit", "population")
        ],
    ),
    (
        "the second figure's quotes are not checked",
        CT,
        "            for q in item.quotes:",
        "            for q in item.quotes[\n                : 0 if key == "
        '"details_matter_figure_3" else None\n            ]:',
        "test_a_quote_on_the_line_beside_its_own_is_refused",
        NO_RAISE,
        ["[details_matter_2010--1]", "[details_matter_2010-1]"],
    ),
    (
        "a broken file is refused without a reason",
        CT,
        'raise RegisterError(f"register: {exc}") from exc',
        'raise RegisterError("register: ") from exc',
        "test_a_file_that_is_no_register_is_refused",
        r"line 1 column' in 'register: '",
        ["[cut short]", "[not text]"],
    ),
    (
        "a missing quote is refused without its line",
        CT,
        'f"missing quote on line {q.line}"',
        '"wrong"',
        "test_a_line_missing_changed_or_doubled_is_refused_by_name",
        r"missing quote on line \d+' in",
        ["-missing]", "-changed]", "-doubled]"],
    ),
    (
        "changed labels are refused without their line",
        CT,
        'f"labels differ on line {line}"',
        '"wrong"',
        "test_a_line_missing_changed_or_doubled_is_refused_by_name",
        r"labels differ on line \d+' in",
        ["-changed]"],
    ),
    (
        "three spaces become two",
        CT,
        're.sub(" +", " ", text)',
        'text.replace("  ", " ")',
        "test_an_extract_passes_however_wide_its_spaces_are",
        "RegisterError",
        ["[details_matter_2010]", "[boomers_2004]", "[minimum_benefits_2006]"],
    ),
    (
        "a count of years may be a bool",
        SG,
        COLUMNS,
        """    columns = []
    for c in spec.inputs:
        plain = [float(x) if isinstance(x, bool) else x for x in frame[c]]
        plain = pd.Series(plain, index=frame.index, dtype=object)
        columns.append(_numbers(frame.assign(**{c: plain}), c, whole=True))""",
        "test_labor_years_lie_inside_the_window",
        NO_RAISE,
        [],
    ),
    (
        "what lies under a blank is read",
        SG,
        PLAIN,
        MASKED + "\n            return raw",
        "test_a_column_may_be_stored_in_each_allowed_way",
        r"SourceGroupError: Invalid |AssertionError",
        [
            f"-{column}]"
            for column in (
                "people-age",
                "people-education_years",
                "people-birth_year",
                "people-last_year",
                "history-total_earnings",
                "history-covered_earnings",
                "population-own",
                "population-shared",
            )
        ],
    ),
    (
        "a small number under a blank age is read",
        SG,
        PLAIN,
        MASKED.replace("name.endswith", 'name != "age" or name.endswith')
        + "\n            raw[raw > 120] = np.nan\n            return raw",
        "test_a_column_may_be_stored_in_each_allowed_way",
        r"assert \[|AssertionError",
        ["-people-age]"],
    ),
    (
        "the rule is recorded as it came",
        SG,
        "asdict(YearsRule(*_window(rule, choices))) if rule else None",
        "asdict(rule) if rule else None",
        "test_a_rule_is_recorded_as_plain_whole_numbers",
        r"assert \{<class",
        ["[BOUNDS]", "[OBSERVED_SHARE]"],
    ),
    (
        "the first of two columns of a name is taken",
        SG,
        FIRST,
        FIRST + "\n    if isinstance(data, pd.DataFrame):\n"
        "        data = data.iloc[:, 0]",
        "test_a_column_that_is_read_stands_there_once",
        NO_RAISE,
        ["-people-age]", "-history-year]", "-total_earnings]"],
    ),
    (
        "a code has to be plain text",
        SG,
        '_require(issubclass(type(x), str), f"Invalid {column}")',
        '_require(type(x) is str, f"Invalid {column}")',
        "test_a_code_is_counted_under_the_spelling_of_the_register",
        r"SourceGroupError: Invalid (sex|marital_status|race_ethnicity)",
        ["[boomers_table_19]", "[boomers_table_21]", "[minimum_benefit"],
    ),
    (
        "the highest age is one more",
        SG,
        '{"age": 120,',
        '{"age": 121,',
        "test_a_number_is_taken_up_to_its_limits",
        NO_RAISE,
        ["-people-age]"],
    ),
    (
        "a scheme names the next line of its source",
        SG,
        "lines {table.label_line}",
        "lines {table.label_line + 1}",
        "test_each_scheme_says_what_the_register_says",
        r"assert \{",
        [],
    ),
    (
        "a scheme has no notes",
        SG,
        "        notes=tuple(r.text for r in (*table.quotes, *table.gaps)),\n",
        "",
        "test_each_scheme_says_what_the_register_says",
        r"assert \{",
        [],
    ),
    (
        "a wrong scheme id",
        SG,
        AGES,
        AGES.replace("ages_{a}_{b}", "ages_{b}_{a}"),
        "test_a_rule_is_recorded_as_plain_whole_numbers",
        r"'scheme_id': '",
        ["[BOUNDS]", "[OBSERVED_SHARE]"],
    ),
    (
        "the scheme has a rule's number as a float",
        SG,
        "    return int(a), int(b), int(p) if share else None",
        "    return a, b, p if share else None",
        "test_a_rule_is_recorded_as_plain_whole_numbers",
        r"ages_\d+\.0_\d+\.0",
        ["[BOUNDS]", "[OBSERVED_SHARE]"],
    ),
    (
        "each option counts the other amount",
        SG,
        AMOUNT,
        '{"LFE_POSITIVE_TOTAL_EARNINGS": "covered_earnings"}.get(\n'
        '        choices["labor_force_year"], "total_earnings"\n    )',
        "test_a_built_holds_its_people_and_how_it_was_made",
        r"assert \[",
        ["[boomers_table_19]"],
    ),
    (
        "pooled and separate samples change places in a table",
        SG,
        '== "WITHIN_BIRTH_COHORT"',
        '== "POOLED_REGISTERED_SAMPLE"',
        "test_each_person_is_in_the_row_that_the_register_gives",
        r"assert \[",
        ["[details_matter_figure_3"],
    ),
    (
        "pooled and separate samples change places",
        SG,
        '== "WITHIN_BIRTH_COHORT"',
        '== "POOLED_REGISTERED_SAMPLE"',
        "test_fifths_are_cut_by_exact_weights",
        r"assert \[|needs positive \w+ for ranked rows|DID NOT RAISE",
        [],
    ),
    (
        "the register says something else of an option",
        DATA,
        "A year with positive total earnings.",
        "A year with any total earnings.",
        "test_the_register_still_says_what_its_options_mean_here",
        "A year with any total earnings",
        ["[labor_force_year]"],
    ),
    (
        "the register says something else of the samples",
        DATA,
        "Each ten-year birth cohort separately.",
        "Each five-year birth cohort separately.",
        "test_the_register_still_says_what_its_options_mean_here",
        "Each five-year birth cohort",
        ["[fifth_population]"],
    ),
    (
        "the message names another column",
        SG,
        '    error = f"Invalid {column}"\n    present',
        '    error = f"Invalid last_{column}"\n    present',
        "test_a_number_is_taken_up_to_its_limits",
        r"\('year', 'Invalid last_year'\)",
        ["-history-year]"],
    ),
    (
        "the message holds a bool",
        SG,
        CHECKED + "error)",
        CHECKED + 'error + (f": {x}" if kind is bool else ""))',
        "test_an_object_cell_of_any_other_type_is_refused",
        r"\('(True|False)', 'Invalid age: (True|False)'\)",
        ["-people-age]"],
    ),
    (
        "the message holds an endless number",
        SG,
        CHECKED + "error)",
        CHECKED
        + 'error + (f": {x}" if kind is float and x - x != 0 else ""))',
        "test_a_number_is_taken_up_to_its_limits",
        r"\('inf', 'Invalid age: -?inf'\)",
        ["-people-age]"],
    ),
    (
        "the message holds a code",
        SG,
        '_require(valid.issuperset(clean), f"Invalid {column}")',
        '_require(valid.issuperset(clean), f"Invalid {column}: "\n'
        "        + str([c for c in clean if c not in valid]))",
        "test_an_unknown_sex_has_a_place_in_one_table_only",
        r"\('unknown', \"Invalid sex: \['unknown'\]\"\)",
        ["[boomers_table_19]", "[boomers_table_21]"],
    ),
    (
        "every row position is zero",
        SG,
        "    provenance = dict(\n",
        '    assignment.long["row_id"] = 0\n    provenance = dict(\n',
        "test_each_person_is_in_the_row_that_the_register_gives",
        r"assert \[0, 0, 0",
        ["[details_matter_figure_2]", "[minimum_benefit_table_6_2025]"],
    ),
    (
        "Total has no rows",
        SG,
        "    provenance = dict(\n",
        "    long = assignment.long\n"
        '    long = long[long["dimension"] != "total"]\n'
        '    object.__setattr__(assignment, "long", long)\n'
        "    provenance = dict(\n",
        "test_each_person_is_in_the_row_that_the_register_gives",
        r"assert \d+ == \(?\d+",
        ["[details_matter_figure_2]", "[minimum_benefit_table_6_2025]"],
    ),
    (
        "an unknown sex is let through",
        SG,
        "valid = {None, *spec.unclassified}",
        'valid = {None, "unknown", *spec.unclassified}',
        "test_an_unknown_sex_has_a_place_in_one_table_only",
        r"\('sex', 'Invalid inputs for boomers_table_\d+'\)",
        ["[boomers_table_19]", "[boomers_table_21]"],
    ),
    (
        "an empty identifier may not be a float",
        SG,
        IDS,
        IDS + '\n        _require(kind != "id" or dtype.kind in "iu", error)',
        "test_an_empty_history_has_no_kind_but_keeps_to_the_list",
        "SourceGroupError: Invalid person_id",
        ["[False]", "[True]"],
    ),
    (
        "one of pandas' text types is refused",
        SG,
        "text = type(dtype) is pd.StringDtype",
        "text = type(dtype) is pd.StringDtype and dtype.na_value is pd.NA",
        "test_an_empty_history_has_no_kind_but_keeps_to_the_list",
        "SourceGroupError: Invalid person_id",
        ["[False]", "[True]"],
    ),
    (
        "person_idx stands in for person_id",
        SG,
        'ids.get("person_id")',
        'ids.get("person_idx")',
        "test_a_history_is_found_by_person_id_whatever_the_key_is",
        r"assert \[",
        ["[alone]", "[and person_id]"],
    ),
    *(
        (
            f"a broken number is taken, in {test}",
            SG,
            FLOOR,
            "        pass",
            test,
            NO_RAISE,
            cases,
        )
        for test, cases in (
            (
                "test_a_number_is_taken_up_to_its_limits",
                ["-people-age]", "-history-year]", "-people-birth_year]"],
            ),
            (
                "test_a_rank_is_a_whole_number_from_1_to_5",
                ["[boomers_own_earnings]", "[details_matter_shared_earnings]"],
            ),
            ("test_labor_years_lie_inside_the_window", []),
        )
    ),
    (
        "a rule may have a broken number",
        SG,
        "low <= x <= high and x == int(x)",
        "low <= x <= high",
        "test_a_rule_outside_its_limits_is_refused",
        NO_RAISE,
        ["[BOUNDS]", "[OBSERVED_SHARE]"],
    ),
    (
        "values are ranked in half the bits",
        SG,
        RANKER,
        RANKER.replace("[indices]", "[indices].astype(np.float32)"),
        "test_two_neighbors_share_a_fifth_where_the_cut_rounds_up",
        r"assert \[",
        ["[1]", "[2]", "[3]", "[4]"],
    ),
    (
        "nobody has no weight",
        SG,
        RANKER,
        RANKER.replace("mass", "np.maximum(mass, mass[mass > 0].min())"),
        "test_no_weight_at_a_rounded_cut_moves_nobody_who_has_one",
        r"assert \[",
        [],
    ),
    (
        "people of no weight are not ranked",
        SG,
        "np.flatnonzero(~np.isnan(values))",
        "np.flatnonzero(~np.isnan(values) & (weights > 0))",
        "test_no_weight_at_a_rounded_cut_moves_nobody_who_has_one",
        r"assert \[",
        ["[1]", "[2]", "[3]", "[4]"],
    ),
    (
        "weights are added as floats",
        GB,
        "cumulative = list(itertools.accumulate(numerators[order].tolist()))",
        "cumulative = list(itertools.accumulate(numerators[order].tolist()))\n"
        "    cumulative = [float(c) for c in cumulative]",
        "test_equal_weights_make_five_equal_fifths",
        r"assert \[",
        [],
    ),
    (
        "a share is the count itself",
        SG,
        "estimate = width * worked // count",
        "estimate = worked",
        "test_one_person_with_one_record_is_enough",
        r"assert \[\(np\.int64\(1\), np\.int64\(1\)\)\] == \[\(\d+, \d+\)\]",
        ["[OBSERVED_SHARE]"],
    ),
    (
        "a known year is unknown too",
        SG,
        "return worked, worked + width - count",
        "return worked, worked + width",
        "test_one_person_with_one_record_is_enough",
        r"assert \[\(np\.int64\(1\), np\.int64\(\d+\)\)\] == \[\(1, \d+\)\]",
        ["[BOUNDS]"],
    ),
    (
        "a frame may have names of two levels",
        SG,
        "frame.get(name) if frame.columns.nlevels == 1 else None",
        "frame.get(name)",
        "test_the_columns_of_a_frame_have_names_of_one_level",
        r"DID NOT RAISE|AssertionError: \('person_id', ",
        [],
    ),
    (
        "the amount that doesn't count has a lower limit",
        SG,
        "_numbers(history, other, minimum=0)",
        "_numbers(history, other, minimum=0, maximum=2**50)",
        "test_a_number_is_taken_up_to_its_limits",
        r"SourceGroupError: Invalid (total|covered)_earnings",
        ["-total_earnings]", "-covered_earnings]"],
    ),
    (
        "a sparse column is taken",
        SG,
        STORED,
        "    if numeric or type(dtype) in (*_NULLABLE, pd.SparseDtype):",
        "test_a_column_stored_in_any_other_way_is_refused",
        NO_RAISE,
        ["-people-age]", "-people-education_years]", "-history-year]"],
    ),
    (
        "a built is matched on the person alone",
        SG,
        MATCHED,
        "positions = [\n        min((i for w, i in where.items() "
        "if w[-1] == k[-1]), default=-1)\n        for k in rows\n    ]",
        "test_a_built_is_matched_on_its_own_key_in_any_order",
        r"assert \[",
        [],
    ),
]
try:
    import pyarrow  # noqa: F401
except ImportError:
    print("no pyarrow here: its fault isn't tried")
else:
    FAULTS.append(
        (
            "a column of pyarrow's own is taken",
            SG,
            "text = type(dtype) is pd.StringDtype",
            "text = type(dtype) in (pd.StringDtype, pd.ArrowDtype)",
            "test_a_column_stored_in_any_other_way_is_refused",
            NO_RAISE,
            ["-people-sex]", "-people-marital_status]", "-person_id]"],
        )
    )


def attempt(fault):
    name, file, old, new, test, reason, cases = fault
    with tempfile.TemporaryDirectory() as top:
        for part in ("src", "data", "tests"):
            shutil.copytree(part, Path(top, part))
        shutil.copy("pyproject.toml", top)
        path = Path(top, file)
        text = path.read_text(encoding="utf-8")
        if text.count(old) != 1:
            return False, f"{name}: the text is there {text.count(old)} times"
        path.write_text(text.replace(old, new), encoding="utf-8")
        where = OF_CT if file == CT else OF_SG
        done = subprocess.run(
            [sys.executable, "-m", "pytest", "-q", "-rf", "--tb=short", "-vv"]
            + ["-p", "no:cacheprovider", f"{where}::{test}"],
            cwd=top,
            env={"PYTHONPATH": "src", "COLUMNS": "300", "PATH": "/usr/bin"},
            capture_output=True,
            text=True,
        )
    out = done.stdout
    failed = re.findall(rf"^FAILED \S+::({test}.*?)(?: - |$)", out, re.M)
    found = re.search(reason, out)
    lacks = [c for c in cases if not any(c in case for case in failed)]
    good = bool(failed and found and not lacks)
    line = f"{name}: {test} failed in {len(failed)} cases"
    line += f", as {found.group()[:90]!r}" if found else ", another reason"
    told = re.search(r"^FAILED \S+ - (.*)$", out, re.M)
    line += f" | {told.group(1)[:230]}" if told else ""
    if lacks:
        line += f", but not in {lacks}"
    if not good:
        line += "\n" + out[-2500:] + done.stderr[-500:]
    return good, line


if __name__ == "__main__":
    with ThreadPoolExecutor(4) as pool:
        results = list(pool.map(attempt, FAULTS))
    for good, line in results:
        print("CAUGHT" if good else "MISSED", line)
    print(sum(good for good, _ in results), "of", len(results), "caught")
