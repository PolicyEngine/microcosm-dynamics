"""Each change: a name, the test files, the edits, the test and its words."""

A, B = ["test_compared_tables.py"], ["test_source_groups.py"]
CT = "src/populace_dynamics/group_breakdowns/compared_tables.py"
SG = "src/populace_dynamics/group_breakdowns/source_groups.py"
GB = "src/populace_dynamics/estimates/group_breakdown.py"
NO = "DID NOT RAISE"
CHANGES = []


def add(name, tests, file, old, new, expect=None, reason=""):
    CHANGES.append((name, tests, [(file, old, new)], expect, reason))


# File A.
add("A control", A, CT, "def _spaces(text):", "# Harmless.\ndef _spaces(text):")
SAID = "                    value = _spaces(getattr(item, name))\n"
add(
    "A shared statement skipped", A, CT, SAID,
    "                    same = [getattr(t, name) for t in register.tables.values()]\n"
    "                    if same.count(getattr(item, name)) > 1:\n"
    "                        continue\n" + SAID,
    "test_a_statement_that_tables_share", NO,
)
QUOTE = "            for q in item.quotes:\n                found ="
add(
    "A shared quote skipped", A, CT, QUOTE,
    "            for q in item.quotes:\n"
    "                every = (*register.tables.values(), *register.groups.values())\n"
    "                if sum(q in i.quotes for i in every) > 1:\n"
    "                    continue\n"
    "                found =",
    "test_a_line_of_quotes_beside", NO,
)
VALID = "    _validate(register, raw)\n    return register\n"
SET = "    object.__setattr__({}, {!r}, {})\n"
MAPPED = "tuple(MappingProxyType(dict(vars(r))) for r in {})"
KEEPS = "test_the_register_keeps_every_word"
for what, lines in {
    "not_covered": SET.format(
        "register", "not_covered", MAPPED.format("register.not_covered")
    ),
    "gaps of groups": "    for g in register.groups.values():\n    "
    + SET.format("g", "gaps", MAPPED.format("g.gaps")),
    "rows of one group": "    g = register.groups['boomers_race']\n"
    + SET.format("g", "rows", MAPPED.format("g.rows")),
    "columns of one table": "    g = register.tables['boomers_table_21']\n"
    + SET.format("g", "columns", MAPPED.format("g.columns")),
    "options": "    for g in register.choices.values():\n    "
    + SET.format(
        "g", "options",
        "MappingProxyType({k: MappingProxyType(dict(vars(o)))"
        " for k, o in g.options.items()})",
    ),
    "sources": SET.format(
        "register", "sources",
        "MappingProxyType({k: MappingProxyType(dict(vars(o)))"
        " for k, o in register.sources.items()})",
    ),
}.items():
    add(
        f"A mappings for {what}", A, CT, VALID,
        VALID.replace("    return", lines + "    return"),
        KEEPS, r"AssertionError: (mappingproxy|\{)",
    )
for cls in ("Quote", "Gap", "NotCovered", "Option"):
    add(
        f"A {cls} not frozen", A, CT,
        f"@dataclass(frozen=True)\nclass {cls}:",
        f"@dataclass(unsafe_hash=True)\nclass {cls}:", KEEPS, NO,
    )
add(
    "A statement in any capitals", A, CT, "value and value in body",
    "value and value.lower() in body.lower()", "test_a_statement_that_tables_share", NO,
)
add(
    "A quote on a line beside", A, CT, "in lines[q.line - 1]",
    "in ' '.join(lines[max(q.line - 2, 0) : q.line + 1])",
    "test_a_line_of_quotes_beside", NO,
)
add(
    "A statistic unchecked", A, CT, '("statistic", "unit", "population")',
    '("unit", "population")', "test_a_statement_that_tables_share", NO + "|missing",
)
add(
    "A statement of the second table unchecked", A, CT, SAID,
    "                    if key == 'boomers_table_21':\n"
    "                        continue\n" + SAID,
    "test_a_statement_that_the_extract_lacks", NO,
)

# File B.
add("B control", B, SG, "def _scalar(x):", "# Harmless.\ndef _scalar(x):")
SCHEME = "def table_scheme(register, table_id, choices, rule=None) -> gb.CategoryScheme:\n"
for what, line in {
    "citations": 'object.__setattr__(s, "citations", list(s.citations))',
    "scheme notes": 'object.__setattr__(s, "notes", list(s.notes))',
    "last definition": 'object.__setattr__(s.dimensions[-1], "definition",'
    " list(s.dimensions[-1].definition))",
    "category codes": 'object.__setattr__(s.dimensions[-1].categories[0], "codes",'
    " list(s.dimensions[-1].categories[0].codes))",
}.items():
    add(
        f"B a list for {what}", B, SG, SCHEME,
        "def table_scheme(*args, **kwargs):\n"
        "    s = _table_scheme(*args, **kwargs)\n"
        f"    {line}\n    return s\n\n\n" + SCHEME.replace("def ", "def _"),
        "test_each_scheme_says", "list",
    )
