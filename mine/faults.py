"""Put each fault into the module, run the named test, and take it out again."""

import re
import subprocess
import sys
from pathlib import Path

MODULE = Path("src/populace_dynamics/labor_alignment.py")
CLEAN = MODULE.read_text()
FAULTS = [
    (
        "BRIEF 1: gen_earn_w4 written too",
        "three_years",
        [
            (
                "            out[name] = held\n",
                "            out[name] = held\n"
                '            out["gen_earn_w4"] = held\n',
            )
        ],
    ),
    (
        "BRIEF 2: factor taken before people move",
        "one_factor_scales_pay",
        [
            (
                "            factor, final = _scale(moved, weights, target)\n",
                "            factor, _ = _scale(drawn, weights, target)\n"
                "            final = {i: y * factor for i, y in moved.items()}\n",
            )
        ],
    ),
    (
        "BRIEF 3: order by chance alone",
        "chance_minus_uniform and 5.5",
        [("return self.uniform - self.chance,", "return -self.chance,")],
    ),
    (
        "BRIEF 4: unknown people counted as not working",
        "unknown_people_stay_unknown",
        [
            (
                'unknown = [person for person in people if person.standing == "unknown"]',
                "unknown = []",
            ),
            (
                'known = [person.standing != "unknown" for person in people]',
                "known = [True for person in people]",
            ),
        ],
    ),
    (
        "BRIEF 5: odd year's factor written into the frame",
        "three_years",
        [
            ("    if result.year % 2:\n", "    if False:\n"),
            ("        if year % 2 == 0:\n", "        if True:\n"),
        ],
    ),
    ("refresh state kept", "", [("state[moved] = np.nan", "pass")]),
    ("law's domain ignored", "", [("if outside.any():", "if False:")]),
    ("starts not compared", "", [("if not frame.equals(opening):", "if False:")]),
    ("first target's own year not compared", "", [("if year <= first_target and", "if year < first_target and")]),
    ("uniforms not compared", "", [("if any(mine[i] != theirs[i] for i in mine.keys() & theirs.keys()):", "if False:")]),
    ("availability not compared", "", [("if apart.any():", "if False:")]),
    ("zero beside unknown people called known", "", [("                        and unknown[label] == 0,\n", "                        and available,\n")]),
    ("fewest moves ignored", "", [("abs(k - drawn), total > goal", "0, total > goal")]),
    ("state of gen_earn_w2 not checked", "", [("if (held[changed] != before[changed]).any():", 'if name == "earnings" and (held[changed] != before[changed]).any():')]),
    ("rows left in their order", "", [("order = sorted(range(len(rows)), key=lambda row: rows[row].person_id)", "order = list(range(len(rows)))")]),
    ("ties by the highest ID", "", [("self.chance, self.person_id", "self.chance, -self.person_id")]),
    ("unaligned run given the targets", "", [("_draw_year(draw, frame, year, untargeted)", "_draw_year(draw, frame, year, targets)")]),
    ("fixed workers left out", "", [("stay = [person for person in before if not person.movable]", "stay = []")]),
    ("weights not matched", "", [("if not np.array_equal(\n        _floats(frame[\"weight\"]", "if False and not np.array_equal(\n        _floats(frame[\"weight\"]")]),
    ("average's tolerance ignored", "", [("if distance > Fraction(target.tolerance):", "if False:")]),
    ("write_back stores the factor always", "", [('"pay_after" if factor_in_state else "pay"', '"pay_after"')]),
    ("kept frames not copied", "", [("draw(frame.copy(), year)", "draw(frame, year)"), ("return drawn.copy(), result", "return drawn, result")]),
]


def run(words):
    command = [sys.executable, "-m", "pytest", "-q", "--tb=line", "-p", "no:cacheprovider", "tests/test_labor_alignment.py"]
    done = subprocess.run(command + (["-k", words] if words else []), capture_output=True, text=True)
    names = sorted(set(re.findall(r"^FAILED \S+::(\S+)", done.stdout, re.M)))
    errors = re.findall(r"^E?\s*(?:/\S+?)?(\S+\.py:\d+: .{0,110})", done.stdout, re.M)
    return done.returncode, names, errors, done.stdout.strip().splitlines()[-1:]


bad = 0
for name, words, edits in FAULTS:
    text = CLEAN
    for old, new in edits:
        if text.count(old) != 1:
            print("NOT PLANTED", name, "|", text.count(old), "|", old)
            bad += 1
            break
        text = text.replace(old, new)
    else:
        if words:
            code, names, _, last = run(words)
            if code or not last or " passed" not in last[0]:
                print("CLEAN MODULE FAILS", name, last)
                bad += 1
        MODULE.write_text(text)
        code, names, errors, last = run(words)
        MODULE.write_text(CLEAN)
        caught = code == 1 and names
        bad += not caught
        print("caught" if caught else "MISSED", "|", name, "|", ", ".join(names)[:300], "|", (errors or last or [""])[0][-160:])
code, names, _, last = run("")
print("clean again:", code, last)
sys.exit(bool(bad or code))
