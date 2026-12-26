"""Compare the module with two calculations of one's own, on invented families only.

Start it from the repository's root. It imports the module from src/ there and opens no survey record.

For each wave it prints the families, the results (three for each family) and the differences from the second version,
own_calc_2.py, with the first ten kinds of them. It does the same for the sealed version, own_calc.py: a difference
counts as "ruled" if the second version, which works out the module's written rules, agrees with the module there, and
the kind of rule is known. Everything else counts in the last line, "DIFFERENCES: n".

Exit codes: 0 none, 1 differences, 2 stopped by the clock, 3 a planted mistake wasn't found.
"""
import itertools
import random
import sys
import time
from collections import Counter
from decimal import Decimal
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(Path.cwd() / "src"))

import own_calc as sealed  # noqa: E402
import own_calc_2 as second  # noqa: E402
from populace_dynamics.data import psid_yearly_labor_income as module  # noqa: E402

START = time.monotonic()
LIMIT = 21 * 60
SEED = 20261226
ROLES = {"head": "reference person", "spouse": "spouse", "couple": "couple"}
OWNERS = {"reference person": "head", "reference person or couple": "head or couple"}
ZERO = Decimal(0)
GONE = object()  # a field without a token
KINDS_SEEN = {}
STATES = {"top code", "bottom code", "one dollar or less", second.MARK, second.ROUNDING}
BAD_TOKENS = ["", " ", "abc", "nan", "+7", "1,2", "1 2", "7e2", "0x7", "--7", "-", "-0", "\u0663", "7_0", "7.5", "7.", ".5",
              "-7", "8", "987654321012", None, 5, GONE]
CONTROLS = {  # a planted mistake in a copy of the second version, and the right text that it replaces
    "marked pay loses its mark": ("    if read.unsettled:\n", "    if read.unsettled and wave < 1980:\n"),
    "too much is put down to rounding": ("abs(rest) < not_zero", "abs(rest) <= not_zero"),
    "a part's top code isn't turned round": (
        "first.minus(whole.amount, [r.amount for r in parts])",
        "first.minus(whole.amount, [first.Amount(r.dollars, r.amount.high, r.amount.low) for r in parts])"),
    "parts pass though they exceed the total": ("high < 0 and not small", "high < -50 and not small"),
}
CONTROL_WAVES = (1979, 1997, 2003)


def flawed_copies():
    text = (HERE / "own_calc_2.py").read_text(encoding="utf-8")
    copies = {}
    for name, (right, wrong) in CONTROLS.items():
        if text.count(right) != 1:
            raise SystemExit(f"control '{name}': its text stands {text.count(right)} times")
        space = {"__name__": "flawed", "__file__": str(HERE / "own_calc_2.py")}
        exec(compile(text.replace(right, wrong), "flawed", "exec"), space)
        copies[name] = space["person"]
    return copies


# ---- the invented families: a dictionary from variable to number, code or raw text


