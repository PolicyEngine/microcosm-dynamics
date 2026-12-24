"""Is the code the same but for its docstrings? Compares the two syntax trees."""
import ast
import sys
from pathlib import Path


def bare(path):
    tree = ast.parse(Path(path).read_text())
    for node in ast.walk(tree):
        body = getattr(node, "body", None)
        if isinstance(node, (ast.Module, ast.FunctionDef)) and ast.get_docstring(node) is not None:
            node.body = body[1:]
    return ast.dump(tree)


print("the same code but for docstrings:", bare(sys.argv[1]) == bare(sys.argv[2]))
