"""What the helpers of the group tests promise, tried many times."""

import sys

sys.path.insert(0, "tests/group_breakdowns")

import test_source_groups as t  # noqa: E402

BAD = 0


def expect(what, good):
    global BAD
    BAD += not good
    print("holds" if good else "BROKEN", what)


def rejects(name, message, supplied=()):
    def call():
        raise t.sg.SourceGroupError(message)

    try:
        t.refused(name, call, supplied=supplied)
    except AssertionError:
        return True
    return False


# The check of a refusal's message.
expect("Invalid age is taken for age", not rejects("age", "Invalid age"))
expect("last_year isn't taken for year", rejects("year", "Invalid last_year"))
for told in ("True", "False", "inf", "-inf", "nan", "None", "NaT", "<NA>"):
    message = f"Invalid age: {told}"
    expect(f"{message} isn't taken", rejects("age", message))
expect("a digit isn't taken", rejects("age", "Invalid age in row 7"))
expect(
    "a supplied word isn't taken", rejects("sex", "Invalid sex: MALE", ["MALE"])
)
t.SECRETS.add("qwxagezvkjp")
expect(
    "a secret with a name in it isn't taken",
    rejects("age", "Invalid age: qwxagezvkjp"),
)
t.SECRETS.discard("qwxagezvkjp")
expect(
    "a table's own digits are taken",
    not rejects(t.TABLE_19, f"{t.TABLE_19} needs choices"),
)


class Told:
    """A generator that gives what it is told to."""

    def __init__(self, *numbers):
        self.numbers = [*numbers]

    def uniform(self, low, high):
        return self.numbers.pop(0)


real = t.RNG
t.RNG = Told(3.0, 2.0, 2.5)
expect("a whole draw is drawn again", t.broken(1, 5) == 2.5)
t.RNG = real
old = t.word()


import test_compared_tables as c  # noqa: E402


class Again:
    """A generator that gives these words, one after another."""

    def __init__(self, *words):
        self.words = [*words]

    def integers(self, *_, **__):
        return None

    def choice(self, *_):
        return [*self.words.pop(0)]


for module, taken in (
    (t, ["unclassified", "qqmaleqqqqq", "qqnanqqqqqq", "population"]),
    (c, ["unsupported", "population", "denominator", "unclassified"]),
):
    real, new = module.RNG, "qwxzqwxzqwx"
    module.RNG = Again()
    old = "zxqwzxqwzxqw"
    module.RNG = Again(old, old, old[:10], f"q{old}", *taken, new)
    first, second = module.word(), module.word()
    module.RNG = real
    expect(
        f"{module.__name__}: no word of the register, no word twice and no "
        "part of an earlier word is drawn",
        (first, second) == (old, new),
    )

# The new looks at a refusal.
expect("a code isn't taken", rejects("sex", "Invalid sex: female"))
expect(
    "a value inside a longer word isn't taken",
    rejects("age", "Invalid age: valueTrue"),
)
expect(
    "a supplied word inside a longer one isn't taken",
    rejects("sex", "Invalid sex: xqzwqkx", ["qzwqk"]),
)
people = t.frame({"sex": ["unknown", None]})


def tells(*_):
    raise t.sg.SourceGroupError("Invalid sex: unknown")


try:
    t.refused("sex", tells, people)
except AssertionError as error:
    expect("a value of a frame isn't taken", "unknown" in str(error))
else:
    expect("a value of a frame isn't taken", False)
for kind, values in ((object, []), (int, [5]), (float, [5]), (str, ["male"])):
    cell = t.hostile(kind, *values)
    for name, use in {
        "__str__": str,
        "__repr__": repr,
        "__eq__": lambda x: x == 1,
        "__getattribute__": lambda x: x.strip,
        "__float__": float,
        "__class__": lambda x: isinstance(x, bytes),
        "__add__": lambda x: x + 1,
        "__hash__": hash,
    }.items():

        def quiet(use=use, cell=cell):
            try:
                use(cell)
            except RuntimeError:
                pass
            raise t.sg.SourceGroupError("Invalid age")

        try:
            t.refused("age", quiet)
        except AssertionError as error:
            good = name in str(error) or "__getattribute__" in str(error)
        else:
            good = False
        expect(f"a call of {name} of a hostile {kind.__name__} shows", good)
expect("an ordinary refusal still passes", not rejects("age", "Invalid age"))

# Storage alone is wrong in a sparse column of codes.
for table, column in (
    (t.TABLE_6, "sex"),
    (t.TABLE_19, "sex"),
    (t.TABLE_19, "marital_status"),
    (t.TABLE_19, t.REPORT),
):
    case, plain = t.small(table)
    values = plain["people"][column]
    odd = [*t.odd_columns(values, "code", column)]
    odd = [s for s in odd if isinstance(s.dtype, t.pd.SparseDtype)]
    frames = t.frames_of(plain)
    for series in odd:
        dense = t.cells([*series])
        t.agree(case, plain, t.swapped(frames, "people", column, dense))
    expect(f"{column}: the same {odd[0].dtype} cells pass as objects", True)
    expect(f"{column}: one sparse column", len(odd) == 1)

