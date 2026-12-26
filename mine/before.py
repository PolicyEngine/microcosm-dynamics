"""Takes the last repair out again, to see its tests fail."""
P = "src/populace_dynamics/insured_awards.py"
PAIRS = [
    ('''        unknown = sum(
            not isinstance(status, str)
            or status not in known
            or not isinstance(rule, str)
            or rule != INSURED_IN_DECEMBER_BEFORE
            for status, rule in zip(log["status"], log["rule"], strict=True)
        )
''', '''        named = log["status"].isin(known) & log["rule"].isin(
            [INSURED_IN_DECEMBER_BEFORE]
        )
        unknown = int((~named).sum())
'''),
    ("                and isinstance(reason, str)\n                and isinstance(basis, str)\n", ""),
]
s = open(P).read()
for now, then in PAIRS:
    assert s.count(now) == 1, now
    s = s.replace(now, then)
open(P, "w").write(s)
