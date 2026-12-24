"""Draw other people than the committed seeds do, and ask the same."""

import random
import sys
import time
import traceback

sys.path.insert(0, "tests/open_population")
import test_entrant_histories as tests  # noqa: E402

for name in (
    "test_the_answers_match_the_statute_counted_by_hand",
    "test_zero_keeps_every_answer_that_unknown_gives",
    "test_births_get_the_same_answers_both_ways",
):
    began, failed = time.time(), 0
    for shift in range(1, 13):
        tests.Random = lambda seed, shift=shift: random.Random(
            seed * 1000 + shift
        )
        try:
            getattr(tests, name)()
        except AssertionError as error:
            failed += 1
            line = traceback.extract_tb(error.__traceback__)[-1]
            print("  ", shift, line.lineno, line.line, str(error)[:200])
    print(name, "12 seeds,", failed, "failed,", round(time.time() - began), "s")
