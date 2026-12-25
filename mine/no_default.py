"""Take the default of ``reserved_real_ids`` away from ``run_gate``."""

from pathlib import Path

path = Path("src/populace_dynamics/open_population/gates.py")
text = path.read_text()
word = "    reserved_real_ids: Iterable[int] = (),\n"
assert text.count(word) == 1
path.write_text(text.replace(word, "    reserved_real_ids: Iterable[int],\n"))
print("run_gate has no default for reserved_real_ids")
