"""Small made-up books, by hand or drawn near the limits of the rules."""

import random

from joined_run_invented.book import Lives, month
from joined_run_invented.families import _table, wage_index

LAST = 2036


def book(people, marriages, last=LAST, homes=()):
    """people: id -> dict(born, sex, par, died, award, plan, pay).

    pay is a list of (first year, last year, share of the wage index).
    marriages: (one, other, start, end or None, "" or divorce or death).
    """
    P, M, C = [], [], []
    for i, x in people.items():
        par = tuple(x.get("par", ())) + (None, None)
        P.append(
            (
                i,
                x["born"],
                x.get("sex", "female"),
                1.0,
                *par[:2],
                x.get("died"),
                x.get("award"),
                x.get("plan"),
            )
        )
        end = last if x.get("died") is None else x["died"] // 12
        for y in range(max(1951, x["born"] // 12 + 22), end + 1):
            share = 0.0
            for a, b, s in x.get("pay", ()):
                if a <= y <= b:
                    share = s
            C.append((i, y, float(round(share * wage_index(y)))))
    for a, b, start, end, how in marriages:
        M += [(a, b, start, end, how), (b, a, start, end, how)]
    return Lives(
        people=_table("people", P),
        marriages=_table("marriages", M),
        careers=_table("careers", C),
        homes=_table("homes", list(homes)),
        known_through=month(last, 12),
    )


def near(r, centre, spread=2):
    return centre + r.randint(-spread, spread)


def drawn(seed):
    """A couple or three, near the ages, lengths and dates that matter."""
    r = random.Random(seed)
    first = month(r.choice([2025, 2025, 2026, 2028]), r.randint(1, 12))
    last = first + r.choice([5, 11, 23, 35])
    mid = r.randint(first, last)
    kind = r.choice(["dis", "dis", "dis", "step", "short", "short", "div", "div"])
    ids = r.sample(range(1, 200), 6)
    people, marriages = {}, []

    def pay(born, share, stop=None):
        a = born // 12 + r.choice([22, 22, 25, 30])
        b = stop if stop is not None else LAST
        if r.random() < 0.12:
            b = min(b, a + r.randint(0, 11))
        got = [(a, b, share)]
        if r.random() < 0.15:
            y = r.randint(a, max(a, b))
            got.append((y, y, 0.0))
        return got

    share = lambda: r.choice([0.05, 0.1, 0.2, 0.4, 0.7, 1.0, 1.3, 1.8])
    he, she, kid, ex, kid2, other = ids

    def plan(born, target=None):
        if target is not None:
            p = target - born
            if 744 <= p <= 840:
                return p
        return r.choice([None, 744, 756, 780, 792, 804, 816, 840])

    if kind == "dis":
        age = r.choice([600, 720, 744, 792, 804, 300, 420, 660])
        born = mid - near(r, age, 3)
        lo, hi = born + 264, min(born + 743, last)
        award = max(born + 217, min(near(r, r.choice([mid, mid - 12, mid - 60]), 6), born + 743))
        people[she] = dict(born=born, award=award, pay=pay(born, share(), award // 12 - 1))
        hborn = born + r.randint(-140, 60)
        hisage = r.choice([744, 780, 804, 840])
        x = people[he] = dict(born=hborn, sex="male", pay=pay(hborn, share()))
        x["plan"] = plan(hborn, near(r, mid, 6))
        fate = r.random()
        if fate < 0.5:
            x["died"] = near(r, r.choice([mid, mid - 24, first]), 3)
        if r.random() < 0.15 and hborn + 264 < mid:
            x["award"] = min(near(r, mid, 6), hborn + 743)
            if x.get("died") is not None and x["award"] >= x["died"]:
                x["award"] = max(hborn + 217, x["died"] - 7)
            if x["award"] < hborn + 216 or x["award"] > hborn + 743:
                x["award"] = None
        wed = max(born, hborn) + 252 + r.randint(0, 60)
        if fate > 0.35 and r.random() < 0.5:
            end = near(r, wed + 120, 1) if r.random() < 0.6 else wed + r.randint(20, 300)
            cap = [mid] + ([x["died"]] if x.get("died") else [])
            if end >= min(cap):
                end = min(cap) - 1
            marriages.append([he, she, wed, end, "divorce"])
        else:
            marriages.append([he, she, wed, None, ""])
        if r.random() < 0.5:
            kborn = r.choice([near(r, mid - 192, 3), mid - r.randint(0, 220), wed + 10])
            people[kid] = dict(born=kborn, par=(she, he))
    elif kind == "step":
        kborn = r.choice([near(r, mid - 216, 3), mid - r.randint(0, 200)])
        people[kid] = dict(born=kborn, par=(she,) if r.random() < 0.4 else (she, ex))
        born = kborn - r.randint(240, 420)
        people[she] = dict(born=born, pay=pay(born, share()), plan=plan(born))
        eborn = born - r.randint(0, 100)
        people[ex] = dict(born=eborn, sex="male", pay=pay(eborn, share()), plan=plan(eborn))
        hborn = mid - r.choice([744, 760, 804, 700, 650])
        x = people[he] = dict(born=hborn, sex="male", pay=pay(hborn, share()), plan=plan(hborn, near(r, mid, 3)))
        if r.random() < 0.3:
            x["award"] = min(hborn + 743, near(r, mid, 4))
        if r.random() < 0.35:
            x["died"] = max(near(r, mid, 6), (x.get("award") or 0) + 1)
        if r.random() < 0.2:
            people[she]["died"] = near(r, mid, 4)
        wed = max(born, hborn) + 230 + r.randint(0, 40)
        wed = r.choice([wed, max(wed, kborn + r.randint(-3, 60)), max(wed, near(r, mid, 14))])
        end, how = None, ""
        if r.random() < 0.5:
            end, how = max(wed + 1, r.choice([near(r, mid, 2), kborn + r.randint(-1, 2)])), "divorce"
        marriages.append([he, she, wed, end, how])
    elif kind == "short":
        hborn = mid - r.choice([744, 760, 804, 850, 700, 500])
        born = hborn + r.randint(-60, 120)
        x = people[he] = dict(born=hborn, sex="male", pay=pay(hborn, share()), plan=plan(hborn, near(r, mid, 12)))
        people[she] = dict(born=born, pay=pay(born, share()), plan=plan(born, near(r, mid, 3)))
        if r.random() < 0.55:
            x["died"] = near(r, mid, 6)
            wed = near(r, x["died"] - 9, 2)
        else:
            wed = near(r, mid - 12, 4)
        if r.random() < 0.15:
            x["award"] = min(hborn + 743, near(r, mid - 10, 9))
            if x.get("died") and x["award"] >= x["died"]:
                x["award"] = None
        marriages.append([he, she, wed, None, ""])
        if r.random() < 0.35:
            people[kid] = dict(
                born=r.choice([near(r, mid, 3), max(born, hborn) + r.randint(230, 400), wed + r.randint(0, 9)]),
                par=(he, she),
            )
        if r.random() < 0.3:
            old = max(born, hborn) + 240
            if old + 20 < wed:
                eborn = born - 20
                people[ex] = dict(born=eborn, sex="male", pay=pay(eborn, share()), plan=plan(eborn))
                marriages.append([ex, she, old, near(r, min(old + 120, wed - 1), 0), "divorce"])
    else:
        born = mid - r.choice([744, 744, 750, 804, 700, 830])
        hborn = mid - r.choice([744, 744, 750, 804, 735, 838])
        born, hborn = near(r, born, 1), near(r, hborn, 1)
        people[she] = dict(born=born, pay=pay(born, share()), plan=plan(born, near(r, mid, 3)))
        if r.random() < 0.25:
            people[she]["award"] = min(born + 743, near(r, mid, 30))
            people[she]["pay"] = pay(born, share(), people[she]["award"] // 12 - 1)
        x = people[he] = dict(born=hborn, sex="male", pay=pay(hborn, share()), plan=plan(hborn, near(r, mid, 6)))
        if r.random() < 0.15:
            x["award"] = min(hborn + 743, near(r, mid, 6))
        if r.random() < 0.2:
            x["died"] = max(near(r, mid, 9), (x.get("award") or 0) + 1)
        end = r.choice([near(r, mid - 24, 3), mid - r.randint(24, 200)])
        wed = max(max(born, hborn) + 217, near(r, end - 120, 1) if r.random() < 0.5 else end - 200)
        if wed < end:
            marriages.append([he, she, wed, end, "divorce"])
            if r.random() < 0.25 and end + 1 < last:
                oborn = born - 5
                people[other] = dict(born=oborn, sex="male", pay=pay(oborn, share()), plan=plan(oborn))
                marriages.append([other, she, r.randint(end + 1, max(end + 1, mid)), None, ""])
        else:
            marriages.append([he, she, end, None, ""])
    # Parents in either order, and young disabled workers with a small child.
    for x in people.values():
        if len(x.get("par", ())) == 2 and r.random() < 0.5:
            x["par"] = x["par"][::-1]
    if r.random() < 0.25:
        i, c = 201, 202
        award = near(r, r.choice([mid, first - 12]), 6)
        born = award - r.choice([264, 300, 340, 400, 436, 444])
        x = people[i] = dict(born=born, sex="male", award=award)
        gap = award // 12 - r.randint(1, 3)
        x["pay"] = [(born // 12 + 22, award // 12 - 1, share())]
        if r.random() < 0.7:
            x["pay"].append((gap, gap, 0.0))
        if r.random() < 0.5:
            x["died"] = award + r.randint(1, 18)
        people[c] = dict(born=12 * gap + r.randint(-38, 13), par=(i,))
    # A death ends whatever marriage is open then.
    for m in marriages:
        dies = [people[i]["died"] for i in m[:2] if people[i].get("died")]
        if dies and (m[3] is None or m[3] > min(dies)):
            m[3], m[4] = min(dies), "death"
    marriages = [m for m in marriages if m[3] is None or m[2] < m[3]]
    for i, x in people.items():
        if x["born"] >= month(LAST, 12):
            x["born"] = month(LAST, 11)
    return book(people, marriages), first, last, kind
