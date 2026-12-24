"""Cases worked out by hand. Dollars in the comments are the arithmetic."""

RATE = {2025: 0.02, 2026: 0.03, 2027: 0.05}


def person(number, year, age, sex="female", home=1, **cells):
    row = {
        "person_id": number,
        "household_id": home,
        "year": year,
        "age": age,
        "birth_year": year - age,
        "sex": sex,
        "weight": 1.5,
        "earnings": 0.0,
        "marital_status": "never_married",
        "spouse_person_id": None,
        "no_link_reason": None,
        "partner_died_year": None,
        "late_spouse_person_id": None,
        "survivor_outcome": None,
        "monthly_retirement": 0.0,
        "monthly_disability": 0.0,
        "monthly_survivors": 0.0,
        "monthly_dependents": 0.0,
        "family_role": "none",
        "care_child_person_id": None,
        "worker_type": "none",
        "full_benefit": None,
        "claim_factor": None,
        "first_paid_year": None,
        "claim_state": "not_yet",
        "partner_birth_year": None,
        "partner_worker_type": None,
        "partner_full_benefit": None,
        "partner_claim_factor": None,
        "partner_first_paid_year": None,
        "partner_claim_state": None,
        "di_entitled": False,
        "di_award_year": None,
        "di_award_age": None,
        "di_recovery_year": None,
        "di_conversion_year": None,
        "di_converted": False,
        "di_event": "none",
        "reports_disability": False,
        "source_year": 2024,
        "two_benefits_possible": False,
        "support_clone_index": 0,
    }
    unknown = set(cells) - set(row)
    assert not unknown, unknown
    return row | cells


def worker(kind, amount, factor=1.0):
    col = {
        "retired_worker": "monthly_retirement",
        "disabled_worker": "monthly_disability",
    }
    return {
        col[kind]: float(amount),
        "worker_type": kind,
        "full_benefit": amount / factor,
        "claim_factor": factor,
        "claim_state": "paid",
        "di_entitled": kind == "disabled_worker",
    }


def two(ret, dis):
    return {
        "monthly_retirement": float(ret),
        "monthly_disability": float(dis),
        "worker_type": "two_worker_amounts",
        "claim_state": "paid",
        "di_entitled": dis > 0,
    }


NEW = {"di_entitled": False}
CASES = []


def case(name, year, rows, answers, expected, changes):
    CASES.append((name, year, rows, answers, expected, changes))


# 1, 2. A wife born in 1961 stops being disabled in the year in which her
# husband dies. 800 x 1.02 = 816; 150 x 1.02 = 153; 816 + 153 = 969.
# His full 1,900 x 1.02 = 1,938. Her survivor's full age is 66 and 10 months,
# 802 months. At 64 she is 34 months early: 0.285 x 34 / 82 = 0.1181707.
# 1,938 x 0.8818293 = 1,708.985.
def both_events():
    return person(
        1, 2025, 64, marital_status="widowed", partner_died_year=2025,
        late_spouse_person_id=9, survivor_outcome="waiting",
        monthly_dependents=150.0, family_role="adult",
        partner_birth_year=1950, partner_worker_type="retired_worker",
        partner_full_benefit=1900.0, partner_claim_factor=1.0,
        partner_claim_state="paid", di_recovery_year=2025,
        **(worker("disabled_worker", 800) | NEW),
    )  # fmt: skip


case(
    "recovers and is widowed in one year", 2025, [both_events()],
    {1: (1708.985, "started")},
    {1: dict(monthly_disability=0, monthly_dependents=0,
             monthly_survivors=1708.985, survivor_outcome="started",
             family_role="adult", worker_type="none", claim_state="not_yet",
             full_benefit=None, claim_factor=None, partner_full_benefit=1938)},
    [(1, "disability", "recovered", 816, 0),
     (1, "survivors", "widowed", 0, 1708.985),
     (1, "dependents", "worker_died", 153, 0)],
)  # fmt: skip
case(
    "the same, and the partner was not paid", 2025, [both_events()],
    {1: (0.0, "partner_not_paid")},
    {1: dict(monthly_survivors=969, survivor_outcome="partner_not_paid",
             family_role="adult")},
    [(1, "disability", "recovered", 816, 0),
     (1, "survivors", "kept", 0, 969),
     (1, "dependents", "worker_died", 153, 0)],
)  # fmt: skip


