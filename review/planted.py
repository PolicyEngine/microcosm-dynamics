"""One or more mistakes for each point of the rule. Which tests notice them?

    python planted.py TOP OUT SECONDS   TOP is the project's folder
"""
import os
import re
import shutil
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

PROGRAM = "src/populace_dynamics/group_breakdowns/compared_run.py"
SCRIPT = "scripts/run_compared_groups_registered.py"
TESTS = "tests/group_breakdowns/test_compared_run.py"
QUICK = "rule_ or same_ or one_feature or recount or public_check or first_step or without_a_fifth or both_poverty"
BEFORE = "bit_change or age_row_change or poverty_both or unexplained or without_a_reason"
M = [
    # Labels stay right, but a row holds other people than its label says.
    ("1 schooling, step 3", '{"0–15": 2, "16+": 1}', '{"0–15": 1, "16+": 2}'),
    ("1 labor years, step 2", '{"Under 30": 2, "30–34": 1, "35+": 1}', '{"Under 30": 1, "30–34": 2, "35+": 1}'),
    ("1 labor years, step 3", '{"Under 30": 2, "30+": 2}', '{"Under 30": 1, "30+": 3}'),
    ("1 race, step 2", '{"White": 1, "Black": 1, "Hispanic or other": 2}', '{"White": 1, "Black": 2, "Hispanic or other": 1}'),
    ("1 marital status, step 2", '{"Married": 1, "Widowed": 1, "Divorced or never married": 2}', '{"Married": 1, "Widowed": 2, "Divorced or never married": 1}'),
    ("1 ages, step 2", '{"50–64": 2, "65–69": 1, "70–79": 1, "80+": 1}', '{"50–64": 1, "65–69": 2, "70–79": 1, "80+": 1}'),
    ("1 ages, step 3", '{"50–64": 2, "65+": 3}', '{"50–64": 1, "65+": 4}'),
    ("1 fifths, step 3", '{"Lowest two fifths": 2, "Highest three fifths": 3}', '{"Lowest two fifths": 1, "Highest three fifths": 4}'),
    ("2 error and gap swapped", '_spread_name(block.table): beside(e.spread),\n                    "half_sample_gap": beside(e.gap),', '_spread_name(block.table): beside(e.gap),\n                    "half_sample_gap": beside(e.spread),'),
    ("2 first result twice", "for s in COLUMNS[table]\n                            ),", "for s in COLUMNS[table][:1] * len(COLUMNS[table])\n                            ),"),
    ("3 uncounted people get a row", "codes[_members(row, parts[group]) & counted] = name", "codes[_members(row, parts[group])] = name"),
    ("4 families of all draws together", "self.frame.family_unit_id[selected].nunique()", "self.frame.family_unit_id[mask].nunique()"),
    ("4 only the first draw", "for domain in self.domains:\n            selected", "for domain in self.domains[:3]:\n            selected"),
    ("5 only those whom the cut makes poor", "moves = [after & ~before, before & ~after]", "moves = [after & ~before] * 2"),
    ("5 cases of the first column only", "for value in self.events),", "for value in self.events[:1]),"),
    ("6 own row by people alone", "breakdown.without is not None and _enough(numbers[WITHOUT,])", "breakdown.without is not None and all(\n            c.people >= 100 for c in numbers[WITHOUT,]\n        )"),
    ("7 a joined row after an own one", "for step in list(breakdown.rows(apart))[first:]:", "for step in [*breakdown.rows(apart), *breakdown.rows(False)][first:]:"),
    ("8 no cases in the second try", "return replace(self, events=self.events[:1], moves=())", "return replace(self, events=(), moves=())"),
    ("8 second try keeps the moves", "return replace(self, events=self.events[:1], moves=())", "return replace(self, events=self.events[:1])"),
    ("9 first draw's people", "people=_round_people(_least(cell.counts))", "people=_round_people(cell.counts[0].people)"),
    ("9 percent cut off", '"percent": _round(e.value, 1)', '"percent": _round(int(e.value * 10) / 10, 1)'),
    ("10 zero for a missing number", "return NOT_AVAILABLE if value is None else _round(value, 2)", "return 0.0 if value is None else _round(value, 2)"),
    ("10 closed in one table only", "if breakdown.group in closed", "if table != T21 and breakdown.group in closed"),
    ("11 half of the people, not of the weight", "weights = self.frame.weight.to_numpy()", "weights = np.ones(len(self.frame))"),
    ("11 half in the first draw", "for counted in self.counted:\n            everybody", "for counted in self.counted[:1]:\n            everybody"),
    ("11 marital rows say post hoc", "copied = self.group in COPIED and count == 1", "copied = self.group in COPIED - {MARITAL} and count == 1"),
    ("one feature: own fifths by shared pay", 'value = "own" if group == OWN else "shared"', 'value = "shared"'),
    ("same rounding: one decimal beside", "return NOT_AVAILABLE if value is None else _round(value, 2)", "return NOT_AVAILABLE if value is None else _round(value, 1)"),
    ("recount: first draw only", "for number in np.unique(draw):", "for number in np.unique(draw)[:1]:"),
    ("recount: no cases", "draws.append(counts.before_the_cut() if table_19_alone else counts)", "draws.append(replace(counts, events=(), moves=()))"),
    ("public check: parsed, not the text", "_require(text == file_text(anew),", "_require(document == anew,"),
    ("public check: own row may be missing", "for apart in (False, True)[: 2 if self.without else 1]:\n            yield from self.rows(apart)", "for apart in (False, True)[: 2 if self.without else 1]:\n            yield from self.rows(apart)\n            if apart:\n                yield from (step[:-1] for step in self.rows(True))"),
    ("before: everybody isn't compared", "if group in COPIED:\n                    cell", "if group in COPIED - {TOTAL}:\n                    cell"),
    ("before: sex by marital status isn't compared", '    "boomers_gender_marital",\n    RECEIVING,', "    RECEIVING,"),
    ("before: no reason needed", "if group in (SHARED, COUPLE):\n                _check_reasons", "if group in ():\n                _check_reasons"),
    ("script: no recount", "                cr.recount(document, results)\n", "", SCRIPT),
    ("script: another text", "text = cr.file_text(document)", 'text = cr.file_text(document) + " "', SCRIPT),
]


