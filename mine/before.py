"""Take this piece out of the copy: the new files and the changed lines."""
from pathlib import Path
Path("src/populace_dynamics/open_population/living_marriages.py").unlink()
Path("tests/open_population/test_living_marriages.py").unlink()
p = Path("src/populace_dynamics/joined/yearly_table.py"); s = p.read_text()
a = s.index('    "couple": {\n'); b = s.index("    },\n", a) + len("    },\n"); p.write_text(s[:a] + s[b:])
p = Path("src/populace_dynamics/open_population/marital_merge.py"); s = p.read_text()
old = '    "no_link_reason",\n    "marriage_year",\n'; assert s.count(old) == 1; p.write_text(s.replace(old, ""))
p = Path("tests/joined/test_yearly_table.py"); s = p.read_text(); p.write_text(s.replace('"pay_memory", "couple")', '"pay_memory")'))
p = Path("tests/open_population/test_marital_merge.py"); s = p.read_text()
a = s.index("def test_the_reason_for_a_missing_link_and"); b = s.index("def test_an_empty_result_leaves", a); p.write_text(s[:a] + s[b:])
