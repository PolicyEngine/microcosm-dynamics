"""Count the statuses and awards of the 200 invented careers."""

import sys

sys.path.insert(0, "tests")
import test_insured_awards as t  # noqa: E402

real = t.step


def step(frame, record_of, log=None, **more):
    out = real(frame, record_of, log, **more)
    print(log[2022]["status"].value_counts().to_dict())
    print("awards", int(log[2022]["awarded"].sum()))
    return out


t.step = step
t.test_200_careers_against_a_separate_count_of_quarters()
