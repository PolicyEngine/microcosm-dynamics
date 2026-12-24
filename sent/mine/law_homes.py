"""Families whose 2024 amounts follow the law, through the run, each year
against household_benefits for November, or against the statute where that
function refuses. Two sets: couples, and families with children."""

from collections import Counter, defaultdict
from fractions import Fraction as F

import numpy as np
from harness import LAW, YEARS, project
from homes import person
from own_rules import start, survivor_full_age, worker_full_age

from populace_dynamics.track_b.gross_benefits import (
    Beneficiary, FamilyConfigurationUnsupported, FamilyKind, HouseholdRecord,
    InsuredAtDeath, OwnBenefit, OwnBenefitKind, RecordState, Role, YearMonth,
    household_benefits,
)

RISES = {2024: "2.5", 2025: "2.8", 2026: "3.6"}
DIME = F(1, 10)


def dime(x):
    return F(int(x * 10), 10)


def pia_in(full, year):
    for y in range(2024, year):
        full = dime(dime(full) * (1 + F(RISES[y]) / 100))
    return dime(full)


def worker_cut(months):
    return min(months, 36) * F(5, 900) + max(0, months - 36) * F(5, 1200)


def spouse_cut(months):
    return min(months, 36) * F(25, 3600) + max(0, months - 36) * F(5, 1200)


