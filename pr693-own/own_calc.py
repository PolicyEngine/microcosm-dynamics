"""A second calculation of a person's yearly labor income, from facts.json and the plan's rules only.

calculate(wave, tokens) takes the text of each field and gives back what passes, what is refused and why, the
bounds, the accuracy pairs and what became of the couple's joint amounts. BadRecord names the wave and the field.
"""
import json
import re
from decimal import Decimal
from pathlib import Path

FACTS = json.loads(Path(__file__).resolve().with_name("facts.json").read_text(encoding="utf-8"))
WAVES = tuple(sorted(int(w) for w in FACTS["waves"]))
UNSETTLED = {"roomers_gardening_labor", "roomers_gardening_asset", "roomers_labor", "roomers_asset", "other_job"}
MARK = "kind_not_settled"
OWN_BUSINESS = {"farm_labor", "farm_asset", "business_labor", "business_asset", "gardening_labor", "gardening_asset",
                "gardening_whole"}
JOINT_ROUNDING = 2  # four shares and the joint amount, each half a dollar off at most: 2.5, so whole dollars differ by 2


class BadRecord(ValueError):
    def __init__(self, wave, field, why):
        super().__init__(f"wave {wave}, field {field}: {why}")
        self.wave, self.field = wave, field


class Amount:
    """A number with the least and the most it can stand for. None in low or high: no limit. dollars None: not an amount."""

    def __init__(self, dollars, low, high, code=None):
        self.dollars, self.low, self.high, self.code = dollars, low, high, code


def specs(wave):
    return FACTS["waves"][str(wave)]["fields"]


def number(wave, field, token, spec):
    if not isinstance(token, str):
        raise BadRecord(wave, field, "no text")
    first, last = spec["columns"]
    if len(token) > last - first + 1:
        raise BadRecord(wave, field, "too long")
    text = token.strip(" ")
    form = r"-?[0-9]*\.[0-9]{2}" if spec["decimals"] == 2 else r"-?[0-9]+"
    if not re.fullmatch(form, text):
        raise BadRecord(wave, field, "not a number of this field")
    return Decimal(text) + 0


def read_amount(wave, field, token, spec):
    value = number(wave, field, token, spec)
    if value == value.to_integral_value() and str(int(value)) in spec["other_codes"]:
        code = spec["other_codes"][str(int(value))]
        if code == "loss_of_unknown_size":
            return Amount(None, None, Decimal(-1), code)
        return Amount(None, None, None, code)
    if spec["top_code"] is not None and value == spec["top_code"]:
        return Amount(value, value, None)
    if spec["bottom_code"] is not None and value == spec["bottom_code"]:
        return Amount(value, None, value)
    if not Decimal(str(spec["low"])) <= value <= Decimal(str(spec["high"])):
        raise BadRecord(wave, field, "the entry doesn't describe this number")
    if spec["one_is_one_or_less"] and value == 1:
        return Amount(value, None, value)
    return Amount(value, value, value)


def bound(low, high):
    if low is None and high is None:
        return "unknown"
    if low is None:
        return "at_most"
    if high is None:
        return "at_least"
    return "exact" if low == high else "between"


def row(wave, owner, kind, fields, dollars, low, high, reason=None, marked=False):
    return {
        "owner": owner,
        "kind": kind,
        "fields": tuple(fields),
        "dollars": dollars,
        "low": low,
        "high": high,
        "bound": bound(low, high),
        "reason": reason,
        "mark": MARK if marked else None,
        "approximate": reason is None and kind in OWN_BUSINESS,
        "income_year": wave - 1,
    }


def minus(whole, parts):
    """whole less the parts: the number, and the least and the most it can stand for."""
    dollars = None if whole.dollars is None else whole.dollars - sum((p.dollars for p in parts), Decimal(0))
    low = high = None
    if whole.low is not None and all(p.high is not None for p in parts):
        low = whole.low - sum((p.high for p in parts), Decimal(0))
    if whole.high is not None and all(p.low is not None for p in parts):
        high = whole.high - sum((p.low for p in parts), Decimal(0))
    return dollars, low, high


def holds_zero(low, high, slack=0):
    return (low is None or low - slack <= 0) and (high is None or high + slack >= 0)


