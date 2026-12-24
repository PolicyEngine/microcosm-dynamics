"""Ten cases with answers typed by hand, before the code was opened.

rates 2, 3, 5 percent for December 2024, 2025, 2026: 1.02, 1.0506, 1.10313.
"""
# raw person: id home female age code spouse source annual(4) claim ill
R = lambda i, h, f, a, c, s=None, y=2024, m=(0, 0, 0, 0), claim=None, ill=False: dict(
    id=i, home=h, female=f, age=a, code=c, spouse=s, source_year=y,
    annual=tuple(12 * x for x in m), claim_age=claim, ill=ill, weight=100.0 + h,
    pay=0.0, reasons=(0, 0), clone=0)
PEOPLE = [
    # 1 born 1957: 66y6m in January 2024. Born 1958: 66y8m in March 2025.
    R(11, 1, False, 67, 7, m=(0, 1000, 0, 0)), R(12, 2, True, 66, 7, m=(0, 1000, 0, 0)),
    # 2 an older level: 400 of 2022 is 432.64; claimed at 62, born 1950: factor 0.75
    R(21, 3, True, 74, 4, y=2022, m=(400, 0, 100, 0), claim=62),
    # 3 codes: 3 and 3 linked; 1 beside 5: both links go; 6 and 6 linked
    R(31, 4, True, 50, 3, 32), R(32, 4, False, 52, 3, 31),
    R(33, 5, True, 50, 1, 34), R(34, 5, False, 52, 5, 33),
    R(35, 6, True, 50, 6, 36), R(36, 6, False, 52, 6, 35),
    # 4 a widow of 59 with a child of 15, one of 60 with a child of 15
    R(41, 7, True, 59, 4, m=(0, 0, 500, 0)), R(42, 7, True, 15, 7, m=(0, 0, 500, 0)),
    R(43, 8, True, 60, 4, m=(0, 0, 500, 0)), R(44, 8, True, 15, 7, m=(0, 0, 500, 0)),
    # 5 two worker amounts, born 1950 (66 in 2016)
    R(51, 9, False, 74, 7, m=(300, 900, 0, 0)),
    # 6 he (75, claimed at 66, full 1,000) dies in 2025; she's 70 with 200 as a wife
    R(61, 10, False, 75, 1, 62, m=(1000, 0, 0, 0), claim=66), R(62, 10, True, 70, 1, 61, m=(0, 0, 0, 200)),
    # 7 he's born 1959, disabled: converts in 2026; she isn't paid
    R(71, 11, False, 65, 1, 72, m=(0, 1200, 0, 0)), R(72, 11, True, 63, 1, 71),
    # 8 he dies in 2025, she in 2026; and a couple who both die in 2025
    R(81, 12, False, 80, 1, 82, m=(900, 0, 0, 0), claim=66), R(82, 12, True, 79, 1, 81),
    R(83, 13, False, 78, 1, 84, m=(900, 0, 0, 0), claim=66), R(84, 13, True, 77, 1, 83, m=(500, 0, 0, 0), claim=66),
    # 9 in 2025 he (1950, full 1,300) dies and she (1963, dis. 900) recovers
    R(91, 14, True, 61, 1, 92, m=(0, 900, 0, 0)), R(92, 14, False, 74, 1, 91, m=(1300, 0, 0, 0), claim=66),
    # 10 a woman of 70 without a link: he'd be 72 at the end of 2024
    R(101, 15, True, 70, 1, m=(0, 0, 0, 300)),
]
LEVEL = {2022: 1.0816, 2023: 1.04, 2024: 1.0}
RATES = {2024: 0.02, 2025: 0.03, 2026: 0.05}
DEAD = {2025: {61, 81, 83, 84, 92}, 2026: {82}, 2027: set()}
RECOVERS = lambda age, sex: (age, sex) == (61, "female")
UNLINKED = lambda y, age, sex: (y, age, sex) == (2025, 72, "male")
N = None
WANT = {  # (year, person): cells
    (2024, 11): dict(monthly_retirement=1000, monthly_disability=0, di_conversion_year=2024, worker_type="retired_worker", full_benefit=1000, claim_factor=1, first_paid_year=N, claim_state="paid", di_entitled=False),
    (2027, 11): dict(monthly_retirement=1103.13, di_conversion_year=2024, full_benefit=1103.13),
    (2024, 12): dict(monthly_disability=1000, di_entitled=True, di_conversion_year=N, worker_type="disabled_worker"),
    (2025, 12): dict(monthly_retirement=1020, monthly_disability=0, di_entitled=False, di_conversion_year=2025, worker_type="retired_worker", full_benefit=1020, claim_factor=1, claim_state="paid"),
    (2024, 21): dict(monthly_retirement=432.64, monthly_survivors=108.16, full_benefit=576.853333333, claim_factor=0.75, first_paid_year=2012, family_role="adult"),
    (2027, 21): dict(monthly_retirement=477.2581632, full_benefit=636.3442176, partner_claim_state=N, survivor_outcome=N),
    (2024, 31): dict(marital_status="married", spouse_person_id=32, no_link_reason=N, partner_birth_year=1972, partner_claim_state="not_yet", partner_worker_type="none"),
    (2024, 33): dict(marital_status="married", spouse_person_id=N, no_link_reason="link_missing", partner_birth_year=N),
    (2024, 34): dict(marital_status="divorced", spouse_person_id=N, no_link_reason=N),
    (2024, 35): dict(marital_status="married", spouse_person_id=36, no_link_reason=N),
    (2024, 41): dict(family_role="carer", care_child_person_id=42),
    (2025, 41): dict(family_role="adult", care_child_person_id=N, monthly_survivors=510),
    (2024, 43): dict(family_role="adult", care_child_person_id=N),
    (2026, 42): dict(family_role="child", age=17, monthly_survivors=525.3),
    (2027, 42): dict(family_role="none", age=18, monthly_survivors=0),
    (2024, 51): dict(monthly_retirement=1200, monthly_disability=0, worker_type="two_worker_amounts", full_benefit=N, claim_factor=N, di_conversion_year=2016, claim_state="paid", di_entitled=False),
    (2025, 62): dict(marital_status="widowed", spouse_person_id=N, late_spouse_person_id=61, partner_died_year=2025, partner_full_benefit=1020, partner_claim_factor=1, partner_first_paid_year=2015, partner_claim_state="paid", monthly_dependents=0, monthly_survivors=1020, survivor_outcome="started"),
    (2027, 62): dict(partner_full_benefit=1103.13, monthly_survivors=1103.13, late_spouse_person_id=61, partner_died_year=2025),
    (2025, 72): dict(partner_worker_type="disabled_worker", partner_full_benefit=1224),
    (2026, 72): dict(partner_worker_type="retired_worker", partner_full_benefit=1260.72, partner_claim_state="paid"),
    (2026, 71): dict(monthly_retirement=1260.72, monthly_disability=0),
    # she's 62 in 2025; 24 + ... born 1963: 67 for the survivor, 60 of 84 months early
    (2025, 91): dict(monthly_disability=0, monthly_retirement=0, claim_state="not_yet", worker_type="none", full_benefit=N, di_recovery_year=2025, monthly_survivors=1326 * (1 - 0.285 * 60 / 84), survivor_outcome="started", partner_full_benefit=1326),
    (2025, 101): dict(marital_status="widowed", late_spouse_person_id=N, partner_died_year=2025, survivor_outcome="no_link", monthly_dependents=0, monthly_survivors=306, partner_full_benefit=N, family_role="adult"),
    (2027, 101): dict(monthly_survivors=330.939),
}
GONE = {2025: {61, 81, 83, 84, 92}, 2026: {61, 81, 82, 83, 84, 92}}
DROPPED = 2  # 33 and 34 each lose one
if __name__ == "__main__":  # my own program against the typed answers
    import law
    now, dropped, _ = law.first(PEOPLE, LEVEL)
    tables = {2024: now}
    for y in (2025, 2026, 2027):
        now, _ = law.year(now, y, DEAD[y], RATES[y - 1], RECOVERS, UNLINKED)
        tables[y] = now
    bad = 0
    for (y, i), cells in WANT.items():
        for c, w in cells.items():
            g = tables[y][i][c]
            same = (g is None) == (w is None) and (w is None or g == w or (not isinstance(w, str) and abs(g - w) < 1e-6))
            if not same:
                bad += 1; print("differs", y, i, c, "got", g, "typed", w)
    print("dropped", dropped, "bad", bad, "cells", sum(map(len, WANT.values())))
