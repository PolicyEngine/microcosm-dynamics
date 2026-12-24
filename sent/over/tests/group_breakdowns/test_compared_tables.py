"""The register of compared tables: what its loader takes and refuses.

Every invented value is drawn from one generator. The other numbers are the
register's own or limits that the loader states, with a comment that says
which, or they are the bounds of a draw and the sizes of a made-up text.
"""

import json
import re
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import FrozenInstanceError, is_dataclass
from hashlib import sha256
from types import NoneType

import numpy as np
import pytest

from populace_dynamics.group_breakdowns import compared_tables as ct

RNG = np.random.default_rng([2376621269, 1])
RAW = json.loads(ct.REGISTER_FILE.read_bytes())
# The digest of the committed register. A new register needs a new digest.
PINNED = "af2e75eb792b682ee2113f35f6a5ce5d59b74d5fc037a0eef00d15ca4eadf546"
FIGURE = "details_matter_figure_2"
BOOMERS = ("boomers_table_19", "boomers_table_21")
MINIMUM = "minimum_benefit_table_6_2025"
AGE, SHARED = "details_matter_age", "details_matter_shared_earnings"
SEX, MARITAL = "boomers_gender", "boomers_marital"
SCHOOL, LABOR = "boomers_education", "boomers_labor_force"
FIFTHS, MEN = "boomers_own_earnings", "minimum_benefit_sex"
BOUNDS = "choices.education.options.SC_IN_HS.bounds"
LAST_GROUP = len(RAW["tables"][BOOMERS[0]]["groups"]) - 1
LAST_GROUP = f"tables.{BOOMERS[0]}.groups.{LAST_GROUP}"
# The fields that an entry may leave out: they apply to some entries only.
OPTIONAL = {"option", "codes", "lower", "upper", "rank", "bounds", "refused"}
# The statuses that the loader knows, of which the register needn't use all.
STATUSES = ("withheld", "baseline_supplement", "unsupported")
DROP = object()
SHORTEST, LONGEST = 10, 15  # letters of a drawn word


def texts_of(value):
    """Every name and every text in the register's JSON."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        yield from texts_of([*value, *value.values()])
    elif isinstance(value, list):
        for inside in value:
            yield from texts_of(inside)


def runs(text):
    """Every run of so many letters in the text as the shortest word has."""
    starts = range(len(text) - SHORTEST + 1)
    return {text[i : i + SHORTEST] for i in starts}


USED = {run for text in (*texts_of(RAW), *STATUSES) for run in runs(text)}


def word():
    """A drawn word that shares no run of letters with what is used already.

    So it's no name and no text of the register, and no part of one. No drawn
    word is a part of another either.
    """
    letters = list("abcdefghijklmnopqrstuvwxyz")
    while True:
        size = RNG.integers(SHORTEST, LONGEST, endpoint=True)
        new = "".join(RNG.choice(letters, size))
        if USED.isdisjoint(runs(new)):
            USED.update(runs(new))
            return new


def number():
    """A drawn whole number above 0, past every line of the register."""
    return int(RNG.integers(1_000, 1_000_000))


def altered(text):
    """The text with a drawn letter or digit changed for a letter."""
    at = int(RNG.choice([i for i, c in enumerate(text) if c.isalnum()]))
    others = sorted(set("abcdefghijklmnopqrstuvwxyz") - {text[at].lower()})
    return text[:at] + str(RNG.choice(others)) + text[at + 1 :]


def find(raw, path):
    for step in path.split(".") if path else ():
        raw = raw[int(step) if isinstance(raw, list) else step]
    return raw


def edited(*changes, raw=RAW):
    """A copy of the register's JSON with the value at each path changed."""
    raw = deepcopy(raw)
    for path, change in changes:
        above, _, last = path.rpartition(".")
        holder = find(raw, above)
        last = int(last) if isinstance(holder, list) else last
        if change is DROP:
            del holder[last]
        else:
            new = change(holder[last]) if callable(change) else change
            holder[last] = new
    return raw


def load(raw, tmp_path):
    path = tmp_path / "register.json"
    text = raw if isinstance(raw, str) else json.dumps(raw)
    path.write_text(text, encoding="utf-8")
    return ct.load_register(path)


def spoken(path):
    """A path as the loader's messages print it."""
    steps = path.split(".") if path else ()
    return "register" + "".join(
        f"[{s}]" if s.isdigit() else f".{s}" for s in steps
    )


