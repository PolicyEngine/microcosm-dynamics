"""Cases worked out by hand, a pair that just passes and just fails for each point."""
import copy
import json
import math

import mine as m
import numpy as np
import pandas as pd

cr = m.cr
REG = m.compared_tables.load_register()
CUT, COLA, FRA, MIN = (cr.SETTINGS[t] for t in ("uniform_cut", "cola", "fra68", "minimum_benefit"))
Refusal = m.common.GroupBreakdownRefusal
FAILED, DONE = [], []


def same(name, got, want):
    DONE.append(name)
    if got != want:
        FAILED.append(name)
        print("DIFFERS", name, "| file:", str(got)[:500], "| by hand:", str(want)[:500])


def stops(name, call, *args):
    try:
        call(*args)
    except Refusal as error:
        same(name, "stops", "stops")
        return str(error)
    except Exception as error:
        same(name, f"another error {type(error).__name__}: {error}"[:200], "stops")
        return None
    same(name, "goes on", "stops")


def crowd(n, **fields):
    """n people: large equal groups, 40 percent poor before, 60 after."""
    i = np.arange(n)
    p = pd.DataFrame(dict(
        sex=i % 2, marital=(i // 2) % 4, race=(i // 2) % 4, school=np.array([10, 13, 16.0])[(i // 2) % 3],
        seen=21, worked=np.array([5, 12, 16, 21])[(i // 2) % 4], level=1000 + i, birth=1940, weight=1.0,
        before=i % 5 < 2, after=i % 5 < 3, family=i, stratum=i % 3, cluster=i % 9, no_history=False))
    return p.assign(**fields)


def cut(p):
    return m.finish(cr.tabulate(m.cut_people(p), CUT, REG), REG)


def lines(document, table, name):
    (item,) = [g for g in document["tables"][table]["groups"] if g["group"] == name]
    if "rows" not in item:
        return item["not_printed"]
    return [(r["label"], r["people"], *(v["percent"] for v in r["results"].values())) for r in item["rows"]]


def both(document, name):
    return tuple(lines(document, t, name) for t in (m.T19, m.T21))


def blocks(*sizes):
    """Group 0, 1, 2 ... with so many people, and each one's place in it."""
    return np.repeat(np.arange(len(sizes)), sizes), np.concatenate([np.arange(k) for k in sizes])


def poor(sizes, before, after, stay=None):
    """So many of each group are poor before and after."""
    group, place = blocks(*sizes)
    return dict(before=place < np.array(before)[group], after=place < np.array(after)[group])


def by(field, sizes, before, after, **more):
    group, _ = blocks(*sizes)
    return crowd(sum(sizes), **{field: group}, **poor(sizes, before, after), **more)


def point_4():
    for women, want in ((100, [("Women", 100, 20.0), ("Men", 400, 25.0)]), (99, m.NO)):
        p = by("sex", (women, 401), (20, 100), (40, 200))
        if women == 99:
            p.loc[p.sex == 1, "before"] = np.arange(401) < 100
        got = lines(cut(p), m.T19, "Sex")
        if women == 100:
            want = [("Women", 100, 20.0), ("Men", 400, 24.9)]
        same(f"4: {women} women", got, want)
    for families, want in ((50, "printed"), (49, m.NO)):
        p = by("sex", (100, 400), (20, 100), (40, 200))
        p.loc[:99, "family"] = 1000 + np.arange(100) % families
        got = lines(cut(p), m.T21, "Sex")
        same(f"4: {families} families", got if got == m.NO else "printed", want)
    # An empty group: nobody is widowed. Divorced and never married have 150 each.
    p = by("marital", (200, 0, 150, 150), (50, 0, 30, 30), (90, 0, 60, 60))
    same("4: an empty row", both(cut(p), "Marital status")[0],
         [("Married", 200, 25.0), ("Not married, or not known", 300, 20.0)])


def point_5():
    for before, after, want in (
        (0, 0, (True, True)), (9, 30, (False, False)), (10, 20, (True, True)), (10, 19, (True, False)),
        (90, 100, (True, True)), (91, 100, (False, False)), (90, 91, (True, False)), (20, 0, (True, True)),
        (20, 11, (True, False)), (20, 10, (True, True)), (100, 100, (True, True)), (0, 10, (True, True))):
        got = both(cut(by("sex", (100, 400), (before, 100), (after, 200))), "Sex")
        same(f"5: {before} poor before, {after} after", tuple(g != m.NO for g in got), want)
    # 30 poor before and 30 after, but 9 leave and 9 join. Then 10 and 10.
    for moved, want in ((9, (True, False)), (10, (True, True))):
        p = by("sex", (100, 400), (30, 100), (30, 200))
        p.loc[:99, "after"] = (np.arange(100) >= moved) & (np.arange(100) < 30 + moved)
        same(f"5: {moved} each way", tuple(g != m.NO for g in both(cut(p), "Sex")), want)


def point_6():
    # 100 people without a known status from 50 families, then from 49, then only 9 poor, then 99 people.
    for lost, families, before, after, own in (
        (100, 50, 20, 40, True), (100, 49, 20, 40, False), (100, 50, 9, 40, False),
        (100, 50, 20, 29, False), (99, 99, 20, 40, False)):
        sizes = (150, 150, 150, 150, lost)
        p = by("marital", sizes, (30, 30, 30, 30, before), (60, 60, 60, 60, after))
        p.loc[600:, "family"] = 5000 + np.arange(lost) % families
        got = [r[:2] for r in lines(cut(p), m.T19, "Marital status")]
        first = [("Married", 150), ("Widowed", 150), ("Divorced", 150)]
        want = [*first, ("Never married", 150), ("Not known", 100)] if own else [*first, ("Never married, or not known", 250)]
        same(f"6: {lost} not known, {families} families, {before} and {after} poor", got, want)
    # Nobody lacks an answer, and the label says so all the same.
    d = cut(crowd(1200))
    same("6: labels with nobody", [[r["label"] for r in g["rows"]] for g in d["tables"][m.T19]["groups"]], [
        ["Women", "Men"], ["Married", "Widowed", "Divorced", "Never married, or not known"],
        ["White", "Black", "Hispanic", "Other, or no answer"], ["0–11", "12–15, or no answer", "16+"],
        ["Under 20", "20–29, or record too short", "30–34", "35+"],
        ["Lowest fifth", "Second fifth", "Middle fifth, or no fifth", "Fourth fifth", "Highest fifth"]])
    same("11: sources", [[r["source"] for r in g["rows"]] for g in d["tables"][m.T19]["groups"]], [
        [m.B] * 2, [m.B] * 3 + [m.P], [m.P] * 4, [m.P] * 3, [m.P] * 4, [m.P] * 5])
    # Joined into the merged row of steps 2 and 3, each breakdown.
    p = by("race", (200, 200, 50, 60, 90), (50, 50, 10, 10, 10), (90, 90, 20, 20, 20))
    same("6: race at step 2", both(cut(p), "Race and ethnicity")[1],
         [("White", 200, 45.0), ("Black", 200, 45.0), ("Hispanic or other, or no answer", 200, 30.0)])
    p = by("race", (200, 90, 50, 60, 0), (50, 20, 10, 10, 0), (90, 40, 20, 20, 0))
    same("6: race at step 3", both(cut(p), "Race and ethnicity")[1],
         [("White", 200, 45.0), ("Black, Hispanic or other, or no answer", 200, 40.0)])
    # Own row at step 3: 100 without an answer.
    p = by("race", (200, 90, 50, 60, 100), (50, 20, 10, 10, 30), (90, 40, 20, 20, 50))
    same("6: race at step 3, own row", both(cut(p), "Race and ethnicity")[1],
         [("White", 200, 45.0), ("Black, Hispanic or other", 200, 40.0), ("No answer", 100, 50.0)])


def school(sizes, before, after):
    group, _ = blocks(*sizes)
    values = np.array([11, 15, 16, np.nan])[group]
    return crowd(sum(sizes), school=values, **poor(sizes, before, after))


def point_7():
    name = "Years of schooling"
    for sizes, want in (
        ((100, 100, 100), [("0–11", 100), ("12–15, or no answer", 100), ("16+", 100)]),
        ((100, 99, 101), [("0–11", 100), ("12+, or no answer", 200)]),
        ((99, 101, 100), [("0–15, or no answer", 200), ("16+", 100)]),
        ((99, 201, 99), m.NO)):
        got = lines(cut(school(sizes, (20,) * 3, (40,) * 3)), m.T19, name)
        same(f"7: schooling {sizes}", got if got == m.NO else [r[:2] for r in got], want)
    # 100 without an answer get their own row, and then no step is enough. Joined, step 1 would be.
    got = lines(cut(school((150, 60, 150, 100), (20, 20, 20, 20), (40, 30, 40, 40))), m.T19, name)
    same("7: no going back to a joined row", [r[:2] for r in got],
         [("0–11", 150), ("12+", 200), ("No answer", 100)])
    got = lines(cut(school((60, 30, 150, 100), (20, 10, 20, 20), (30, 20, 40, 40))), m.T19, name)
    same("7: an own row stays although all steps fail", got, m.NO)


def point_8():
    name = "Years of schooling"
    # The cut makes 9 people poor in 0-11 and 9 in 16+. Steps 2 and 3 fail too. Table 19 alone: step 1.
    p = school((150, 150, 150), (20, 20, 20), (29, 40, 29))
    got = both(cut(p), name)
    same("8: second try at step 1", got, ([("0–11", 150, 13.3), ("12–15, or no answer", 150, 13.3), ("16+", 150, 13.3)], m.NO))
    # The second try decides afresh about the people without an answer: 9 become poor among those 100.
    # In 0-11 and in 16+ too 9 become poor, so that no step is enough for both tables.
    p = school((150, 150, 150, 100), (20, 20, 20, 20), (29, 40, 29, 29))
    got = both(cut(p), name)
    same("8: own row in the second try", got, (
        [("0–11", 150, 13.3), ("12–15", 150, 13.3), ("16+", 150, 13.3), ("No answer", 100, 20.0)], m.NO))
    # Table 19 fails too: 9 poor before in 0-11 and in 16+.
    p = school((150, 150, 150), (9, 20, 9), (29, 40, 29))
    same("8: neither table", both(cut(p), name), (m.NO, m.NO))
    # A step that is enough for both comes before any step for Table 19 alone.
    p = school((150, 150, 150), (20, 20, 20), (40, 29, 40))
    same("8: step 2 for both", both(cut(p), name), (
        [("0–11", 150, 13.3), ("12+, or no answer", 300, 13.3)], [("0–11", 150, 26.7), ("12+, or no answer", 300, 23.0)]))


def point_9():
    for n, want in ((124, 100), (125, 150), (149, 150), (174, 150), (175, 200), (225, 250)):
        got = lines(cut(by("sex", (n, 400), (20, 100), (40, 200))), m.T19, "Sex")
        same(f"9: {n} people", got[0][1], want)
    # 1 of 8 is 12.5 percent. 45 of 2,000 by weight is 2.25, exactly between.
    p = by("sex", (160, 400), (20, 100), (40, 200))
    same("9: 12.5 percent", lines(cut(p), m.T19, "Sex")[0][2], 12.5)
    # Two rounded steps would make 13.0 of 12.947: it is 12.9.
    source = m.source_6(500, 500, 0, {o: (100, 100, 200) for o in (2, 3, 4, 5)},
                        {(3, "men"): 12.947, (2, "men"): 0.04, (5, "men"): -0.04, (4, "men"): 99.96})
    d = m.finish(cr.minimum_results(source, MIN), REG)
    same("9: test 4", lines(d, m.T6, "Sex")[0], ("Men", 500, 12.9, 0.0, 0.0, 100.0))
    same("9: no minus zero", "-0.0" in json.dumps(d), False)
    same("9: spread", d["tables"][m.T6]["groups"][0]["rows"][1]["results"]["option_3"],
         dict(percent=22.0, design_se=3.10, half_sample_gap=1.31))


def point_10():
    # All women weigh nothing. A percent for them can't be worked out.
    p = by("sex", (150, 400), (20, 100), (40, 200))
    p.loc[:149, "weight"] = 0.0
    try:
        got = both(cut(p), "Sex")
    except Exception as error:
        got = f"{type(error).__name__}: {error}"
    same("10: a percent that can't be worked out", got, (m.NO, m.NO))


def ages(sizes, **more):
    group, place = blocks(*sizes)
    n = len(group)
    return pd.DataFrame(dict(
        age=np.array([55, 63, 67, 75, 85])[group], year=2005, pay=1000.0 + np.arange(n), weight=1.0,
        family=np.arange(n), spouse=-1)).assign(**more)


def projection(p, base, reform, settings=COLA):
    return m.finish(cr.tabulate(m.projected(p, base, reform, dead=0), settings, REG), REG)


def tests_1_and_3():
    p = ages((150, 150, 150, 150, 150))
    n = len(p)
    # One draw: no standard deviation. Losses 1, 2, 3, 4 and 5 percent by age.
    loss = np.repeat([1, 2, 3, 4, 5], 150) / 100
    base = np.full(n, 1000.0)
    d = projection(p, base, base * (1 - loss))
    same("2: ages", lines(d, m.F2, "Age in 2030"), [
        ("50–61", 150, -1.0, -1.0), ("62–64", 150, -2.0, -2.0), ("65–69", 150, -3.0, -3.0),
        ("70–79", 150, -4.0, -4.0), ("80+", 150, -5.0, -5.0)])
    first = d["tables"][m.F2]["groups"][0]["rows"][0]
    same("10: one draw has no deviation", first["results"]["ratio_of_scenario_means"],
         dict(percent=-1.0, draw_sd="not available", half_sample_gap=0.0))
    same("11: ages from the blind test", first["source"], m.B)
    # The two results differ: half get 1,000 and lose 10 percent, half get 3,000 and lose nothing.
    big = np.arange(n) % 2 == 1
    base = np.where(big, 3000.0, 1000.0)
    d = projection(p, base, np.where(big, base, 900.0), FRA)
    same("2: average benefits, then each person", lines(d, m.F2, "Age in 2030")[0], ("50–61", 150, -2.5, -5.0))
    # Two draws: a loss of 1 and of 3 percent. Mean 2, deviation 1.41.
    base = np.full((2, n), 1000.0)
    d = projection(p, base, base * np.array([[0.99], [0.97]]))
    same("2: deviation of two draws", d["tables"][m.F2]["groups"][0]["rows"][2]["results"]["mean_of_individual_ratios"],
         dict(percent=-2.0, draw_sd=1.41, half_sample_gap=0.0))
    # 62-64 has 99 people in one draw: step 2, and 50-64 has 249.
    base[1, 150:201] = 0
    d = projection(p, base, base * 0.99)
    same("4: smallest draw", [r[:2] for r in lines(d, m.F2, "Age in 2030")],
         [("50–64", 250), ("65–69", 150), ("70–79", 150), ("80+", 150)])
    same("11: a merged age", [r["source"] for r in d["tables"][m.F2]["groups"][0]["rows"]], [m.P, m.B, m.B, m.B])
    # In 70-79, 120 get one before and 120 after the change, but only 100 or 99 both.
    for joint, want in ((100, "70–79"), (99, "65+")):
        base = np.full(n, 1000.0)
        reform = base * 0.99
        start = 450
        only = 120 - joint
        gone = 150 - joint - 2 * only
        base[start:start + only] = 0
        reform[start + only:start + 2 * only] = 0
        base[start + 2 * only:start + 2 * only + gone] = reform[start + 2 * only:start + 2 * only + gone] = 0
        got = lines(projection(p, base, reform, FRA), m.F2, "Age in 2030")
        rows = [r[0] for r in got]
        same(f"4: {joint} get it both ways", want in rows, True)
        if joint == 100:
            same("4: the smallest count is printed", dict((r[0], r[1]) for r in got)["70–79"], 100)
    # Families: 49 in 80+.
    q = p.copy()
    q.loc[600:, "family"] = 9000 + np.arange(150) % 49
    base = np.full(n, 1000.0)
    same("4: 49 families of 80+", [r[0] for r in lines(projection(q, base, base * 0.9), m.F2, "Age in 2030")], ["50–64", "65+"])
    # Shared fifths. Everybody born 1950-59 or so ranks in a decade; here all the same age.
    q = ages((0, 0, 0, 600, 0))
    q.loc[500:, "pay"] = np.nan
    base = np.full(600, 1000.0)
    d = projection(q, base, base * 0.9)
    same("1: fifths and no fifth", [r[:2] for r in lines(d, m.F3, "Shared earnings")], [
        ("Lowest fifth", 100), ("Second fifth", 100), ("Middle fifth", 100), ("Fourth fifth", 100), ("Highest fifth", 100), ("No fifth", 100)])
    same("8: no age step", lines(d, m.F2, "Age in 2030"), m.NO)
    # Under half by weight: 400 with a fifth weigh 1 each, 200 without weigh 1.99, 2 or 2.01.
    for weight, want in ((1.99, False), (2.0, False), (2.01, True)):
        q["pay"] = np.where(np.arange(600) < 400, 1000.0 + np.arange(600), np.nan)
        q["weight"] = np.where(np.arange(600) < 400, 1.0, weight)
        block = projection(q, base, base * 0.9)["tables"][m.F3]["groups"][0]
        same(f"11: under half, weight {weight}", (block.get("note"), "rows" in block), (m.HALF if want else None, True))
    # Somebody of 45 stops the program if they get a benefit, and only then.
    q = ages((150, 150, 150, 150, 150))
    q.loc[0, "age"] = 45
    base = np.full(n, 1000.0)
    message = stops("6: no age row", projection, q, base, base * 0.9)
    base[0] = 0
    same("6: no benefit, no stop", lines(projection(q, base, base * 0.9), m.F2, "Age in 2030")[0][:2], ("50–61", 150))
    return message


def test_4():
    def run(men, women, unknown, get):
        return m.finish(cr.minimum_results(m.source_6(men, women, unknown, get), MIN), REG)

    def get(*three, **one):
        return {o: one.get(f"o{o}", three) for o in (2, 3, 4, 5)}

    def labels(document):
        got = lines(document, m.T6, "Sex")
        return got if got == m.NO else [r[:2] for r in got]

    pair = [("Men", 200), ("Women", 300)]
    same("4: test 4", labels(run(200, 300, 0, get(20, 30, 50))), pair)
    same("4: 99 men", labels(run(99, 300, 0, get(20, 30, 50))), [("All", 400)])
    same("4: 100 men", labels(run(100, 300, 0, get(20, 30, 50))), [("Men", 100), ("Women", 300)])
    same("4: 99 in all", labels(run(50, 49, 0, get(20, 30, 50))), m.NO)
    same("6: one of unknown sex", labels(run(200, 300, 1, get(20, 30, 50))), [("All", 500)])
    same("6: 100 of unknown sex", labels(run(200, 300, 100, get(20, 30, 70))), [("All", 600)])
    for option in (2, 3, 4, 5):
        same(f"5: 9 women under option {option}", labels(run(200, 300, 0, get(20, 30, 50, **{f"o{option}": (20, 9, 29)}))), [("All", 500)])
        same(f"5: 9 women don't, option {option}", labels(run(200, 300, 0, get(20, 30, 50, **{f"o{option}": (20, 291, 311)}))), [("All", 500)])
    same("5: none and everybody", labels(run(200, 300, 0, get(0, 300, 300))), pair)
    same("8: 9 in all", labels(run(200, 300, 0, get(4, 5, 9))), m.NO)
    d = run(200, 300, 0, get(20, 30, 50))
    row = d["tables"][m.T6]["groups"][0]["rows"][0]
    same("2: options", list(row["results"]), ["option_3", "option_2", "option_5", "option_4"])
    same("2: each option's own percent", [v["percent"] for v in row["results"].values()], [21.0, 14.0, 35.0, 28.0])
    same("11: source", row["source"], m.B)
    source = m.source_6(200, 300, 0, get(20, 30, 50))
    source["rows"]["MS0"]["tabulation"]["n_column"]["all"]["unweighted"] = 499
    stops("6: more men and women than people", cr.minimum_results, source, MIN)


def point_11():
    # Own earnings: 300 with a record weigh 1, 299 or 301 percent of that without.
    for weight, want in ((1.0, None), (1.01, m.HALF)):
        p = crowd(600, seen=np.repeat([21, 0], 300), worked=np.repeat([10, 0], 300), weight=np.repeat([1.0, weight], 300))
        d = cut(p)
        for table in (m.T19, m.T21):
            item = d["tables"][table]["groups"][5]
            same(f"11: own fifths, {weight}, {table}", (item["group"], item.get("note"), len(item.get("rows", []))), ("Own earnings", want, 3))
    files = [cut(crowd(1200)), d, projection(ages((150,) * 5), np.full(750, 1.0), np.full(750, 0.9)),
             m.finish(cr.minimum_results(m.source_6(200, 300, 0, {o: (20, 30, 50) for o in (2, 3, 4, 5)}), MIN), REG)]
    parts = [f["left_out_of_this_file"] for f in files]
    same("11: left out, in the same words", all(x == parts[0] for x in parts), True)
    same("11: six parts", [x["part"] for x in parts[0]], [
        'Total in Tables 19 and 21, "All" beside men and women', "Sex by marital status", "Shared earnings in test 2",
        "The six alternatives", "Shares left out, by case and in all", "Hidden rows"])


def stops_of_the_finished_test():
    """Total and sex by marital status are still compared in every digit."""
    pop = m.cut_people(crowd(480))
    for name in ("all", "women", "never_married", "men_widowed"):
        for field in ("baseline_rate", "reform_rate", "weight_total", "se", "floor", "n_persons"):
            wrong = copy.deepcopy(pop)
            (cell,) = [c for c in wrong.tabulation["cells"] if c["cell"] == name]
            if field == "se":
                box, key = cell["design_se"]["reform_rate"], "se"
            elif field == "floor":
                box, key = cell["floor"]["baseline_rate"], "mean"
            else:
                box, key = cell, field
            box[key] = box[key] + 1 if field == "n_persons" else math.nextafter(box[key], 1e9)
            try:
                cr.tabulate(wrong, CUT, REG)
                got = "goes on"
            except Exception as error:
                got = "stops"
            same(f"finished test: {name}, {field}", got, "stops")
    q = ages((150,) * 5)
    base = np.full((2, 750), 1000.0)
    pop = m.projected(q, base, base * np.array([[0.9], [0.8]]), dead=0)
    for k in range(5):
        wrong = copy.deepcopy(pop)
        group = wrong.tabulation["groups"][k]
        group["mean_of_individual_ratios"]["mean"] = math.nextafter(group["mean_of_individual_ratios"]["mean"], 1e9)
        try:
            cr.tabulate(wrong, COLA, REG)
            got = "goes on"
        except Exception:
            got = "stops"
        same(f"finished test: age row {k}", got, "stops")


def recount():
    results = cr.tabulate(m.cut_people(crowd(600)), CUT, REG)
    document = cr.public_document(results, REG, registration=dict(pointer=m.POINTER, commit=m.COMMIT))
    cr.recount(document, results)

    def spoil(name, change):
        wrong, paper = copy.deepcopy((results, document))
        change(wrong, paper)
        stops(f"recount: {name}", cr.recount, paper, wrong)

    def swap(wrong, paper):
        # Somebody outside the main row takes the place of one person.
        frame = wrong.sample.frame
        wrong.sample.frame = pd.concat([frame, frame.iloc[[0]].assign(person_id=99999)], ignore_index=True)
        for name in ("domains", "counted"):
            setattr(wrong.sample, name, tuple(np.r_[x, name == "domains"] for x in getattr(wrong.sample, name)))
        for block in wrong.blocks:
            for cell in block.cells:
                cell.mask = np.r_[cell.mask, False]
        cell = wrong.blocks[7].cells[0]
        gone = np.flatnonzero(cell.mask)[0]
        cell.mask[gone], cell.mask[-1] = False, True

    spoil("one person exchanged in Table 21", swap)
    def two(wrong, paper):
        cells = wrong.blocks[2].cells
        cells[1].mask[np.flatnonzero(cells[0].mask)[0]] = True
    spoil("somebody in two rows", two)
    def none(wrong, paper):
        cell = wrong.blocks[11].cells[4]
        cell.mask[np.flatnonzero(cell.mask)[0]] = False
    spoil("somebody in no row", none)
    def number(wrong, paper):
        paper["tables"][m.T21]["groups"][0]["rows"][1]["people"] += 50
    spoil("another number of people", number)
    def families(wrong, paper):
        wrong.sample.frame["family_unit_id"] = np.arange(600) % 49
    spoil("49 families", families)
    def moved(wrong, paper):
        frame = wrong.sample.frame
        women = np.flatnonzero(frame.sex == "female")
        frame.loc[women, "poor_reform"] = frame.poor_baseline.to_numpy()[women]
        calm = [i for i in women if not frame.poor_baseline[i]][:9]
        frame.loc[calm, "poor_reform"] = True
    spoil("9 become poor", moved)
    finished_text(cr.file_text(document))


def finished_text(text):
    """Mistakes in the finished text of test 2, one at a time."""
    cr.check_public(text, REG)
    first = '"percent": 40.0'
    same("text: first percent", first in text, True)

    def spoil(name, wrong):
        same(f"text: {name} is a change", wrong != text, True)
        stops(f"text: {name}", cr.check_public, wrong, REG)

    def edit(name, change):
        paper = json.loads(text)
        change(paper["tables"], paper)
        spoil(name, cr.file_text(paper))

    for name, new in (("without its decimal", "40"), ("as an exponent", "4e1"), ("as words", '"40.0"'), ("true", "true"), ("with two", "40.00")):
        spoil(f"percent {name}", text.replace(first, f'"percent": {new}', 1))
    spoil("a dash as itself", text.replace("\\u2013", "\u2013", 1))
    spoil("another line at the end", text + "\n")
    spoil("a space", text.replace('": ', '":  ', 1))
    edit("another number of people in Table 21", lambda t, d: t[m.T21]["groups"][3]["rows"][0].update(people=250))
    edit("a hyphen in a label", lambda t, d: t[m.T19]["groups"][3]["rows"][0].update(label="0-11"))
    edit("the note in one table", lambda t, d: t[m.T19]["groups"][5].update(note=m.HALF))
    edit("under half with a number", lambda t, d: [t[x]["groups"][5].update(note="49 percent have a fifth.") for x in (m.T19, m.T21)])
    edit("a source", lambda t, d: [t[x]["groups"][0]["rows"][0].update(source=m.P) for x in (m.T19, m.T21)])
    edit("later years", lambda t, d: [t[x].update(timing=t[x]["timing"].replace("2007", "2013")) for x in (m.T19, m.T21)])
    edit("another issue", lambda t, d: d["registration"].update(pointer=m.POINTER.replace("/42", "/43")))
    edit("a commit in capitals", lambda t, d: d["registration"].update(commit="A" * 40))
    edit("a reason with a number", lambda t, d: d["left_out_of_this_file"][5].update(reason="7 rows."))
    edit("a choice more", lambda t, d: d["choices"].update(fifth_population="POOLED_REGISTERED_SAMPLE"))
    edit("a total", lambda t, d: t[m.T19]["groups"].insert(0, dict(group="Total", rows=t[m.T19]["groups"][0]["rows"][:1])))
    edit("a step without its last row", lambda t, d: [t[x]["groups"][1]["rows"].pop() for x in (m.T19, m.T21)])
    edit("rows of two steps", lambda t, d: [t[x]["groups"][1]["rows"].__setitem__(slice(2, 4), [dict(t[x]["groups"][1]["rows"][3], label="Not married, or not known")]) for x in (m.T19, m.T21)])
    # A file without any rows is fine, and so is one without a breakdown in Table 21.
    paper = json.loads(text)
    paper["tables"][m.T21]["groups"][2] = dict(group="Race and ethnicity", not_printed=m.NO)
    cr.check_public(cr.file_text(paper), REG)
    for x in (m.T19, m.T21):
        paper["tables"][x]["groups"] = [dict(group=g["group"], not_printed=m.NO) for g in paper["tables"][x]["groups"]]
    cr.check_public(cr.file_text(paper), REG)
    same("text: fewer rows are fine", True, True)


def all_of_it(names):
    for part in (point_4, point_5, point_6, point_7, point_8, point_9, point_10, tests_1_and_3, test_4, point_11,
                 stops_of_the_finished_test, recount):
        if names and part.__name__ not in names:
            continue
        before = len(DONE), len(FAILED)
        try:
            part()
        except Exception as error:
            import traceback
            FAILED.append(part.__name__)
            print("ERROR", part.__name__, "".join(traceback.format_exception(error))[-900:])
        print(part.__name__, len(DONE) - before[0], "cases,", len(FAILED) - before[1], "differ")
    print("hand cases", len(DONE), "differ", len(FAILED))


if __name__ == "__main__":
    import sys

    all_of_it(sys.argv[1:])
