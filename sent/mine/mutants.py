"""Plant one fault at a time in a module, in memory, and run its test file.

usage: mutants.py SECONDS missed|rest|narrow|seeds ct|sg [FIRST [LAST]]
missed: the changes that a test should notice. rest: the others. narrow: the
changes about the long double, with one of eight bytes put in its place.
Each fault gets a forked child of its own. Nothing is written but one line a
fault in results-KIND-MODULE.txt; a later call goes on where the last stopped.
"""
import ast, copy, os, re, select, signal, sys, tempfile, time, types
from pathlib import Path

import numpy as np

W = Path(__file__).resolve().parents[1]
SRC = W / "in/src/populace_dynamics/group_breakdowns"
FILES = {"ct": ("compared_tables", W / "out/test_compared_tables.py"),
         "sg": ("source_groups", W / "out/test_source_groups.py")}
WORKERS = 4
SWAP = {ast.Lt: ast.LtE, ast.LtE: ast.Lt, ast.Gt: ast.GtE, ast.GtE: ast.Gt, ast.Eq: ast.NotEq,
        ast.NotEq: ast.Eq, ast.In: ast.NotIn, ast.NotIn: ast.In, ast.Is: ast.IsNot, ast.IsNot: ast.Is}
OPS = {ast.Add: ast.Sub, ast.Sub: ast.Add, ast.Mult: ast.Add, ast.FloorDiv: ast.Mult, ast.Pow: ast.Mult,
       ast.BitOr: ast.BitAnd, ast.BitAnd: ast.BitOr}


def auto(source, wanted):
    """(label, new source) for each small change of one node that is wanted."""
    seen = {}
    tree = ast.parse(source)
    skip = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.ClassDef, ast.Module)) and ast.get_docstring(node):
            skip.add(id(node.body[0].value))
        if isinstance(node, ast.JoinedStr):
            skip.update(id(n) for n in ast.walk(node))
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") in ("_require", "_check"):
            for arg in node.args[1:]:
                skip.update(id(n) for n in ast.walk(arg))
        if isinstance(node, ast.arg) and node.annotation or isinstance(node, ast.AnnAssign):
            skip.update(id(n) for n in ast.walk(node.annotation))
    nodes = [n for n in ast.walk(tree) if id(n) not in skip]
    for i, node in enumerate(ast.walk(tree)):
        if id(node) in skip or not hasattr(node, "lineno"):
            continue
        before = ast.unparse(node)
        for what, change in changes(node):
            label = f"L{node.lineno} {what}: {' '.join(before.split())[:110]}"
            seen[label] = seen.get(label, 0) + 1
            label = f"{label} #{seen[label]}"
            if label not in wanted:
                continue
            twin = copy.deepcopy(tree)
            target = next(n for j, n in enumerate(ast.walk(twin)) if j == i)
            new = change(target)
            if new is not None and new is not target:
                class Swap(ast.NodeTransformer):
                    def visit(self, n):
                        return new if n is target else self.generic_visit(n)
                twin = Swap().visit(twin)
            ast.fix_missing_locations(twin)
            yield label, ast.unparse(twin)


def const(value):
    return ast.Constant(value)


def changes(node):
    if isinstance(node, ast.Compare):
        for k, op in enumerate(node.ops):
            def f(n, k=k, op=op):
                n.ops[k] = SWAP[type(op)]()
                return n
            yield f"op{k}", f
    if isinstance(node, ast.BoolOp):
        def f(n):
            n.op = ast.Or() if isinstance(n.op, ast.And) else ast.And()
            return n
        yield "and-or", f
        for k in range(len(node.values)):
            def g(n, k=k):
                del n.values[k]
                return n if len(n.values) > 1 else n.values[0]
            yield f"without part {k}", g
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, ast.Not):
        yield "not", lambda n: n.operand
    if isinstance(node, ast.BinOp) and type(node.op) in OPS:
        def f(n):
            n.op = OPS[type(n.op)]()
            return n
        yield "arith", f
    if isinstance(node, ast.IfExp):
        yield "always", lambda n: n.body
        yield "never", lambda n: n.orelse
    if isinstance(node, ast.If):
        def t(n):
            n.test = const(True)
            return n
        def u(n):
            n.test = const(False)
            return n
        yield "if always", t
        yield "if never", u
    if isinstance(node, ast.Call) and getattr(node.func, "id", "") in ("_require", "_check"):
        def f(n):
            n.args[0] = const(True)
            return n
        yield "no check", f
    if isinstance(node, ast.Expr) and isinstance(node.value, ast.Call) and getattr(node.value.func, "id", "") not in ("_require", "_check"):
        yield "not called", lambda n: ast.Pass()
    if isinstance(node, ast.Constant):
        if isinstance(node.value, bool):
            yield "flip", lambda n: const(not n.value)
        elif isinstance(node.value, int):
            yield "+1", lambda n: const(n.value + 1)
            yield "-1", lambda n: const(n.value - 1)
        elif isinstance(node.value, str):
            yield "text", lambda n: const(n.value + "x")
    if isinstance(node, ast.comprehension) and node.ifs:
        def f(n):
            n.ifs = []
            return n
        yield "no filter", f


