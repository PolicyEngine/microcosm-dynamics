"""The program with a small repair of the step on shares: everybody left out may not bound the few cases from below."""
import inspect, textwrap
from populace_dynamics.group_breakdowns import compared_run as cr

OLD = """            continue
        cases = [line for line in ours if line[-1] in CASES]
"""
NEW = """            # But if only a few cases have no number, everybody left out
            # shows how many people they have at least.
            left = [n for n in ours if n[-1] not in CASES]
            few = [n for n in ours if n not in left and small(times[n])]
            if few and left and not any(n in withheld for n in ours):
                shown = [n for n in ours if n not in left + few]
                more = sum(times[n] if n in left else -times[n] for n in left + shown)
                if (people @ more > 99 * (len(few) - 1)).any():
                    withheld.update(left)
            continue
        cases = [line for line in ours if line[-1] in CASES]
"""
_plain = cr._withhold
_text = textwrap.dedent(inspect.getsource(cr._withhold)); assert _text.count(OLD) == 1
_space = dict(vars(cr)); exec(_text.replace(OLD, NEW), _space); _fixed = _space["_withhold"]


def use(on): cr._withhold = _fixed if on else _plain
