"""Who still uses the benefit rules of the finished runs.

Finished runs keep them, because their numbers are published. A new user
takes ``benefit_rules`` or ``track_b/gross_benefits.py``. This scan reads
names, attributes and whole strings in the syntax trees of ``src/`` and
``scripts/``, so a user that never imports the old names directly is found
too. A name put together from pieces while the code runs isn't.
"""

from __future__ import annotations

import ast
import functools
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = "src/populace_dynamics/"

BENEFITS = PACKAGE + "cola_track_a/benefits.py"
SCENARIO = PACKAGE + "scenario_benefits.py"
FRA68 = PACKAGE + "fra68_track/benefits.py"
SECOND_VERSION = PACKAGE + "track_a_v2/benefits.py"
EQUIVALENCE = "scripts/acola_mechanism_l_equivalence.py"
PROJECTION = "scripts/d1408_projection.py"

#: Files that may join later, for the row builder and its class only.
MAY_JOIN = {
    PACKAGE + "current_benefits.py",
    PACKAGE + "baselines/labelled_run.py",
}
OLD_RULE_USERS = {
    "reference_benefit_rows": {
        BENEFITS,
        PACKAGE + "cola_track_a/runner.py",
        PACKAGE + "acola_track/runner.py",
        PACKAGE + "group_breakdowns/cola.py",
        EQUIVALENCE,
        PROJECTION,
    },
    "_Calculator": {BENEFITS, FRA68, SECOND_VERSION, PROJECTION},
    "spouse_excess_path": {SCENARIO, BENEFITS, FRA68, SECOND_VERSION},
    "widow_benefit_path": {SCENARIO, BENEFITS, FRA68},
    "spouse_scenario_paths": {SCENARIO},
    "widow_scenario_paths": {SCENARIO},
}
#: The one helper of ``household.py`` that new code may take, under this
#: name only. Each call has to name the span, which goes by the widow's or
#: widower's birth year.
HELPER = "survivor_months_early"
#: As text they serve ``getattr``.
OLD_NAMES = frozenset(OLD_RULE_USERS)
HOUSEHOLD = PACKAGE + "household.py"
HOUSEHOLD_USERS = {
    "scripts/replication_r7_sharing.py",
    "scripts/build_aux_benefit_examples.py",
    # Loads the helpers of the finished sharing run with their old imports.
    "scripts/d1408_sharing.py",
}


def _names(tree: ast.AST) -> set[str]:
    """Names used, imported or defined, attributes, and old names as text."""
    found = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            found.add(node.attr)
        elif isinstance(node, ast.Name):
            found.add(node.id)
        elif isinstance(node, ast.alias):
            found.add(node.name.rsplit(".", 1)[-1])
        elif isinstance(
            node, ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef
        ):
            found.add(node.name)
        elif isinstance(node, ast.Constant) and node.value in OLD_NAMES:
            found.add(node.value)
    return found


def _root(node: ast.AST) -> str:
    """The first name of a chain such as ``a.b.c``, or nothing."""
    while isinstance(node, ast.Attribute):
        node = node.value
    return node.id if isinstance(node, ast.Name) else ""


def _without_a_span(tree: ast.AST) -> bool:
    """Whether the helper gets another name, or a call of it names no span.

    Under another name, a second module could call it unseen. So the helper
    keeps its own name, whether a file imports it or only hands it on. The
    span is an argument whose name holds "span". Some ways aren't seen,
    such as ``getattr`` with the helper's name as text, or a new name for
    the helper taken from a module that the file didn't get by an import.
    """
    imports = [
        alias
        for node in ast.walk(tree)
        if isinstance(node, ast.Import | ast.ImportFrom)
        for alias in node.names
    ]
    if any(
        alias.name == HELPER and alias.asname not in (None, HELPER)
        for alias in imports
    ):
        return True
    imported = any(alias.name in (HELPER, "*") for alias in imports)
    modules = {alias.asname or alias.name.split(".")[0] for alias in imports}
    calls = [node for node in ast.walk(tree) if isinstance(node, ast.Call)]
    named = {
        id(call.func)
        for call in calls
        if any("span" in (word.arg or "") for word in call.keywords)
    }
    used = [
        node
        for node in ast.walk(tree)
        if isinstance(node, ast.Name | ast.Attribute)
        and isinstance(node.ctx, ast.Load)
        and (
            (imported and getattr(node, "id", "") == HELPER)
            or (getattr(node, "attr", "") == HELPER and _root(node) in modules)
        )
    ]
    # Not imported: only calls, as others name their numbers so.
    used += [
        call.func
        for call in calls
        if getattr(call.func, "attr", getattr(call.func, "id", "")) == HELPER
    ]
    return any(id(node) not in named for node in used)