class Wave:
    def __init__(self, wave):
        self.wave = wave
        self.spec = sealed.specs(wave)
        self.brackets = {f: b for f, b in second.MORE["brackets"].get(str(wave), {}).items()}
        self.accuracy = {}
        for s in self.spec.values():
            if s["accuracy"] is not None:
                self.accuracy[s["accuracy"]] = s["accuracy_codes"]
        self.name_of = {item.variable: item.field for item in module.wave_fields(wave).fields.values()}
        self.variable_of = {name: variable for variable, name in self.name_of.items()}
        self.total = {s["owner"]: f for f, s in self.spec.items() if s["use"] == "total"}
        self.parts = {o: [f for f, s in self.spec.items() if s["owner"] == o and s["use"] == "part"] for o in self.total}
        self.joint, self.shares = second.shares_of(wave)
        self.whole_of = {}  # other whole amounts and their parts, 1993 only
        if wave == 1993:
            self.whole_of = {"V21731": ["V21733", "V21809", "V21803", "V21813"], "V21781": ["V21783", "V21811"],
                             "V21798": ["V21800", "V21812"]}
        self.values = {f: self.values_for(s) for f, s in self.spec.items()}

    def width(self, field):
        first, last = self.spec[field]["columns"]
        return last - first + 1

    def values_for(self, s):
        width = s["columns"][1] - s["columns"][0] + 1
        found = {0, 1, 2, 500, -1, 10**width - 1, 10**width - 2, 1 - 10 ** (width - 1), 2 - 10 ** (width - 1)}
        for limit in (s["top_code"], s["bottom_code"]):
            if limit is not None:
                found |= {int(limit) + step for step in (-1, 0, 1)}
        found |= {int(Decimal(str(s[end]))) + step for end in ("low", "high") for step in (-1, 0, 1)}
        found |= {int(code) for code in s["other_codes"]}
        if s["low"] < 0:
            found |= {-2, -500}
        found = {Decimal(v) for v in found}
        if s["decimals"]:
            found |= {Decimal(v) for v in ("0.01", "0.50", "0.99", "500.25", "999998.99", "999999.01", "-0.01")}
        return [v for v in sorted(found) if len(self.text(s, v)) <= width]

    @staticmethod
    def text(s, value):
        return f"{value:.2f}" if s["decimals"] else str(int(value))

    def is_amount(self, field, value):
        s = self.spec[field]
        return isinstance(value, (int, Decimal)) and value == value and str(int(value)) not in s["other_codes"]

    def most(self, field):
        s = self.spec[field]
        if s["top_code"] is not None:
            return Decimal(s["top_code"])
        return min(Decimal(str(s["high"])), Decimal(10 ** self.width(field) - 2)).to_integral_value(rounding="ROUND_DOWN")

    def least(self, field):
        s = self.spec[field]
        return max(Decimal(str(s["low"])), Decimal(2 - 10 ** (self.width(field) - 1))) if s["low"] < 0 else ZERO

    def fit(self, field, value):
        return min(max(Decimal(value), self.least(field)), self.most(field))

    def add_up(self, family, fields):
        return sum((Decimal(family[f]) for f in fields if self.is_amount(f, family[f])), ZERO)

    def settle(self, family, delta=0, joint_delta=0):
        """Set each total, and each whole amount, to the sum of its parts plus a difference."""
        for owner, total in self.total.items():
            if self.parts[owner]:
                family[total] = self.fit(total, self.add_up(family, self.parts[owner]) + delta)
        for whole, fields in self.whole_of.items():
            family[whole] = self.fit(whole, self.add_up(family, fields))
        if self.joint:
            family[self.joint] = self.fit(self.joint, self.add_up(family, self.shares) + joint_delta)
        return family

    def zero(self):
        family = {f: ZERO for f in self.spec}
        family |= {f: 1 if f == "V700" else 0 for f in self.brackets}
        return family | {f: 0 for f in self.accuracy}

    def ordinary(self, step=37):
        family = {f: Decimal(100 + step * i) for i, f in enumerate(self.spec)}
        family |= {f: 5 if f == "V700" else 3 for f in self.brackets}
        family |= {f: 1 for f in self.accuracy}
        return self.settle(family)

    def tokens(self, family, rng=None):
        out = {}
        for field, value in family.items():
            if value is GONE:
                continue
            if isinstance(value, tuple):  # raw
                out[field] = value[0]
            elif field in self.spec:
                text = self.text(self.spec[field], value)
                room = self.width(field)
                if rng is not None and len(text) < room:
                    pick = rng.random()
                    if pick < 0.2:
                        text = text.rjust(room)
                    elif pick < 0.4:
                        text = "-" + text[1:].rjust(room - 1, "0") if text.startswith("-") else text.rjust(room, "0")
                    elif pick < 0.45:
                        text = text + " "
                out[field] = text
            else:
                out[field] = str(value)
        return out


