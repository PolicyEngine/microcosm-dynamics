"""The second check's own tests, written from the brief before the code."""

import random
from fractions import Fraction as F

import pytest

from populace_dynamics import benefit_totals as t
from populace_dynamics.track_b import gross_benefits as g
from tests.track_b_gross_benefit_support import ssa_params

K, R, O = g.FamilyKind, g.Role, g.OwnBenefitKind
P = ssa_params()


def own(pia, kind=O.OLD_AGE, **more):
    return g.OwnBenefit(kind, F(pia), **more)


def retired(pia, most, **more):
    return g.RecordState(
        K.RETIREMENT, F(pia), F(most), worker=own(pia, **more)
    )


def disabled(pia, most, birth=None):
    return g.RecordState(
        K.DISABILITY, F(pia), F(most), worker_birth_year=birth
    )


def dead(pia, most):
    return g.RecordState(
        K.SURVIVOR,
        F(pia),
        F(most),
        widow_drc_savings_clause=False,
        insured_at_death=g.InsuredAtDeath.FULLY,
    )


def member(name, role, **more):
    return g.Beneficiary(name, role, **more)


def family(
    key, weight, records, withheld, *, year=2030, month=12, charges=None, **ev
):
    records = {
        rid: g.HouseholdRecord(worker, state, tuple(members))
        for rid, (worker, state, members) in records.items()
    }
    when = g.YearMonth(year, month)
    if charges is None and not ev:
        compute = lambda: g.household_benefits(  # noqa: E731
            records, payment_month=when, params=P
        )
    else:
        people = {
            b.beneficiary_id: "home"
            for r in records.values()
            for b in r.beneficiaries
        }
        compute = lambda: g.household_benefits_after_deductions(  # noqa: E731
            records,
            payment_month=when,
            params=P,
            deductions=ev.get("deductions", {}),
            households=people,
            worker_deductions=charges or {},
        )
    return t.FamilyDecember(
        records=records,
        outcome=g.evaluate_family(key, F(weight), compute),
        own_withheld={k: F(v) for k, v in withheld.items()},
    )


def people(families, refused=(), year=2030):
    return {
        p.person_id: p
        for p in t.december_people(families, refused, year=year, params=P)
    }


def brief_a(weight=3, wen=0, hal=0):
    return family(
        "A",
        weight,
        {
            "hal": (
                "Hal",
                retired(2000, 3500),
                [
                    member(
                        "Wen",
                        R.SPOUSE,
                        own_benefit=own(600),
                        own_benefit_first=True,
                    )
                ],
            ),
            "wen": ("Wen", retired(600, 900), []),
        },
        {"Hal": hal, "Wen": wen},
    )


def table(rows, **more):
    values = dict(
        title="Invented",
        source="invented",
        year=2030,
        number_unit=1,
        money_unit=1,
        rows=tuple(rows),
        two_benefits={"retired_worker": "said", "disabled_worker": "said"},
        partly_withheld=(False, "said"),
    )
    values.update(more)
    return t.PublishedTable(**values)


def row(label, types, number=None, monthly=None, average=None):
    f = lambda x: None if x is None else F(x)  # noqa: E731
    return t.PublishedRow(
        label=label,
        types=frozenset(types),
        number=f(number),
        monthly=f(monthly),
        average=f(average),
    )


def compared(families, rows, refused=(), **more):
    lines = t.december_totals(
        t.december_people(families, refused, year=2030, params=P)
    )
    got = t.compare_with_published(lines, table(rows, **more), not_in_run={})
    return {r.cell: r for r in got.rows}


def cell(got, label, measure):
    for key, value in got.items():
        parts = key if isinstance(key, tuple) else tuple(str(key).split(": "))
        if label in parts and measure in parts:
            return value
    raise AssertionError(f"{label} {measure} not in {list(got)}")