few = 99
for table in (t.TABLE_19, t.TABLE_21, t.TABLE_6) * 1000:
    _, plain = t.small(table)
    few = min(few, sum(sex is not None for sex in plain["people"]["sex"]))
expect(f"a small scene has at least {few} people with a sex", few > 1)

real = t.spread


def worst(items, size):
    """The pairs of codes without a sex come first."""
    items = [*items]
    if isinstance(items[0], tuple):
        return sorted(items, key=lambda pair: pair[0] is not None)[:size]
    return real(items, size)


t.spread, few = worst, 99
for table in (t.TABLE_19, t.TABLE_21) * 100:
    _, plain = t.small(table)
    few = min(few, sum(sex is not None for sex in plain["people"]["sex"]))
t.spread = real
expect(f"at the worst {few} people of a small scene have a sex", few == 2)
# The fixtures.
bad = {"fifths": 0, "blank": 0, "ties": 0, "first": 0, "mass": 0}
for turn in range(600):
    size = (60, 150)[turn % 2]
    ids = t.shuffled(range(size + size // 2))
    sample, inside = t.drawn_sample(ids, size), {*ids[:size]}
    for value in (t.OWN_VALUE, t.SHARED_VALUE):
        held = dict(zip(sample["person_id"], sample[value], strict=True))
        bad["blank"] += all(held[p] is not None for p in inside)
        for _, members in t.RANKED.values():
            ranks = t.ranks_of(sample[value], sample[t.WEIGHT], members(sample))
            pairs = zip(sample["person_id"], ranks, strict=True)
            found = {rank for person, rank in pairs if person in inside}
            bad["fifths"] += found != {1, 2, 3, 4, 5, None}
for _ in range(3000):
    ids = t.shuffled(range(1, 128))[: t.SAMPLE]
    sample = t.drawn_sample(ids, t.PEOPLE)
    at = sample["person_id"].index(ids[0])
    bad["first"] += not sample[t.WEIGHT][at]
    for value in (t.OWN_VALUE, t.SHARED_VALUE):
        bad["first"] += sample[value][at] is None
        full = [v for v in sample[value] if v is not None]
        bad["ties"] += len(full) == len({*full})
        for people in t.apart(sample):
            mass = [
                sample[t.WEIGHT][i]
                for i in people
                if sample[value][i] is not None
            ]
            bad["mass"] += sum(w > 0 for w in mass) < 2
expect(f"every fifth, a blank, a tie and a weight are there: {bad}", not any(bad.values()))
bad, fewest = 0, 99
for _ in range(3000):
    rule = t.drawn_rule({}, years=t.whole(4, 9))
    ids = t.shuffled(range(1, 128))[: t.SAMPLE]
    born = [t.whole(1900, 1950) for _ in ids]
    history = t.drawn_history(ids, born, rule, counted=False)
    rows = [*zip(*history.values(), strict=True)]
    fewest = min(fewest, len(rows))
    for at in (0, -1):
        start, stop = born[at] + rule.first_age, born[at] + rule.last_age
        bad += not any(
            who == ids[at] and start <= year <= stop and all(paid)
            for who, year, *paid in rows
        )
expect(f"the first and the last person have a record ({fewest} rows)", not bad)
bad = 0
for size in [*range(2, 30)] * 40:
    bad += t.frame({"a": range(size)}).index.is_unique
expect("an index repeats itself", not bad)
bad = 0
for _ in range(20000):
    row = t.neighbors(5)
    bad += len({high - low for low, high in zip(row, row[1:], strict=False)}) > 1
expect("floats in a row lie equally far apart", not bad)
bad = {}
for table, place, column, kind in t.COLUMNS * 60:
    if kind != "id" and column not in t.NEVER_BLANK:
        _, plain = t.small(table)
        name = t.SPOKEN.get(column, column)
        bad[name] = bad.get(name, 0) + (None not in plain[place][column])
expect(f"each column of a small scene has a blank: {bad}", not any(bad.values()))
series = [*t.storages([None, *t.shuffled(range(9))], "number")]
kinds = {str(s.dtype) for s in series}
expect(f"{len(series)} storages: {sorted(kinds)}", len(kinds) > 14)
under = [s.array._data[0] for s in series if hasattr(s.array, "_mask")]
expect(f"under a blank lies {under}", len({*map(float, under)}) > 9)
print(BAD, "broken promises")
sys.exit(BAD > 0)
