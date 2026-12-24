"""Writes the proposed changes into the test file, then plants the faults that the tests had missed."""
import re, subprocess, sys
from pathlib import Path
CODE, TEST = Path("src/populace_dynamics/from_2024/widowing.py"), Path("tests/from_2024/test_widowing.py")
text, old = CODE.read_text(), TEST.read_text(); new = old
for a, b in [
    ('''    return [alone(n, 1950, ("male", "female")[n % 2]) for n in numbers]
''', '''    reasons = ("separated", "spouse_absent", "link_missing")
    return [
        alone(n, 1950, ("male", "female")[n % 2], reasons[n % 3])
        for n in numbers
    ]
'''),
    ('''def test_everybody_draws_anew_each_year():''', '''def test_the_draw_is_the_first_of_the_marriage_stream():
    """Not the draw of the person's own death, which they have survived."""
    after = next_year(table(crowd(range(200))), (), lambda *_: 0.5)
    streams = ProjectionRNGRegistry(0, 3)
    assert widowed(after) == {
        n
        for n in range(200)
        if streams.person_generator(1, "marital_core", n).random() < 0.5
    }


def test_everybody_draws_anew_each_year():'''),
    ('''    frame = table([*couple(1, 1950, 2, 1951), alone(3, 1950, "male")])
    context''', '''    frame = table([alone(3, 1950, "male"), *couple(1, 1950, 2, 1951)])
    context'''),
]:
    assert new.count(a) == 1, a
    new = new.replace(a, b)
TEST.write_text(new)
def run():
    out = subprocess.run([sys.executable, "-m", "pytest", str(TEST), "-q", "-p", "no:cacheprovider", "--tb=line"], capture_output=True, text=True).stdout
    return out.strip().splitlines()[-1], ", ".join(sorted({f.split("[")[0] for f in re.findall(r"^FAILED \S+::(\S+)", out, re.M)}))
print("no fault |", *run())
print(subprocess.run("black --line-length 79 --check " + str(TEST) + "; ruff check --no-cache --isolated --select E,W,F,I,B,UP --ignore E501 --line-length 79 " + str(TEST), shell=True, capture_output=True, text=True).stderr.strip()[-200:])
for name, a, b in [
    ("the stream of the deaths step", '"marital_core"', '"mortality"'),
    ("the stream of the claims step", '"marital_core"', '"claiming"'),
    ("only separated people draw", 'state["marital_status"].eq("married") & ~linked', 'state["no_link_reason"].eq("separated")'),
    ("those with a missing link don't draw", 'state["marital_status"].eq("married") & ~linked', 'state["marital_status"].eq("married") & ~linked & state["no_link_reason"].ne("link_missing")'),
    ("rows by number", "return MaritalStepResult(sim_years=state", 'return MaritalStepResult(sim_years=state.sort_values("person_id")'),
]:
    assert text.count(a) == 1, name
    CODE.write_text(text.replace(a, b))
    try: print(name, "|", *run(), flush=True)
    finally: CODE.write_text(text)
TEST.write_text(old)