# 1. Two worked cases, by hand. Half of 2,000 is 1,000 (402(b)(2)); less her
# own 600 (402(k)(3)(A)) leaves 400. 2,000 + 1,000 fits under 3,500.
def test_worked_wife():
    got = people([brief_a()])
    hal, wen = got["Hal"], got["Wen"]
    assert (hal.beneficiary_type, hal.second_type) == ("retired_worker", None)
    assert (hal.own_dollars, hal.second_dollars) == (2000, 0)
    assert wen.beneficiary_type == "retired_worker"
    assert wen.second_type == "spouse_of_retired_worker"
    assert (wen.own_dollars, wen.second_dollars) == (600, 400)
    assert {hal.status, wen.status} == {"paid"}
    assert hal.weight == wen.weight == 3


# The whole PIA for the widow, three quarters for the child: 1,750 < 1,800.
def test_worked_survivors():
    got = people(
        [
            family(
                "C",
                4,
                {
                    "x": (
                        "Dead",
                        dead(1000, 1800),
                        [
                            member("Ann", R.WIDOW, child_in_care="Bo"),
                            member("Bo", R.CHILD),
                        ],
                    )
                },
                {},
            )
        ]
    )
    assert set(got) == {"Ann", "Bo"}
    assert got["Ann"].beneficiary_type == "widow_or_widower"
    assert got["Ann"].second_dollars == 1000
    assert got["Bo"].beneficiary_type == "child_of_deceased_worker"
    assert got["Bo"].second_dollars == 750
    assert not got["Bo"].own_dollars


# 2. Ordinary people whom the brief doesn't name.
def test_ordinary_two_benefits():
    widow = family(
        "w",
        2,
        {
            "x": (
                "Dead",
                dead(1500, 2700),
                [
                    member(
                        "Ida",
                        R.WIDOW,
                        birth_year=1955,
                        child_in_care=False,
                        own_benefit=own(700),
                    )
                ],
            )
        },
        {"Ida": 0},
    )
    divorced = family(
        "d",
        1,
        {
            "x": (
                "Ed",
                retired(2000, 3500),
                [
                    member(
                        "Fay",
                        R.DIVORCED_SPOUSE,
                        own_benefit=own(500, O.DISABILITY),
                        own_benefit_first=True,
                        child_in_care=False,
                        first_entitlement_child_in_care=False,
                    )
                ],
            )
        },
        {"Ed": 0, "Fay": 0},
    )
    got = people([widow, divorced])
    ida, fay = got["Ida"], got["Fay"]
    assert set(got) == {"Ida", "Ed", "Fay"}
    assert (ida.beneficiary_type, ida.second_type) == (
        "retired_worker",
        "widow_or_widower",
    )
    assert (ida.own_dollars, ida.second_dollars) == (700, 800)
    assert (fay.beneficiary_type, fay.second_type) == (
        "disabled_worker",
        "spouse_of_retired_worker",
    )
    assert (fay.own_dollars, fay.second_dollars) == (500, 500)


def test_wife_with_too_much_of_her_own_has_one_benefit():
    # 402(b)(1)(D): her PIA, 1,000, is at least half of his 2,000.
    both = family(
        "e",
        1,
        {
            "x": (
                "Ed",
                retired(2000, 3500),
                [
                    member(
                        "Flo",
                        R.SPOUSE,
                        own_benefit=own(1000),
                        own_benefit_first=True,
                    )
                ],
            )
        },
        {"Ed": 0, "Flo": 0},
    )
    flo = people([both])["Flo"]
    assert (flo.beneficiary_type, flo.second_type) == ("retired_worker", None)
    assert (flo.own_dollars, flo.second_dollars) == (1000, 0)