def families(w, rng):
    """All invented families of a wave. Yields (group, tokens)."""
    spec = w.spec
    normal = w.ordinary()
    backgrounds = [w.zero(), normal]
    for delta in (5000, -50):
        backgrounds.append(w.settle(dict(normal), delta, delta))
    low = dict(normal)
    for total in w.total.values():
        low[total] = ZERO
    backgrounds.append(low)
    for back in backgrounds:
        yield "background", w.tokens(back)
        for field in spec:
            for value in w.values[field]:
                family = back | {field: value}
                yield "one value", w.tokens(family)
                if spec[field]["use"] in ("part", "beside"):
                    yield "one value, totals follow", w.tokens(w.settle(dict(family)))
        for field, fact in w.brackets.items():
            for code in fact["codes"]:
                yield "bracket", w.tokens(back | {field: code})
        for field, codes in w.accuracy.items():
            for code in codes:
                yield "accuracy", w.tokens(back | {field: code})
        yield "no accuracy", w.tokens({f: v for f, v in back.items() if f not in w.accuracy})
    # every value of the total against every value of each part
    for owner, total in w.total.items():
        for part in w.parts[owner]:
            for whole_value, part_value in itertools.product(w.values[total], w.values[part]):
                yield "total and part", w.tokens(w.zero() | {total: whole_value, part: part_value})
        # two parts with codes, a total with one
        coded = {f: [w.most(f), *([w.least(f)] if spec[f]["low"] < 0 else []), *map(Decimal, spec[f]["other_codes"])]
                 for f in w.parts[owner]}
        for one, two in itertools.combinations(w.parts[owner], 2):
            for a, b in itertools.product(coded[one], coded[two]):
                for whole_value in (ZERO, Decimal(500), w.most(total)):
                    yield "two codes", w.tokens(w.zero() | {one: a, two: b, total: whole_value})
        # small and large differences, with none to all parts above zero
        steps = [Decimal(d) for d in (*range(-13, 14), -1000, 1000)]
        if spec[total]["decimals"]:
            steps += [Decimal(s) + Decimal(c) for s in range(-10, 10) for c in ("0.01", "0.50", "0.99")]
        for count in range(len(w.parts[owner]) + 1):
            for sign in (1, -1):
                family = w.zero()
                for i, field in enumerate(w.parts[owner][:count]):
                    negative = sign < 0 and spec[field]["low"] < 0
                    family[field] = Decimal(-40 if negative else 30 + i)
                for step in steps:
                    yield "difference", w.tokens(w.settle(dict(family), step, step))
                if all(spec[f]["low"] >= 0 for f in w.parts[owner][:count]):
                    break
    if w.joint:
        yield from joint_families(w, normal)
    for _ in range(1200):
        yield "random", w.tokens(random_family(w, rng), rng)
    for field in [*spec, *w.brackets, *w.accuracy]:
        for token in BAD_TOKENS:
            yield "bad token", w.tokens(normal | {field: token if token is GONE else (token,)})


def joint_families(w, normal):
    """All combinations of codes and kinds of amounts in the joint business amount and its four shares."""
    choices = []
    for field in w.shares:
        s = w.spec[field]
        kinds = [ZERO, Decimal(3), w.most(field)]
        if s["low"] < 0:
            kinds += [Decimal(-7), w.least(field)]
        kinds += [Decimal(code) for code in s["other_codes"]]
        choices.append(kinds)
    codes = [w.most(w.joint), w.least(w.joint), *map(Decimal, w.spec[w.joint]["other_codes"])]
    steps = (0, 1, -1, 2, -2, 3, -3, 4, -4, 1000, -1000) if w.wave == 1993 else (0, 1, 1000)
    for number, combination in enumerate(itertools.product(*choices)):
        base = dict(normal) if number % 2 else w.zero()
        base |= dict(zip(w.shares, combination))
        w.settle(base)
        for step in steps:
            joint = w.fit(w.joint, w.add_up(base, w.shares) + step)
            yield "joint", w.tokens(base | {w.joint: joint})
        for joint in codes if number % 3 == 0 or w.wave == 1993 else ():
            yield "joint", w.tokens(base | {w.joint: joint})


def random_family(w, rng):
    family = {}
    for field, s in w.spec.items():
        pick = rng.random()
        if pick < 0.45:
            family[field] = ZERO
        elif pick < 0.9:
            family[field] = w.fit(field, rng.randint(-9000 if s["low"] < 0 else 1, 60000))
        else:
            family[field] = rng.choice(w.values[field])
    if rng.random() < 0.85:
        steps = (0, 0, 0, 1, -1, 2, -2, 5, -5, 700, -700)
        w.settle(family, rng.choice(steps), rng.choice(steps))
        if w.wave == 1997 and rng.random() < 0.5:
            total = w.total["head"]
            family[total] = w.fit(total, family[total] + Decimal(rng.randint(-99, 99)) / 100)
    for field, fact in w.brackets.items():
        family[field] = rng.choice(fact["codes"])
    for field, codes in w.accuracy.items():
        family[field] = rng.choice(codes)
    return family


# ---- one shape for the module's results and the second version's