def refused(where, says, call, *args):
    """Refused, with the place first in the message and then the fault."""
    with pytest.raises(ct.RegisterError) as caught:
        call(*args)
    assert str(caught.value).startswith(f"{where}: "), caught.value
    assert says in str(caught.value)


def plain(value):
    """A register or its JSON as dicts and lists, without the nulls."""
    if is_dataclass(value):
        value = vars(value)
    if isinstance(value, Mapping):
        return {k: plain(v) for k, v in value.items() if v is not None}
    if isinstance(value, list | tuple):
        return [plain(v) for v in value]
    return value


def parts_of(value):
    """The value and everything that it holds, however deep."""
    yield value
    if is_dataclass(value):
        value = vars(value)
    if isinstance(value, Mapping):
        value = value.values()
    elif not isinstance(value, list | tuple):
        return
    for part in value:
        yield from parts_of(part)


def test_the_committed_register_is_the_pinned_one():
    assert sha256(ct.REGISTER_FILE.read_bytes()).hexdigest() == PINNED
    assert ct.load_register().sha256 == PINNED


def records_of(register):
    """What stands in each place where the register has a record."""
    yield from (register, *register.sources.values(), *register.not_covered)
    for item in (*register.tables.values(), *register.groups.values()):
        yield from (item, *item.quotes, *item.gaps)
    for table in register.tables.values():
        yield from table.columns
    for group in register.groups.values():
        yield from group.rows
    for choice in register.choices.values():
        yield from (choice, *choice.options.values())


def test_the_register_keeps_every_word_of_its_file_and_cannot_change():
    register = ct.load_register(str(ct.REGISTER_FILE))
    assert plain(register) == plain(RAW | {"sha256": PINNED})
    for record in records_of(register):  # its fields are read by name
        assert is_dataclass(record), record
        with pytest.raises(FrozenInstanceError):
            setattr(record, next(iter(vars(record))), word())
    for part in parts_of(register):
        if is_dataclass(part):
            with pytest.raises(FrozenInstanceError):
                setattr(part, next(iter(vars(part))), word())
        elif isinstance(part, Mapping):
            with pytest.raises(TypeError):
                part[word()] = word()
        else:  # nothing of these types can change where it stands
            assert type(part) in (tuple, str, int, NoneType), part


ENTRIES = (
    "",
    "sources.boomers_2004",
    f"tables.{FIGURE}",
    f"tables.{MINIMUM}",
    f"tables.{MINIMUM}.columns.0",
    f"tables.{MINIMUM}.quotes.0",
    f"tables.{MINIMUM}.gaps.0",
    f"groups.{AGE}",
    f"groups.{AGE}.rows.0",
    f"groups.{SEX}.rows.0",
    f"groups.{FIFTHS}.rows.0",
    "choices.education",
    "choices.education.options.SC_IN_HS",
    "choices.education.options.DEGREE_REQUIRED",
    "not_covered.0",
)


@pytest.mark.parametrize("path", ENTRIES)
def test_every_field_is_there_with_its_own_type(path, tmp_path):
    def expect(name, change, place, says):
        raw = edited((f"{path}.{name}".strip("."), change))
        refused(place, says, load, raw, tmp_path)

    here = spoken(path)
    nullable = OPTIONAL | {"total_label"}
    nullable |= {"line"} if "gaps" in path else set()
    wrong = {
        str: (number(), True, [word()]),
        int: (word(), True, number() + float(RNG.random()), [number()]),
        list: (word(), {word(): word()}, number()),
        dict: (word(), [word()], number()),
    }
    for name, value in find(RAW, path).items():
        inside = spoken(f"{path}.{name}".strip("."))
        if name not in OPTIONAL:
            expect(name, DROP, here, f"missing {name}")
        elif name not in ("lower", "upper"):
            expect(name, None, here, f"null {name}")
        if name not in nullable:
            expect(name, None, inside, "expected")
        # The one null among these entries is Figure 2's total label.
        for bad in wrong[str if value is None else type(value)]:
            expect(name, bad, inside, "expected")
        if isinstance(value, str) and name != "heading":
            blank = " " * int(RNG.integers(1, 9))
            expect(name, blank, inside, "blank text")
    new = word()
    expect(new, word(), here, new)
    for bad in wrong[dict] if path else ():  # in place of the whole entry
        raw = edited((path, bad))
        refused(here, "expected object", load, raw, tmp_path)


MAPPINGS = ("sources", "tables", "groups", "choices")
MAPPINGS += ("choices.education.options",)