FIRST = int(os.environ.get("FIRST", 0))


def main(top, out, seconds):
    top, out = Path(top).resolve(), Path(out).resolve()
    start = time.time()

    def run(where, words):
        env = os.environ | dict(PYTHONPATH=str(where / "src"), PYTHONDONTWRITEBYTECODE="1", OMP_NUM_THREADS="1")
        command = [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:warnings", "-p", "no:xdist", "--tb=no", "-rfE", *(["-x"] if words else []), TESTS]
        try:
            done = subprocess.run(command + (["-k", words] if words else []), cwd=where, env=env, capture_output=True, text=True, timeout=400)
        except subprocess.TimeoutExpired:
            return [], "too long"
        found = re.findall(r"^(?:FAILED|ERROR) (\S+)", done.stdout, re.M)
        failed = sorted({re.sub(r"\[.*", "", x.split("::")[-1]) for x in found})
        return failed, done.stdout.strip().splitlines()[-1]

    def one(item):
        name, old, new, *rest = item if item else ("the copy without a mistake", "", "")
        if time.time() - start > seconds:
            return name, "no time", ""
        where = out / re.sub(r"\W+", "_", name)
        shutil.copytree(top, where, ignore=shutil.ignore_patterns("review", ".git", "runs"))
        path = where / (rest[0] if rest else PROGRAM)
        text = path.read_text()
        if item:
            if text.count(old) != 1:
                return name, f"found {text.count(old)} times", ""
            path.write_text(text.replace(old, new))
        words = "guide or final_check or interrupted" if rest else BEFORE if name.startswith("before") else QUICK
        failed, last = run(where, words)
        stage = "quick"
        shutil.rmtree(where)
        return name, stage, f"{len(failed)} fail: " + ", ".join(x.removeprefix("test_") for x in failed[:5]) if failed else f"NOTHING NOTICES ({last})"

    # The first eleven ran before.
    with ThreadPoolExecutor(1) as pool:
        for name, stage, found in pool.map(one, [*M[FIRST:], None]):
            print(f"{name} | {stage} | {found}", flush=True)
    print("seconds", round(time.time() - start))


if __name__ == "__main__":
    main(sys.argv[1], sys.argv[2], float(sys.argv[3]))
