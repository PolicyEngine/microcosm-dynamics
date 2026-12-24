"""Puts the mended rule into the two modules here, for the tests."""

from pathlib import Path

from planted import MENDED, RECOVERY

top = Path("src/populace_dynamics/from_2024")
for name, (old, new) in {"widowing.py": MENDED, "in_payment.py": RECOVERY}.items():
    text = (top / name).read_text()
    assert text.count(old) == 1
    text = text.replace(old, new).replace("import widow_benefit\n", "import survivor_reduction\n")
    (top / name).write_text(text)