@pytest.mark.parametrize("path", [*ENTRIES, *MAPPINGS])
def test_a_name_written_twice_in_one_object_is_refused(path, tmp_path):
    text, entry = json.dumps(RAW), find(RAW, path)
    name, value = next(iter(entry.items()))
    part = json.dumps(entry)
    twice = f"{{{json.dumps(name)}: {json.dumps(value)}, {part[1:]}"
    text = text.replace(part, twice, 1)
    refused(spoken(path), f"['{name}']", load, text, tmp_path)


@pytest.mark.parametrize(
    ("content", "says"),
    [
        # All of the JSON is on one line, so the fault is there too.
        (
            json.dumps(RAW).encode()[: int(RNG.integers(1, 1_000))],
            "line 1 column",
        ),
        # No text in UTF-8 has this byte.
        (json.dumps(RAW).encode() + b"\xff", "codec can't decode byte"),
        (json.dumps([RAW]).encode(), "expected object"),
        (json.dumps(word()).encode(), "expected object"),
        (json.dumps(RAW | {"sha256": word()}).encode(), "unexpected sha256"),
    ],
    ids=["cut short", "not text", "a list", "a word", "its own digest"],
)
def test_a_file_that_is_no_register_is_refused(content, says, tmp_path):
    path = tmp_path / "register.json"
    path.write_bytes(content)
    refused("register", says, ct.load_register, path)


def more(step):
    return lambda value: value + step


def first_again(items):
    return [*items, items[0]]


def backwards(items):
    return items[::-1]


def renamed(old, new):
    return lambda entries: {
        new if k == old else k: v for k, v in entries.items()
    }


