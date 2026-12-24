"""A second pair of eyes: expected values worked out by hand from the brief."""

import copy
import json
import math
import random

import numpy as np
import pandas as pd
import pytest

from populace_dynamics.earnings_recorder import (
    EarningsHistory,
    EarningsHistoryError,
    labor_rows,
)
from populace_dynamics.engine.accounting import PopulationEventKind as Kind
from populace_dynamics.engine.entrant_schedule import (
    ENTRY_KIND_BIRTH,
    ENTRY_KIND_IMMIGRANT,
)
from populace_dynamics.open_population.events import FlowEvent

COLUMNS = [
    "person_id", "year", "weight", "labor", "covered_least", "covered_most",
    "earnings_test", "labor_origin", "covered_origin", "earnings_test_origin",
    "labor_note", "covered_note", "earnings_test_note",
]  # fmt: skip
NAN = float("nan")
ACCOUNTS = ("labor", "covered", "earnings_test")


def line(who, year, weight, labor, least, most, test, origin="reported"):
    """One row; None is an amount that isn't known."""
    def of(value, reason):
        return (NAN, "unknown", reason) if value is None else (value, origin, None)  # fmt: skip

    l, lo, ln = of(labor, "source_missing")
    c, co, cn = of(least, "coverage_unresolved")
    m = NAN if most is None else most
    t, to, tn = of(test, "earnings_test_unresolved")
    return (who, year, float(weight), float(l), float(c), float(m), float(t), lo, co, to, ln, cn, tn)  # fmt: skip


def frame(*lines):
    rows = pd.DataFrame(list(lines), columns=COLUMNS)
    kinds = {"person_id": "int64", "year": "int64", "weight": "float64"}
    kinds |= {c: "float64" for c in COLUMNS[3:7]}
    kinds |= {c: object for c in COLUMNS[7:]}
    return rows.astype(kinds)


def event(who, year, kind, weight):
    entry = {Kind.BIRTH: ENTRY_KIND_BIRTH, Kind.SCHEDULED_ENTRY: ENTRY_KIND_IMMIGRANT}  # fmt: skip
    return FlowEvent(who, year, kind, float(weight), entry.get(kind))


def said(history, who, year, account):
    a = history.amount(who, year, account)
    return (a.value, a.least, a.most, a.state, a.origin, a.note)


def refused(reason, who, call):
    with pytest.raises(EarningsHistoryError) as caught:
        call()
    assert caught.value.reason == reason, str(caught.value)
    if who is not None:
        assert tuple(caught.value.person_ids) == tuple(who)


# --- two worked cases ------------------------------------------------------


def law(wages, public, business):
    """403(f)(5): all wages, noncovered ones too, plus a gain, minus a loss.

    Covered: covered wages and a business gain; a loss takes nothing off.
    """
    return wages + public + business, wages + max(business, 0)


def test_by_hand_2010():
    # wages 50,000; a public job 60,000; wages 30,000 and a loss of 10,000
    assert law(50_000, 0, 0) == (50_000, 50_000)
    assert law(0, 60_000, 0) == (60_000, 0)
    assert law(30_000, 0, -10_000) == (20_000, 30_000)
    history = EarningsHistory.start(
        frame(
            line(3, 2010, 3, 20_000, 30_000, 30_000, 20_000),
            line(1, 2010, 1, 50_000, 50_000, 50_000, 50_000),
            line(4, 2010, 4, 25_000, 18_000, 25_000, None),
            line(2, 2010, 2, 60_000, 0, 0, 60_000),
        ),
        run_id="hand",
    )
    known = lambda v: (v, v, v, "known_amount" if v else "known_zero", "reported", None)  # noqa: E731  # fmt: skip
    want = {
        (1, "labor"): known(50_000.0), (1, "covered"): known(50_000.0), (1, "earnings_test"): known(50_000.0),
        (2, "labor"): known(60_000.0), (2, "covered"): known(0.0), (2, "earnings_test"): known(60_000.0),
        (3, "labor"): known(20_000.0), (3, "covered"): known(30_000.0), (3, "earnings_test"): known(20_000.0),
        (4, "labor"): known(25_000.0),
        (4, "covered"): (None, 18_000.0, 25_000.0, "unknown", "reported", "coverage_unresolved"),
        (4, "earnings_test"): (None, None, None, "unknown", "unknown", "earnings_test_unresolved"),
    }  # fmt: skip
    assert {key: said(history, key[0], 2010, key[1]) for key in want} == want
    counts = history.counts()
    got = {
        (r.account, r.state, r.origin, r.note): (r.people, r.weight)
        for r in counts.itertuples()
    }
    assert set(counts["year"]) == {2010}
    assert got == {
        ("labor", "known_amount", "reported", None): (4, 10.0),
        ("covered", "known_amount", "reported", None): (2, 4.0),
        ("covered", "known_zero", "reported", None): (1, 2.0),
        ("covered", "unknown", "reported", "coverage_unresolved"): (1, 4.0),
        ("earnings_test", "known_amount", "reported", None): (3, 6.0),
        ("earnings_test", "unknown", "unknown", "earnings_test_unresolved"): (1, 4.0),
    }  # fmt: skip


