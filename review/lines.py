"""Take each new line of the program out, or weaken it, and see which test fails. The unchanged file runs first."""
import ast, hashlib, re, subprocess, sys, time
from pathlib import Path

PROGRAM = Path("src/populace_dynamics/group_breakdowns/compared_run.py")
TESTS = "tests/group_breakdowns/test_compared_run.py"
GOOD = PROGRAM.read_text()
TEXT_TEST = "test_file_says_which_years_are_on_record"
NAMES = ["test_person_never_asked_has_no_average", "test_years_without_an_answer_are_no_zeros",
         "test_married_year_with_only_the_spouse_unknown", "test_skipped_survey_years_take_their_neighbors_pay",
         "test_other_pay_than_the_cohorts_is_refused", "test_reading_people_changes_no_input", TEXT_TEST,
         "test_projection_career_cutoff", "test_other_payment_dates_are_refused"]
FOUR = NAMES[:4]

def run(names):
    done = subprocess.run([sys.executable, "-m", "pytest", TESTS, "-q", "-p", "no:cacheprovider", "--tb=line", "-rfE",
                           "-k", " or ".join(names)], capture_output=True, text=True, timeout=300)
    out = done.stdout
    failed = re.findall(r"^FAILED \S+::(\S+)", out, re.M)
    errors = re.findall(r"^ERROR \S+", out, re.M)
    why = [line.split(": ", 1)[-1][:150] for line in re.findall(r"^\S+\.py:\d+: .*", out, re.M)]
    return done.returncode, failed, errors, why, out.strip().splitlines()[-1]

def once(old, new):
    assert GOOD.count(old) == 1, (GOOD.count(old), old)
    return GOOD.replace(old, new)

build = """    careers = psid2010._careers(
        pool.copy(), raw.observed_earnings, cohort.start_year
    )
"""
check = re.search(r'    _require\(\n        careers\.set_index.*?"careers differ from the cohort\'s",\n    \)\n', GOOD, re.S).group(0)
keep = "    careers = careers[careers.provenance != CareerProvenance.UNKNOWN.value]\n"
as_before = """    careers = pd.DataFrame(
        [(pid, y, v) for pid, c in cohort.careers.items() for y, v in c.items() if y <= cohort.start_year],
        columns=["person_id", "year", "earnings"],
    ).assign(provenance="observed")
"""
same = "careers.set_index([\"person_id\", \"year\"]).earnings.to_dict()\n        == {"
block = re.search(r'        if test in PROJECTIONS:\n            document\["earnings"\] \+= \(\n(.*?)            \)\n', GOOD, re.S)
words = ast.literal_eval("(" + block.group(1) + ")")
sentences = re.findall(r" [^.]*\.", words)
assert "".join(sentences) == words and len(sentences) == 6, sentences

CASES = [
    ("out: the import", once("from populace_dynamics.estimates.career import CareerProvenance\n", ""), FOUR),
    ("out: raw = ...", once("    raw = raw_inputs[row.anchor_wave]\n", ""), FOUR),
    ("out: the builder's careers, with the cohort's in their place", once(build, as_before), FOUR),
    ("weaker: the builder gets the pool itself", once("pool.copy()", "pool"), NAMES[5:6]),
    ("weaker: the builder gets the cohort's own people", once("pool.copy()", "cohort.persons"), NAMES[5:6]),
    ("weaker: the builder stops a year later", once("raw.observed_earnings, cohort.start_year\n", "raw.observed_earnings, cohort.start_year + 1\n"), FOUR),
    ("out: the comparison", once(check, ""), [f"{NAMES[4]}[{c}]" for c in ("cent", "gap", "year", "person")]),
    ("out: the comparison's last year", once("""            for y, v in career.items()
            if y <= cohort.start_year
""", """            for y, v in career.items()
"""), ["test_projection_career_cutoff"]),
    ("weaker: whole dollars only", once(check, check.replace(".earnings.to_dict()", ".earnings.round().to_dict()").replace("(pid, y): v\n", "(pid, y): round(v)\n")),
     [f"{NAMES[4]}[{c}]" for c in ("cent", "gap")]),
    ("weaker: more years in the builder's careers may pass", once(same, "careers.set_index([\"person_id\", \"year\"]).earnings.to_dict().items()\n        >= {").replace(
        "            if y <= cohort.start_year\n        },\n", "            if y <= cohort.start_year\n        }.items(),\n"), [f"{NAMES[4]}[year]"]),
    ("weaker: only people in the pool", once("            for pid, career in cohort.careers.items()\n", "            for pid, career in cohort.careers.items()\n            if pid in set(pool.person_id)\n"),
     [f"{NAMES[4]}[person]"]),
    ("out: the filter on unknown years", once(keep, ""), FOUR),
    ("weaker: only observed years stay", once(keep, keep.replace("!= CareerProvenance.UNKNOWN", "== CareerProvenance.OBSERVED")), NAMES[3:4]),
    ("wrong: the filled years go instead", once(keep, keep.replace("UNKNOWN", "GAP_IMPUTED")), FOUR),
    ("out: history = ...", once("    history = raw.marriage_history\n", ""), FOUR),
    ("weaker: test 2's file gets the text too", once(block.group(0), block.group(0).replace("if test in PROJECTIONS:", "if True:")), [TEXT_TEST + "[uniform_cut]"]),
    ("out: the whole text", once(block.group(0), ""), [TEXT_TEST + "[cola]", TEXT_TEST + "[fra68]"]),
]
for n, sentence in enumerate(sentences, start=1):
    CASES.append((f"out: sentence {n},{sentence[:45]}...",
                  once(block.group(1), "                " + repr(words.replace(sentence, "")) + "\n"),
                  [TEXT_TEST + "[cola]", TEXT_TEST + "[fra68]"]))

start = time.time()
code, failed, errors, why, last = run(NAMES)
print("unchanged:", last, flush=True)
assert code == 0 and not failed and not errors, (failed, errors, why)
missed = 0
try:
    for name, text, expected in CASES:
        assert text != GOOD, name
        ast.parse(text)
        PROGRAM.write_text(text)
        code, failed, errors, why, last = run([TEXT_TEST] if "text" in name or "sentence" in name else NAMES)
        found = set(expected) <= set(failed) and not errors
        missed += not found
        print(f"{'found ' if found else 'MISSED'} | {name}\n         fails: {', '.join(failed) or 'none'}\n         first: {why[0] if why else '-'}", flush=True)
        if not found:
            print("         expected:", expected, "errors:", errors)
finally:
    PROGRAM.write_text(GOOD)
code, failed, errors, why, last = run(NAMES)
print("unchanged again:", last)
print(f"{len(CASES) - missed} of {len(CASES)} found, {round(time.time() - start)} seconds, program", hashlib.sha256(PROGRAM.read_bytes()).hexdigest()[:16])
sys.exit(bool(missed or code))