def _package(path: str) -> list[str]:
    """The package that relative imports in a file of ``src/`` start from."""
    return list(Path(path).relative_to("src").parts[:-1])


def _household_names(tree: ast.AST, path: str) -> set[str]:
    """What a file takes from ``household.py``; the module itself is ``*``."""
    module = "populace_dynamics.household"
    packages = {"populace_dynamics"} | {
        alias.asname
        for node in ast.walk(tree)
        if isinstance(node, ast.Import)
        for alias in node.names
        if alias.name == "populace_dynamics" and alias.asname
    }
    taken = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            if any(alias.name == module for alias in node.names):
                taken.add("*")
        elif isinstance(node, ast.ImportFrom):
            source = node.module or ""
            if node.level:
                package = _package(path) if path.startswith("src/") else []
                base = package[: len(package) - node.level + 1]
                source = ".".join([*base, *filter(None, [source])])
            for alias in node.names:
                if source == module:
                    taken.add(alias.name)
                elif f"{source}.{alias.name}" == module:
                    taken.add("*")
        elif isinstance(node, ast.Attribute) and node.attr == "household":
            if isinstance(node.value, ast.Name) and node.value.id in packages:
                taken.add("*")
        elif isinstance(node, ast.Constant) and node.value in (
            module,
            ".household",
            "household.py",
        ):
            taken.add("*")
    return taken


@functools.cache
def _trees() -> dict[str, ast.AST]:
    """The sources that hold any of the old names as text, parsed once."""
    words = ("household", HELPER, *OLD_RULE_USERS)
    texts = {
        path.relative_to(ROOT).as_posix(): path.read_text(encoding="utf-8")
        for base in ("src", "scripts")
        for path in (ROOT / base).rglob("*.py")
    }
    return {
        path: ast.parse(text)
        for path, text in texts.items()
        if any(word in text for word in words)
    }


@functools.cache
def _names_by_file() -> dict[str, set[str]]:
    return {path: _names(tree) for path, tree in _trees().items()}


def test_no_new_user_of_the_old_benefit_rules():
    for name, listed in OLD_RULE_USERS.items():
        users = {
            path for path, names in _names_by_file().items() if name in names
        }
        allowed = set(listed)
        if name in ("reference_benefit_rows", "_Calculator"):
            allowed |= MAY_JOIN
        new = sorted(users - allowed)
        assert not new, f"{new} use {name}: use benefit_rules"
        gone = sorted(listed - users)
        assert not gone, f"{gone} no longer use {name}: take them off"


def _household_strangers(trees) -> list[str]:
    """Files off the list that take more than the helper with its span."""
    return sorted(
        path
        for path, tree in trees.items()
        if path != HOUSEHOLD
        and path not in HOUSEHOLD_USERS
        and (_household_names(tree, path) - {HELPER} or _without_a_span(tree))
    )


def test_no_new_user_of_the_old_family_payments():
    new = _household_strangers(_trees())
    assert not new, (
        f"{new}: family payments go through track_b/gross_benefits.py, and "
        f"{HELPER} keeps its name and needs its span by name"
    )
    gone = sorted(
        path
        for path in HOUSEHOLD_USERS
        if not _household_names(_trees()[path], path)
    )
    assert not gone, f"{gone} no longer use household.py: take them off"


def test_the_helper_has_an_argument_for_the_span():
    """Else the rule about calls below would ask for something else."""
    arguments = [
        argument.arg
        for node in ast.walk(_trees()[HOUSEHOLD])
        if isinstance(node, ast.FunctionDef) and node.name == HELPER
        for argument in [*node.args.args, *node.args.kwonlyargs]
    ]
    assert [name for name in arguments if "span" in name]


def _strangers(source: str, path: str = "scripts/new.py") -> bool:
    return bool(_household_strangers({path: ast.parse(source)}))