def test_by_hand_coming_and_going():
    def years(*who_weight, year):
        return frame(*(line(p, year, w, 100, 100, 100, 100) for p, w in who_weight))  # fmt: skip

    h = EarningsHistory.start(years((1, 1), (2, 2), (3, 3), (4, 4), year=2010), run_id="r")  # fmt: skip
    h = h.append(years((1, 1), (3, 3), (4, 4), (5, 5), year=2011), year=2011,
                 events=[event(2, 2011, Kind.DEATH, 2), event(5, 2011, Kind.SCHEDULED_ENTRY, 5)])  # fmt: skip
    h = h.append(years((1, 1), (3, 3), (4, 4), (6, 6), year=2012), year=2012,
                 events=[event(7, 2012, Kind.DEATH, 7), event(5, 2012, Kind.EMIGRATION, 5),
                         event(6, 2012, Kind.BIRTH, 6), event(7, 2012, Kind.SCHEDULED_ENTRY, 7)])  # fmt: skip
    h = h.append(years((1, 1), (3, 3), (4, 4), (6, 6), year=2013), year=2013)
    k = ("known_amount", "reported", None)
    entry, gone = ("unknown", None, "before_entry"), ("unknown", None, "after_emigration")  # fmt: skip
    unborn, dead = ("absent", None, "not_born"), ("absent", None, "after_death")  # fmt: skip
    died, left = ("unknown", "unknown", "died_in_year"), ("unknown", "unknown", "emigrated_in_year")  # fmt: skip
    grid = {
        1: [k, k, k, k], 2: [k, died, dead, dead], 3: [k, k, k, k], 4: [k, k, k, k],
        5: [entry, k, left, gone], 6: [unborn, unborn, k, k], 7: [entry, entry, died, dead],
    }  # fmt: skip
    for history in (h, EarningsHistory.from_json(h.to_json(), expected_digest=h.digest)):  # fmt: skip
        for who, cells in grid.items():
            for year, cell in enumerate(cells, 2010):
                for account in ACCOUNTS:
                    a = history.amount(who, year, account)
                    assert (a.state, a.origin, a.note) == cell
                    if a.state != "known_amount":
                        assert (a.value, a.least, a.most) == (None,) * 3
    table = h.table()
    assert list(table.columns) == COLUMNS
    by_year = table.groupby("year")["weight"].agg(["size", "sum"])
    assert by_year["size"].tolist() == [4, 5, 6, 4]
    assert by_year["sum"].tolist() == [10.0, 15.0, 26.0, 14.0]
    assert table["person_id"].tolist() == [1, 2, 3, 4] + [1, 2, 3, 4, 5] + [1, 3, 4, 5, 6, 7] + [1, 3, 4, 6]  # fmt: skip


# --- an ordinary case that the brief doesn't name --------------------------