ROWS = f"groups.{AGE}.rows"
OPTIONS = "choices.education.options"
ORDER = "overlap, gap or wrong order"
NEW = word()
# Where the message says that it is, what it says, and the changes.
DAMAGE = [
    ("schema_version", "unknown", ("schema_version", word())),
    # What the register leaves out.
    (RAW["not_covered"][0]["table"], "status", ("not_covered.0.status", NEW)),
    ("not_covered", "repeated table", ("not_covered", first_again)),
    # Names.
    ("choices", "bad key", ("choices", renamed("education", NEW.upper()))),
    (f"_{NEW}", "bad key", ("tables", renamed(FIGURE, f"_{NEW}"))),
    (f"{NEW}-", "bad key", ("groups", renamed(AGE, f"{NEW}-"))),
    (f"{AGE}.0{NEW}", "bad key", (f"{ROWS}.0.key", f"0{NEW}")),
    # Choices.
    (
        "missing_years",
        "too few",
        ("choices.missing_years.options.BOUNDS", DROP),
    ),
    (
        "missing_years",
        "no usable option",
        ("choices.missing_years.options.BOUNDS.refused", word()),
        ("choices.missing_years.options.OBSERVED_SHARE.refused", word()),
    ),
    (
        "education.DEGREE_REQUIRED",
        "bounds on a refused option",
        (f"{OPTIONS}.DEGREE_REQUIRED.bounds", [[None, number()]]),
    ),
    # Sources, quotes and gaps, of a table and of a group. The loader wants the
    # number of a line above 0, because an extract's first line is line 1.
    *(
        damage
        for key, path in ((MINIMUM, "tables"), (SHARED, "groups"))
        for damage in (
            (key, f"bad source {NEW}", (f"{path}.{key}.source", NEW)),
            (
                key,
                "no quote or gap",
                (f"{path}.{key}.quotes", []),
                (f"{path}.{key}.gaps", []),
            ),
            (key, "bad quote line", (f"{path}.{key}.quotes.0.line", 0)),
            (
                key,
                "bad quote line",
                (f"{path}.{key}.quotes.0.line", -number()),
            ),
            (key, "bad gap origin", (f"{path}.{key}.gaps.0.origin", NEW)),
            (key, "bad gap line", (f"{path}.{key}.gaps.0.line", None)),
            (key, "bad gap line", (f"{path}.{key}.gaps.0.line", 0)),
            (key, "bad gap line", (f"{path}.{key}.gaps.0.line", -number())),
        )
    ),
    (AGE, "bad gap line", (f"groups.{AGE}.gaps.1.line", 0)),
    # Tables. The line of the labels is above 0 as well.
    (FIGURE, "invalid table", (f"tables.{FIGURE}.columns", [])),
    (FIGURE, "invalid table", (f"tables.{FIGURE}.groups", [])),
    (FIGURE, "invalid table", (f"tables.{FIGURE}.label_line", 0)),
    (FIGURE, "invalid table", (f"tables.{FIGURE}.label_line", -number())),
    (FIGURE, "bad scenario", (f"tables.{FIGURE}.columns.1.scenario", NEW)),
    (FIGURE, "bad option", (f"tables.{FIGURE}.columns.1.option", number())),
    (MINIMUM, "bad option", (f"tables.{MINIMUM}.columns.1.option", DROP)),
    (
        MINIMUM,
        "repeated option",
        (
            f"tables.{MINIMUM}.columns.1.option",
            RAW["tables"][MINIMUM]["columns"][0]["option"],
        ),
    ),
    (FIGURE, "repeated column", (f"tables.{FIGURE}.columns", first_again)),
    (FIGURE, "repeated group", (f"tables.{FIGURE}.groups", first_again)),
    (FIGURE, f"unknown group {NEW}", (f"tables.{FIGURE}.groups.0", NEW)),
    (FIGURE, f"wrong source for {SEX}", (f"tables.{FIGURE}.groups.0", SEX)),
    (BOOMERS[0], f"unknown group {NEW}", (LAST_GROUP, NEW)),
    (BOOMERS[0], f"wrong source for {AGE}", (LAST_GROUP, AGE)),
    # Groups.
    (AGE, "unknown kind", (f"groups.{AGE}.kind", NEW)),
    (AGE, "empty inputs", (f"groups.{AGE}.inputs", [])),
    (AGE, "empty rows", (f"groups.{AGE}.rows", [])),
    (AGE, f"unknown choice {NEW}", (f"groups.{AGE}.choices", [NEW])),
    (LABOR, "repeated choice", (f"groups.{LABOR}.choices", first_again)),
    (AGE, "repeated row key", (f"{ROWS}.0.key", "age_62_64")),
    (AGE, "repeated label", (f"{ROWS}.0.label", "62-64")),
    (SEX, "repeated code", (f"groups.{SEX}.rows.0.codes", ["male"])),
    (SEX, "repeated code", (f"groups.{SEX}.rows.0.codes", first_again)),
    (SEX, "repeated code", (f"groups.{SEX}.unclassified", ["male"])),
    (MARITAL, "repeated", (f"groups.{MARITAL}.unclassified", first_again)),
    (f"{SEX}.female", "empty codes", (f"groups.{SEX}.rows.0.codes", [])),
    # A row carries the rule of its group's kind, and no other.
    *(
        (f"{group}.{RAW['groups'][group]['rows'][0]['key']}", "wrong row rule")
        + ((f"groups.{group}.rows.0.{field}", change),)
        for group, field, change in (
            (AGE, "lower", DROP),
            (AGE, "upper", DROP),
            (AGE, "rank", number()),
            (AGE, "codes", [word()]),
            (SEX, "codes", DROP),
            (SEX, "lower", number()),
            (FIFTHS, "rank", DROP),
            (FIFTHS, "upper", number()),
            (SCHOOL, "lower", number()),
        )
    ),
    # Fifths are ranked from 1 to 5, in order, so one more than 5 is no rank.
    (FIFTHS, "bad fifths", (f"groups.{FIFTHS}.rows", backwards)),
    (FIFTHS, "bad fifths", (f"groups.{FIFTHS}.rows.4", DROP)),
    (FIFTHS, "bad fifths", (f"groups.{FIFTHS}.rows.4.rank", more(1))),
    # Bands, whose limits stand in the rows or in a choice. A band starts one
    # above the end of the band before it: one more is a gap, and one less is
    # an overlap.
    (AGE, "reversed band 0", (f"{ROWS}.0.lower", more(number()))),
    (AGE, ORDER, (f"{ROWS}.1.lower", more(1))),
    (AGE, ORDER, (f"{ROWS}.1.lower", more(-1))),
    (AGE, ORDER, (f"{ROWS}.1.lower", None)),
    (AGE, ORDER, (f"{ROWS}.1.upper", None)),
    (AGE, ORDER, (f"{ROWS}.4.lower", more(number()))),
    (AGE, ORDER, (f"{ROWS}", backwards)),
    *(
        (f"{SCHOOL}.education.SC_IN_HS", says, change)
        for says, change in (
            (ORDER, (f"{BOUNDS}.1.0", more(1))),
            (ORDER, (f"{BOUNDS}.1.0", more(-1))),
            (ORDER, (f"{BOUNDS}.0.1", None)),
            (ORDER, (BOUNDS, backwards)),
            ("reversed band 1", (f"{BOUNDS}.1.1", more(-number()))),
            ("wrong number of bounds", (f"{BOUNDS}.2", DROP)),
            ("wrong number of bounds", (BOUNDS, first_again)),
            ("wrong number of bounds", (BOUNDS, DROP)),
        )
    ),
    # The other usable option's limits are checked as well: an end moved up by
    # one overlaps the next band.
    *(
        (f"{SCHOOL}.education.SC_IN_COLLEGE", says, change)
        for says, change in (
            (ORDER, (f"{OPTIONS}.SC_IN_COLLEGE.bounds.1.1", more(1))),
            (
                "wrong number of bounds",
                (f"{OPTIONS}.SC_IN_COLLEGE.bounds", DROP),
            ),
        )
    ),
    # A band has two limits, neither one nor three.
    (spoken(BOUNDS) + "[0]", "a pair", (f"{BOUNDS}.0", [number()])),
    (spoken(BOUNDS) + "[0]", "a pair", (f"{BOUNDS}.0", [None] * 3)),
    (
        SHARED,
        "unexpected choice bounds",
        (
            "choices.fifth_population.options.WITHIN_BIRTH_COHORT.bounds",
            [[None, number()]],
        ),
    ),
    # Entries that nothing uses.
    *(
        ("register", f"unused entries {{'{NEW}'}}")
        + ((f"{part}.{NEW}", entry),)
        for part, entry in (
            ("sources", RAW["sources"]["boomers_2004"]),
            ("groups", RAW["groups"][AGE]),
            ("choices", RAW["choices"]["education"]),
        )
    ),
]