def shape(w, result):
    """The module's result with variables for field names, in the second version's shape."""
    names = w.variable_of
    passed, refused = [], []
    for row in result.amounts:
        passed.append({
            "owner": OWNERS.get(row.owner, row.owner), "kind": row.kind, "year": row.income_year, "dollars": row.dollars,
            "bound": row.bound, "terms": {(t.variable, t.sign) for t in row.terms},
            "notes": {note for note in row.cautions if note[1] in STATES}, "accuracy": set(row.accuracy)})
        if len(row.terms) != 1 or row.left_out is not None or not row.flags:
            passed[-1]["bound"] = "a row that isn't one field"
    for row in result.refusals:
        refused.append({
            "reason": row.reason, "owner": OWNERS.get(row.owner, row.owner), "year": row.income_year, "dollars": row.dollars,
            "bound": row.bound, "terms": {(t.variable, t.sign) for t in row.terms}, "inside": {names[f] for f in row.inside},
            "notes": {note for note in row.cautions if note[1] in STATES}})
    check, joint, account = result.check, result.joint, result.account
    return {
        "passed": passed, "refused": refused,
        "check": check and (names[check.total], check.outcome, check.difference, check.bound),
        "joint": joint and (names[joint.joint], {names[f] for f in joint.shares}, joint.outcome, joint.difference, joint.bound),
        "left_to_couple": {names[f] for f in result.left_to_couple},
        "held": account.held, "settled": account.passed, "marked": account.kind_not_settled,
        "refused_dollars": account.refused, "without_dollars": {names[f] for f in account.without_dollars}}


def main_field(row):
    return next(field for field, sign in row["terms"] if sign == 1)


def differences(theirs, ours):
    """Every point where two results in the same shape differ: (what, where, theirs, ours)."""
    found = []
    for side, points in (("passed", ("owner", "year", "dollars", "bound", "terms", "notes", "accuracy")),
                         ("refused", ("reason", "owner", "year", "dollars", "bound", "terms", "inside", "notes"))):
        a, b = ({main_field(row): row for row in result[side]} for result in (theirs, ours))
        if len(a) != len(theirs[side]) or len(b) != len(ours[side]):
            found.append((f"{side}: a field twice", "", sorted(a), sorted(b)))
        for field in sorted(a.keys() | b.keys()):
            if field not in a or field not in b:
                found.append((f"{side}: row", field, field in a, field in b))
                continue
            for point in points:
                if a[field][point] != b[field][point]:
                    found.append((f"{side}: {point}", field, a[field][point], b[field][point]))
            for row in (a[field],):
                if row["dollars"] is not None and row["dollars"] == 0 and row["dollars"].is_signed():
                    found.append((f"{side}: minus zero", field, row["dollars"], ZERO))
            if side == "passed":
                KINDS_SEEN.setdefault(b[field]["kind"], set()).add(a[field]["kind"])
    for point in ("check", "joint", "left_to_couple", "held", "settled", "marked", "refused_dollars", "without_dollars"):
        if theirs[point] != ours[point]:
            found.append((point, "", theirs[point], ours[point]))
    if theirs["held"] != theirs["settled"] + theirs["marked"] + theirs["refused_dollars"]:
        found.append(("the account doesn't add up", "", theirs["held"], ""))
    return found


def run_module(w, owner, tokens, record=None):
    """The module's result for one person, or its error."""
    answers = {w.name_of[f]: t for f, t in tokens.items() if f in w.name_of}
    try:
        return module.person_year(w.wave, ROLES[owner], answers, record=record)
    except module.LaborIncomeError as error:
        return error


def run_own(person, wave, tokens, owner):
    try:
        return person(wave, tokens, owner)
    except sealed.BadRecord as error:
        return error


def error_text(w, error, field, tokens):
    """What is wrong with the module's message: it must name the wave and the field, and no answer."""
    text = str(error)
    problems = []
    if str(w.wave) not in text or w.name_of.get(field, "?") not in text:
        problems.append("names no wave or field")
    token = tokens.get(field)
    if isinstance(token, str) and len(token.strip()) > 2 and token.strip() in text:
        problems.append("repeats the answer")
    return problems


# ---- the sealed version's results in a coarser shape, since it has fewer reasons