def test_a_row_given_for_the_year_of_a_death_is_kept_and_a_filled_one_too():
    start = EarningsHistory.start(
        frame(line(8, 2020, 2.5, 100, 100, 100, 100), line(9, 2020, 1.5, 5, 5, 5, 5)),
        run_id="r",
    )  # fmt: skip
    rows = frame(
        line(8, 2021, 2.5, 40.25, 0, 40.25, None),
        line(9, 2021, 1.5, 7, 3, 7, 7, origin="filled"),
    )
    for name in ("labor_note", "covered_note", "earnings_test_note"):
        rows.loc[1, name] = "constant_pay_v1"
    history = start.append(rows, year=2021, events=[event(8, 2021, Kind.DEATH, 2.5)])  # fmt: skip
    assert said(history, 8, 2021, "labor") == (40.25, 40.25, 40.25, "known_amount", "reported", None)  # fmt: skip
    assert said(history, 8, 2021, "covered") == (None, 0.0, 40.25, "unknown", "reported", "coverage_unresolved")  # fmt: skip
    assert said(history, 9, 2021, "labor") == (7.0, 7.0, 7.0, "known_amount", "filled", "constant_pay_v1")  # fmt: skip
    assert said(history, 9, 2021, "covered") == (None, 3.0, 7.0, "unknown", "filled", "coverage_unresolved")  # fmt: skip
    assert len(history.table()) == 4
    later = history.append(frame(line(9, 2022, 1.5, 7, 7, 7, 7)), year=2022)
    assert said(later, 8, 2022, "labor") == (None, None, None, "absent", None, "after_death")  # fmt: skip
    everybody_gone = later.append(
        later.table().iloc[:0], year=2023, events=[event(9, 2023, Kind.EMIGRATION, 1.5)]
    ).append(later.table().iloc[:0], year=2024)  # fmt: skip
    assert everybody_gone.counts()["year"].max() == 2023
    text = everybody_gone.to_json()
    again = EarningsHistory.from_json(text, expected_digest=everybody_gone.digest)  # fmt: skip
    assert again.to_json() == text
    assert said(again, 9, 2024, "labor")[3:] == ("unknown", None, "after_emigration")  # fmt: skip


# --- at a boundary ---------------------------------------------------------


@pytest.mark.parametrize("whole", ["int64", "Int64"])
def test_the_age_and_year_limits(whole):
    people = pd.DataFrame(
        {
            "person_id": [1, 2, 3, 4], "year": 2016, "age": [14, 15, 14, 15],
            "weight": 1.0, "earnings": [0.0, 0.0, 0.0, 0.01],
            "earnings_domain": [True, True, False, True],
        }
    ).astype({"person_id": whole, "year": whole, "age": whole})  # fmt: skip
    h = EarningsHistory.start(labor_rows(people), run_id="r")
    outside = (None, None, None, "unknown", "unknown", "outside_earnings_law")
    zero = (0.0, 0.0, 0.0, "known_zero", "projected", None)
    for account in ACCOUNTS:
        assert [said(h, p, 2016, account) for p in (1, 2, 3)] == [outside, zero, outside]  # fmt: skip
    assert said(h, 4, 2016, "covered") == (None, 0.0, 0.01, "unknown", "projected", "coverage_unresolved")  # fmt: skip
    # The survey's opening year holds pay at any age, inside the domain.
    people["earnings"] = [250.0, 0.0, 0.0, 0.01]
    refused("bad_row", [1], lambda: labor_rows(people))
    h = EarningsHistory.start(labor_rows(people, origin="reported"), run_id="r")  # fmt: skip
    assert said(h, 1, 2016, "labor") == (250.0, 250.0, 250.0, "known_amount", "reported", None)  # fmt: skip
    assert said(h, 3, 2016, "labor") == outside
    refused("bad_row", None, lambda: EarningsHistory.start(frame(line(1, 2009, 1, 1, 1, 1, 1)), run_id="r"))  # fmt: skip
    EarningsHistory.start(frame(line(1, 2010, 1, 1, 1, 1, 1)), run_id="r")


# --- inputs that have to be refused ----------------------------------------