@pytest.mark.parametrize(
    ("where", "says", "changes"),
    [(where, says, changes) for where, says, *changes in DAMAGE],
)
def test_each_kind_of_damage_is_refused_where_it_is(
    where, says, changes, tmp_path
):
    refused(where, says, load, edited(*changes), tmp_path)


ALLOWED = {
    # Line 1 is the lowest number above 0, which is what the loader wants.
    "the first line of an extract": [
        (f"tables.{FIGURE}.label_line", 1),
        (f"tables.{FIGURE}.quotes.0.line", 1),
        (f"tables.{FIGURE}.gaps.0.line", 1),
    ],
    "a quote without a gap": [(f"tables.{MINIMUM}.gaps", [])],
    "a gap without a quote": [(f"tables.{MINIMUM}.quotes", [])],
    "a model gap with a line": [(f"groups.{AGE}.gaps.1.line", number())],
    "open and closed ends": [
        (f"{ROWS}.0.lower", None),
        (f"{ROWS}.4.upper", number()),
    ],
    # The third band ends where it starts, and the fourth starts one above.
    "a band of one age": [
        (f"{ROWS}.3.lower", RAW["groups"][AGE]["rows"][2]["lower"] + 1),
        (f"{ROWS}.2.upper", RAW["groups"][AGE]["rows"][2]["lower"]),
    ],
    "a key with digits and lines": [(f"{ROWS}.0.key", f"{NEW}_{number()}")],
    "a heading and a total": [
        (f"groups.{AGE}.heading", word()),
        (f"tables.{FIGURE}.total_label", word()),
    ],
    "one usable option": [
        ("choices.missing_years.options.BOUNDS.refused", word())
    ],
    "every status": [
        (f"not_covered.{i}.status", status)
        for i, status in enumerate(STATUSES)
    ],
}


@pytest.mark.parametrize("changes", ALLOWED.values(), ids=ALLOWED)
def test_what_the_rules_allow_is_kept_as_written(changes, tmp_path):
    raw = edited(*changes)
    digest = sha256(json.dumps(raw).encode()).hexdigest()
    assert plain(load(raw, tmp_path)) == plain(raw | {"sha256": digest})


# Invented extracts: drawn words, with what the register cites on its lines.


def widened(text):
    """The text with each space drawn out to two or three."""
    return re.sub(" ", lambda _: " " * int(RNG.integers(2, 4)), text)


def of_source(raw, source):
    """The source's tables and groups, in the order they are checked."""
    items = (*raw["tables"].items(), *raw["groups"].items())
    return {k: v for k, v in items if v["source"] == source}


def cited(item):
    """The lines that an entry cites, each with words that stand there."""
    lines = [(q["line"], q["text"]) for q in item["quotes"]]
    if "label_line" in item:
        lines.append((item["label_line"], item["caption"]))
    return lines


