"""Takes the last repairs out again, one at a time, and shows which tests fail."""
import re, subprocess, sys
P = "src/populace_dynamics/insured_awards.py"
good = open(P).read()
UNDO = [
    ("a table of awards as shares",
     "        shares, InsuredShares | None\n    ):", "        shares, object\n    ) and False:"),
    ("a blank reason for a yes",
     '            else answer.reason == ""\n', "            else not answer.reason.strip()\n"),
    ("a log with one column twice",
     "if twice := int(log.columns.duplicated().sum()):", "if twice := 0:"),
    ("nobody, without disability columns",
     '            "awarded": awarded,\n',
     '            "awarded": (out["di_event"].iloc[rows] == "award").to_numpy(),\n'),
]
bad = 0
for name, new, old in UNDO:
    assert good.count(new) == 1, name
    open(P, "w").write(good.replace(new, old))
    out = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=line", "tests/test_insured_awards.py"], capture_output=True, text=True).stdout
    open(P, "w").write(good)
    failed = re.findall(r"^FAILED \S+::(\S+)", out, re.M)
    bad += not failed
    print(name, "->", " ".join(failed) or "NOTHING FAILS", re.findall(r"KeyError\S*.*|DID NOT RAISE.*", out)[:1])
sys.exit(bad)
