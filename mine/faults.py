"""Plants each fault in place, runs the test file, names what caught it, takes it out."""
import re, subprocess, sys, time
from pathlib import Path
LIVE = Path("src/populace_dynamics/open_population/coming_of_age.py")
TESTS = "tests/open_population/test_coming_of_age.py"
CLEAN = LIVE.read_text()
ADMIT_ASKED = '''            asked = birth if process == "marital" else came
            let_in ='''
COUNT_ASKED = '''        asked = birth if process == "marital" else came
        answers ='''
F = [
 ("18 reached a year early", [("(age >= law.age)", "(age + 1 >= law.age)")], "first_year_in"),
 ("years from donor_peinusyr", [('_years(table, "entry_year", came)', '_years(table, "donor_peinusyr", came)')], "first_year_in and came"),
 ("one true opens all", [("    out = table.copy()\n", '''    every = np.logical_or.reduce([cells[c] for c in ADMITTED_COLUMNS.values()])
    for process in PROCESSES:
        cells[ADMITTED_COLUMNS[process]] = every
        cells[OUT_OF_DOMAIN_COLUMNS[process]] = (
            cells[OUT_OF_DOMAIN_COLUMNS[process]] & ~every
        )
    out = table.copy()
''')], "one_door or each_door"),
 ("marker stays true", [("_flags(table, marker) & ~let_in", "_flags(table, marker)")], "awards"),
 ("a false marker lets in", [("            let_in = asked & (age", "            let_in = asked & ~_flags(table, marker) | asked & (age")], "false_marker"),
 ("nobody counted outside", [("            if counted:\n", "            if counted and let_in:\n")], "counts_of_2031"),
 ("fertility marker cleared", [("cells = {fertility: _flags(table, fertility)}", "cells = {fertility: _flags(table, fertility) & ~came}")], "only_the_cells or each_door"),
 ("only the year's age asked", [("(age >= law.age)", "(age == law.age)")], "first_year_in and 63"),
 ("CLOSED lets in", [("        let_in = np.zeros(len(table), dtype=bool)\n        if law", "        let_in = came.copy()\n        if law")], "closed"),
 ("arrivals asked about weddings", [(ADMIT_ASKED, ADMIT_ASKED.replace('birth if process == "marital" else came', "came"))], "first_year_in and weddings"),
 ("somebody let in goes out silently", [("    if out_again.any():", "    if False:")], "changes_its_rules or no_rule_can_give"),
 ("rows of another year pass", [("    if others.any():", "    if others.all() and len(table):")], "cannot_be_right or counted_on_a_guess"),
 ("arrivals in the wedding counts", [(COUNT_ASKED, COUNT_ASKED.replace('birth if process == "marital" else came', "came"))], "counts_of_2031"),
 ("weights added in row order", [("math.fsum(amounts)", "float(np.cumsum(amounts)[-1])")], "one_cell"),
 ("the caller's table written", [("    out = table.copy()\n", "    out = table\n")], "only_the_cells"),
 ("pay from 26 on only", [("pay.age < AGE_MIN", "pay.age <= AGE_MIN")], "first_age_of_the_law"),
 ("no answer counted as outside", [("    if unsaid:\n", "    if False:\n")], "counted_on_a_guess or without_an_answer_is"),
 ("a child's other entry year passes", [(" | (birth & (here != age))", "")], "cannot_be_right"),
 ("arrival of the year refused", [("(here < 0) |", "(here <= 0) |")], "first_year_in and 63"),
 ("a birth asked by age alone", [("(here >= law.years_here)", "(birth | (here >= law.years_here))")], "both_numbers"),
 ("a marker of the start's people cleared", [("_flags(table, marker) & ~let_in", "_flags(table, marker) & came & ~let_in")], "keep_their_markers"),
 ("openers taken for newcomers", [("entry_kinds=(ENTRY_KIND_IMMIGRANT, ENTRY_KIND_BIRTH)", 'entry_kinds=(ENTRY_KIND_IMMIGRANT, ENTRY_KIND_BIRTH, "realized_opener")')], "keep_their_markers"),
 ("years counted from the birth year", [('_years(table, "entry_year", came)', '_years(table, "birth_year", came)')], "first_year_in and came"),
 ("either number is enough", [("(age >= law.age) & (here", "(age >= law.age) | (here")], "first_year_in and three or both_numbers"),
 ("an arrival before birth passes", [("(here > age) | ", "")], "cannot_be_right"),
 ("a run may change three of the rules", [("lost.values()", "[lost['disability']]")], "no_rule_can_give"),
 ("two people of one cell counted as one", [("len(amounts), math", "1, math")], "one_cell"),
]
def run(*args):
    done = subprocess.run([sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", "-rfE", TESTS, *args], capture_output=True, text=True)
    names = [re.sub(r"\[.*", "", l.split("::")[1].split(" ")[0]) for l in done.stdout.splitlines() if l.startswith(("FAILED", "ERROR")) and "::" in l]
    return done.returncode, names, done.stdout.strip().splitlines()[-1]
def main():
    only = [int(n) for n in sys.argv[1:]] or range(len(F))
    for i in only:
        name, changes, tests = F[i]
        text = CLEAN
        for old, new in changes:
            if text.count(old) != 1: print(i, name, "NOT PLANTED", text.count(old)); break
            text = text.replace(old, new)
        else:
            LIVE.write_text(text)
            try:
                code, names, last = run("-k", tests)
                _, every, _ = run("-k", "not drawn_rosters and not four_closed")
            finally:
                LIVE.write_text(CLEAN)
            print(f"{i} {name}: {'CAUGHT' if code == 1 and names else 'SURVIVED'} by {sorted(set(names))} ({last}); all quick tests that fail: {len(every)} in {len(set(every))}")
    print("clean again:", LIVE.read_text() == CLEAN, run("-k", "not drawn_rosters and not four_closed")[2])
main()
