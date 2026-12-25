"""Plant one mistake at a time in a copy of the program, and see which tests fail."""
import os, re, shutil, subprocess, sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path.cwd()
PROGRAM = "src/populace_dynamics/group_breakdowns/compared_run.py"
TESTS = "tests/group_breakdowns/test_compared_run.py"
SCRIPT = "scripts/run_compared_groups_registered.py"
TEXT = (ROOT / PROGRAM).read_text()
SCRIPT_TEXT = (ROOT / SCRIPT).read_text()
# Without the recount and the public check, only the test itself can catch.
BARE = [
    ('"""Count the people behind each printed row afresh, before writing."""\n', '"""Off."""\n    return\n'),
    ('"""Check a finished file from its text alone. Anybody can run this."""\n', '"""Off."""\n    return\n'),
]
OWN = '    Breakdown("Own earnings", OWN, _FIFTHS, "no fifth", 2),\n'
SMALL = '            self.people < 100\n'
FAMILIES = "self.families is not None and self.families < 50"
MASK = '                    mask = assignment.mask(group, f"row_{i}")\n'
CODES = "        frame[group] = codes\n"
PEOPLE = "people=_round_people(_least(cell.counts)),"
PERCENT = '"percent": _round(e.value, 1),'
FOUND = "            chosen[group] = found\n"
STEPS = "list(breakdown.rows(apart))[first:]"
AVERAGE = '''    n = len(counts)
    mean = replace(
        counts[0],
        people=sum(c.people for c in counts) // n,
        families=counts[0].families and sum(c.families for c in counts) // n,
    )
    return not mean.small()
'''
SEXES = "".join(f'"{s}: {m}": 1, ' for s in ("Women", "Men") for m in ("married", "widowed", "divorced", "never married"))
M = {
    "test_rule_01_tables": {
        "shared earnings back in test 2": [(OWN, OWN + '    Breakdown("Shared earnings", COUPLE, _FIFTHS, "no fifth", 2),\n')],
        "two breakdowns swapped": [("    T19: _BOOMERS,\n    T21: _BOOMERS,\n", "    T19: (_BOOMERS[0], _BOOMERS[2], _BOOMERS[1], *_BOOMERS[3:]),\n    T21: (_BOOMERS[0], _BOOMERS[2], _BOOMERS[1], *_BOOMERS[3:]),\n")],
        "one label changed": [('{"0–11": 1, "12+": 2}', '{"0–11": 1, "12 or more": 2}')],
    },
    "test_rule_02_columns": {
        "Tables 19 and 21 swapped": [("    T19: (gb.POVERTY_RATE_CURRENT_LAW,),\n    T21: (gb.POVERTY_RATE_PROPOSAL,),\n", "    T21: (gb.POVERTY_RATE_CURRENT_LAW,),\n    T19: (gb.POVERTY_RATE_PROPOSAL,),\n")],
        "options 2, 3, 4, 5": [('("option_3", "option_2", "option_5", "option_4")', '("option_2", "option_3", "option_4", "option_5")')],
    },
    "test_rule_03_everybody_once": {
        "people without a group dropped": [("parts, copied = (*parts, WITHOUT), False", "copied = False")],
        "a Total row": [("    if block.under_half:\n        item", '    item["rows"].append(dict(item["rows"][0], label="Total"))\n    if block.under_half:\n        item')],
        "somebody in two rows": [(MASK, MASK + "                    if i == 1:\n                        first = np.flatnonzero(cells[0].mask)[0]\n                        mask = mask.copy()\n                        mask[first] = True\n")],
    },
    "test_rule_04_enough_people": {
        "99 people pass": [(SMALL, SMALL.replace("100", "99"))],
        "49 families pass": [(FAMILIES, FAMILIES.replace("50", "49"))],
        "the average draw decides": [("    return not any(c.small() for c in counts)\n", AVERAGE)],
        "a benefit under both isn't counted": [("for draw in draws for m in masks)", "for draw in draws for m in masks[:2])")],
        "an empty row passes": [(SMALL, SMALL.replace("self", "0 < self")), (FAMILIES, "self.families is not None and 0 < self.families < 50")],
    },
    "test_rule_05_enough_cases": {
        "9 poor pass": [("            *self.events,\n", "            *(v for v in self.events if v != 9),\n")],
        "9 who aren't poor pass": [("            *(self.people - value for value in self.events),\n", "            *(self.people - v for v in self.events if self.people - v != 9),\n")],
        "the 7 new ones pass": [("            *self.moves,\n", "")],
        "0 poor fails": [("0 < value < 10 for value in few", "0 <= value < 10 for value in few")],
    },
    "test_rule_06_without_a_group": {
        "they join the wrong row": [(OWN, OWN.replace("2)", "0)"))],
        "the label is silent if there's nobody": [(FOUND, '            if not any(c.people for c in counts[WITHOUT,]):\n                found = found[0], [replace(r, label=r.label.split(", or ")[0]) for r in found[1]]\n' + FOUND)],
        "step 1 with one unknown sex": [("        first = 1\n", "        first = 0\n")],
    },
    "test_rule_07_merging": {
        "step 2 skipped": [(STEPS, "[s for i, s in enumerate(breakdown.rows(apart)) if i != 1 and i >= first]")],
        "only the small row merged": [('"Middle fifth": 1, "Highest two fifths": 2}', '"Middle fifth": 1, "Fourth fifth": 1, "Highest fifth": 1}')],
        "the last passing step taken": [(STEPS, STEPS + "[::-1]")],
    },
    "test_rule_08_no_step": {
        "no second try": [("        tries.append(([T19], alone))\n", "        pass\n")],
        "Table 21 after the second try": [("([T19], alone)", "(tables, alone)")],
        "a failing step 3 printed": [("                return shown, step\n    return None\n", "                return shown, step\n    return tables, step\n")],
    },
    "test_rule_09_rounding": {
        "125 people print 100": [("(count + 25) // 50 * 50", "round(count / 50) * 50")],
        "rounded twice": [("round(float(value), places) + 0.0", "round(round(float(value), places + 1), places) + 0.0")],
        "minus zero": [("round(float(value), places) + 0.0", "round(float(value), places)")],
    },
    "test_rule_10_not_printed": {
        "the breakdown is missing": [("        groups[block.table].append(_public_block(block))\n", "        if block.cells:\n            groups[block.table].append(_public_block(block))\n")],
        "the sentence names the row": [("return item | dict(not_printed=NOT_PRINTED)", 'return item | dict(not_printed=f"{NOT_PRINTED} The row: {next(block.breakdown.rows())[0].label}.")')],
        "an empty percent": [("        if any(e.value is None for cell in cells for e in cell.estimates)\n", "        if False\n"), (PERCENT, '"percent": None if e.value is None else _round(e.value, 1),')],
    },
    "test_rule_11_fixed_words": {
        "a merged row from the blind test": [("copied = self.group in COPIED and count == 1", "copied = self.group in COPIED")],
        "under half, with 51 percent": [("lacking > 0.5", "lacking > 0.485")],
        "the left-out parts change": [("for part, reason in LEFT_OUT\n", 'for part, reason in LEFT_OUT[: 5 if "not_printed" in str(groups) else 6]\n')],
    },
    "test_same_people_in_every_table": {
        "B covers only people with a fifth": [(CODES, "        if group == SHARED:\n            codes[parts[group][WITHOUT]] = None\n" + CODES)],
        "one table leaves out one person": [(CODES, "        if group == AGE:\n            codes[np.flatnonzero(counted)[0]] = None\n" + CODES)],
        "people paid only after the change aren't counted": [("tuple(draw & (masks[0] | masks[1]) for draw in draws)", "tuple(draw & masks[0] for draw in draws)")],
        "Table 21 without the poor of Table 19": [(MASK, MASK + "                    if table == T21:\n                        mask = mask & ~pop.frame.poor_baseline.to_numpy(bool)\n")],
    },
    "test_one_feature_per_table": {
        "sex by marital status back": [(OWN, '    Breakdown("Sex by marital status", "boomers_gender_marital", ({' + SEXES + '},), "not known", 7),\n' + OWN)],
        "fifths split by age": [(CODES, "        if group == SHARED:\n            codes[(codes == \"row_0\") & (pop.frame.age > 70).to_numpy()] = \"row_1\"\n" + CODES)],
    },
    "test_same_rounding_everywhere": {
        "Table 21 has two decimals": [(PERCENT, '"percent": _round(e.value, 2 if block.table == T21 else 1),')],
        "people by age to the nearest 10": [(PEOPLE, "people=(int(round(_least(cell.counts), -1)) if block.breakdown.group == AGE else _round_people(_least(cell.counts))),")],
        "blind rows keep their exact counts": [(PEOPLE, "people=(_least(cell.counts) if cell.row.source == BLIND else _round_people(_least(cell.counts))),")],
        "test 4 keeps its source's decimals": [(PERCENT, '"percent": e.value if block.table == T6 else _round(e.value, 1),')],
    },
    "test_recount_same_set_of_people": {
        "one person exchanged for another": [(CODES, "        if group == SHARED and not counted.all():\n            draw = pop.frame.draw.to_numpy()\n            out = np.flatnonzero(~counted)[0]\n            inside = np.flatnonzero(counted & (draw == draw[out]))[0]\n            codes[out], codes[inside] = codes[inside], None\n" + CODES)],
        "the recount compares numbers alone": [("_require(set(people) == everybody,", "_require(len(set(people)) == len(everybody),")],
    },
    "test_recount_stops_small_rows_and_other_numbers": {
        "the recount skips the limits": [('                _require(_enough(draws), "small row")\n', "")],
        "the recount skips the printed number": [('row["people"] == _round_people(_least(draws)),', "True,")],
    },
}
CHECK = "                cr.check_public(text, register)\n"
IN_SCRIPT = {
    "no recount": [("                cr.recount(document, results)\n", "")],
    "no public check": [(CHECK, "")],
    "another text than the checked one": [("artifact=json.loads(text),", "artifact=dict(json.loads(text), more=1),")],
    "the check after the writing": [(CHECK, ""), ("                    environment=environment,\n                )\n    except", "                    environment=environment,\n                )\n" + CHECK + "    except")],
}
CONDITIONS = ("test_same_people_in_every_table", "test_one_feature_per_table", "test_same_rounding_everywhere", "test_rule_03_everybody_once")
JOBS = [("none", "every test above", [])]
for test, plants in M.items():
    for name, changes in plants.items():
        JOBS.append((test, name, changes))
        if test in CONDITIONS and "Total" not in name:
            JOBS.append((test, name + " (recount and public check off)", changes + BARE))

