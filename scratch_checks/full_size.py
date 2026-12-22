"""Run the donor-file script once on two invented files of the real size.

Every person, year and amount is drawn here. The files have as many rows as
the script's pins say. The six arrays that must come out are worked out from
the drawn numbers, not from the files. The check prints how long the run took,
the most memory it held and the bytes it wrote.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve()
SCRIPT = HERE.parents[1] / "scripts" / "build_gate_h1_donor_file.py"
FIELDS = (
    *("person_id", "birth_year", "sex"),
    *("row_person_id", "row_year", "row_earnings"),
)


def load():
    sys.dont_write_bytecode = True
    spec = importlib.util.spec_from_file_location("donor", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def child(plan: dict) -> int:
    """The run itself, alone in its process, through the command line."""
    donor = load()
    donor.run.__kwdefaults__.update(
        input_sha256=plan["sha256"], input_rows=plan["rows"]
    )
    donor.clean_commit = lambda repository: "0" * 40
    code = donor.main(["--epuf-dir", plan["in"], "--out-dir", plan["out"]])
    # Linux counts the parent's memory in ru_maxrss, and not in VmHWM.
    status = Path("/proc/self/status").read_text()
    peak = int(status.split("VmHWM:")[1].split()[0])
    print("peak", peak * 1024)
    return code


def place(salt: str, person: int) -> float:
    digest = hashlib.sha256(f"{salt}{person}".encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2.0**64


def enters(person: int) -> bool:
    first = place("populace_dynamics.history_attachment.split.v1|", person)
    if first >= 0.6:
        return False
    return place("populace_dynamics.epuf_fill.split.v1|", person) < 0.8


def write(path: Path, header: str, columns: list, last: str) -> str:
    """Write the columns as rows, and return the file's SHA-256."""
    digest = hashlib.sha256()
    line = ",".join(["%d"] * len(columns)) + last + "\n"
    with open(path, "wb") as handle:
        block = (header + "\n").encode()
        handle.write(block)
        digest.update(block)
        step = 500_000
        for start in range(0, len(columns[0]), step):
            part = [column[start : start + step] for column in columns]
            flat = np.column_stack(part).astype(np.int64).ravel().tolist()
            block = (line * len(part[0]) % tuple(flat)).encode()
            handle.write(block)
            digest.update(block)
    return digest.hexdigest()


def draw(rng, people: int, rows: int):
    """People in no order, and for each a run of years in no order of rows."""
    ids = rng.choice(20_000_000, people, replace=False).astype(np.int32) + 1
    born = rng.integers(1870, 2007, people).astype(np.int16)
    sex = rng.integers(1, 4, people).astype(np.int8)
    count = np.minimum(rng.geometric(1 / 14, people) - 1, 56)
    while (gap := rows - int(count.sum())) != 0:
        some = rng.integers(0, people, min(abs(gap), people))
        some = np.unique(some)[: abs(gap)]
        count[some] = np.clip(count[some] + np.sign(gap), 0, 56)
    first = 1951 + (rng.random(people) * (57 - count)).astype(np.int64)
    who = np.repeat(np.arange(people, dtype=np.int32), count)
    begins = np.repeat(np.cumsum(count) - count, count)
    year = (np.arange(rows) - begins + first[who]).astype(np.int16)
    order = rng.permutation(rows)
    pay = rng.integers(0, 100_000, rows).astype(np.int32)
    return ids, born, sex, ids[who][order], year[order], pay


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=41)
    parser.add_argument("--part", type=float, default=1.0)
    options = parser.parse_args()
    donor = load()
    print("script SHA-256", hashlib.sha256(SCRIPT.read_bytes()).hexdigest())
    print(f"python {sys.version.split()[0]}, numpy {np.__version__}")
    names = (donor.DEMOGRAPHIC_FILE, donor.ANNUAL_FILE)
    rows = {n: int(donor.INPUT_ROWS[n] * options.part) for n in names}
    print(f"seed {options.seed}, rows {rows}", flush=True)
    rng = np.random.default_rng(options.seed)
    drawn = draw(rng, rows[names[0]], rows[names[1]])
    ids, born, sex, row_ids, row_year, row_pay = drawn
    top = Path(tempfile.mkdtemp(prefix="full-size-")).resolve()
    try:
        (top / "in").mkdir()
        sha256 = {
            names[0]: write(
                top / "in" / names[0],
                "ID,YOB,SEX,TOT_COV_EARN3750,QC3750,QC5152",
                [ids, born, sex],
                ",39,8,4",
            ),
            names[1]: write(
                top / "in" / names[1],
                "ID,YEAR_EARN,ANNUAL_EARNINGS,ANNUAL_QTRS",
                [row_ids, row_year, row_pay],
                ",4",
            ),
        }
        sizes = [(top / "in" / name).stat().st_size for name in names]
        print(f"input bytes {sizes}", flush=True)
        plan = {"in": str(top / "in"), "out": str(top / "out")}
        plan |= {"sha256": sha256, "rows": rows}
        command = [sys.executable, "-B", str(HERE), "--child"]
        begun = time.monotonic()
        done = subprocess.run(
            [*command, json.dumps(plan)], capture_output=True, text=True
        )
        seconds = time.monotonic() - begun
        print(f"exit {done.returncode} after {seconds:,.0f} s")
        print(done.stdout + done.stderr, flush=True)
        if done.returncode:
            return 1
        keep = np.fromiter(map(enters, ids.tolist()), bool, len(ids))
        order = np.flatnonzero(keep)[np.argsort(ids[keep])]
        row_keep = np.isin(row_ids, ids[keep])
        some = [column[row_keep] for column in (row_ids, row_year, row_pay)]
        by = np.lexsort((some[1], some[0]))
        want = [ids[order], born[order], sex[order]]
        want += [column[by] for column in some]
        wrong = 0
        record = json.loads((top / "out" / donor.RECORD).read_text())
        for name, last in ((donor.EARLY_VERSION, 1988), (donor.FULL_VERSION, 2006)):
            path = top / "out" / name
            got = donor.read_version(path, record["versions"][name]["sha256"])
            early = want[4] <= last
            for field, column in zip(FIELDS, want, strict=True):
                if field.startswith("row_"):
                    column = column[early]
                value = getattr(got, field)
                same = value.dtype == column.dtype
                same = same and np.array_equal(value, column)
                wrong += not same
                print(f"{name} {field}: {'same' if same else 'DIFFERS'}")
            print(f"{name}: {path.stat().st_size:,} bytes")
        # The comparison must see one changed number.
        changed = want[5].copy()
        changed[len(changed) // 2] += 1
        seen = not np.array_equal(got.row_earnings, changed)
        print("control, one amount changed:", "caught" if seen else "MISSED")
        return int(bool(wrong or not seen))
    finally:
        shutil.rmtree(top, ignore_errors=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--child"]:
        sys.exit(child(json.loads(sys.argv[2])))
    sys.exit(main())