GROUPS = {
    "mixed total": "mixed", "mixed_rest_of_total": "mixed", "no_part_in_dollars": "mixed",
    "spouse_total_parts_not_settled": "mixed", "parts exceed the total": "exceeds", "total_below_wages": "exceeds",
    "unexplained remainder": "difference", "net loss that the total doesn't show": "difference",
    "remainder of a top, bottom or low code": "difference", "total_differs_from_parts": "difference",
    second.ROUNDING: "difference", "added sample": "sample", "parts_not_calculated": "sample",
    "not_calculated_latino_sample": "sample", "not_calculated_immigrant_sample": "sample",
    "a couple's amount": "couple", "owner not settled": "couple", "couple_amount_not_split": "couple",
    "joint amount differs from its shares": "joint", "joint_differs": "joint",
    "joint_differs_within_rounding_or_codes": "joint, explained",
}
JOINT_GROUPS = {"equal": "agrees", "agrees": "agrees", "differs": "differs", "difference refused": "differs",
                "differs_within_rounding_or_codes": "differs", "the joint amount is a missing answer": "differs",
                "a share has only an added-sample code": "not compared", "not_compared": "not compared"}


def coarse(w, results):
    found = {}
    for owner, result in results.items():
        for row in result["passed"]:
            marked = any(note[1] == second.MARK for note in row["notes"])
            found[owner, "passes", main_field(row)] = (row["dollars"], row["bound"], marked)
        for row in result["refused"]:
            fields = tuple(sorted(field for field, _ in row["terms"]))
            if fields[0] in w.brackets:
                continue
            group = GROUPS[row["reason"]]
            if w.joint in fields and group == "difference":
                group = "joint, explained"
            found[owner, "refused", fields] = (row["dollars"], row["bound"], group)
        if result["joint"]:
            found[owner, "joint", result["joint"][0]] = JOINT_GROUPS.get(result["joint"][2], "not compared")
    return found


def coarse_sealed(result):
    found = {}
    for row in result["passed"]:
        found[row["owner"], "passes", row["fields"][0]] = (row["dollars"], second.WORDS[row["bound"]], row["mark"] is not None)
    for row in result["refused"]:
        bound = None if row["dollars"] is None else second.WORDS[row["bound"]]
        found[row["owner"], "refused", tuple(sorted(row["fields"]))] = (row["dollars"], bound, GROUPS[row["reason"]])
    for row in result["joint"]:
        found["couple", "joint", row["fields"][0]] = JOINT_GROUPS[row["outcome"]]
    return found


def rule_of(w, key, results):
    """The written rule of the module behind a difference from the sealed version, or None."""
    owner, what, field = key
    if owner == "couple":
        if "V21731" in field:
            return "1993: the whole farm amount isn't compared with its shares"
        if w.wave == 1993:
            return "1993: allowance for rounding, codes and an unknown loss in the joint business amount"
        if w.wave == 1997 and results["couple"]["joint"][2].startswith("a share"):
            return "1997: the joint amount stands in for shares with an added-sample code"
        return None
    outcome = results[owner]["check"]
    reasons = {row["reason"] for row in results[owner]["refused"]}
    if outcome[1] == "total refused":
        return ("an added-sample code in total or parts refuses the whole total" if "added sample" in reasons
                else "parts exceed the total: no part passes, the whole total is refused")
    if outcome[1] == "remainder refused":
        if str(w.wave) in second.MORE["parts_the_total_leaves_open"]:
            return "a part that the total may leave out: at least"
        if outcome[2] == 0:
            return "a remainder of zero with a code stays refused"
    return None


# ---- sums over a person and over families


def add_bounds(bounds):
    known = {b for b in bounds if b is not None} - {"exact"}
    return "exact" if not known else known.pop() if len(known) == 1 else "above or below"