def test_unentitled_worker_isnt_counted():
    ex = family(
        "u",
        1,
        {
            "x": (
                "Gus",
                g.RecordState(
                    K.RETIREMENT,
                    F(1600),
                    F(2800),
                    conditions={g.RecordCondition.WORKER_NOT_ENTITLED},
                ),
                [
                    member(
                        "Hope",
                        R.DIVORCED_SPOUSE,
                        child_in_care=False,
                        first_entitlement_child_in_care=False,
                    )
                ],
            )
        },
        {},
    )
    got = people([ex])
    assert set(got) == {"Hope"}
    assert got["Hope"].beneficiary_type == "spouse_of_retired_worker"
    assert got["Hope"].second_dollars == 800


# 3. Withholding.
def test_withheld_on_the_line():
    whole = people([brief_a(wen=600)])["Wen"]
    assert whole.status == "partly_withheld"
    assert whole.beneficiary_type == "retired_worker"
    assert whole.second_type == "spouse_of_retired_worker"
    assert (whole.own_dollars, whole.second_dollars) == (0, 400)
    hal = people([brief_a(hal=2000)])["Hal"]
    assert (hal.status, hal.beneficiary_type) == (
        "nothing_paid",
        "retired_worker",
    )
    hal = people([brief_a(hal="1999.9")])["Hal"]
    assert (hal.status, hal.own_dollars) == ("partly_withheld", F(1, 10))


def two_kids(charges, deductions):
    return family(
        "k",
        1,
        {
            "x": (
                "Ida",
                retired(1000, 1800),
                [member("K1", R.CHILD), member("K2", R.CHILD)],
            )
        },
        {"Ida": 0},
        charges=charges,
        deductions=deductions,
    )


def test_charges_against_children():
    # 1,800 less 1,000 leaves 400 for each child; a charge of 150 on one.
    got = people([two_kids({"K1": F(150)}, {})])
    assert got["K1"].status == "partly_withheld"
    assert got["K1"].second_dollars == 250
    assert got["K1"].beneficiary_type == "child_of_retired_worker"
    assert got["K2"].status == "paid"
    assert got["Ida"].status == "paid"
    # One child's whole benefit is withheld for their own earnings. The other
    # then has 500 less a charge of 100, reported as a reservation alone.
    stop = g.BenefitDeduction(
        g.DeductionReason.OWN_EARNINGS_TEST, F(0), permanent=False
    )
    got = people([two_kids({"K2": F(100)}, {"K1": stop})])
    assert (got["K1"].status, got["K1"].second_dollars) == ("nothing_paid", 0)
    assert got["K1"].beneficiary_type == "child_of_retired_worker"
    assert got["K2"].status == "partly_withheld"
    assert got["K2"].second_dollars == 400


# 4. At a line: 66 years and 8 months for births in 1958 (416(l)).
@pytest.mark.parametrize("where", ["record", "row"])
def test_disability_line(where):
    def one(year):
        if where == "record":
            return family(
                "x",
                1,
                {"x": ("Jo", disabled(900, 1350, 1958), [])},
                {"Jo": 0},
                year=year,
            )
        wife = member(
            "Jo",
            R.SPOUSE,
            birth_year=1958,
            own_benefit=own(300, O.DISABILITY),
            own_benefit_first=True,
        )
        return family(
            "x",
            1,
            {"x": ("Hal", retired(2000, 3500), [wife])},
            {"Hal": 0, "Jo": 0},
            year=year,
        )

    assert people([one(2024)], year=2024)["Jo"].beneficiary_type == (
        "disabled_worker"
    )
    with pytest.raises(t.DisabilityPastRetirementAgeError):
        people([one(2025)], year=2025)


def test_published_average_line():
    # 100 people and 100,000 dollars are 1,000 each; 1,010 is 1 percent off.
    types = {"retired_worker"}
    compared([], [row("a", types, 100, 100_000, 1010)])
    compared([], [row("a", types, 100, 100_000, 990)])
    for average in ("1010.01", "989.99"):
        with pytest.raises(t.PublishedTableError):
            compared([], [row("a", types, 100, 100_000, average)])