# 3, 4. The only child reaches 16 in 2026. 500 x 1.03 = 515; 700 x 1.03 = 721.
def parent(age, dep, surv, disabled=False):
    return [
        person(1, 2026, age, monthly_dependents=float(dep),
               monthly_survivors=float(surv), family_role="carer",
               care_child_person_id=2, reports_disability=disabled),
        person(2, 2026, 16),
    ]  # fmt: skip


for age, dep, surv, disabled, goes_on in [
    (62, 500, 0, False, True), (61, 500, 0, False, False),
    (61, 500, 0, True, False), (60, 0, 700, False, True),
    (59, 0, 700, False, False), (50, 0, 700, True, True),
    (49, 0, 700, True, False),
]:  # fmt: skip
    kind = "dependents" if dep else "survivors"
    paid = 515 if dep else 721
    case(
        f"only child is 16, parent {age}, dep {dep}, surv {surv}, {disabled}",
        2026, parent(age, dep, surv, disabled), {},
        {1: {"monthly_" + kind: paid if goes_on else 0,
             "family_role": "adult" if goes_on else "none",
             "care_child_person_id": None}},
        [] if goes_on else [(1, kind, "no_child_under_16", paid, 0)],
    )  # fmt: skip

# 5. The named child is dead. Two are left at home, a younger one next door.
case(
    "the youngest at home takes the place", 2025,
    [person(1, 2025, 45, monthly_survivors=900.0, family_role="carer",
            care_child_person_id=2, marital_status="widowed"),
     person(3, 2025, 12), person(4, 2025, 9), person(5, 2025, 4, home=2)],
    {}, {1: dict(monthly_survivors=918, care_child_person_id=4,
                 family_role="carer")}, [],
)  # fmt: skip

# 6. 18 in the year in which the father at home stops being paid.
# 300 x 1.03 = 309; 200 x 1.03 = 206; 1,000 x 1.03 = 1,030.
for disabled in (True, False):
    case(
        f"18 and the father recovers, disabled {disabled}", 2026,
        [person(1, 2026, 18, monthly_survivors=300.0,
                monthly_dependents=200.0, family_role="child",
                reports_disability=disabled),
         person(2, 2026, 50, "male", di_recovery_year=2026,
                **(worker("disabled_worker", 1000) | NEW))],
        {}, {1: dict(monthly_survivors=309 if disabled else 0,
                     monthly_dependents=0,
                     family_role="adult_child" if disabled else "none"),
             2: dict(monthly_disability=0, worker_type="none")},
        [(2, "disability", "recovered", 1030, 0)] + (
            [(1, "dependents", "worker_not_paid", 206, 0)] if disabled
            else [(1, "survivors", "reached_18", 309, 0),
                  (1, "dependents", "reached_18", 206, 0)]),
    )  # fmt: skip

# 7. The father recovers, but the mother at home is a retired worker.
case(
    "somebody at home is still paid", 2026,
    [person(1, 2026, 30, monthly_dependents=200.0, family_role="adult_child",
            reports_disability=True),
     person(2, 2026, 60, "male", di_recovery_year=2026,
            **(worker("disabled_worker", 1000) | NEW)),
     person(3, 2026, 64, **worker("retired_worker", 400, 0.8))],
    {}, {1: dict(monthly_dependents=206, family_role="adult_child")},
    [(2, "disability", "recovered", 1030, 0)],
)  # fmt: skip

# 8. A husband with two amounts recovers; his retirement amount goes on.
# 300 x 1.03 = 309; 700 x 1.03 = 721; 100 x 1.03 = 103; 250 x 1.03 = 257.50.
for age, surv in ((60, 824), (59, 103)):
    case(
        f"two amounts, recovers at {age}", 2026,
        [person(1, 2026, 63, marital_status="married", spouse_person_id=2,
                monthly_dependents=250.0, family_role="adult"),
         person(2, 2026, age, "male", marital_status="married",
                spouse_person_id=1, monthly_survivors=100.0,
                family_role="adult", di_recovery_year=2026,
                **(two(300, 700) | NEW))],
        {}, {1: dict(monthly_dependents=257.5, family_role="adult"),
             2: dict(monthly_retirement=309, monthly_disability=0,
                     monthly_survivors=surv, claim_state="paid",
                     worker_type="two_worker_amounts")},
        [(2, "disability", "recovered", 721, 0)]
        + ([(2, "survivors", "own_ended", 103, 824)] if age == 60 else []),
    )  # fmt: skip