def check_sums(w, batch):
    """merge_amounts, family_years, unresolved_pay and joint_checks on whole families. Returns what differs."""
    found = []
    everything, records = [], []
    for number, tokens in enumerate(batch):
        results = [run_module(w, owner, tokens, number) for owner in ROLES]
        if any(isinstance(r, Exception) for r in results):
            continue
        answers = {w.name_of[f]: t for f, t in tokens.items() if f in w.name_of}
        records.append((number, answers))
        everything += results
        amounts = [a for r in results for a in r.amounts]
        for rows in (results[0].amounts, results[1].amounts, amounts):
            if not rows:
                continue
            settled = [r for r in rows if not r.kind_not_settled]
            marked = [r for r in rows if r.kind_not_settled]
            whole = module.merge_amounts(rows, include=module.KIND_NOT_SETTLED)
            if (whole.dollars, whole.bound) != (sum((r.dollars for r in rows), ZERO), add_bounds(r.bound for r in rows)):
                found.append(("merge: all pay", str(number), whole.dollars, ""))
            if whole.kind_not_settled != bool(marked):
                found.append(("merge: mark", str(number), whole.kind_not_settled, bool(marked)))
            owners = {r.owner for r in rows}
            if whole.owner != (owners.pop() if len(owners) == 1 else None) or whole.income_year != w.wave - 1:
                found.append(("merge: owner or year", str(number), whole.owner, ""))
            try:
                plain = module.merge_amounts(rows)
            except module.LaborIncomeError:
                if settled:
                    found.append(("merge: refused", str(number), "", ""))
                continue
            left = plain.left_out
            ours = (sum((r.dollars for r in settled), ZERO), add_bounds(r.bound for r in settled), bool(settled),
                    sum((r.dollars for r in marked), ZERO) if marked else None, plain.kind_not_settled)
            theirs = (plain.dollars, plain.bound, True, left.dollars if left else None, False)
            if ours != theirs:
                found.append(("merge: settled pay", str(number), theirs, ours))
            again = module.merge_amounts([plain], include=module.KIND_NOT_SETTLED)
            if again.dollars != whole.dollars or len(again.terms) != len(rows):
                found.append(("merge: a sum again", str(number), again.dollars, whole.dollars))
            try:
                module.merge_amounts([plain, rows[0]])
                found.append(("merge: a field twice", str(number), "", ""))
            except module.LaborIncomeError:
                pass
    turned = module.family_years(w.wave, reversed(records))
    if [r for number, _ in records for r in turned[number]] != everything:
        found.append(("family_years: another order", "", "", ""))
    for attempt in (lambda: module.family_years(w.wave, [records[0], records[0]]),
                    lambda: module.unresolved_pay([everything[0]] * (1 if everything[0].left_to_couple else 2)), lambda: module.joint_checks(everything[:3] * 2)):
        try:
            attempt()
            found.append(("a repeated or lone result passes", "", "", ""))
        except module.LaborIncomeError:
            pass
    reasons = {}
    for row in (row for r in everything for row in r.refusals):
        reasons.setdefault(row.reason, []).append(row)
    ours = {}
    for reason, rows in reasons.items():
        dollars = [r.dollars for r in rows if r.dollars is not None]
        ours[reason] = (sum((d for d in dollars if d > 0), ZERO), sum((d for d in dollars if d < 0), ZERO),
                        add_bounds(r.bound for r in rows), len(rows), len(rows) - len(dollars),
                        sum(any(note[1] == second.MARK for note in r.cautions) for r in rows))
    theirs = {u.reason: (u.gains, u.losses, u.bound, u.count, u.without_dollars, u.kind_not_settled)
              for u in module.unresolved_pay(everything)}
    if ours != theirs:
        found.append(("unresolved_pay", "", theirs, ours))
    ours = Counter(r.joint.outcome for r in everything if r.joint is not None)
    theirs = {c.outcome: c.families for c in module.joint_checks(everything) if c.waves == (w.wave,)}
    if dict(ours) != theirs:
        found.append(("joint_checks", "", theirs, dict(ours)))
    return found


# ---- the run


def plain(value):
    if isinstance(value, (set, frozenset)):
        return "{" + ", ".join(sorted(plain(v) for v in value)) + "}"
    if isinstance(value, (tuple, list)):
        return "(" + ", ".join(plain(v) for v in value) + ")"
    return str(value)


