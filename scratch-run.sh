set -uo pipefail
F="src/populace_dynamics/data/family_accuracy.py tests/data/test_family_accuracy.py"
ruff check $F; echo "ruff: $?"
black --check $F; echo "black: $?"
git fetch -q --depth 1 origin 3e8fbaf05bddc77f0bd8fda85fbf8151dcd7896c; echo "fetch: $?"
mkdir -p old; for f in $F; do git show 3e8fbaf05bddc77f0bd8fda85fbf8151dcd7896c:$f > old/$(basename $f); done
python - <<'P'
import ast
def bare(t):
    t = ast.parse(t)
    for n in ast.walk(t):
        if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and ast.get_docstring(n, clean=False) is not None:
            n.body[0].value.value = "D"
    return ast.dump(t)
for f in ("src/populace_dynamics/data/family_accuracy.py", "tests/data/test_family_accuracy.py"):
    a, b = open("old/" + f.split("/")[-1]).read(), open(f).read()
    print("same program:", bare(a) == bare(b), "| same text:", a == b, "| control, one line added:", bare(a) == bare(b + "\nx = 1\n"), f)
P
python -m pytest -q -p no:cacheprovider --tb=short -rs tests/data/test_family_accuracy.py; echo "tests: $?"
