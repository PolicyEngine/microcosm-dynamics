"""check.py STAGE: the two files have the SHA-256 of this stage."""
import hashlib, json, sys
from pathlib import Path
sums = json.loads(Path("mine/sums.json").read_text())
for name, by_stage in sums.items():
    same = hashlib.sha256(Path(name).read_bytes()).hexdigest() == by_stage[sys.argv[1]]
    print(sys.argv[1], Path(name).name, "as expected" if same else "DIFFERS")