def test_rows_against_the_rules():
    good = frame(line(1, 2012, 1, 5, 5, 5, 5), line(2, 2012, 2, 6, 0, 6, None))

    def changed(name, value, at=1):
        rows = good.copy()
        rows.loc[at, name] = value
        return rows

    EarningsHistory.start(good, run_id="r")
    cases = [
        changed("labor", NAN), changed("labor", math.inf), changed("covered_most", -math.inf),
        changed("covered_least", 6.5), changed("covered_least", -0.01), changed("weight", NAN), changed("weight", -1.0),
        changed("earnings_test", 0.0), changed("earnings_test_note", None), changed("earnings_test_note", "died_in_year"),
        changed("earnings_test_note", "no idea"), changed("labor_origin", "filled"), changed("labor_origin", None),
        changed("labor_origin", "Reported"), changed("covered_origin", "unknown"), changed("person_id", 1),
        changed("year", 2013), good.drop(columns="labor_note"), good.assign(more=1),
        good.assign(weight=good["weight"].astype("float32")), good.assign(person_id=good["person_id"].astype("float64")),
    ]  # fmt: skip
    for number, rows in enumerate(cases):
        with pytest.raises(EarningsHistoryError) as caught:
            EarningsHistory.start(rows, run_id="r")
        assert caught.value.reason == "bad_row", number
    for run_id in ("", " ", None, 5):
        refused("bad_row", None, lambda r=run_id: EarningsHistory.start(good, run_id=r))  # fmt: skip


# --- a property over a few hundred drawn runs, against a naive record ------


def drawn_run(seed):
    """Draw a small run and what a plain dictionary says of it."""
    r = random.Random(seed)
    weight = {p: r.choice([0.0, 1.0, r.uniform(0, 9e3)]) for p in r.sample(range(-50, 400), 24)}  # fmt: skip
    ids = list(weight)
    here, fresh = ids[: r.randint(1, 8)], ids[8:]
    first = r.randint(2010, 2020)
    cells, steps, born, left = {}, [], {}, {}

    def pay():
        return r.choice([0.0, r.uniform(0, 2e5), r.uniform(1e-9, 1), 1 / 3])

    def one(p, year):
        values = {}
        row = {"person_id": p, "year": year, "weight": weight[p]}
        for account in ACCOUNTS:
            origin = r.choice(["reported", "projected", "filled", "unknown"])
            note = {"filled": "assumed_7", "unknown": "source_missing"}.get(origin)  # fmt: skip
            note = note or r.choice([None, "a remark"])
            least = most = pay()
            if account == "covered" and r.random() < 0.5:
                most = least + pay()
            elif account != "covered" and r.random() < 0.3:
                least = most = -least
            if origin == "unknown":
                least = most = NAN
                values[account] = (None, None, None, "unknown", origin, note)
            elif least != most:
                values[account] = (None, least, most, "unknown", origin, "coverage_unresolved")  # fmt: skip
            else:
                values[account] = (least, least, least, "known_amount" if least else "known_zero", origin, note)  # fmt: skip
            names = ("covered_least", "covered_most") if account == "covered" else (account,)  # fmt: skip
            row |= dict(zip(names, (least, most), strict=False))
            row |= {f"{account}_origin": origin, f"{account}_note": note}
        if year % 2 and row["labor_origin"] == "projected" and row["labor"] == 0:  # fmt: skip
            last = cells.get((p, year - 1, "labor"))
            if last is None or last[3] == "unknown":
                why = last[5] if last else "outside_earnings_law"
                for account, value in values.items():
                    if value[3:5] == ("known_zero", "projected"):
                        values[account] = (None, None, None, "unknown", "unknown", why)  # fmt: skip
        for account, value in values.items():
            cells[p, year, account] = value
        return tuple(row[c] for c in COLUMNS)

    start = frame(*(one(p, first) for p in here))
    for year in range(first + 1, first + r.randint(2, 6)):
        events, exits = [], {}
        for _ in range(r.randint(0, 2)):
            p, kind = fresh.pop(), r.choice([Kind.BIRTH, Kind.SCHEDULED_ENTRY])
            events.append(event(p, year, kind, weight[p]))
            born[p] = (year, kind)
            here = [*here, p]
        for p in here:
            if r.random() < 0.15:
                exits[p] = r.choice([Kind.DEATH, Kind.EMIGRATION])
                events.append(event(p, year, exits[p], weight[p]))
                left[p] = (year, exits[p])
        rows = [one(p, year) for p in here if p not in exits or r.random() < 0.3]  # fmt: skip
        given = {row[0] for row in rows}
        for p, kind in exits.items():
            if p not in given:
                note = "died_in_year" if kind is Kind.DEATH else "emigrated_in_year"  # fmt: skip
                for account in ACCOUNTS:
                    cells[p, year, account] = (None, None, None, "unknown", "unknown", note)  # fmt: skip
        here = [p for p in here if p not in exits]
        r.shuffle(rows)
        r.shuffle(events)
        steps.append((year, frame(*rows), events))
        last = year
    asked = {}
    for p in {key[0] for key in cells}:
        for year in range(first, last + 1):
            for account in ACCOUNTS:
                told = cells.get((p, year, account))
                if told is None and p in born and year < born[p][0]:
                    told = ("absent", None, "not_born") if born[p][1] is Kind.BIRTH else ("unknown", None, "before_entry")  # fmt: skip
                    told = (None, None, None, *told)
                elif told is None:
                    assert year > left[p][0]
                    told = ("absent", None, "after_death") if left[p][1] is Kind.DEATH else ("unknown", None, "after_emigration")  # fmt: skip
                    told = (None, None, None, *told)
                asked[p, year, account] = told
    return start, steps, cells, asked, weight


