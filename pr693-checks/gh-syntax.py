"""Compare two modules with their older versions as syntax trees.

Run it from the repository's root. Docstrings are left out, and a tree never
holds comments. The value of the table's pin is taken out and shown apart.
Prints one line per result. Exits with 1 if any of them isn't as it should be.
"""

import ast
import hashlib
import sys
from pathlib import Path

OLD = Path(__file__).resolve().parent / "gh-old"
NEW = Path("src/populace_dynamics/data")
TABLE = Path("data/external/psid_yearly_labor_income_v1/fields.json")
PIN = "TABLE_SHA256"
# Each module, how often it sets the pin, and a change that must be seen.
MODULES = (
    (
        "psid_yearly_labor_income.py",
        0,
        "if difference < 0 and bound in",
        "if difference <= 0 and bound in",
    ),
    (
        "psid_yearly_labor_income_registry.py",
        1,
        "if type(wave) is not int or",
        "if type(wave) is int or",
    ),
)
WITH_DOCSTRING = (
    ast.Module,
    ast.ClassDef,
    ast.FunctionDef,
    ast.AsyncFunctionDef,
)


def code(text):
    """Return the tree without docstrings and pins, and the pins."""
    tree, pins = ast.parse(text), []
    for node in ast.walk(tree):
        if isinstance(node, WITH_DOCSTRING):
            if ast.get_docstring(node, clean=False) is not None:
                node.body = node.body[1:]
        elif isinstance(node, ast.Assign):
            if [getattr(name, "id", None) for name in node.targets] == [PIN]:
                pins.append(ast.literal_eval(node.value))
                node.value = ast.Constant(value="the pin")
    return ast.dump(tree), pins


def main():
    results = []

    def say(what, good):
        results.append(good)
        print(f"{what}: {'ok' if good else 'WRONG'}", flush=True)

    for name, count, before, after in MODULES:
        old = (OLD / name).read_text(encoding="utf-8")
        new = (NEW / name).read_text(encoding="utf-8")
        (old_code, old_pins), (new_code, new_pins) = code(old), code(new)
        say(f"{name}, the files differ", old != new)
        say(f"{name}, the code is the same", old_code == new_code)
        say(f"{name}, pins found", len(old_pins) == len(new_pins) == count)
        for one, two in zip(old_pins, new_pins, strict=False):
            print(f"{name}, old pin {one}")
            print(f"{name}, new pin {two}")
            found = hashlib.sha256(TABLE.read_bytes()).hexdigest()
            say(f"{name}, the new pin is the table's", two == found)
            say(f"{name}, the pin has changed", one != two)
        once = new.count(before) == 1
        changed, _ = code(new.replace(before, after))
        say(f"{name}, control must differ", once and changed != old_code)
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