# 9. Two amounts become one at full retirement age. 309 + 721 = 1,030.
case(
    "two amounts, converts", 2026,
    [person(1, 2026, 67, di_conversion_year=2026, di_converted=True,
            **(two(300, 700) | NEW))],
    {}, {1: dict(monthly_retirement=1030, monthly_disability=0,
                 worker_type="two_worker_amounts", claim_state="paid",
                 full_benefit=None)},
    [(1, "retirement", "converted", 309, 1030),
     (1, "disability", "converted", 721, 0)],
)  # fmt: skip

# 10. A carer of 59 loses her amount at the death; at 60 she is asked again.
# 1,500 x 1.02 x 1.03 = 1,575.90, and 71.5 percent of it is 1,126.7685.
case(
    "59 and widowed: nothing yet", 2025,
    [person(1, 2025, 59, marital_status="widowed", partner_died_year=2025,
            late_spouse_person_id=9, survivor_outcome="waiting",
            monthly_dependents=400.0, family_role="carer",
            care_child_person_id=2, partner_full_benefit=1500.0,
            partner_claim_state="paid"),
     person(2, 2025, 10)],
    {1: (0.0, "waiting")},
    {1: dict(monthly_dependents=0, monthly_survivors=0, family_role="none",
             care_child_person_id=None, survivor_outcome="waiting",
             partner_full_benefit=1530)},
    [(1, "dependents", "worker_died", 408, 0)],
)  # fmt: skip
case(
    "60 in the year after", 2026,
    [person(1, 2026, 60, marital_status="widowed", partner_died_year=2025,
            late_spouse_person_id=9, survivor_outcome="waiting",
            partner_full_benefit=1530.0, partner_claim_state="paid")],
    {1: (1126.7685, "started")},
    {1: dict(monthly_survivors=1126.7685, family_role="adult",
             survivor_outcome="started", partner_full_benefit=1575.9)},
    [(1, "survivors", "widowed", 0, 1126.7685)],
)  # fmt: skip

# 11. 60, with an amount from an earlier marriage: 510 + 102 = 612. At 59
# only the 510 of the earlier marriage is left.
for age, surv in ((60, 612), (59, 510)):
    case(
        f"an earlier amount as well, {age}", 2025,
        [person(1, 2025, age, marital_status="widowed",
                partner_died_year=2025, late_spouse_person_id=9,
                survivor_outcome="waiting", monthly_dependents=100.0,
                monthly_survivors=500.0, family_role="adult",
                partner_full_benefit=700.0, partner_claim_state="paid")],
        {1: (510.0, "earlier_is_larger")},
        {1: dict(monthly_survivors=surv, monthly_dependents=0,
                 family_role="adult", survivor_outcome="earlier_is_larger")},
        ([(1, "survivors", "kept", 510, 612)] if age == 60 else [])
        + [(1, "dependents", "worker_died", 102, 0)],
    )  # fmt: skip

# 12. Both of a couple recover in one year, she with an amount on his record.
# 600 x 1.05 = 630; 90 x 1.05 = 94.50; her 724.50 ends with his benefit.
case(
    "both recover", 2027,
    [person(1, 2027, 62, marital_status="married", spouse_person_id=2,
            monthly_dependents=90.0, family_role="adult",
            di_recovery_year=2027, **(worker("disabled_worker", 600) | NEW)),
     person(2, 2027, 61, "male", marital_status="married",
            spouse_person_id=1, di_recovery_year=2027,
            **(worker("disabled_worker", 1500) | NEW))],
    {}, {1: dict(monthly_dependents=0, monthly_disability=0,
                 family_role="none")},
    [(1, "disability", "recovered", 630, 0),
     (1, "dependents", "worker_not_paid", 94.5, 0),
     (2, "disability", "recovered", 1575, 0)],
)  # fmt: skip
