"""The second version of the own calculation. own_calc.py was sealed before the module was opened; this one came after.

The first version follows the plan where the module's introduction sets a finer rule. This version works out the rules
that the introduction describes, from the own facts and with the first version's reading of numbers. The module's field
table gives it nothing. Each change and its reason:

 1. A total or part with an added-sample code: no part passes, the whole total is refused. (Introduction.)
 2. Parts that exceed the total for certain: no part passes, the whole total is refused. (Introduction. The plan says
    only that the difference is refused.)
 3. A top, bottom or low code, or a part that the total may leave out, keeps a remainder refused, even one of zero.
 4. Parts that a total's entry doesn't name: 1974 wages and 1997 other job pay, from facts_2.json.
 5. 1997: a difference below a dollar for each part that isn't zero has a reason and a caution of its own.
 6. 1970-1975: brackets are tokens too. Those of the total's parts lie inside its refused rest, the others stand alone.
 7. 1969: the brackets for wages, practice and roomers stand alone, because no entry ties them to the total.
    The receipts (V695) and the yes or no question (V700) aren't pay in dollars, so they aren't read.
 8. 1993: farm, gardening and roomers' whole amounts aren't read. The business shares may differ by less than a dollar
    for each share that isn't zero. A joint loss of unknown size can't be compared, and nothing is refused.
 9. 1997: if a share has the added-sample code, the joint amount less the shares with dollars is refused.
10. 1994 on: the joint amount isn't read otherwise.
11. A minus sign before zero, and all nines at an end that the entry leaves open, aren't described: an error.
12. The owner of the farm amount isn't settled in 1997 and 2003: both entries name the head alone, and the rule for
    halves in 1997 hangs on a code that the other question doesn't print.
13. Accuracy codes come with an amount that passes, only where the code's own entry names the field, and are optional.
14. A refused amount has the mark only if it holds, or may hold, such pay: not for zero or for a part taken off.

One point stays as the plan and the introduction word it: a difference of the 1993 joint amount that no rounding and no
code can explain is named as a plain difference, even if one of the amounts has a code.
"""
import json
import re
from decimal import Decimal
from pathlib import Path

import own_calc as first

MORE = json.loads(Path(__file__).resolve().with_name("facts_2.json").read_text(encoding="utf-8"))
BadRecord = first.BadRecord
OWNERS = ("head", "spouse", "couple")
MARK = first.MARK
ROUNDING = "difference consistent with whole-dollar rounding"
WORDS = {"exact": "exact", "at_least": "at least", "at_most": "at most", "unknown": "above or below"}
ZERO = Decimal(0)


class Read:
    """One field's answer: its amount or code, and what kind of answer it is."""

    def __init__(self, field, owner, kind, amount, state, code=None):
        self.field, self.owner, self.kind, self.amount, self.state, self.code = field, owner, kind, amount, state, code
        self.dollars = amount.dollars
        self.unsettled = kind in first.UNSETTLED or "roomers" in kind

    def holds_marked_pay(self):
        return self.unsettled and self.dollars != 0 and self.code != 0


def token_of(wave, tokens, field):
    if field not in tokens:
        raise BadRecord(wave, field, "missing")
    return tokens[field]


def read_money(wave, field, tokens):
    spec = first.specs(wave)[field]
    token = token_of(wave, tokens, field)
    value = first.number(wave, field, token, spec)
    if value == 0 and "-" in token:
        raise BadRecord(wave, field, "a minus sign before zero")
    width = spec["columns"][1] - spec["columns"][0] + 1
    if spec["top_code"] is None and not spec["decimals"] and value == 10**width - 1 and not spec["other_codes"]:
        raise BadRecord(wave, field, "all nines, not described")
    if spec["bottom_code"] is None and value == 1 - 10 ** (width - 1) and not spec["other_codes"]:
        raise BadRecord(wave, field, "all nines below zero, not described")
    amount = first.read_amount(wave, field, token, spec)
    if amount.code == "loss_of_unknown_size":
        state = "missing answer"
    elif amount.code is not None:
        state = "added sample"
    elif amount.low is None and value == 1:
        state = "one dollar or less"
    elif amount.low is None:
        state = "bottom code"
    elif amount.high is None:
        state = "top code"
    else:
        state = "reported"
    return Read(field, spec["owner"], spec["kind"], amount, state)


def read_bracket(wave, field, tokens):
    fact = MORE["brackets"][str(wave)][field]
    token = token_of(wave, tokens, field)
    if not isinstance(token, str) or not re.fullmatch("[0-9]", token) or int(token) not in fact["codes"]:
        raise BadRecord(wave, field, "not a code of this field")
    state = "missing answer" if token == "9" else "bracket"
    return Read(field, fact["owner"], fact["kind"], first.Amount(None, None, None, state), state, int(token))


