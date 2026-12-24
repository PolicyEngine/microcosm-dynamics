"""With OLD=yes, the program without its newest step on the shares of people left out."""
import inspect, os
from populace_dynamics.group_breakdowns import compared_run as cr
TEXT = inspect.getsource(cr._withhold)
START, END = "    # A case without a number has 1 to 99 people", "    return frozenset(withheld)"
OLDER = TEXT[: TEXT.index(START)] + TEXT[TEXT.rindex(END) :]
if os.environ.get("OLD") == "yes":
    space = dict(vars(cr)); exec(OLDER, space); cr._withhold = space["_withhold"]
WORD = "BEFORE" if os.environ.get("OLD") == "yes" else "NOW"