# 5. What has to be refused.
def test_stops():
    good = brief_a()
    params = dict(year=2030, params=P)
    with pytest.raises(t.PersonTwiceError):
        t.december_people([good, brief_a()], (), **params)
    lost = t.RefusedPerson("Wen", F(1), "not_known", "insured_status")
    with pytest.raises(t.PersonTwiceError):
        t.december_people([good], [lost], **params)
    with pytest.raises(t.PersonTwiceError):
        t.december_people([], [lost, lost], **params)
    with pytest.raises(t.InvalidInputError):
        t.december_people([good], (), year=2029, params=P)
    records = {"x": ("Hal", retired(2000, 3500), [])}
    with pytest.raises(t.WithheldMissingError):
        people([family("x", 1, records, {})])
    with pytest.raises(t.InvalidInputError):
        people([family("x", 1, records, {"Hal": 2001})])
    with pytest.raises(t.InvalidInputError):
        people([family("x", 1, records, {"Hal": -1})])
    with pytest.raises(t.InvalidInputError):
        people([family("x", 1, records, {"Hal": 0, "Al": 0})])
    with pytest.raises(t.InvalidInputError):
        people([family("x", 1, records, {"Hal": 0}, month=11)])


def child_of_both(second_state, birth=None):
    kid = member("Kid", R.CHILD)
    return family(
        "two",
        5,
        {
            "m": ("Ma", retired(1500, 2600), [kid]),
            "f": ("Pa", second_state, [kid]),
        },
        {},
    )


def test_refused_family_types():
    got = people([child_of_both(disabled(1000, 1500))])
    assert got["Kid"].beneficiary_type == "not_known"
    assert got["Ma"].beneficiary_type == "retired_worker"
    assert got["Pa"].beneficiary_type == "disabled_worker"
    for p in got.values():
        assert (p.status, p.reason) == ("refused", "combined_family_maximum")
        assert p.own_dollars is None and p.second_dollars is None
    got = people([child_of_both(retired(1000, 1500))])
    assert got["Kid"].beneficiary_type == "child_of_retired_worker"
    with pytest.raises(t.DisabilityPastRetirementAgeError):
        people([child_of_both(disabled(1000, 1500, 1963))])
    # The dead parent isn't counted, and two kinds of child leave no type.
    got = people([child_of_both(dead(1000, 1800))])
    assert set(got) == {"Ma", "Kid"}
    assert got["Kid"].beneficiary_type == "not_known"


# 6. Rows of a published table.
def test_left_out_person_needs_no_source():
    # Wen alone has two benefits. She is partly withheld, and the table
    # leaves such people out, so the missing source doesn't matter.
    rows = [
        row("Retired", {"retired_worker"}, 10, None, 1000),
        row("Wives", {"spouse_of_retired_worker"}, 5, 3000),
    ]
    none = {"retired_worker": None, "disabled_worker": None}
    got = compared([brief_a(wen=100)], rows, two_benefits=none)
    hers = cell(got, "Retired", "people")
    assert (hers.value, hers.reason) == (3, None)
    assert hers.ratio == F(3, 10)
    assert hers.partly_withheld_people == 3
    assert hers.two_benefit_people == 3
    assert cell(got, "Retired", "monthly_dollars").value == 6000
    # Two give the third: 10 people at 1,000.
    assert cell(got, "Retired", "monthly_dollars").reference == 10_000
    assert cell(got, "Wives", "average").reference == 600
    assert not cell(got, "Retired", "people").spouse_or_survivor
    assert cell(got, "Wives", "people").spouse_or_survivor
    wives = cell(got, "Wives", "average")
    assert (wives.value, wives.reason) == (None, "no_people")
    assert cell(got, "Wives", "people").value == 0
    # Counted, the same person needs the source in both rows.
    got = compared(
        [brief_a(wen=100)],
        rows,
        two_benefits=none,
        partly_withheld=(True, "said"),
    )
    for label in ("Retired", "Wives"):
        r = cell(got, label, "people")
        assert (r.value, r.reason) == (None, "two_benefits_not_stated")
    # Unstated treatment comes first where she's in the row.
    got = compared(
        [brief_a(wen=100)], rows, two_benefits=none, partly_withheld=None
    )
    r = cell(got, "Retired", "people")
    assert (r.value, r.reason) == (None, "partly_withheld_not_stated")
    r = cell(got, "Wives", "people")
    assert (r.value, r.reason) == (None, "two_benefits_not_stated")


