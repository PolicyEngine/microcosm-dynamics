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


class Again:
    def __init__(self):
        self.words = [old, old, "abcdefghijk"]

    def integers(self, *_):
        return None

    def choice(self, *_):
        return [*self.words.pop(0)]


t.RNG = Again()
expect("a word that was drawn is drawn again", t.word() == "abcdefghijk")
t.RNG = real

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
