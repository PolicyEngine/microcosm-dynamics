"""Give every run of the tests the seed in the variable SEED."""

import os


def pytest_configure(config):
    from tests.known_answers import feed

    seed = int(os.environ["SEED"])
    for run in (feed.closed_run, feed.open_run):
        assert run.__kwdefaults__["seed"] == 0
        run.__kwdefaults__["seed"] = seed
    assert feed.one_draw_each.__defaults__ == (0,)
    feed.one_draw_each.__defaults__ = (seed,)
