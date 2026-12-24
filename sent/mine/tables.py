"""tables.py SCRIPTS OUT saves the eleven families' tables; tables.py compares."""

import sys

import pandas as pd

if len(sys.argv) == 3:
    sys.path.insert(0, sys.argv[1])
    from joined_run_invented import families, price

    lives = families.invented_lives()
    for law in ("todays_law", "changed_law"):
        got = price.price(lives, getattr(families, law)(), families.increases())
        for name in ("paid", "records", "outcomes"):
            getattr(got, name).to_csv(f"{sys.argv[2]}-{law}-{name}.csv", index=False)
    sys.exit()
for law in ("todays_law", "changed_law"):
    for name in ("paid", "records", "outcomes"):
        old, new = (
            open(f"{side}-{law}-{name}.csv").read().splitlines() for side in ("old", "new")
        )
        assert len(old) == len(new)
        print(law, name, len(old) - 1, "rows;", old[0])
        for a, b in zip(old, new):
            if a != b:
                now = int(a.split(",")[0])
                print(f"   {now // 12}-{now % 12 + 1:02d}", a, "->", b)