def test_counted_with_both_amounts():
    rows = [row("Retired", {"retired_worker"}, 6, 9000)]
    got = compared([brief_a(wen=100)], rows, partly_withheld=(True, "said"))
    assert cell(got, "Retired", "people").value == 6
    # 3 x 2,000 and 3 x (500 + 400).
    assert cell(got, "Retired", "monthly_dollars").value == 8700
    assert cell(got, "Retired", "average").value == 1450
    # Her wife's benefit is in the row's money.
    assert cell(got, "Retired", "people").spouse_or_survivor


def test_only_refusals():
    rows = [
        row("Children", {"child_of_retired_worker"}, 5, 3000),
        row("Parents", {"parent"}, 5, 3000),
    ]
    got = compared([child_of_both(retired(1000, 1500))], rows)
    r = cell(got, "Children", "people")
    assert (r.value, r.reason) == (None, "only_refusals")
    assert (r.refused_people, r.refused_share) == (5, 1)
    r = cell(got, "Parents", "people")
    assert (r.value, r.reason, r.refused_share) == (0, None, None)


# 7. Properties over drawn families, against a loop of its own.
def drawn(rng, i):
    n = lambda s: f"{s}{i}"  # noqa: E731
    pia = rng.randrange(400, 3000)
    most = pia + rng.randrange(0, pia)
    kind = rng.choice(["old", "old", "di", "dead"])
    if kind == "old":
        state = retired(pia, most)
    elif kind == "di":
        state = disabled(pia, most, rng.choice([None, 1990]))
    else:
        state = dead(pia, most)
    members = [member(n("c"), R.CHILD) for _ in range(rng.randrange(0, 2))]
    records, withheld, charges = {}, {}, {}
    has = rng.random() < 0.6
    mine = rng.randrange(100, 1500)
    if has:
        o = own(mine, rng.choice([O.OLD_AGE, O.DISABILITY]))
        if kind == "dead":
            spouse = member(
                n("s"),
                R.WIDOW,
                birth_year=1965,
                child_in_care=False,
                own_benefit=o,
            )
        else:
            spouse = member(
                n("s"), R.SPOUSE, own_benefit=o, own_benefit_first=True
            )
        members.append(spouse)
        withheld[n("s")] = rng.choice([0, 0, mine, mine // 3])
        if rng.random() < 0.5 and kind != "dead":
            records["own"] = (
                n("s"),
                (
                    retired(mine, mine * 2)
                    if o.kind is O.OLD_AGE
                    else disabled(mine, mine * 2)
                ),
                [],
            )
    elif rng.random() < 0.5 and kind != "dead":
        members.append(member(n("s"), R.SPOUSE))
    if kind != "dead":
        withheld[n("w")] = rng.choice([0, 0, pia, pia // 3])
    records["main"] = (n("w"), state, members)
    if members and members[0].role is R.CHILD and rng.random() < 0.3:
        charges[n("c")] = F(rng.randrange(1, 40))
    return records, withheld, charges


def test_drawn_families():
    rng = random.Random(77)
    families, used, refused, charged = [], 0, 0, 0
    for i in range(300):
        records, withheld, charges = drawn(rng, i)
        weight = F(rng.randrange(1, 9), rng.randrange(1, 4))
        try:
            one = family(i.__str__(), weight, records, withheld, charges=charges)
        except g.InvalidFamilyInput:  # a charge above the benefit
            one = family(i.__str__(), weight, records, withheld)
        charged += any(
            r.reserved_work_deduction
            for f in (one.outcome.benefits.records.values() if one.outcome.supported else ())
            for r in f.beneficiaries
        )
        if one.outcome.unsupported is not None:
            refused += 1
            one = family(i.__str__(), weight, records, {})
            if one.outcome.unsupported is None:
                continue
        families.append(one)
        used += 1
    print("drawn:", used, "refused:", refused, "charged:", charged)
    assert used > 250 and charged > 10
    got = t.december_people(families, (), year=2030, params=P)
    seen = {}
    for f in families:
        w = f.outcome.weight
        for rid, rec in f.records.items():
            if rec.state.kind is not K.SURVIVOR:
                seen[rec.worker_id] = w
            for b in rec.beneficiaries:
                seen[b.beneficiary_id] = w
    assert {p.person_id: p.weight for p in got} == seen
    assert len(got) == len(seen)
    by = {p.person_id: p for p in got}
    money = F(0)
    for f in families:
        if f.outcome.unsupported is not None:
            continue
        done = f.outcome.benefits.records
        money += f.outcome.weight * f.outcome.benefits.record_total
        for who, off in f.own_withheld.items():
            money -= f.outcome.weight * off
        for rid, fam in done.items():
            for r in fam.beneficiaries:
                p = by[r.beneficiary_id]
                off = f.own_withheld.get(r.beneficiary_id, F(0))
                mine = (r.own_benefit or F(0)) - off
                if r.beneficiary_id not in {
                    x.worker_id for x in f.records.values()
                }:
                    money += f.outcome.weight * (r.own_benefit or 0)
                assert (p.own_dollars, p.second_dollars) == (
                    mine,
                    r.auxiliary_payable,
                )
                cut = off or r.deduction or r.reserved_work_deduction
                want = (
                    "nothing_paid"
                    if mine + r.auxiliary_payable == 0
                    else "partly_withheld" if cut else "paid"
                )
                assert p.status == want
                assert (
                    p.beneficiary_type in ("retired_worker", "disabled_worker")
                ) == bool(r.own_benefit)
                due = r.auxiliary_payable + r.deduction
                due += r.reserved_work_deduction
                assert bool(p.second_type) == bool(due and r.own_benefit)
    lines = t.december_totals(got)
    assert money == sum(
        p.weight * (p.own_dollars + p.second_dollars)
        for p in got
        if p.status != "refused"
    )
    assert money == sum(
        x.own_dollars + x.second_dollars
        for x in lines
        if x.status != "refused"
    )
    assert sum(x.people for x in lines) == sum(seen.values())
    assert sum(x.rows for x in lines) == len(seen)
    # The order of the families changes no line.
    mixed = list(families)
    rng.shuffle(mixed)
    again = t.december_totals(
        t.december_people(mixed, (), year=2030, params=P)
    )
    assert list(again) == list(lines)


# 8. The comparison against the brief's rules, one person at a time.
WORKERS = ("retired_worker", "disabled_worker")
OTHERS = tuple(x for x in t.BENEFIT_TYPES if x not in WORKERS)


def drawn_person(rng, i):
    status = rng.choice(["paid", "paid", "partly_withheld", "nothing_paid", "refused"])
    kind = rng.choice(WORKERS + OTHERS)
    second = rng.choice(OTHERS) if kind in WORKERS and rng.random() < 0.3 else None
    mine = F(rng.randrange(1, 3000)) if kind in WORKERS else F(0)
    other = F(rng.randrange(1, 900)) if second or kind in OTHERS else F(0)
    if status == "nothing_paid":
        mine = other = F(0)
    if status == "refused":
        mine = other = None
        if rng.random() < 0.3:
            kind, second = "not_known", None
    return t.PersonDecember(
        year=2030,
        person_id=f"p{i}",
        weight=F(rng.randrange(1, 50), 7),
        status=status,
        beneficiary_type=kind,
        second_type=second,
        own_dollars=mine,
        second_dollars=other,
        reason="why" if status == "refused" else None,
    )


def by_the_rules(persons, types, two, partly):
    inside = [p for p in persons if p.beneficiary_type in types | {"not_known"}]
    weigh = lambda ps: sum((p.weight for p in ps), F(0))  # noqa: E731
    of = lambda s: [p for p in inside if p.status == s]  # noqa: E731
    counts = ["paid"] + (["partly_withheld"] if partly and partly[0] else [])
    counted = [p for p in inside if p.status in counts]
    in_doubt = [
        p
        for p in persons
        if (p.status == "paid" or (p.status == "partly_withheld" and not (partly and not partly[0])))
        and p.second_type
        and (p.beneficiary_type in types) != (p.second_type in types)
        and two[p.beneficiary_type] is None
    ]
    if partly is None and of("partly_withheld"):
        reason = "partly_withheld_not_stated"
    elif in_doubt:
        reason = "two_benefits_not_stated"
    elif not counted and of("refused"):
        reason = "only_refusals"
    else:
        reason = None
    n, d = weigh(counted), sum((p.weight * (p.own_dollars + p.second_dollars) for p in counted), F(0))
    values = {"people": n, "monthly_dollars": d, "average": d / n if n else None}
    base = weigh(of("paid") + of("partly_withheld") + of("refused"))
    both = [p for p in persons if p.status != "refused" and p.second_type and types & {p.beneficiary_type, p.second_type}]
    out = {}
    for m, v in values.items():
        why = reason or ("no_people" if v is None else None)
        out[m] = (
            None if reason else v,
            why,
            weigh(both),
            weigh(of("partly_withheld")),
            weigh(of("refused")),
            weigh(of("refused")) / base if base else None,
        )
    return out


def test_comparison_against_the_rules():
    rng = random.Random(5)
    seen = {}
    for _ in range(600):
        persons = [drawn_person(rng, i) for i in range(rng.randrange(0, 9))]
        types = frozenset(rng.sample(t.BENEFIT_TYPES, rng.choice([1, 1, 2, 3, 10])))
        two = {w: rng.choice([None, "said"]) for w in WORKERS}
        partly = rng.choice([None, (True, "said"), (False, "said")])
        got = t.compare_with_published(
            t.december_totals(persons),
            table([row("r", types, 10, None, 1000)], two_benefits=two, partly_withheld=partly),
            not_in_run={},
        )
        want = by_the_rules(persons, types, two, partly)
        for r in got.rows:
            m = r.cell.measure
            assert (
                r.value,
                r.reason,
                r.two_benefit_people,
                r.partly_withheld_people,
                r.refused_people,
                r.refused_share,
            ) == want[m]
            seen[r.reason] = seen.get(r.reason, 0) + 1
            ref = {"people": 10, "monthly_dollars": 10_000, "average": 1000}[m]
            assert r.reference == ref
            assert r.ratio == (None if r.value is None else r.value / ref)
    print("reasons:", seen)
    assert len(seen) == 5


# 9. The own benefit's order, age and cohort don't stop an ordinary person.
def test_cohort_known_on_one_record_only():
    # Her birth year stands on her own record alone. Claimed 36 months early,
    # her 700 becomes 560; the wife's excess, 1,000 - 700, stays whole.
    wife = member(
        "Wen",
        R.SPOUSE,
        own_benefit=own(700, reduction_months=36),
        own_benefit_first=True,
    )
    f = family(
        "c",
        1,
        {
            "hal": ("Hal", retired(2000, 3500), [wife]),
            "wen": (
                "Wen",
                retired(700, 1100, birth_year=1962, reduction_months=36),
                [],
            ),
        },
        {"Hal": 0, "Wen": 0},
    )
    wen = people([f])["Wen"]
    assert (wen.own_dollars, wen.second_dollars) == (560, 300)