add(
    "B labels in a list", B, GB,
    "        return tuple(c.label for c in self.categories)",
    "        return [c.label for c in self.categories]",
    "test_each_scheme_says", "list",
)
add(
    "B another name for an unprinted Total", B, SG,
    'table.total_label or "Total (not printed)"',
    'table.total_label or "Total"', "test_each_person_is_in_the_row", "Total",
)
PARTS = "    for indices in partitions.values():\n"
FIFTHS = "test_fifths_are_cut_by_exact_weights"
add(
    "B no value refused", B, SG, PARTS,
    '    _require(partitions, f"{group} needs positive {weight} for ranked rows")\n' + PARTS,
    FIFTHS, "SourceGroupError",
)
MASS = '        _require(any(mass), f"{group} needs positive {weight} for ranked rows")\n'
add(
    "B no mass taken as blank", B, SG, MASS,
    "        if not any(mass):\n            continue\n", FIFTHS, NO,
)
add("B every weight needed", B, SG, "any(mass)", "all(mass)", FIFTHS, "SourceGroupError")
add(
    "B mass of all cohorts together", B, SG, "any(mass)",
    "any(weights[~np.isnan(values)])", FIFTHS, "Invalid inputs for",
)
STORE = '        _require(text or (native and dtype.kind == "O"), error)\n'
STORED = "test_a_column_stored_in_any_other_way"
OTHER = "test_an_object_cell_of_any_other_type"
ONCE = "test_a_column_that_is_read_stands_there_once"
add(
    "B a fixed code told with the storage", B, SG, STORE,
    STORE.replace("error)", 'error + (": female" if kind == "code" else ""))'),
    STORED, "'female', 'Invalid",
)
add(
    "B a held code told with the storage", B, SG, STORE,
    "        told = [v for v in data if type(v) is str][:1]\n"
    + STORE.replace("error)", 'error + "".join(f": {v}" for v in told))'),
    STORED, r"\('[\w, -]+', 'Invalid",
)
SERIES = '    _require(isinstance(data, pd.Series), f"Check column {name}")\n'
add(
    "B a held code told with a column that stands twice", B, SG, SERIES,
    "    if not isinstance(data, pd.Series):\n"
    "        held = [] if data is None else data.iloc[:, 0]\n"
    "        held = [v for v in held if type(v) is str][:1]\n"
    '        raise SourceGroupError(f"Check column {name}" + "".join(held))\n',
    ONCE, "'Check column",
)
add(
    "B another column's code told with an absent column", B, SG, SERIES,
    "    if not isinstance(data, pd.Series):\n"
    "        held = [v for v in frame.iloc[0] if type(v) is str][:1]\n"
    '        raise SourceGroupError(f"Check column {name}" + "".join(held))\n',
    ONCE, "'Check column",
)
CODES = '    _require(valid.issuperset(clean), f"Invalid {column}")\n'
add(
    "B another person's code told", B, SG, CODES,
    "    told = [c for c in clean if c in valid and c][:1]\n"
    + CODES.replace('{column}")', '{column}" + "".join(told))'),
    OTHER, "'Invalid",
)
add(
    "B unknown told", B, SG, CODES,
    CODES.replace('{column}")', '{column}" + ": unknown" * ("unknown" in clean))'),
    "test_an_unknown_sex", "'unknown', 'Invalid sex: unknown'",
)
NUMBER = "    _require((kind is int or kind is float) and -(2**51) <= x <= 2**51, error)\n"
add(
    "B valueTrue", B, SG, NUMBER,
    "    if kind is bool:\n        error = f'{error} value{x}'\n" + NUMBER,
    OTHER, "'True', 'Invalid .*valueTrue",
)
TRY = "{0}try:\n{0}    {1}\n{0}except Exception:\n{0}    pass\n"
KIND = "    kind = type(x)\n"
for call in ("str(x)", "hash(x)", "bool(x)", "float(x)", "x == x", "len(x)",
             "isinstance(x, int)", "x + 1", "f'{x}'"):
    add(
        f"B number tries {call}", B, SG, KIND, KIND + TRY.format("    ", call),
        OTHER, r"\['?__",
    )
for call in ("+x", "x ** 1", "divmod(x, 1)", "~x"):
    add(
        f"B number tries {call}, a method that the cell may lack", B, SG, KIND,
        KIND + TRY.format("    ", call), OTHER, r"\['?__",
    )