def label_line(raw, table):
    """A table's labels as an extract prints them.

    The columns and the year that the register leaves out are there too.
    """
    groups = [raw["groups"][g] for g in table["groups"]]
    blocks = [(g["heading"], [r["label"] for r in g["rows"]]) for g in groups]
    columns = [word()]
    for column in table["columns"]:
        columns += [column["label"], word()]
    total = table["total_label"]
    if total and blocks[0][0]:
        columns = [{"labels": columns}]
        blocks.insert(0, (total, []))
    elif total:
        blocks = [(table["period"], [total, *blocks[0][1]])]
        blocks.append((word(), [total, word(), word()]))
    return {
        "caption": table["caption"],
        "columns": columns,
        "groups": [{"group": h, "labels": rows} for h, rows in blocks],
    }


def statements(table):
    return {n: table[n] for n in ("statistic", "unit", "population")}


def extract(raw, source, **labels):
    """The lines of an invented extract that says all the register cites."""
    items = of_source(raw, source)
    size = max(line for i in items.values() for line, _ in cited(i))
    lines = [word() for _ in range(size + int(RNG.integers(1, 9)))]
    tables = {k: t for k, t in items.items() if "columns" in t}
    said = [text for t in tables.values() for text in statements(t).values()]
    for i, text in enumerate(dict.fromkeys(said)):
        lines[i] = f"{word()} {text} {word()}"
    for item in items.values():
        for quote in item["quotes"]:
            lines[quote["line"] - 1] += f" {quote['text']} {word()}"
    for key, table in tables.items():
        block = labels.get(key) or label_line(raw, table)
        lines[table["label_line"] - 1] = json.dumps(block)
    return lines


def check(tmp_path, raw, source, content):
    """Check an extract against a register that holds its digest."""
    if isinstance(content, list):
        content = "\n".join(content).encode()
    digest = sha256(content).hexdigest()
    raw = edited((f"sources.{source}.sha256", digest), raw=raw)
    register = load(raw, tmp_path)
    assert ct.check_against_extract(register, source, content) is None


@pytest.mark.parametrize("source", RAW["sources"])
def test_an_extract_passes_however_wide_its_spaces_are(source, tmp_path):
    lines = extract(RAW, source)
    check(tmp_path, RAW, source, lines)
    check(tmp_path, RAW, source, [widened(line) for line in lines])
    texts = [
        *(
            f"tables.{key}.{field}"
            for key in RAW["tables"]
            for field in ("caption", "period", *statements(RAW["tables"][key]))
        ),
        *(
            f"tables.{key}.columns.{i}.label"
            for key, table in RAW["tables"].items()
            for i in range(len(table["columns"]))
        ),
        *(f"groups.{key}.heading" for key in RAW["groups"]),
        *(
            f"groups.{key}.{part}.{i}.{field}"
            for key, group in RAW["groups"].items()
            for part, field in (("rows", "label"), ("quotes", "text"))
            for i in range(len(group[part]))
        ),
    ]
    check(tmp_path, edited(*((t, widened) for t in texts)), source, lines)


def test_an_extract_of_another_digest_or_source_is_refused():
    register, name = ct.load_register(), word()
    look = ct.check_against_extract
    for source in RAW["sources"]:
        content = "\n".join(extract(RAW, source)).encode()
        refused(source, "hash mismatch", look, register, source, content)
    refused(name, "unknown source", look, register, name, b"")


@pytest.mark.parametrize("damage", ["missing", "changed", "doubled"])
@pytest.mark.parametrize("source", RAW["sources"])
def test_a_line_missing_changed_or_doubled_is_refused_by_name(
    source, damage, tmp_path
):
    """A line too few or too many moves every later line from its place."""
    items = {k: cited(item) for k, item in of_source(RAW, source).items()}
    for here in dict.fromkeys(x for lines in items.values() for x in lines):
        (line, text), lines = here, extract(RAW, source)
        old = lines[line - 1]
        assert text in old
        lines[line - 1 : line] = {
            "missing": [],
            "changed": [old.replace(text, altered(text))],
            "doubled": [old, old],
        }[damage]
        # The first of a doubled line's two copies is still in its place.
        after = line + (damage == "doubled")
        wrong = [
            (key, n, words)
            for key, found in items.items()
            for n, words in found
            if ((n, words) == here if damage == "changed" else n >= after)
        ]
        for _, n, words in wrong:  # every one is gone from its line
            assert words not in "".join(lines[n - 1 : n])
        if wrong:
            key, n, _ = wrong[0]
            says = f"missing quote on line {n}"
            if n == RAW["tables"].get(key, {}).get("label_line"):
                # A line that has come from another place holds no JSON.
                says = "invalid extract"
                if damage == "changed":
                    says = f"labels differ on line {n}"
            refused(key, says, check, tmp_path, RAW, source, lines)
        else:  # nothing cited stands after the doubled line
            check(tmp_path, RAW, source, lines)


