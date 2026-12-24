"""Take each new piece of text out, and see which test fails. The unchanged file runs first."""
import ast, re, subprocess, sys
from pathlib import Path

PROGRAM = Path("src/populace_dynamics/group_breakdowns/compared_run.py")
GOOD = PROGRAM.read_text()
KEEP = "filled_in_year_can_raise or survey_leaves_open or on_record"
OPEN, RAISE = "test_file_says_what_the_survey_leaves_open", "test_only_a_filled_in_year_can_raise_the_average"
TESTS = ("cola", "fra68", "uniform_cut")

def run():
    done = subprocess.run([sys.executable, "-m", "pytest", "tests/group_breakdowns/test_compared_run.py", "-q", "-p", "no:cacheprovider",
                           "--tb=no", "-rfE", "-k", KEEP], capture_output=True, text=True, timeout=200)
    return done.returncode, set(re.findall(r"^(?:FAILED|ERROR) \S+::(\S+)", done.stdout, re.M)), done.stdout.strip().splitlines()[-1]

def once(old, new):
    assert GOOD.count(old) == 1, (GOOD.count(old), old)
    return GOOD.replace(old, new)

business = '''            "Pay for 1993 and later years leaves out what people earn from "
            "their own unincorporated business or farm. After a person's last "
'''
marriages = '''After a person's last "
            "report on marriages, we take their last known marital status as "
            "lasting."
'''
choice = "                if test in PROJECTIONS\n                else"
CASES = [
    ("out: the business sentence", once(business, '            "After a person\'s last "\n'), {f"{OPEN}[business-{t}]" for t in TESTS}),
    ("out: the marriage sentence", once(marriages, '"\n'), {f"{OPEN}[marriages-{t}]" for t in TESTS}),
    ("the old words for every test", once(choice, choice.replace("test in PROJECTIONS", "False")), {f"{RAISE}[{t}]" for t in TESTS[:2]}),
    ("the new words for every test", once(choice, choice.replace("test in PROJECTIONS", "True")), {f"{RAISE}[{TESTS[2]}]"}),
]
code, failed, last = run()
print("unchanged:", last)
assert code == 0 and not failed
missed = 0
try:
    for name, text, expected in CASES:
        ast.parse(text)
        PROGRAM.write_text(text)
        code, failed, last = run()
        missed += failed != expected
        print("found " if failed == expected else "MISSED", "|", name, "| fails:", ", ".join(sorted(failed)) or "none")
finally:
    PROGRAM.write_text(GOOD)
print(f"{len(CASES) - missed} of {len(CASES)} found")
sys.exit(bool(missed))