def exact(told):
    return tuple(v.hex() if isinstance(v, float) else v for v in told)


@pytest.mark.parametrize("block", range(10))
def test_drawn_runs_agree_with_a_plain_dictionary(block):
    for seed in range(30 * block, 30 * block + 30):
        start, steps, cells, asked, weight = drawn_run(seed)
        h = EarningsHistory.start(start, run_id=f"run {seed}")
        for year, rows, events in steps:
            before = rows.copy(deep=True)
            h = h.append(rows, year=year, events=events)
            pd.testing.assert_frame_equal(rows, before)
        copied = EarningsHistory.from_json(h.to_json(), expected_digest=h.digest)  # fmt: skip
        for history in (h, copied):
            for (p, year, account), told in asked.items():
                assert exact(said(history, p, year, account)) == exact(told)
        table = h.table()
        keys = sorted({(year, p) for p, year, _ in cells})
        assert list(zip(table["year"], table["person_id"], strict=True)) == keys  # fmt: skip
        assert all(weight[p] == w for p, w in zip(table["person_id"], table["weight"], strict=True))  # fmt: skip
        tally = {}
        for (p, year, account), told in cells.items():
            key = (year, account, told[3], told[4], told[5] if told[3] == "unknown" else None)  # fmt: skip
            tally.setdefault(key, []).append(weight[p])
        counts = h.counts()
        got = {
            (c.year, c.account, c.state, c.origin, c.note): (c.people, c.weight)
            for c in counts.itertuples()
        }
        assert got == {k: (len(v), math.fsum(v)) for k, v in tally.items()}
        assert len(got) == len(counts)
        table.loc[:, "labor"] = 1.0
        counts.loc[:, "people"] = 0
        assert h.to_json() == copied.to_json()


