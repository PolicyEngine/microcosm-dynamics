"""Try plant.py: three faults, then odd cases with a limit of 8 seconds."""

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, "faults")
import plant

os.environ["OTHER_COPY"] = str(Path("src").resolve())
known = {f["id"]: f for f in json.loads(Path("faults/faults.json").read_text())}
gap, kept = known["scheme-band-gap"], known["code-enum-kept"]
code = gap["file"]
three = [
    gap,
    kept,
    dict(id="broken-import", file=code, find="class SourceGroupError(ValueError):", replace="class SourceGroupError(ValueErro):"),
]
odd = [
    dict(id="endless", file=code, find="    ids, _ = _keys(people, key, table_id)\n", replace="    while True:\n        pass\n    ids, _ = _keys(people, key, table_id)\n"),
    dict(id="does-not-fit", file=code, find="no such text", replace="x"),
    dict(id="outside", file="data/external/compared_table_groups_v1.json", find="1936-45", replace="x"),
    gap,
]


def go(title, faults, *tests):
    print("==", title, flush=True)
    listed = Path("mine/listed.json")
    listed.write_text(json.dumps(faults))
    code = plant.main(["mine/out.tsv", f"--faults={listed}", *tests])
    left = [p for p in Path(tempfile.gettempdir()).glob("plant-*")]
    print("exit", code, "folders left", len(left), flush=True)


go("three faults", three, "small=mine/test_small.py")
plant.LIMIT = 8
go("odd cases", odd, "small=mine/test_small.py")
go("a file that tests another copy", three, "small=mine/test_small.py", "other=mine/test_elsewhere.py")