def main():
    copies = flawed_copies()
    caught = dict.fromkeys(copies, 0)
    every, ruled, unruled = Counter(), Counter(), Counter()
    totals = Counter()
    stopped = False
    print(f"waves: {len(sealed.WAVES)} own, {len(module.registered_waves())} in the module; seed {SEED}")
    if tuple(sealed.WAVES) != tuple(module.registered_waves()):
        print("the waves differ")
        every["waves"] += 1
    for wave in sealed.WAVES:
        w = Wave(wave)
        rng = random.Random(SEED + wave)
        count, valid, groups = 0, 0, Counter()
        kinds, examples, batch = Counter(), {}, []
        sealed_kinds = Counter()

        def note(kind, group):
            what, where, theirs, ours = kind
            kinds[what, where] += 1
            examples.setdefault((what, where), f"[{group}] module {plain(theirs)}; own {plain(ours)}")

        for group, tokens in families(w, rng):
            if time.monotonic() - START > LIMIT:
                stopped = True
                break
            count += 1
            groups[group] += 1
            theirs, ours, agree = {}, {}, True
            for owner in ROLES:
                a, b = run_module(w, owner, tokens), run_own(second.person, wave, tokens, owner)
                if isinstance(a, Exception) or isinstance(b, Exception):
                    if not isinstance(b, Exception):
                        note(("module alone stops", owner, a, "a result"), group)
                        agree = False
                    elif not isinstance(a, Exception):
                        if b.field in w.name_of:
                            note(("module doesn't stop", b.field, "a result", b), group)
                            agree = False
                    elif group == "bad token":
                        for problem in error_text(w, a, b.field, tokens):
                            note((f"message {problem}", b.field, a, b), group)
                    theirs[owner] = ours[owner] = None
                    continue
                theirs[owner], ours[owner] = shape(w, a), b
                found = differences(theirs[owner], ours[owner])
                agree = agree and not found
                for kind in found:
                    note(kind, group)
                if wave in CONTROL_WAVES and not found:
                    for name, person in copies.items():
                        c = run_own(person, wave, tokens, owner)
                        caught[name] += isinstance(c, Exception) or bool(differences(theirs[owner], c))
            stops = any(value is None for value in theirs.values())
            valid += not stops
            if group == "random" and len(batch) < 150:
                batch.append(tokens)
            # the sealed version
            try:
                first = coarse_sealed(sealed.calculate(wave, tokens))
            except sealed.BadRecord:
                first = None
            if first is None or stops:
                if (first is None) != stops:
                    label = "a token: minus zero, all nines at an open end, a field that the module doesn't read, no accuracy code"
                    (ruled if agree else unruled)[label] += 1
                    sealed_kinds["ruled" if agree else "not ruled"] += 1
                continue
            a, b = coarse(w, theirs), coarse(w, ours)
            for key in a.keys() | first.keys():
                if a.get(key) != first.get(key):
                    rule = rule_of(w, key, ours) if a.get(key) == b.get(key) else None
                    if rule is None:
                        unruled[f"{wave} {key[0]} {key[1]} {plain(key[2])[:80]}"] += 1
                        examples.setdefault(("sealed", plain(key)), f"module {plain(a.get(key))}; own {plain(first.get(key))}")
                    else:
                        ruled[rule] += 1
                    sealed_kinds["not ruled" if rule is None else "ruled"] += 1
        if stopped:
            print(f"{wave}: STOPPED by the clock after {count} families")
            break
        for kind in check_sums(w, batch):
            note(kind, "sums")
        n = sum(kinds.values())
        totals.update(families=count, results=3 * count, valid=valid, second=n)
        print(f"{wave}: families {count} (without an error {valid}), results {3 * count}, differences {n}; sealed version: "
              f"ruled {sealed_kinds['ruled']}, not ruled {sealed_kinds['not ruled']}; {time.monotonic() - START:.0f} s")
        for (what, where), number in kinds.most_common(10):
            print(f"    {number} x {what} {where}: {examples[what, where][:300]}")
        extra = [key for key in examples if key[0] == "sealed"]
        for key in extra[:10]:
            print(f"    sealed, not ruled: {key[1][:120]}: {examples[key][:200]}")
        for (what, _), number in kinds.items():
            every[what] += number
        sys.stdout.flush()
    print("\nSecond version, differences by kind, all waves:")
    for what, number in every.most_common():
        print(f"    {number} x {what}")
    print("Sealed version, differences that a written rule of the module explains:")
    for what, number in ruled.most_common():
        print(f"    {number} x {what}")
    print("Sealed version, differences that no rule explains:")
    for what, number in unruled.most_common(20):
        print(f"    {number} x {what}")
    print("Kinds of pay, own word and the table's:")
    for kind, words in sorted(KINDS_SEEN.items()):
        print(f"    {kind}: {', '.join(sorted(words))}")
    print("Controls, planted mistakes: results in which the comparison finds each one")
    for name, number in caught.items():
        print(f"    {name}: {number}")
    n = sum(every.values()) + sum(unruled.values())
    print(f"\nfamilies {totals['families']}, results {totals['results']}, seconds {time.monotonic() - START:.0f}")
    print(f"second version: {sum(every.values())}; sealed version: {sum(ruled.values())} ruled (not in the last line), "
          f"{sum(unruled.values())} not ruled")
    print(f"DIFFERENCES: {n}")
    if stopped:
        return 2
    if not all(caught.values()):
        return 3
    return 1 if n else 0


if __name__ == "__main__":
    sys.exit(main())