def read_accuracy(wave, field, tokens):
    """The code beside an amount, or None if its entry names no such code or the caller gives none."""
    spec = first.specs(wave)[field]
    name = spec["accuracy"]
    if name is None or spec["accuracy_basis"] != "named":
        return None
    if name not in tokens:
        return (field, None)
    token = tokens[name]
    if not isinstance(token, str) or not re.fullmatch("[0-9]", token) or int(token) not in spec["accuracy_codes"]:
        raise BadRecord(wave, name, "not a code of this field")
    return (field, int(token))


def word(low, high):
    return WORDS[first.bound(low, high)]


def codes_of(reads):
    return {(r.field, r.state) for r in reads if r.state in ("top code", "bottom code", "one dollar or less")}


def passes(wave, read, accuracy, rounded=False):
    notes = codes_of([read])
    if read.unsettled:
        notes.add((read.field, MARK))
    if rounded:
        notes.add((read.field, ROUNDING))
    return {
        "owner": read.owner,
        "kind": read.kind,
        "year": wave - 1,
        "dollars": read.dollars,
        "bound": word(read.amount.low, read.amount.high),
        "terms": {(read.field, 1)},
        "notes": notes,
        "accuracy": set() if accuracy is None else {accuracy},
    }


def refuses(wave, reason, whole, less=(), inside=(), open_part=False, owner=None):
    """Refuse one field, or one field less others. Fields inside lie in the refused dollars."""
    dollars, low, high = first.minus(whole.amount, [r.amount for r in less])
    if open_part:  # that pay may lie outside the total, so more than the difference is left
        high = None
    held = [whole, *inside]
    return {
        "reason": reason,
        "owner": owner or whole.owner,
        "year": wave - 1,
        "dollars": dollars,
        "bound": None if dollars is None else word(low, high),
        "terms": {(whole.field, 1)} | {(r.field, -1) for r in less},
        "inside": {r.field for r in inside},
        "notes": codes_of([whole, *less]) | {(r.field, MARK) for r in held if r.holds_marked_pay()},
    }


def stands_alone(wave, read, accuracy, reason=None):
    if read.state in ("added sample", "missing answer"):
        return False, refuses(wave, read.state, read)
    if read.state == "bracket":
        return False, refuses(wave, "bracket", read)
    if reason is not None:
        owner = "head or couple" if reason == "owner not settled" else None
        return False, refuses(wave, reason, read, owner=owner)
    return True, passes(wave, read, accuracy)


def split_total(wave, whole, parts, inside, accuracy):
    """A person's total against its parts: the check, what passes and what is refused."""
    everything = [*parts, *inside]
    open_names = MORE["parts_the_total_leaves_open"].get(str(wave), {})
    open_part = any(r.field in open_names and r.dollars != 0 for r in parts)
    if any(r.state == "added sample" for r in [whole, *parts]):
        row = refuses(wave, "added sample", whole, inside=everything, open_part=open_part)
        return (whole.field, "total refused", None, None), [], [row]
    if not parts:
        row = refuses(wave, "mixed total", whole, inside=everything)
        return (whole.field, "no dollar parts", None, None), [], [row]
    rest, low, high = first.minus(whole.amount, [r.amount for r in parts])
    not_zero = sum(1 for r in parts if r.dollars != 0)
    small = wave == 1997 and low is not None and low == high and rest != 0 and abs(rest) < not_zero
    if high is not None and high < 0 and not small:
        row = refuses(wave, "parts exceed the total", whole, inside=everything, open_part=open_part)
        return (whole.field, "total refused", rest, word(low, high)), [], [row]
    passed = [passes(wave, r, accuracy[r.field], small) for r in parts]
    exact = low is not None and low == high
    if small:
        reason = ROUNDING
    elif inside:
        reason = "mixed total"
    elif not exact:
        reason = "remainder of a top, bottom or low code"
    elif rest == 0 and not open_part:
        return (whole.field, "equal", rest, "exact"), passed, []
    elif whole.dollars == 0 and sum((r.dollars for r in parts), ZERO) < 0:
        reason = "net loss that the total doesn't show"
    else:
        reason = "unexplained remainder"
    row = refuses(wave, reason, whole, less=parts, inside=inside, open_part=open_part)
    return (whole.field, "remainder refused", rest, row["bound"]), passed, [row]


def shares_of(wave):
    """The couple's joint business field and the four shares of it, or None."""
    spec = first.specs(wave)
    joint = [f for f, s in spec.items() if s["kind"] == "business_joint"]
    if not joint:
        return None, []
    return joint[0], [f for f, s in spec.items() if s["kind"] in ("business_labor", "business_asset")]