def listed(short, kind, source):
    """(label, new source) for each change of missed.py of this kind."""
    sys.path.insert(0, str(W / "trials"))
    import missed
    first = int(sys.argv[4]) if kind == "rest" and len(sys.argv) > 4 else 0
    def fits(number):
        if number < first:
            return False
        if kind == "narrow":
            return number in missed.NARROW
        return (number in missed.CAUGHT) == (kind == "missed")
    for module, numbers, name, old, new in missed.TEXT:
        if module == short and fits(int(numbers.split()[0])):
            assert source.count(old) == 1, name
            yield f"{numbers} {name}", source.replace(old, new)
    wanted = {label: n for module, n, label in missed.LABELS if module == short and fits(n)}
    for label, text in auto(source, wanted):
        yield f"{wanted.pop(label)} {label}", text
    assert not wanted, wanted


class LongDouble(np.float64):
    """A long double of eight bytes, as some computers have."""


def install(name, source):
    path = SRC / f"{name}.py"
    full = f"populace_dynamics.group_breakdowns.{name}"
    module = types.ModuleType(full)
    module.__file__ = str(path)
    module.__package__ = "populace_dynamics.group_breakdowns"
    sys.modules[full] = module
    setattr(sys.modules["populace_dynamics.group_breakdowns"], name, module)
    exec(compile(source, str(path), "exec"), module.__dict__)


class First:
    def __init__(self):
        self.failed, self.passed = [], 0
    def pytest_runtest_logreport(self, report):
        if report.failed:
            text = str(report.longrepr).splitlines()
            self.failed.append((report.nodeid.split("::")[-1], text[-1] if text else ""))
        elif report.when == "call" and report.passed:
            self.passed += 1
    def pytest_collectreport(self, report):
        if report.failed:
            self.failed.append(("collection", str(report.longrepr).splitlines()[-1]))


def too_long(*_):
    raise TimeoutError("this test does not end")


def child(name, source, test, stop, seconds, narrow):
    import pytest
    null = os.open(os.devnull, os.O_WRONLY)
    os.dup2(null, 1), os.dup2(null, 2)
    signal.signal(signal.SIGALRM, too_long)
    signal.alarm(seconds)
    if narrow:
        np.longdouble = LongDouble
    try:
        install(name, source)
    except BaseException as error:
        return f"import: {type(error).__name__}"
    seen = First()
    args = ["-q", "-p", "no:cacheprovider", "-o", "tmp_path_retention_policy=none", "--assert=plain", "--tb=line", str(test)]
    pytest.main(args + (["-x"] if stop else []), plugins=[seen])
    if not seen.failed:
        return f"SURVIVED ({seen.passed} passed)" if seen.passed else "NOTHING RAN"
    where = "; ".join(sorted({f"{a} <{b[-150:]}>" for a, b in seen.failed}))
    return f"caught by {where}"


def main():
    limit, kind = time.monotonic() + float(sys.argv[1]), sys.argv[2]
    short = sys.argv[3]
    name, test = FILES[short]
    source = (SRC / f"{name}.py").read_text()
    if kind == "seeds":
        faults = [(f"seed {n}", source) for n in range(int(sys.argv[4]), 1 + int(sys.argv[5]))]
    else:
        faults = [("control", source), *listed(short, kind, source)]
    out = W / f"trials/results-{kind}-{short}.txt"
    done = {line.split(" => ")[0] for line in out.read_text().splitlines()} if out.exists() else set()
    import numpy, pandas, pytest  # noqa: before the forks
    import populace_dynamics.estimates.group_breakdown, populace_dynamics.group_breakdowns  # noqa
    todo = [(label, text) for label, text in faults if label not in done]
    total, running, count = len(todo), {}, 0
    with out.open("a") as log:
        while running or (todo and time.monotonic() < limit):
            while todo and len(running) < WORKERS and time.monotonic() < limit:
                label, text = todo.pop(0)
                r, w = os.pipe()
                pid = os.fork()
                if not pid:
                    os.close(r)
                    os.environ["TMPDIR"] = tempfile.mkdtemp()
                    tempfile.tempdir = None
                    path = test
                    if kind == "seeds":
                        n = label.split()[1]
                        path = Path(os.environ["TMPDIR"]) / f"seed{n}" / test.name
                        path.parent.mkdir()
                        path.write_text(re.sub(r"\[2376621269, (\d)\]", rf"[{n}, \1]", test.read_text()))
                    try:
                        seconds = 40 if "L407" in label else 240
                        said = child(name, text, path, kind != "seeds", seconds, kind == "narrow")
                    except BaseException as error:
                        said = f"driver: {error!r}"
                    os.write(w, said.encode()[:4000])
                    os._exit(0)
                os.close(w)
                running[r] = (pid, label)
            for r in select.select(list(running), [], [], 1)[0]:
                said = os.read(r, 5000).decode()
                pid, label = running.pop(r)
                os.close(r)
                os.waitpid(pid, 0)
                log.write(f"{label} => {said or 'HUNG or died'}\n")
                log.flush()
                count += 1
    print(f"{kind} {short}: {count} done now, {total - count} left")


if __name__ == "__main__":
    main()