@pytest.mark.parametrize("name", ["statistic", "unit", "population"])
@pytest.mark.parametrize("key", RAW["tables"])
def test_a_statement_that_the_extract_lacks_is_refused(key, name, tmp_path):
    """Tables share statements, so this one gets a drawn word of its own."""
    shared, source = RAW["tables"][key][name], RAW["tables"][key]["source"]
    said = f"{shared} {word()}"
    raw = edited((f"tables.{key}.{name}", said))
    lines = extract(raw, source)
    check(tmp_path, raw, source, lines)
    for new in (word(), shared, altered(said), said.swapcase()):
        wrong = [line.replace(said, new) for line in lines]
        assert not any(said in line for line in wrong)
        refused(key, f"missing {name}", check, tmp_path, raw, source, wrong)


@pytest.mark.parametrize("key", RAW["tables"])
def test_a_statement_that_tables_share_is_missed_in_the_first(key, tmp_path):
    """The register is as it is, so a text goes from every table with it."""
    source = RAW["tables"][key]["source"]
    tables = [k for k in of_source(RAW, source) if k in RAW["tables"]]
    for text in statements(RAW["tables"][key]).values():
        for new in (word(), text.swapcase()):
            lines = extract(RAW, source)
            assert any(text in line for line in lines)
            lines = [line.replace(text, new) for line in lines]
            assert not any(text in line for line in lines)
            where, name = next(
                (k, name)
                for k in tables
                for name, said in statements(RAW["tables"][k]).items()
                if not any(said in line for line in lines)
            )
            says = f"missing {name}"
            refused(where, says, check, tmp_path, RAW, source, lines)


def columns_of(block):
    first = block["columns"][0]
    return first["labels"] if isinstance(first, dict) else block["columns"]


def longest(block):
    """The labels of the block with the most rows, which is always checked."""
    return max((g["labels"] for g in block["groups"]), key=len)


def respelled(items, at):
    items[at] = altered(items[at])


FIRST, LAST = 1, -2  # the places of the register's columns in label_line
LABEL_DAMAGE = {
    "caption": lambda b: b.update(caption=altered(b["caption"])),
    "caption in other capitals": lambda b: b.update(
        caption=b["caption"].swapcase()
    ),
    "first column": lambda b: respelled(columns_of(b), FIRST),
    "last column": lambda b: respelled(columns_of(b), LAST),
    "heading": lambda b: b["groups"][0].update(group=word()),
    "row": lambda b: respelled(longest(b), int(RNG.integers(2))),
    "rows backwards": lambda b: longest(b).reverse(),
    "a row too few": lambda b: longest(b).pop(),
    "a row too many": lambda b: longest(b).append(word()),
    "a row too many at the top": lambda b: b["groups"][0]["labels"].append(
        word()
    ),
    "first group left out": lambda b: b["groups"].pop(0),
    "first group doubled": lambda b: b["groups"].insert(0, b["groups"][0]),
}
OF_MANY_GROUPS = {
    "groups backwards": lambda b: b["groups"].reverse(),
    "heading in other capitals": lambda b: b["groups"][-1].update(
        group=b["groups"][-1]["group"].swapcase()
    ),
    "last group left out": lambda b: b["groups"].pop(),
    "a group too many": lambda b: b["groups"].append(
        {"group": word(), "labels": [word()]}
    ),
}


def add_year(block, years):
    """Put the labels of an earlier or a later year above the others."""
    year = int(RAW["tables"][MINIMUM]["period"]) + years
    block["groups"].insert(0, {"group": str(year), "labels": [word()]})


# Another year's block, and columns that the register leaves out.
LEFT_OUT = {
    "another year": lambda b: b["groups"][-1]["labels"].append(word()),
    "years backwards": lambda b: b["groups"].reverse(),
    "another year left out": lambda b: b["groups"].pop(),
    "one more column": lambda b: columns_of(b).insert(FIRST, word()),
    "an earlier year": lambda b: add_year(b, -int(RNG.integers(1, 100))),
    "a later year": lambda b: add_year(b, int(RNG.integers(1, 100))),
}