def one_field(wave, field, spec, amount, passes, reason):
    """The row of one field: it passes, or is refused for the reason, or for a code that isn't an amount."""
    marked = spec["kind"] in UNSETTLED
    if amount.dollars is None:
        return False, row(wave, spec["owner"], spec["kind"], [field], None, None, None, amount.code, marked)
    return passes, row(wave, spec["owner"], spec["kind"], [field], amount.dollars, amount.low, amount.high,
                       None if passes else reason, marked)


def calculate(wave, tokens):
    if wave not in WAVES:
        raise BadRecord(wave, None, "no such wave")
    spec = specs(wave)
    amounts, accuracy = {}, {}
    for field, s in spec.items():
        if field not in tokens:
            raise BadRecord(wave, field, "missing")
        amounts[field] = read_amount(wave, field, tokens[field], s)
    for field, s in spec.items():
        if s["accuracy"] is not None:
            if s["accuracy"] not in tokens:
                raise BadRecord(wave, s["accuracy"], "missing")
            text = tokens[s["accuracy"]]
            if not isinstance(text, str) or not re.fullmatch(r"[0-9]", text) or int(text) not in s["accuracy_codes"]:
                raise BadRecord(wave, s["accuracy"], "not a code of this field")
            accuracy[field] = (s["accuracy"], int(text), s["accuracy_basis"])
    passed, refused, joint = [], [], []

    def put(item):
        (passed if item[0] else refused).append(item[1])

    for owner in ("head", "spouse"):
        own = {f: s for f, s in spec.items() if s["owner"] == owner}
        total = next(f for f, s in own.items() if s["use"] == "total")
        parts = [f for f, s in own.items() if s["use"] == "part"]
        whole = amounts[total]
        if not parts:  # 1969's head, and the spouse in every wave but 1993: one total, never split
            why = "no_part_in_dollars" if owner == "head" else "spouse_total_parts_not_settled"
            put(one_field(wave, total, own[total], whole, False, why))
        else:
            for f in parts:
                put(one_field(wave, f, own[f], amounts[f], True, None))
            if whole.dollars is None:
                put(one_field(wave, total, own[total], whole, False, None))
            else:
                known = [amounts[f] for f in parts if amounts[f].dollars is not None]
                rest, low, high = minus(whole, known)
                if wave <= 1975:  # the rest of the total is one mixed amount
                    why = "mixed_rest_of_total" if rest >= 0 else "total_below_wages"
                    refused.append(row(wave, owner, "mixed", [total, *parts], rest, low, high, why))
                elif rest != 0:
                    why = "total_differs_from_parts" if len(known) == len(parts) else "parts_not_calculated"
                    refused.append(row(wave, owner, "difference", [total, *parts], rest, low, high, why))
        for f, s in own.items():
            if s["use"] == "beside":
                put(one_field(wave, f, s, amounts[f], True, None))
    for f, s in spec.items():
        if s["owner"] == "couple" and s["use"] == "beside":
            put(one_field(wave, f, s, amounts[f], False, "couple_amount_not_split"))
    make_up = FACTS["shares_make_up_joint_amount"].get(str(wave))
    if make_up:
        for name in sorted(make_up):
            field, shares = make_up[name]["joint"], make_up[name]["shares"]
            whole = amounts[field]
            rest, low, high = minus(whole, [amounts[f] for f in shares])
            if rest == 0:
                outcome = "agrees"
            elif holds_zero(low, high, JOINT_ROUNDING):
                outcome = "differs_within_rounding_or_codes"
            else:
                outcome = "differs"
            joint.append({"name": name, "fields": (field, *shares), "outcome": outcome})
            if outcome != "agrees":
                refused.append(row(wave, "couple", "joint_difference", [field, *shares], rest, low, high,
                                   "joint_" + outcome))
    else:
        for f, s in spec.items():
            if s["use"] == "joint":
                joint.append({"name": "business", "fields": (f,), "outcome": "not_compared"})
    return {"wave": wave, "income_year": wave - 1, "passed": passed, "refused": refused, "joint": joint,
            "accuracy": accuracy}


def sums(result, owner):
    """What passes for a person: without the pay whose kind isn't settled, and that pay apart."""
    mine = [r for r in result["passed"] if r["owner"] == owner]
    return {
        "settled": sum((r["dollars"] for r in mine if r["mark"] is None), Decimal(0)),
        MARK: sum((r["dollars"] for r in mine if r["mark"] is not None), Decimal(0)),
    }
