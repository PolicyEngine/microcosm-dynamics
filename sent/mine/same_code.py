"""Is the module's code, without its docstrings, the one that ran before?"""

import ast
import sys


def code(name):
    tree = ast.parse(open(name).read())
    for node in ast.walk(tree):
        if ast.get_docstring(node) if isinstance(node, (ast.Module, ast.FunctionDef, ast.ClassDef)) else None:
            node.body = node.body[1:]
    return ast.dump(tree)


same = code(sys.argv[1]) == code(sys.argv[2])
print("the same code:", same)
sys.exit(not same)
