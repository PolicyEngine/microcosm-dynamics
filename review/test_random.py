"""Random made-up people: a second reading of the rule, written apart from the program."""
import numpy as np
import pandas as pd
import pytest
import test_compared_run as t
from test_compared_run import register  # noqa: F401

cr = t.cr
many = pytest.mark.parametrize("seed", range(24))


def expect(entry, first, nobody, draws, family, flags=()):
    """The labels, people and masks of each printed row, and whether both tables print."""
    _, steps, own, joins = entry

    def enough(mask, both):
        for draw in draws:
            here = mask & draw
            n = here.sum()
            if n < 100 or len(set(family[here])) < 50:
                return False
            cases = []
            for flag in flags[: 2 if both else 1]:
                cases += [(here & flag).sum(), (here & ~flag).sum()]
            if both and flags:
                a, b = flags
                cases += [(here & a & ~b).sum(), (here & b & ~a).sum()]
            if any(0 < c < 10 for c in cases):
                return False
        return True

    for both in (True, False) if flags else (True,):
        apart = own is not None and enough(nobody, both)
        for step in steps:
            rows, start = [], 0
            for label, width in zip(step, t.widths(steps[0], step), strict=True):
                mask = np.logical_or.reduce(first[start : start + width])
                if own and not apart and steps[0].index(joins) in range(start, start + width):
                    label, mask = f"{label}, or {own}", mask | nobody
                rows.append((label, mask))
                start += width
            if apart:
                rows.append((t.capital(own), nobody))
            if all(enough(mask, both) for _, mask in rows):
                return both, [
                    (label, t.half_up(min((mask & d).sum() for d in draws)), mask)
                    for label, mask in rows
                ]
    return None


@many
def test_random_poverty(seed, register):  # noqa: F811
    rng = np.random.default_rng([11, seed])
    n = int(rng.integers(300, 1000))

    def pick(values, missing):
        odds = rng.dirichlet(np.full(len(values), rng.choice([1.0, 4.0])))
        odds = np.append(odds * (1 - missing), missing)
        found = np.array([*values, None], dtype=object)
        return found[rng.choice(len(odds), n, p=odds / odds.sum())]

    lacking = rng.choice([0, 0.02, 0.15, 0.3], 5)
    race = pick(t.RACES, lacking[0])
    marital = pick(t.MARITAL, lacking[1])
    marital[marital == None] = "unclassified"  # noqa: E711
    school = pick((8.0, 12.0, 15.0, 17.0), lacking[2]).astype(float)
    worked = pick((3.0, 11.0, 16.0, 20.0), lacking[3]).astype(float)
    pay = np.where(rng.random(n) < lacking[4], np.nan, rng.permutation(n) + 1.0)
    worked[np.isnan(pay)] = np.nan
    before = rng.random(n) < rng.choice([0.03, 0.1, 0.3])
    after = before | (rng.random(n) < rng.choice([0.02, 0.08, 0.2]))
    after &= rng.random(n) > rng.choice([0, 0, 0.02])
    family = rng.integers(rng.choice([150, n, 3 * n]), size=n)
    weight = rng.uniform(1, rng.choice([1.01, 20]), n)
    pop = t.cut_people(
        n, race=race, marital=marital, school=school, worked=worked, pay=pay,
        before=before, after=after, family=family, weight=weight,
        sex=np.where(rng.random(n) < 0.5, "male", "female"),
    )
    results = cr.tabulate(pop, cr.SETTINGS["uniform_cut"], register)
    document = t.finished(results, register)
    ranks = t.fifths(
        pd.DataFrame(dict(person_id=range(n), own=pay, weight=weight)), "own"
    ).to_numpy()
    scaled = 41 * worked // 21
    first = {
        "Sex": [pop.frame.sex.eq(s).to_numpy() for s in ("female", "male")],
        "Marital status": [marital == m for m in t.MARITAL],
        "Race and ethnicity": [race == r for r in t.RACES],
        "Years of schooling": [school < 12, (school >= 12) & (school < 16), school >= 16],
        "Years in the labor force": [scaled < 20, (scaled >= 20) & (scaled < 30), (scaled >= 30) & (scaled < 35), scaled >= 35],
        "Own earnings": [ranks == k for k in range(1, 6)],
    }
    printed = 0
    for entry in t.rule_table()[cr.T19]:
        name = entry[0]
        rows = [np.asarray(m, bool) for m in first[name]]
        nobody = ~np.logical_or.reduce(rows)
        want = expect(entry, rows, nobody, [np.ones(n, bool)], family, (before, after))
        for table, flag in ((cr.T19, before), (cr.T21, after)):
            if want is None or (table == cr.T21 and not want[0]):
                assert t.lines(document, table, name) == t.NOT_PRINTED
                continue
            shown = t.lines(document, table, name)
            assert [row[:2] for row in shown] == [(label, people) for label, people, _ in want[1]]
            for row, (_, _, mask) in zip(shown, want[1], strict=True):
                assert abs(row[2] - 100 * np.average(flag[mask], weights=weight[mask])) <= 0.05 + 1e-9
            printed += 1
    print(f"AGREE poverty {seed}: {n} people, {printed} of 12 breakdowns printed")


