"""How many of the 200 careers have each status, and how many are awarded."""

import sys

import pandas as pd

sys.path.insert(0, "tests")
import test_insured_awards as t

seen = {}
real = t.step


def step(frame, record_of, log=None, **more):
    seen["log"] = log
    return real(frame, record_of, log, **more)


t.step = step
t.test_200_careers_against_a_separate_count_of_quarters()
print(t.award_counts(seen["log"]).to_string())
