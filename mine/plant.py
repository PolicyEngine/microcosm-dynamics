"""Plant one fault at a time in a copy, and name the test that sees it first."""
import os
import re
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

E = ("src/populace_dynamics/harness/career_change_score.py", "tests/harness/test_career_change_score.py")
A = ("src/populace_dynamics/award_share_score.py", "tests/test_award_share_score.py")
G = ("src/populace_dynamics/open_population/gate_scoring.py", "tests/open_population/test_gate_scoring.py")
F = [
    (E, "two respondents of a text and a number are one", "return rows[\"person_id\"]\n    source", "return rows[\"person_id\"].astype(str)\n    source"),
    (A, "a refusal beside shares passes for men", "if key in forecast.shares:", "if key in forecast.shares and key[0] == \"female\":"),
    (G, "error before rounding in the critical values", "simulation_error**2,\n                    degrees=plan", "chance.var(axis=-1, ddof=1) / draws,\n                    degrees=plan"),
    (E, "a flag passes as a year of the index", "if _is_flag(year):", "if False:"),
    (A, "a refusal beside shares passes for women", "if key in forecast.shares:", "if key in forecast.shares and key[0] == \"male\":"),
    (G, "critical values before rounding", "len(names),\n                    design_variance,", "len(names),\n                    estimate,"),
]


def one(number):
    (path, test), name, was, new = F[number]
    text = open(path).read()
    if text.count(was) != 1:
        return f"{path[-14:]} {name}: NOT PLANTED ({text.count(was)})"
    top = f"planted/{number}"
    for folder in ("src", "tests", "data"):
        shutil.copytree(folder, f"{top}/{folder}")
    shutil.copy("pyproject.toml", top)
    open(f"{top}/{path}", "w").write(text.replace(was, new))
    skip = ["--deselect", "tests/test_award_share_score.py::test_trend_equals_polyfit"]
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-x", "-p", "no:cacheprovider", "--tb=no", "-rfE", test, *skip],
        cwd=top,
        env={**os.environ, "PYTHONPATH": os.path.abspath(f"{top}/src")},
        capture_output=True,
        text=True,
    )
    failed = re.findall(r"^(?:FAILED|ERROR) \S+?::(\w+)", done.stdout, re.M)
    shutil.rmtree(top)
    word = "caught" if done.returncode == 1 and failed else "SURVIVED"
    return f"{path[-14:-3]} {name}: {word}; {done.stdout.strip().splitlines()[-1][:60]}; {failed[:1]}"


with ThreadPoolExecutor(4) as pool:
    for line in pool.map(one, range(len(F))):
        print(line, flush=True)