def test_the_scan_sees_these_ways_to_the_old_code():
    names = _names(
        ast.parse(
            "from a import _Calculator as c\nx = b.spouse_excess_path\n"
            "def widow_benefit_path(): pass\n"
            "getattr(d, 'widow_scenario_paths')"
        )
    )
    assert {
        "_Calculator",
        "spouse_excess_path",
        "widow_benefit_path",
        "widow_scenario_paths",
    } <= names
    inside = PACKAGE + "sub/new.py"
    assert _strangers("from populace_dynamics import household")
    assert _strangers("import populace_dynamics.household as h")
    assert _strangers("from populace_dynamics.household import couple_benefit")
    assert _strangers("from .. import household", inside)
    assert _strangers("from ..household import couple_benefit", inside)
    assert _strangers("import_module('populace_dynamics.household')")
    assert _strangers("import_module('.household', 'populace_dynamics')")
    assert _strangers("load(PACKAGE / 'household.py')")
    assert _strangers("import populace_dynamics as p\np.household.couple(1)")
    assert not _strangers("import pandas as p\np.household.couple(1)")
    assert not _strangers(
        "from populace_dynamics.household import survivor_months_early"
    )
    assert not _strangers("household = 3\nframe.household")


HELPED = f"from populace_dynamics.household import {HELPER}"


@pytest.mark.parametrize(
    "source",
    [
        f"{HELPED}\n{HELPER}(63)",
        # A span without its name, or among arguments that one can't read.
        f"{HELPED}\n{HELPER}(63, 72)",
        f"{HELPED}\n{HELPER}(63, **more)",
        f"{HELPED} as early\nearly(63)",
        f"{HELPED}\nlist(map({HELPER}, ages))",
        f"{HELPED}\nearly = {HELPER}",
        # One good call doesn't cover another.
        f"{HELPED}\n{HELPER}(63, span=72) + {HELPER}(63)",
        # Through another module, or as an attribute of one.
        f"from populace_dynamics.other import {HELPER}\n{HELPER}(63)",
        f"from populace_dynamics.other import {HELPER} as early\nearly(63)",
        f"import a\na.{HELPER}(63)",
        f"import a.b\nlist(map(a.b.{HELPER}, ages))",
        f"from populace_dynamics.other import *\nearly = {HELPER}",
    ],
)
def test_the_helper_without_a_span_by_name_is_found(source):
    assert _strangers(source)


@pytest.mark.parametrize(
    "first",
    [
        f"{HELPED} as early",
        f"from .household import {HELPER} as early",
        f"from populace_dynamics.other import {HELPER} as early",
        f"{HELPED}\nearly = {HELPER}",
        f"from populace_dynamics import other\nearly = other.{HELPER}",
        f"import populace_dynamics.other as o\nearly = o.{HELPER}",
        f"def ask():\n    {HELPED} as early\n    return early",
        # The good call in the module itself doesn't make up for it.
        f"{HELPED} as early\nearly(63, survivor_span_months=72)",
    ],
)
def test_no_module_hands_the_helper_on_under_another_name(first):
    # The second module holds no word that the scan looks for.
    second = "from populace_dynamics.first import early\nearly(63)"
    trees = {
        PACKAGE + "first.py": ast.parse(first),
        PACKAGE + "second.py": ast.parse(second),
    }
    assert _household_strangers(trees) == [PACKAGE + "first.py"]


def test_a_module_that_hands_the_helper_on_leaves_the_second_one_in_sight():
    second = f"from populace_dynamics.first import {HELPER}\n{HELPER}(63)"
    trees = {
        PACKAGE + "first.py": ast.parse(HELPED),
        PACKAGE + "second.py": ast.parse(second),
    }
    assert _household_strangers(trees) == [PACKAGE + "second.py"]


@pytest.mark.parametrize(
    "source",
    [
        f"{HELPED}\n{HELPER}(63, span=72)",
        f"{HELPED} as {HELPER}\n{HELPER}(63, survivor_span_months=span)",
        f"import a\na.{HELPER}(63, span=72)",
        f"{HELPED}\nlist(map(lambda age: {HELPER}(age, span=72), ages))",
        # A number that somebody calls the same.
        f"{HELPER} = max(0, 72 - 36)\nreduce({HELPER}={HELPER})",
        f"import a\nfor row in a.rows:\n    print(row.{HELPER})",
        "early(63)",
    ],
)
def test_the_helper_with_its_span_and_other_names_pass(source):
    assert not _strangers(source)
