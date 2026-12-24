"""The program with a small repair of the step on shares: a line of few may not be bounded from below by the others."""
import inspect, textwrap
from populace_dynamics.group_breakdowns import compared_run as cr

OLD = """        # Unless every line prints a number, the sum tells nothing.
        if any(line in withheld or small(times[line]) for line in ours):
            continue
        cases = [line for line in ours if line[-1] in CASES]
"""
NEW = """        # If a line prints nothing, the sum tells nothing.
        if any(line in withheld for line in ours):
            continue
        few = [line for line in ours if small(times[line])]
        cases = [n for n in ours if n[-1] in CASES and n not in few]
        if few:
            # The few cases have at least the people whom the others lack, and
            # each has under 100. So all but one can't have more than that.
            lack = sum(-times[n] if n in cases else times[n] for n in ours)
            lack = people @ (lack - sum(times[n] for n in few))
            if (
                cases
                and all(n[-1] in CASES for n in few)
                and (lack > 99 * (len(few) - 1)).any()
            ):
                kept = [n for n in cases if n[-1] not in OWN_ONLY_EXCLUSIONS]
                withheld.add((kept or cases)[-1])
            continue
"""
_plain = cr._withhold
_text = textwrap.dedent(inspect.getsource(cr._withhold)); assert _text.count(OLD) == 1
_space = dict(vars(cr)); exec(_text.replace(OLD, NEW), _space); _fixed = _space["_withhold"]


def use(on): cr._withhold = _fixed if on else _plain