@pytest.mark.parametrize("key", RAW["tables"])
def test_labels_that_differ_are_refused_by_line(key, tmp_path):
    table = RAW["tables"][key]
    source = table["source"]
    damage = LABEL_DAMAGE | (OF_MANY_GROUPS if key in BOOMERS else {})
    if len(table["columns"]) > 1:  # one column is the same backwards
        damage["columns backwards"] = lambda b: columns_of(b).reverse()
    for change in damage.values():
        block = label_line(RAW, table)
        old = json.dumps(block)
        change(block)
        assert json.dumps(block) != old
        lines, says = extract(RAW, source, **{key: block}), "labels differ"
        says += f" on line {table['label_line']}"
        refused(key, says, check, tmp_path, RAW, source, lines)


def test_columns_and_years_that_the_register_leaves_out_may_differ(tmp_path):
    table = RAW["tables"][MINIMUM]
    for change in LEFT_OUT.values():
        block = label_line(RAW, table)
        change(block)
        lines = extract(RAW, table["source"], **{MINIMUM: block})
        check(tmp_path, RAW, table["source"], lines)


def test_a_block_headed_by_its_year_holds_one_group_without_a_heading(
    tmp_path,
):
    table = RAW["tables"][MINIMUM]
    block = label_line(RAW, table)
    other = word()
    for changes in (
        [(f"groups.{MEN}.heading", word())],
        [
            (f"groups.{other}", RAW["groups"][MEN]),
            (f"tables.{MINIMUM}.groups", [MEN, other]),
        ],
    ):
        raw = edited(*changes)
        source = table["source"]
        lines = extract(raw, source, **{MINIMUM: block})
        refused(MINIMUM, "labels differ", check, tmp_path, raw, source, lines)


@pytest.mark.parametrize("key", RAW["tables"])
def test_an_extract_that_cannot_be_read_is_refused_by_name(key, tmp_path):
    table = RAW["tables"][key]
    source, at = table["source"], table["label_line"] - 1
    good = label_line(RAW, table)
    for bad in (
        word(),
        json.dumps(good)[: int(RNG.integers(1, 99))],
        json.dumps([good]),
        json.dumps({k: v for k, v in good.items() if k != "caption"}),
        json.dumps({k: v for k, v in good.items() if k != "groups"}),
        json.dumps(good | {"columns": []}),
    ):
        lines = extract(RAW, source)
        old, lines[at] = lines[at], bad
        assert old not in lines
        refused(key, "invalid extract", check, tmp_path, RAW, source, lines)
    lines = extract(RAW, source)
    assert lines[at] not in lines[:at]
    refused(key, "invalid", check, tmp_path, RAW, source, lines[:at])
    content = "\n".join(lines).encode() + b"\xff"  # never a byte of UTF-8
    refused(source, "invalid", check, tmp_path, RAW, source, content)


@pytest.mark.parametrize("beside", [-1, 1])
@pytest.mark.parametrize("source", RAW["sources"])
def test_a_quote_on_the_line_beside_its_own_is_refused(
    source, beside, tmp_path
):
    """Entries share quotes, so each quote in turn gets a word of its own.

    Everything else stays in its place.
    """
    for key, item in of_source(RAW, source).items():
        part = "tables" if key in RAW["tables"] else "groups"
        for i, quote in enumerate(item["quotes"]):
            text, at = f"{quote['text']} {word()}", quote["line"] - 1
            raw = edited((f"{part}.{key}.quotes.{i}.text", text))
            lines = extract(raw, source)
            check(tmp_path, raw, source, lines)
            lines[at] = lines[at].replace(text, word())
            lines[at + beside] += f" {text}"
            assert text not in lines[at] and text in lines[at + beside]
            says = f"missing quote on line {quote['line']}"
            refused(key, says, check, tmp_path, raw, source, lines)


@pytest.mark.parametrize("beside", [-1, 1])
@pytest.mark.parametrize("source", RAW["sources"])
def test_a_line_of_quotes_beside_its_place_is_missed_in_the_first(
    source, beside, tmp_path
):
    """The register is as it is, so all that cite the line miss their words.

    Everything else stays in its place.
    """
    quotes = [
        (key, quote["line"], quote["text"])
        for key, item in of_source(RAW, source).items()
        for quote in item["quotes"]
    ]
    for line in dict.fromkeys(line for _, line, _ in quotes):
        lines, at = extract(RAW, source), line - 1
        old, lines[at] = lines[at], word()
        lines[at + beside] += f" {old}"
        moved = [text for _, n, text in quotes if n == line]
        assert all(text in lines[at + beside] for text in moved)
        assert not any(text in lines[at] for text in moved)
        key = next(k for k, n, text in quotes if text not in lines[n - 1])
        says = f"missing quote on line {line}"
        refused(key, says, check, tmp_path, RAW, source, lines)