JOBS += [("test_guide_stays_shut", name, changes) for name, changes in IN_SCRIPT.items()]

def run(job):
    number, (test, name, changes) = job
    where, text = (SCRIPT, SCRIPT_TEXT) if name in IN_SCRIPT else (PROGRAM, TEXT)
    for old, new in changes:
        if text.count(old) != 1:
            return number, test, name, f"NOT PLANTED: {text.count(old)} places for {old[:50]!r}"
        text = text.replace(old, new)
    place = Path("/tmp/planted") / str(number)
    shutil.copytree(ROOT, place)
    (place / where).write_text(text)
    # One test alone, or every one of them on the program as it is.
    chosen = " or ".join(M) if test == "none" else test
    done = subprocess.run(
        [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=line", TESTS, "-k", chosen],
        cwd=place, capture_output=True, text=True,
        env=dict(os.environ, PYTHONPATH=str(place / "src")),
    )
    shutil.rmtree(place)
    failed = re.findall(r"^FAILED \S+::(\S+)(.*)$", done.stdout, re.M)
    last = done.stdout.strip().splitlines()[-1]
    if test == "none":
        return number, test, name, ("CLEAN " if done.returncode == 0 else "NOT CLEAN ") + last
    if done.returncode == 1 and failed:
        return number, test, name, "caught by " + failed[0][0] + failed[0][1][:110] + f" [{len(failed)}]"
    return number, test, name, f"NOT CAUGHT (exit {done.returncode}) " + last

def main():
    only = sys.argv[1:]
    jobs = [j for j in enumerate(JOBS) if not only or any(o in j[1][0] for o in only)]
    with ThreadPoolExecutor(4) as pool:
        for number, test, name, result in pool.map(run, jobs):
            print(f"{number:2} {test} | {name} | {result}", flush=True)

if __name__ == "__main__":
    main()