NOT_NONE = "        if x is not None:\n"
add(
    "B code tries str(x)", B, SG, NOT_NONE,
    NOT_NONE + TRY.format("            ", "str(x)"),
    "test_an_object_cell_may_have_each_allowed_type", "__str__",
)
add(
    "B code tries x == x", B, SG, NOT_NONE,
    NOT_NONE + TRY.format("            ", "x == x"),
    "test_a_code_is_counted_under_the_spelling", "__eq__",
)
IDS = "def _identifiers(values, column):\n"
add(
    "B identifier tries str(x)", B, SG, IDS,
    IDS + "    for x in values:\n" + TRY.format("        ", "str(x)"),
    OTHER, "__str__",
)
SPARSE = STORE.replace(", error)", ' or (kind == "{}" and type(dtype) is pd.SparseDtype), error)')
for kind in ("code", "number", "id"):
    add(
        f"B sparse column of kind {kind} taken", B, SG, STORE,
        SPARSE.format(kind), STORED, NO,
    )
WRONG = '    _require(valid, f"Missing or invalid {column}")\n'
add(
    "B text identifier told", B, SG, WRONG,
    "    told = [x for x in values if type(x) is str][:1]\n"
    + WRONG.replace('{column}")', '{column}" + "".join(told))'),
    OTHER, "Missing or invalid",
)
add(
    "B number told", B, SG, NUMBER,
    "    if kind is int:\n        error = f'{error} {x}'\n" + NUMBER,
    "test_a_number_is_taken_up_to_its_limits", "Invalid",
)
PROV = "        table_id=table_id,\n"
add(
    "B Table 21 recorded as Table 19", B, SG, PROV,
    "        table_id=table_id.replace('table_21', 'table_19'),\n",
    "test_", ".",
)
add(
    "B Table 6 recorded as Table 19", B, SG, PROV,
    "        table_id=table_id.replace('minimum_benefit_table_6_2025', 'boomers_table_19'),\n",
    "test_", ".",
)
add(
    "B a row's key for its label", B, GB,
    "[label_of[c] for c in codes.tolist()]", "codes.tolist()",
    "test_each_person_is_in_the_row", ".",
)
add(
    "B a count of one too many", B, GB, "int((codes == c.key).sum())",
    "int((codes == c.key).sum()) + 1", "test_each_person_is_in_the_row", ".",
)


KEEP = {
    "B no value refused", "B no mass taken as blank", "B every weight needed",
    "B mass of all cohorts together", "B a fixed code told with the storage",
    "B a held code told with the storage",
    "B a held code told with a column that stands twice",
    "B another column's code told with an absent column",
    "B another person's code told", "B unknown told", "B valueTrue",
}
CHANGES = [c for c in CHANGES if c[0] in KEEP]
assert len(CHANGES) == len(KEEP)
for name in (FIFTHS, STORED, ONCE, OTHER, "test_an_unknown_sex"):
    CHANGES.append((f"B control, {name} alone", B, [], None, name))
for call in ("1 / x", "1 % x", "complex(x)"):
    add(f"B number tries {call}", B, SG, KIND, KIND + TRY.format("    ", call),
        OTHER, r"\['?__")
add(
    "B the rows of Table 21 under Table 19's scheme", B, SG,
    "    rule = None\n    if _LABOR in table.groups:\n        _require(_LABOR in supplied",
    "    rule = None\n    table_id = table_id.replace('table_21', 'table_19')\n"
    "    if _LABOR in table.groups:\n        _require(_LABOR in supplied",
    "test_", ".",
)
TA, TB = (f"tests/group_breakdowns/{t}" for t in (*A, *B))
RESERVED = 'kinds = ["no value", "all of both"]\n    kinds += ["no weight"] * 20 + ["as drawn"] * 200'
for left, kinds in {
    "blank": '["all of both"] + ["no weight"] * 20',
    "ranked": '["no value"] + ["no weight"] * 20',
    "refused": '["no value", "all of both"]',
}.items():
    add(f"B test without {left} samples", B, TB, RESERVED, f"kinds = {kinds}",
        FIFTHS, "assert")
add("B test with the reserved samples only", B, TB, RESERVED,
    'kinds = ["no value", "all of both", "no weight"]', None, FIFTHS)
add("A test with a label line twice", A, TA,
    "    assert lines[at] not in lines[:at]\n",
    "    lines[0] = lines[at]\n    assert lines[at] not in lines[:at]\n",
    "test_an_extract_that_cannot_be_read", "assert")
add("A test that leaves a statement in the last line that has it", A, TA,
    "            lines = [line.replace(text, new) for line in lines]\n",
    "            last = max(i for i, x in enumerate(lines) if text in x)\n"
    "            lines = [x if i == last else x.replace(text, new)\n"
    "                     for i, x in enumerate(lines)]\n",
    "test_a_statement_that_tables_share", "assert not")

SEEDS = []
for seed in range(510, 540):
    both = [
        (f"tests/group_breakdowns/{t}", "default_rng([2376621269,", f"default_rng([{seed},")
        for t in (*A, *B)
    ]
    SEEDS.append((f"seed {seed}", [*A, *B], both, None, ""))
