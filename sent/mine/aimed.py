"""Drawn books in which something began wrongly before the window, or nearly."""

import random

from books import LAST, book
from joined_run_invented.book import month


def aimed(seed):
    r = random.Random(seed)
    then = month(r.choice([2021, 2022, 2023, 2024, 2025, 2026]), r.randint(1, 12))
    kind = r.choice(["wed", "former", "former", "disabled", "disabled"])
    he, she, third, child = r.sample(range(1, 100), 4)
    pick = r.choice

    def pay(born, share, stop=LAST):
        return [(born // 12 + 22, stop, share)]

    def claimant(claim, age, share, sex="female"):
        """Claims in this month at this age, if the law allows it."""
        born = claim - max(744, min(840, age))
        return dict(born=born, sex=sex, plan=claim - born, pay=pay(born, share))

    small, large = pick([0.0, 0.05, 0.1, 0.2, 0.4, 0.8]), pick([0.8, 1.0, 1.3, 1.8])
    ages = [744, 744, 750, 765, 780, 792, 795, 796, 797, 798, 799, 800, 801, 802, 803, 804, 810]
    people, links = {}, []
    if kind == "wed":
        people[she] = claimant(then, pick(ages), small)
        people[he] = claimant(then - r.randint(-3, 30), pick(ages), large, "male")
        wed = then - pick([0, 1, 3, 6, 10, 11, 12, 13])
        links.append([he, she, wed, None, ""])
        fate = r.random()
        if fate < 0.25:
            people[he]["died"] = max(wed, then) + r.randint(3, 30)
        elif fate < 0.4:
            links[0][3:] = [max(wed, then) + r.randint(3, 30), "divorce"]
        if r.random() < 0.15:
            people[child] = dict(born=wed + pick([-200, -3, 2, 5]), par=(he, she))
        if r.random() < 0.3:
            ex = people[third] = claimant(then - r.randint(-3, 30), pick(ages), large, "male")
            links.append([third, she, max(ex["born"], people[she]["born"]) + 300, wed - r.randint(1, 100), "divorce"])
    elif kind == "former":
        people[she] = claimant(then, pick(ages), small)
        if r.random() < 0.25:
            x = people[she]
            x["award"], x["plan"] = min(then, x["born"] + 743), None
        people[he] = claimant(then + r.randint(-4, 40), pick([744, 760, 780, 804, 830]), large, "male")
        end = then - pick([20, 23, 24, 25, 60, 150])
        links.append([he, she, end - pick([119, 120, 121, 200]), end, "divorce"])
        if r.random() < 0.25:
            people[he]["died"] = then + r.randint(2, 40)
        if r.random() < 0.4:
            people[third] = claimant(then + r.randint(-4, 40), pick([744, 760, 780, 804]), large, "male")
            links.append([third, she, then + r.randint(-20, 20), None, ""])
            if links[1][2] < end:
                links[1][2] = end
            if r.random() < 0.3:
                links[1][3:] = [links[1][2] + r.randint(2, 40), "divorce"]
    else:
        age = pick([600, 700, 720, 744, 770, 790, 792, 797, 798, 799, 803, 804, 805])
        born = then - age
        award = min(born + 743, then - r.randint(0, 100))
        people[she] = dict(born=born, award=max(born + 300, award), pay=pay(born, small, award // 12 - 1))
        people[he] = claimant(then - pick([-2, 0, 1, 12, 60]), pick([744, 780, 804, 840]), large, "male")
        end = pick([None, None, then - 30, then + 3])
        links.append([he, she, (end or then) - pick([119, 120, 200]), end, "divorce" if end else ""])
        if r.random() < 0.55:
            people[he]["died"] = then + r.randint(-8, 14)
        if r.random() < 0.2:
            people[child] = dict(born=then - pick([190, 192, 60]), par=(she, he))
        if r.random() < 0.2:
            people[third] = claimant(then + r.randint(-10, 20), 760, large, "male")
            links.append([third, she, then + r.randint(1, 20), None, ""])
    kept, free = [], 0
    for m in sorted(links, key=lambda m: m[2]):
        dies = [people[i]["died"] for i in m[:2] if people[i].get("died")]
        if dies and (m[3] is None or m[3] >= min(dies)):
            m[3], m[4] = min(dies), "death"
        if m[2] >= free and (m[3] is None or m[2] < m[3]):
            kept.append(m)
            free = 10**6 if m[3] is None else m[3]
    r.shuffle(kept)
    first = max(month(2025, 1), then + pick([3, 7, 13, 19, 25, 37, 50]))
    return book(people, kept), first, kind
