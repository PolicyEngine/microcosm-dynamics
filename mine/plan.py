"""Name what check.py runs for the module that ages amounts by rank."""

MODULE = "src/populace_dynamics/income_resources/rank_ageing.py"
TESTS = ["tests/income_resources/test_rank_ageing.py"]
FORMER = "mine/former_module.py"
SHIM = ""
FAILS_BEFORE = [
    "test_a_rank_that_misses_a_share_by_rounding_equals_it",
    "test_a_weight_too_small_to_tell_from_rounding_is_refused",
    "test_ids_of_two_kinds_are_refused",
    "test_an_id_column_of_two_kinds_is_refused",
    "test_each_column_of_a_key_has_its_own_kind",
    "test_the_unit_of_the_weights_changes_no_amount",
]
KINDS = "        if old and new and old != new:\n"
FAULTS = [
    (
        "the tie is added to the rank",
        "rank[at] - _TIE",
        "rank[at] + _TIE",
        "test_a_rank_that_misses_a_share_by_rounding_equals_it",
    ),
    (
        "a lost weight is checked without the tie",
        "math.fsum(below) / total + _TIE:",
        "math.fsum(below) / total:",
        "test_a_weight_too_small_to_tell_from_rounding_is_refused",
    ),
    (
        "only text at the start is refused",
        KINDS,
        KINDS.replace("old and new and", 'old == "text" and new and'),
        "test_ids_of_two_kinds_are_refused",
    ),
    (
        "only text later is refused",
        KINDS,
        KINDS.replace("old and new and", 'old and new == "text" and'),
        "test_ids_of_two_kinds_are_refused",
    ),
    (
        "an empty later table is refused",
        KINDS,
        "        if old != new:\n",
        "test_ids_of_two_kinds_are_refused",
    ),
    (
        "only the first key column is compared",
        "        old, new = _kind(ranks.ranks[name]), _kind(later[name])\n",
        "        old, new = _kind(ranks.ranks[key[0]]), _kind(later[key[0]])\n",
        "test_each_column_of_a_key_has_its_own_kind",
    ),
    (
        "a mixed column passes",
        "isinstance(one, str) for one in keys[name]",
        "True for one in keys[name]",
        "test_an_id_column_of_two_kinds_is_refused",
    ),
]