def credit_rate(born):
    """402(w)(6), per month."""
    percent = min(8, 3 + F((born - 1923) // 2, 2)) if born >= 1925 else 3
    return F(percent) / 1200


def claim(rng, p, full, at=None):
    """An old-age benefit first paid at a drawn age in months."""
    age_now = min(840, 12 * p["age"] + 5)
    fra = worker_full_age(p["born"])
    c = at or int(rng.choice([744, int(rng.integers(744, age_now + 1)), min(fra, age_now), age_now]))
    p["cut"], p["late"], p["credit"] = max(0, fra - c), None, max(0, c - fra)
    factor = 1 - worker_cut(p["cut"]) if p["cut"] else 1 + p["credit"] * credit_rate(p["born"])
    p.update(full=F(full), factor=factor, ret=full * factor, type="retired_worker", state="paid", claimed=c)


def disability(p, full):
    p.update(full=F(full), factor=F(1), dis=F(full), type="disabled_worker", state="paid", di=True, disabled=True)
    p["cut"] = p["credit"] = 0


def own_benefit(p, year, converted):
    pia = pia_in(p["full"], year)
    if p["type"] == "disabled_worker" and not converted:
        return OwnBenefit(kind=OwnBenefitKind.DISABILITY, pia=pia, birth_year=p["born"])
    return OwnBenefit(kind=OwnBenefitKind.OLD_AGE, pia=pia, reduction_months=p["cut"],
                      delayed_credit_months=p["credit"], birth_year=p["born"])


def living(p, year, converted, most=F(7, 4)):
    pia, own = pia_in(p["full"], year), own_benefit(p, year, converted)
    kind = FamilyKind.DISABILITY if own.kind is OwnBenefitKind.DISABILITY else FamilyKind.RETIREMENT
    return RecordState(kind=kind, pia=pia, family_maximum=dime(pia * most), worker=own if kind is FamilyKind.RETIREMENT else None, worker_birth_year=p["born"])


def dead(p, year, most=F(7, 4)):
    pia = pia_in(p["full"], year)
    limit = dime(pia * p["factor"]) if p["cut"] else None
    return RecordState(kind=FamilyKind.SURVIVOR, pia=pia, family_maximum=dime(pia * most), rib_lim_benefit=limit,
                       insured_at_death=InsuredAtDeath.FULLY, widow_drc_savings_clause=False, worker_birth_year=p["born"])


def ask(year, **records):
    return household_benefits(records, payment_month=YearMonth(year, 11), params=LAW)


def couple(rng, home):
    """A paid worker, and a husband or wife with the rest of half, if any."""
    disabled = rng.random() < 0.4
    h_age = int(rng.integers(55, 67)) if disabled else int(rng.integers(62, 96))
    w_age = int(np.clip(h_age + rng.integers(-9, 10), 54, 95))
    sexes = ("male", "female") if rng.random() < 0.7 else ("female", "male")
    h, w = (person(2 * home + i, home, 2024 - a, s, "married") for i, (a, s) in enumerate(zip((h_age, w_age), sexes)))
    h["spouse"], w["spouse"] = w["id"], h["id"]
    full = F(int(rng.integers(9000, 38000)), 10)
    if disabled and h["born"] >= 1958:
        disability(h, full)
    elif h_age >= 62:
        claim(rng, h, full)
    else:
        disability(h, full)
    small = dime(full * F(int(rng.integers(5, 130)), 100))
    luck = rng.random()
    if luck < 0.45 and w_age >= 62:
        claim(rng, w, small)
    elif luck < 0.75 and w["born"] >= 1958:
        disability(w, small)
    if w_age >= 62:  # the spouse's benefit starts with the own one, or as early as it can
        c = w.get("claimed") or int(rng.integers(744, min(840, 12 * w_age + 5) + 1))
        w["wife_cut"] = max(0, worker_full_age(w["born"]) - c)
        over = max(F(0), full / 2 - (w["full"] or 0)) * (1 - spouse_cut(w["wife_cut"]))
        # Credits of the own benefit are taken off as well.
        credits = max(F(0), w["ret"] - (w["full"] or 0)) if w["ret"] else F(0)
        w["dep"] = max(F(0), over - credits)
        w["role"] = "adult" if w["dep"] else "none"
    return start([h, w])


def widow_by_law(h, w, year, age):
    """402(e), (q)(3)(C) or (E), (e)(2)(D), (k)(3)(A), without dimes."""
    up = pia_in(h["full"], year)
    whole = up * max(F(1), h["factor"])
    fra = survivor_full_age(w["born"])
    cut = F(285, 1000) * max(0, fra - 12 * age) / (fra - 720)
    own = pia_in(w["full"], year) if w["full"] else F(0)
    amount = whole - cut * max(F(0), whole - own)
    if h["factor"] < 1:
        amount = min(amount, max(up * h["factor"], up * F(825, 1000)))
    return max(F(0), amount - own)


def couples(n, seed, steps=None, verbose=True):
    rng = np.random.default_rng(seed)
    homes = [couple(rng, k) for k in range(1, n + 1)]
    gone = {y: set() for y in YEARS}
    for h, w in homes:
        y = int(rng.choice([*YEARS, 0, 0]))
        if y:
            gone[y].add(h["id"] if rng.random() < 0.85 else w["id"])
    done = project(homes, gone, set(), set(), RISES, lambda *_: 0.0, **(steps or {}))
    rows = {y: done.tables[y].set_index("person_id").to_dict("index") for y in YEARS}
    asked, worst, off, by_hand = Counter(), defaultdict(float), defaultdict(list), []
    for h, w in homes:
        began = None
        for year in YEARS:
            table = rows[year]
            alive = {p["id"] for p in (h, w) if p["id"] in table}
            conv = {p["id"]: 12 * year + 11 >= 12 * p["born"] + 6 + worker_full_age(p["born"]) for p in (h, w)}

            def check(what, row, kinds, want):
                have = sum(row[f"monthly_{k}"] for k in kinds)
                asked[what] += 1
                worst[what] = max(worst[what], abs(have - float(want)))
                if abs(have - float(want)) > 0.5:
                    off[what].append((h["id"], year, round(have, 2), round(float(want), 2)))

            if alive == {h["id"], w["id"]}:
                paid_as_wife = w["dep"] > 0
                b = ()
                if paid_as_wife:
                    own = own_benefit(w, year, conv[w["id"]]) if w["full"] else None
                    b = (Beneficiary(beneficiary_id="w", role=Role.SPOUSE, reduction_months=w["wife_cut"], own_benefit=own,
                                     own_benefit_first=True if own else None, birth_year=w["born"]),)
                got = ask(year, h=HouseholdRecord("h", living(h, year, conv[h["id"]]), b)).records["h"]
                kind = h["type"].split("_")[0]
                check(f"worker, {kind}{', converted' if kind == 'disabled' and conv[h['id']] else ''}", table[h["id"]], ("retirement", "disability"), got.worker_benefit)
                if paid_as_wife:
                    x = got.by_id()["w"]
                    label = "spouse" + ("" if not w["full"] else ", own disability" if w["type"] == "disabled_worker" else ", own retirement")
                    check(label, table[w["id"]], ("dependents",), x.auxiliary_payable)
                    if x.own_benefit is not None:
                        check("the spouse's own", table[w["id"]], ("retirement", "disability"), x.own_benefit)
                else:
                    check("no spouse's amount", table[w["id"]], ("dependents", "survivors"), 0)
            elif alive == {w["id"]}:
                age = year - w["born"]
                row = table[w["id"]]
                if age < 60:
                    check("widow(er) under 60", row, ("survivors", "dependents"), 0)
                    continue
                fra = survivor_full_age(w["born"])
                disabled = w["type"] == "disabled_worker"

                def payable(at):
                    basis = pia_in(h["full"], year) * h["factor"] if h["credit"] else None
                    early = max(0, fra - 12 * at)
                    b = Beneficiary(beneficiary_id="w", role=Role.WIDOW, reduction_months=early, reduction_period_months=fra - 720,
                                    birth_year=w["born"], original_benefit_basis=dime(basis) if basis else None,
                                    own_benefit=own_benefit(w, year, conv[w["id"]]) if w["full"] else None)
                    return ask(year, h=HouseholdRecord("h", dead(h, year), (b,))).records["h"].by_id()["w"].auxiliary_payable

                if disabled:
                    if not conv[w["id"]]:
                        try:
                            payable(began or age)
                            asked["household_benefits answered for a disabled widow(er)"] += 1
                        except FamilyConfigurationUnsupported:
                            asked["household_benefits refused: widow(er) with an own disability benefit"] += 1
                    want = widow_by_law(h, w, year, began or age)
                    began = began or (age if want >= 1 else None)
                    if conv[w["id"]] and row["monthly_disability"] == 0:
                        asked["converted widow(er)s with an own benefit, not compared"] += 1
                        continue
                    by_hand.append((h["id"], year, age, row["monthly_survivors"], float(want), row["survivor_outcome"], row["monthly_disability"]))
                    check("widow(er), own disability, by 402(q)(3)(C)", row, ("survivors",), want)
                else:
                    want = payable(began or age)
                    if began is None and want > 0:
                        began = age
                    label = "widow(er)" + (", own retirement" if w["full"] else "")
                    label += ", he claimed " + ("early" if h["cut"] else "late" if h["credit"] else "at full age or was disabled")
                    check(label, row, ("survivors",), want)
            elif alive == {h["id"]}:
                check("worker whose partner died", table[h["id"]], ("retirement", "disability"), ask(year, h=HouseholdRecord("h", living(h, year, conv[h["id"]]), ())).records["h"].worker_benefit)
    if verbose:
        print(f"{n} couples; comparisons, largest difference, and how many are over 50 cents")
        for what in sorted(asked):
            print(f"  {asked[what]:5d}  {worst.get(what, 0):8.2f}  {len(off.get(what, [])):4d}  {what}")
            if off.get(what):
                print("         e.g.", off[what][:3])
        short = [(law - run, run, law, out) for _, _, _, run, law, out, _ in by_hand if law - run > 0.5]
        if short:
            gaps = sorted(x[0] for x in short)
            print(f"  own disability benefit: {len(by_hand)} rows, {len(short)} too low; median {gaps[len(gaps) // 2]:.2f}, mean {sum(gaps) / len(gaps):.2f}, largest {gaps[-1]:.2f} a month; "
                  f"{sum(1 for x in short if x[1] == 0)} of them get nothing; too high {sum(1 for r in by_hand if r[3] - r[4] > 0.5)}")
    return {k: v for k, v in off.items()}, asked


if __name__ == "__main__":
    import sys, time
    couples(int(sys.argv[1]), int(sys.argv[2]))
    print(round(time.process_time(), 1), "s")