@pytest.mark.parametrize("block", range(4))
def test_one_thing_left_out_is_refused_and_named(block):
    for seed in range(1000 + 25 * block, 1025 + 25 * block):
        start, steps, _, _, _ = drawn_run(seed)
        h = EarningsHistory.start(start, run_id="r")
        present = set(start["person_id"])
        for year, rows, events in steps:
            leaving = {e.person_id for e in events if e.entry_kind is None}
            coming = {e.person_id for e in events if e.entry_kind}
            for p in set(rows["person_id"]) - leaving:
                less = rows[rows["person_id"] != p]
                refused("person_missing", [p], lambda: h.append(less, year=year, events=events))  # fmt: skip
            for p in coming:
                fewer = [e for e in events if e.person_id != p or not e.entry_kind]  # fmt: skip
                reason = "bad_event" if p in leaving else "person_unannounced"
                refused(reason, [p], lambda: h.append(rows, year=year, events=fewer))  # fmt: skip
            for p in rows["person_id"]:
                more = rows.assign(weight=rows["weight"].where(rows["person_id"] != p, rows["weight"] + 0.5))  # fmt: skip
                refused("weight_changed", [p], lambda: h.append(more, year=year, events=events))  # fmt: skip
            refused("year_skipped", None, lambda: h.append(rows, year=year + 1, events=events))  # fmt: skip
            refused("year_skipped", None, lambda: h.append(rows, year=year - 1, events=events))  # fmt: skip
            h = h.append(rows, year=year, events=events)
            present = (present | coming) - leaving
            for p in leaving:
                back = [event(p, year + 1, Kind.SCHEDULED_ENTRY, 1.0)]
                nobody = rows.iloc[:0]
                refused("person_returned", [p], lambda: h.append(nobody, year=year + 1, events=back))  # fmt: skip


ODD = [None, True, -1, 0, 3, 1.5, 10**30, "", "x", "0x1p+0", "nan", "inf", [], [1], {}, {"a": 1}, "\ud800"]  # fmt: skip


def places(node, at=()):
    yield at
    items = node.items() if isinstance(node, dict) else enumerate(node) if isinstance(node, list) else ()  # fmt: skip
    for key, inner in items:
        yield from places(inner, (*at, key))


@pytest.mark.parametrize("block", range(4))
def test_a_changed_text_is_refused_by_name_or_is_the_text_of_its_record(block):
    r = random.Random(block)
    start, steps, *_ = drawn_run(5000 + block)
    h = EarningsHistory.start(start, run_id="r")
    for year, rows, events in steps:
        h = h.append(rows, year=year, events=events)
    text, digest = h.to_json(), h.digest
    whole = json.loads(text)
    spots = [at for at in places(whole) if at]
    tried = 0
    for _ in range(150):
        document = copy.deepcopy(whole)
        *way, last = r.choice(spots)
        node = document
        for key in way:
            node = node[key]
        if r.random() < 0.2:
            del node[last]
        else:
            node[last] = r.choice(ODD)
        other = json.dumps(document, sort_keys=True, separators=(",", ":"))
        if other == text:
            continue
        tried += 1
        refused("bad_text", None, lambda: EarningsHistory.from_json(other, expected_digest=digest))  # fmt: skip
        try:
            loaded = EarningsHistory.from_json(other)
        except EarningsHistoryError:
            continue
        assert loaded.to_json() == other
    for _ in range(150):
        spot = r.randrange(len(text))
        other = text[:spot] + r.choice('0a"[]{},:\\ x\ud800') + text[spot + r.randint(0, 2) :]  # fmt: skip
        if other == text:
            continue
        tried += 1
        try:
            loaded = EarningsHistory.from_json(other)
        except EarningsHistoryError:
            continue
        assert loaded.to_json() == other
    assert tried > 250


def test_two_futures_of_one_past_stay_apart():
    one = np.array([1.0])
    h = EarningsHistory.start(frame(line(1, 2010, one[0], 9, 9, 9, 9)), run_id="r")  # fmt: skip
    before = h.to_json()
    a = h.append(frame(line(1, 2011, 1, 1, 1, 1, 1)), year=2011)
    b = h.append(frame(), year=2011, events=[event(1, 2011, Kind.DEATH, 1)])
    assert h.to_json() == before
    assert h.last_year == 2010
    assert said(a, 1, 2011, "labor")[0] == 1.0
    assert said(b, 1, 2011, "labor")[5] == "died_in_year"
    refused("not_recorded", None, lambda: h.amount(1, 2011, "labor"))
    refused("not_recorded", None, lambda: a.amount(2, 2011, "labor"))
    refused("not_recorded", None, lambda: a.amount(1, 2009, "labor"))
    refused("not_recorded", None, lambda: a.amount(1, 2011, "pay"))