@many
def test_random_projection(seed, register):  # noqa: F811
    rng = np.random.default_rng([12, seed])
    sizes = rng.integers(20, 320, 5) if seed % 2 else rng.integers(95, 260, 5)
    people = t.in_fifths(sizes, without=int(rng.choice([0, 40, 100, 200])))
    n = len(people)
    people["age"] = rng.choice([50, 61, 62, 64, 65, 69, 70, 79, 80, 85], n, p=rng.dirichlet(np.full(10, 2.0)))
    people["family"] = rng.integers(rng.choice([120, n, 3 * n]), size=n)
    people["weight"] = np.where(people.fifth.isna(), rng.choice([1.0, 9.0]), 1.0)
    draws = int(rng.integers(1, 4))
    pays = 1000.0 * (rng.random((draws, n)) < rng.choice([0.9, 1.0]))
    base = pays * (rng.random((draws, n)) < rng.choice([0.97, 1.0]))
    reform = pays * (rng.random((draws, n)) < rng.choice([0.97, 1.0])) * rng.uniform(0.8, 1, n)
    test = ("cola", "fra68")[seed % 2]
    results, document = t.projection_file(test, register, people, base, reform)
    ages = people.age.to_numpy()
    fifth = people.fifth.to_numpy()
    first = {
        "Age in 2030": [(ages >= a) & (ages <= b) for a, b in ((50, 61), (62, 64), (65, 69), (70, 79), (80, 120))],
        "Shared earnings": [fifth == k for k in range(1, 6)],
    }
    domains = [m for d in range(draws) for m in (base[d] > 0, reform[d] > 0, (base[d] > 0) & (reform[d] > 0))]
    printed = 0
    for table in (cr.FIG2, cr.FIG3):
        (entry,) = t.rule_table()[table]
        rows = first[entry[0]]
        nobody = ~np.logical_or.reduce(rows)
        want = expect(entry, rows, nobody, domains, people.family.to_numpy())
        shown = t.lines(document, table, entry[0])
        if want is None:
            assert shown == t.NOT_PRINTED
            continue
        assert [row[:2] for row in shown] == [(label, k) for label, k, _ in want[1]]
        w = people.weight.to_numpy()
        for row, (_, _, mask) in zip(shown, want[1], strict=True):
            means, owns = [], []
            for d in range(draws):
                a, b = mask & (base[d] > 0), mask & (reform[d] > 0)
                means.append(np.average(reform[d][b], weights=w[b]) / np.average(base[d][a], weights=w[a]) - 1)
                c = a & b
                owns.append(np.average(reform[d][c] / base[d][c], weights=w[c]) - 1)
            assert abs(row[2] - 100 * np.mean(means)) <= 0.05 + 1e-9
            assert abs(row[3] - 100 * np.mean(owns)) <= 0.05 + 1e-9
        printed += 1
        if table == cr.FIG3:
            shares = [w[(~nobody) & (p > 0)].sum() / w[p > 0].sum() for p in base + reform]
            assert ("note" in t.entry(document, table, entry[0])) == (np.mean(shares) < 0.5)
    print(f"AGREE projection {seed}: {n} people, {draws} draws, {printed} of 2 breakdowns printed")