def compare_joint(wave, joint, whole, shares):
    """The 1993 joint amount against its shares. Whole dollars: each share that isn't zero may be off by less than one."""
    names = {r.field for r in shares}
    if whole.dollars is None:
        return (joint, names, "the joint amount is a missing answer", None, None), []
    rest, low, high = first.minus(whole.amount, [r.amount for r in shares])
    exact = low is not None and low == high
    if exact and rest == 0:
        return (joint, names, "equal", rest, "exact"), []
    slack = max(sum(1 for r in shares if r.dollars != 0) - 1, 0)
    if not first.holds_zero(low, high, slack):
        reason = "joint amount differs from its shares"
    elif exact:
        reason = ROUNDING
    else:
        reason = "remainder of a top, bottom or low code"
    row = refuses(wave, reason, whole, less=shares)
    return (joint, names, "difference refused", rest, row["bound"]), [row]


def person(wave, tokens, owner):
    """One person's result, or the couple's."""
    if wave not in first.WAVES:
        raise BadRecord(wave, None, "no such wave")
    spec = first.specs(wave)
    brackets = MORE["brackets"].get(str(wave), {})
    joint, share_names = shares_of(wave)
    passed, refused, check, joint_check = [], [], None, None
    couple_fields = [f for f, s in spec.items() if s["owner"] == "couple" and s["use"] == "beside"]
    couple_fields += [f for f, b in brackets.items() if b["owner"] == "family" and f != "V695"]
    couple_fields += [joint] if wave == 1993 else []

    def put(row):
        (passed if row[0] else refused).append(row[1])

    if owner == "couple":
        extra = ZERO
        left = set()
        nameless = set()
        for field in couple_fields:
            if field == joint:
                continue
            read = read_bracket(wave, field, tokens) if field in brackets else read_money(wave, field, tokens)
            if field not in brackets:
                read_accuracy(wave, field, tokens)
            unsettled = wave == 1997 or field in MORE["owner_not_settled"].get(str(wave), {})
            put(stands_alone(wave, read, None, "owner not settled" if unsettled else "a couple's amount"))
            extra += read.dollars or ZERO
            nameless |= {field} if read.dollars is None else set()
        if wave in (1993, 1997):
            shares = [read_money(wave, f, tokens) for f in share_names]
            coded = any(r.state == "added sample" for r in shares)
            if wave == 1993 or coded:
                whole = read_money(wave, joint, tokens)
                read_accuracy(wave, joint, tokens)
            if wave == 1993:
                joint_check, rows = compare_joint(wave, joint, whole, shares)
            elif coded:
                joint_check = (joint, set(share_names), "a share has only an added-sample code", None, None)
                rows = [refuses(wave, "a couple's amount", whole, less=[r for r in shares if r.dollars])]
            else:
                rows = []
            refused += rows
            extra += sum((r["dollars"] for r in rows), ZERO)
        if joint is not None and joint_check is None:
            joint_check = (joint, set(share_names), "not compared: no entry says that the shares make it up", None, None)
        held = extra
    else:
        own = {f: s for f, s in spec.items() if s["owner"] == owner and s["use"] in ("total", "part", "beside")}
        reads = {f: read_money(wave, f, tokens) for f in own}
        accuracy = {f: read_accuracy(wave, f, tokens) for f in own}
        mine = {f: b for f, b in brackets.items() if b["owner"] == owner and f != "V700"}
        marks = {f: read_bracket(wave, f, tokens) for f in mine}
        inside = [marks[f] for f in mine if mine[f]["use"] == "inside" and wave != 1969]
        total = next(f for f, s in own.items() if s["use"] == "total")
        parts = [reads[f] for f, s in own.items() if s["use"] == "part"]
        check, passed, refused = split_total(wave, reads[total], parts, inside, accuracy)
        alone = [reads[f] for f, s in own.items() if s["use"] == "beside"]
        alone += [marks[f] for f in mine if marks[f] not in inside]
        for read in alone:
            put(stands_alone(wave, read, accuracy.get(read.field)))
        outer = [reads[total], *alone]
        held = sum((r.dollars for r in outer if r.dollars is not None), ZERO)
        nameless = {r.field for r in outer if r.dollars is None}
        left = set(couple_fields)
        if wave == 1997 and any(reads[f].state == "added sample" for f in share_names if f in reads):
            left.add(joint)
    marked = [any(n[1] == MARK for n in r["notes"]) for r in passed]
    return {
        "passed": passed,
        "refused": refused,
        "check": check,
        "joint": joint_check,
        "left_to_couple": left,
        "held": held,
        "settled": sum((r["dollars"] for r, m in zip(passed, marked) if not m), ZERO),
        "marked": sum((r["dollars"] for r, m in zip(passed, marked) if m), ZERO),
        "refused_dollars": sum((r["dollars"] for r in refused if r["dollars"] is not None), ZERO),
        "without_dollars": nameless,
    }
