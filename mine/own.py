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
    (E, "only the first row is searched for flags", "map(_is_flag, values)", "map(_is_flag, values[:1])"),
    (E, "a flag passes as a year of the index", "if _is_flag(year):", "if False:"),
    (E, "weights cut in the covariance", "(y - end[\"mean\"]), weights=weight", "(y - end[\"mean\"]), weights=weight.astype(int)"),
    (E, "weights cut in the ranks", "weighted_spearman(x, y, weight)", "weighted_spearman(x, y, weight.astype(int))"),
    (E, "weights under 1 left out", "rows[rows[\"weight\"] > 0]", "rows[rows[\"weight\"] >= 1]"),
    (E, "people counted by row", "rows[\"respondent\"].nunique()", "len(rows)"),
    (A, "the last year may lie among the years", "if last_year_used >= min(years):", "if last_year_used >= max(years):"),
    (A, "the last row seen counts as the last year", "last[sex] = max(year, last.get(sex, year))", "last[sex] = year"),
    (A, "too small a sum passes", "if abs(total - 1) > _FLOAT_ROUNDING:", "if total - 1 > _FLOAT_ROUNDING:"),
    (A, "the mean counts rows without a score", "sum(misplaced) / len(misplaced)", "sum(misplaced) / len(rows)"),
    (A, "only men's schedule years are checked", "year = _whole_year(key)", "year = _whole_year(key) if sex == \"male\" else key"),
    (A, "a refusal beside shares passes for women", "if key in forecast.shares:", "if key in forecast.shares and key[0] == \"male\":"),
    (G, "one seed draw too few", "draws, repeats = seed_repeats + 1,", "draws, repeats = seed_repeats,"),
    (G, "critical values before rounding", "len(names),\n                    design_variance,", "len(names),\n                    estimate,"),
    (G, "each profile has errors of its own", "run = truth[:, None] + error[..., None]", "run = truth[:, None] + rng.permutation(error)[..., None]"),
    (G, "a planned 0 passes under a log ratio", "(log & (value <= 0))", "(log & (value < 0))"),
    (G, "noise is read in its own order", "        .set_index(\"cell\")\n        .reindex(names)\n", "        .set_index(\"cell\")\n"),
    (G, "room from the reference alone", "np.maximum(np.abs(run), np.abs(reference)[:, None])", "(0 * np.abs(run) + np.abs(reference)[:, None])"),
    (G, "a still seed gate counts as outside", "verdicts[(kept[\"seed\"] == 0).all(axis=(1, 2))] = \"too_imprecise\"", "verdicts[(kept[\"seed\"] == 0).all(axis=(1, 2))] = \"outside\""),
    (G, "reference variance left out of the power's bounds", "design_variance,\n                reference,\n", "design_variance,\n                0 * reference,\n"),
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
