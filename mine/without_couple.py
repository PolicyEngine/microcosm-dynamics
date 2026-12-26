from pathlib import Path
p = Path("src/populace_dynamics/joined/yearly_table.py"); s = p.read_text()
a = s.index('    "couple": {\n'); b = s.index("    },\n", a) + len("    },\n")
p.write_text(s[:a] + s[b:])
