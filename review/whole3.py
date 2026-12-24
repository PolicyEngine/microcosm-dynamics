"""Tests 1 and 3 from the start script to the written file, on invented people,
with paid spouses outside the cohort, some with losses.

The project's own invented survey gets more families and these spouses: late
ones, divorced ones, first ones of people who married again, and young ones
whose birth year only their age in the wave gives. Then the printed numbers
are worked out again from the invented answers and from what each person is
paid under both policies.
"""

import json
import math
import os
import statistics
import sys
import tempfile
import time
import traceback
from collections import Counter
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(Path.cwd() / "scripts")]

import oracle3 as oracle  # noqa: E402
import projection_groups_dry_run as projection  # noqa: E402
import run_compared_groups_registered as cli  # noqa: E402
import run_projection_groups_registered as legacy  # noqa: E402

from populace_dynamics import cola_track_a, fra68_track  # noqa: E402
from populace_dynamics.cohorts import psid2010  # noqa: E402
from populace_dynamics.cola_track_a import invented  # noqa: E402
from populace_dynamics.group_breakdowns import (  # noqa: E402
    cola,
    common,
    compared_tables,
    fra68,
)
from populace_dynamics.group_breakdowns import compared_run as cr  # noqa: E402

TEST = os.environ.get("TEST", "cola")
SCALE, DRAWS = int(os.environ.get("SCALE", "8")), int(os.environ.get("DRAWS", "3"))
SEED = int(os.environ.get("SEED", "41"))
if "TINY" in os.environ:
    for k in invented.INVENTED_FAMILY_COUNTS:
        invented.INVENTED_FAMILY_COUNTS[k] = 1
for k in invented.INVENTED_FAMILY_COUNTS:
    invented.INVENTED_FAMILY_COUNTS[k] *= SCALE
START = time.time()


def say(*a):
    print(*a, flush=True)


def wage(year):
    return 5_900.0 * 1.045 ** (year - 1968)


original = invented.invented_psid2010_inputs


def enriched(*, seed=20260922, claiming_pmf=None, anchor_wave=2011):
    raw = original(seed=seed, claiming_pmf=claiming_pmf, anchor_wave=anchor_wave)
    rng = np.random.default_rng([seed, 2012])
    history = raw.marriage_history.to_dict("records")
    pay = raw.observed_earnings.to_dict("records")
    anchor = raw.anchor.set_index("person_id")
    deaths = raw.death_records.to_dict("records")
    inside = set(anchor.index)
    own_row = {r["person_id"]: r for r in history}
    more, new_pay, gone = [], [], set()
    counter = iter(range(500_000_000, 600_000_000))

    def earn(pid, birth, last, *, age=True, first=0):
        """Every surveyed year, with now and then no pay or a year missing."""
        if rng.random() < 0.06:
            return
        level = float(np.exp(rng.normal(0.0, 0.6)))
        rows = []
        for year in range(max(1968, birth + 22, first), last + 1):
            if year >= 1997 and year % 2:
                continue
            amount = 0.0 if rng.random() < 0.06 else level * wage(year)
            amount = float(np.round(amount * np.exp(rng.normal(0, 0.2))))
            rows.append([year, amount])
        if not rows:
            return
        if rng.random() < 0.06:
            del rows[int(rng.integers(len(rows)))]
        style = int(rng.integers(8))
        for i, row in enumerate(rows):
            late = row[0] in (1996, 1998, 2000, 2002)
            if style == 0 or (style == 1 and i % 4 == 0) or (style == 2 and late):
                row[1] = -float(rng.integers(1, 90_000))
        for year, amount in rows:
            new_pay.append(dict(person_id=pid, period=year, earnings=amount,
                                age=year - birth if age else 999,
                                earnings_acc=0, role="spouse", weight=1.0))

    def partner(row, birth, start, end, how):
        """Somebody outside the cohort, married to this person."""
        pid = next(counter)
        sex = "male" if row["sex"] == "female" else "female"
        never = how == "divorce" and rng.random() < 0.05
        more.append({**row, "person_id": pid, "sex": sex, "birth_year": birth,
                     "marriage_order": pd.NA if never else 1,
                     "spouse_person_id": pd.NA if never else row["person_id"],
                     "start_year": pd.NA if never else start,
                     "end_year": pd.NA if never else end,
                     "how_ended": "never_married" if never else how,
                     "last_known_status": "never_married" if never else "divorced",
                     "n_marriages": 0 if never else 1, "is_marriage": not never})
        deaths.append(dict(person_id=pid, sex=sex, death_status="not_deceased",
                           death_year=pd.NA, death_year_lo=pd.NA, death_year_hi=pd.NA))
        return pid

    for pid, row in own_row.items():
        birth = row["birth_year"]
        if pid not in inside:  # A late spouse, whom the survey saw working.
            earn(pid, birth, int(row["end_year"]))
        elif row["how_ended"] == "divorce" and rng.random() < 0.85:
            theirs = birth - int(rng.integers(0, 7))
            ex = partner(row, theirs, row["start_year"], row["end_year"], "divorce")
            row["spouse_person_id"] = ex
            earn(ex, theirs, 2010)
    for pid, row in own_row.items():
        if pid not in inside or row["how_ended"] != "intact" or pid in gone:
            continue
        other, birth = row["spouse_person_id"], row["birth_year"]
        if other in gone:
            continue
        theirs = own_row[other]
        if row["sex"] == "male" and birth >= 1962 and rng.random() < 0.7:
            # The wife becomes younger than the cohort. Only her age in the
            # wave says so, which is taken in the wave's year.
            young = int(rng.integers(1981, 1986))
            start = int(rng.integers(young + 22, 2010))
            for r in (row, theirs):
                r["start_year"] = start
            theirs["birth_year"] = pd.NA
            anchor.loc[other, "age"] = anchor_wave - 1 - young
            gone.add(other)
            earn(other, young, 2010, age=False)
        elif rng.random() < 0.35:
            # A first marriage, before the present one.
            end = row["start_year"] - 1
            start = birth + 21
            if start >= end:
                continue
            first = birth - int(rng.integers(0, 5))
            ex = partner({**row, "end_year": end}, first, start, end, "divorce")
            earn(ex, first, 2010)
            more.append({**row, "marriage_order": 1, "spouse_person_id": ex,
                         "start_year": start, "end_year": end,
                         "how_ended": "divorce", "n_marriages": 2})
            row.update(marriage_order=2, n_marriages=2)
    pay = [r for r in pay if r["person_id"] not in gone] + new_pay
    out = replace(
        raw,
        anchor=anchor.reset_index()[list(raw.anchor)].astype(raw.anchor.dtypes),
        death_records=pd.DataFrame(deaths).astype(raw.death_records.dtypes),
        marriage_history=pd.DataFrame(history + more).astype(raw.marriage_history.dtypes),
        observed_earnings=pd.DataFrame(pay).astype({**raw.observed_earnings.dtypes, "earnings": "float64"}),
    )
    digest = psid2010.input_frames_sha256(out)
    return replace(out, provenance={**raw.provenance, "input_frames_sha256": digest})


invented.invented_psid2010_inputs = enriched


def plain(raw):
    """The invented answers as the slow calculation wants them."""
    num = lambda v: None if pd.isna(v) else int(v)
    pay, history = {}, {}
    for r in raw.observed_earnings.itertuples(index=False):
        amount = None if pd.isna(r.earnings) else float(r.earnings)
        pay.setdefault(int(r.person_id), []).append((int(r.period), amount, num(r.age)))
    for r in raw.marriage_history.itertuples(index=False):
        history.setdefault(int(r.person_id), []).append(dict(
            birth=num(r.birth_year), marriage=bool(r.is_marriage), order=num(r.marriage_order),
            start=num(r.start_year), how=str(r.how_ended), end=num(r.end_year),
            separation=num(r.separation_year), spouse=num(r.spouse_person_id)))
    a = raw.anchor
    a = a[(a.weight > 0) & a.sequence.between(1, 20)]
    ages = {int(p): num(x) for p, x in zip(a.person_id, a.age, strict=True)}
    weights = {int(p): float(w) for p, w in zip(a.person_id, a.weight, strict=True)}
    sex = {int(p): str(s) for p, s in zip(raw.death_records.person_id, raw.death_records.sex, strict=True)}
    return pay, history, ages, weights, sex


def by_hand(raw, index):
    pay, history, ages, weights, sex = plain(raw)
    born = {p: oracle.birth_year(p, pay, history, ages) for p in {*pay, *history, *ages}}
    pool = [p for p in ages if born[p] and born[p] <= 1980 and sex.get(p) in ("male", "female")]
    records = {p: oracle.survey_record(rows, born[p], 2010) for p, rows in pay.items()}
    answers = {p: oracle.person_result(p, born[p], records, history, index) for p in pool}
    return pay, history, born, weights, answers


def paid(frame, components):
    """Each person's benefit in each draw, now and under the reform."""
    rows = []
    for r in frame.itertuples(index=False):
        sums = []
        for side in ("base", "reform"):
            total = math.fsum(r.benefit_components[c][side] for c in components if c in r.benefit_components)
            sums.append(total if getattr(r, f"beneficiary_{side}") else 0.0)
        rows.append((int(r.draw), int(r.person_id), r.family_unit_id, float(r.weight), *sums))
    return rows


def figures(rows, member, draws):
    """The two changes in percent, their spread, and the smallest count."""
    results, counts, families = [], [], []
    for d in draws:
        mine = [r for r in rows if r[0] == d and member(r[1])]
        base = [r for r in mine if r[4] > 0]
        after = [r for r in mine if r[5] > 0]
        both = [r for r in base if r[5] > 0]
        for part in (base, after, both):
            counts.append(len(part))
            families.append(len({r[2] for r in part}))
        if not (base and after and both):
            return None, 0, 0
        mean = lambda part, i: math.fsum(r[3] * r[i] for r in part) / math.fsum(r[3] for r in part)
        ratio = math.fsum(r[3] * r[5] / r[4] for r in both) / math.fsum(r[3] for r in both)
        results.append((100 * (mean(after, 5) / mean(base, 4) - 1), 100 * (ratio - 1)))
    out = []
    for values in zip(*results, strict=True):
        spread = statistics.stdev(values) if len(values) > 1 else None
        out.append((round(statistics.fmean(values), 1), None if spread is None else round(spread, 2)))
    return out, min(counts), min(families)


def left_out(rows, member, draws):
    shares, few = [], False
    for d in draws:
        everybody = [r for r in rows if r[0] == d and (r[4] > 0 or r[5] > 0)]
        out = [r for r in everybody if member(r[1])]
        few |= 0 < len(out) < 100
        shares.append(math.fsum(r[3] for r in out) / math.fsum(r[3] for r in everybody))
    return cr.FEW if few else round(100 * statistics.fmean(shares))


def main():
    inputs, raws = projection.build_invented_inputs(SEED)
    raw = raws[2011]
    draws = tuple(range(DRAWS))
    if TEST == "cola":
        config, original_run, module, name = (
            projection.TrackAConfig(draw_indices=draws), projection.run_track_a, cola, "reproduce_cola")
        cola_track_a.TrackAConfig = lambda: config
    else:
        config, original_run, module, name = (
            projection.FRA68Config(draw_indices=draws), projection.run_fra68, fra68, "reproduce_fra68")
        fra68_track.FRA68Config = lambda: config
    parent = original_run(inputs, config=config)
    say(f"finished test on {len(inputs.cohort.careers)} people, {DRAWS} draws: {time.time() - START:.0f} s")

    # Stand in for the registered files, the specification and the loaders.
    legacy._check_specification = lambda *a: None
    common.assert_sha256 = lambda *a: None
    legacy._parent = lambda test: (parent, {}, None)
    legacy.build_registered_inputs = lambda *a, **kw: (inputs, {"invented": True}, raws, {})
    cli._binding = lambda *a: None
    folder = Path(tempfile.mkdtemp())
    place = folder / f"{TEST}_compared_groups_posthoc_v1.json"
    common.preflight = lambda **kw: SimpleNamespace(
        registration_pointer=None, registered_commit=None, output_path=place)
    replayed = getattr(module, name)
    kept = {}

    def repeat(data, config, **kw):
        try:
            return replayed(data, config=config)
        except Exception:
            kept["error"] = traceback.format_exc()
            raise

    setattr(module, name, repeat)
    compared = common.verify_reproduction

    def verify(*a):
        try:
            return compared(*a)
        except Exception:
            kept["error"] = traceback.format_exc()
            raise

    common.verify_reproduction = verify
    for part in ("people", "tabulate"):
        def keep(*a, _part=part, _call=getattr(cr, part), **kw):
            try:
                kept[_part] = _call(*a, **kw)
            except Exception:
                kept["error"] = traceback.format_exc()
                raise
            kept[_part + " given"] = a
            return kept[_part]
        setattr(cr, part, keep)
    say("the start script's steps:")
    code = cli.main(["--test", TEST, "--registered-commit", "0" * 40,
                     "--registration-pointer", "invented", "--output", str(place)])
    say(f"exit {code}, files written {sorted(p.name for p in folder.iterdir())}, {time.time() - START:.0f} s")
    if code:
        say(kept.get("error", "stopped elsewhere")[-1800:])
        for path, value in walk(parent, "parent"):
            if isinstance(value, float) and not math.isfinite(value):
                say("not finite in the finished test's own result:", path, value)
        if "tabulate" in kept:
            document = cr.public_document(kept["tabulate"], cr.suppress(kept["tabulate"]), compared_tables.load_register())
            cr.check_public(document, kept["tabulate"], compared_tables.load_register())
        return
    text = place.read_text()
    document = json.loads(text)
    pop, results = kept["people"], kept["tabulate"]
    replay = kept["people given"][0]
    check(document, pop, results, replay, raw, inputs, config, parent)
    variants(kept, raw, document, config)


def check(document, pop, results, replay, raw, inputs, config, parent):
    pay, history, born, weights, answers = by_hand(raw, inputs.params.nawi)
    pool = set(answers)
    told = Counter()
    for p in pool:
        out = {r["spouse"] for r in history.get(p, ())} - {None} - pool
        told["with a paid spouse outside the cohort"] += any(any(v is not None for _, v, _ in pay.get(s, ())) for s in out)
        told["whose such spouse has a loss"] += any(any(v is not None and v < 0 for _, v, _ in pay.get(s, ())) for s in out)
        told["whose spouse's birth year only the wave gives"] += any(
            oracle.birth_year(s, pay, history) is None and born[s] is not None for s in out)
        told["with a shared average"] += answers[p]["main"]["shared"] is not None
        told["with a shared average and such a paid spouse"] += answers[p]["main"]["shared"] is not None and any(pay.get(s) for s in out)
    for row in pop.pool.itertuples(index=False):
        assert born[int(row.person_id)] == row.birth_year and weights[int(row.person_id)] == row.weight
    say(f"## {TEST}: cohort {len(pool)}, the same people as the program's {pool == set(pop.pool.person_id)};", dict(told))

    # Averages and cases, person by person.
    main_values = cr._averaged(pop, cr.MAIN, None)
    for option in oracle.OPTIONS:
        label = cr.MAIN if option == "main" else option
        values = cr._averaged(pop, label, main_values if label == cr.ALL else None).set_index("person_id")
        off = 0
        for p, a in answers.items():
            want, row = a[option], values.loc[p]
            cases = set(want["cases"]) | ({8} if want["case8"]["page"] else set())
            off += not (same(want["own"], row.own) and same(want["shared"], row.shared)
                        and cases == {n for n, x in enumerate(cr.CASES, 1) if row[x]})
        say(f"averages and cases, {option}: people {len(answers)}, differ {off}")

    rows = paid(pop.frame, pop.config.components)
    draws = config.draw_indices
    decade = {p: born[p] // 10 for p in pool}
    shown = off = hidden = 0
    tables = document["tables"]
    for block in tables[cr.FIG3]["groups"]:
        option = block["option"]
        source = option if option in (cr.ALL, cr.OWN_ONLY) else "main"
        values = {p: a[source]["shared"] for p, a in answers.items()}
        cells = dict.fromkeys(values, 0) if option == cr.POOLED else decade
        rank = oracle.fifths(values, weights, cells)
        lines, sizes = [], []
        for i, row in enumerate(block["rows"], 1):
            want, n, families = figures(rows, lambda p: rank.get(p) == i, draws)
            sizes.append((n, families))
            if "results" not in row:
                hidden += 1
                lines.append(f"{row['key']} hidden, smallest count {n}")
                continue
            got = [(r["percent"], r["draw_sd"]) for r in row["results"].values()]
            shown += 1
            bad = got != want or row["people"] != round(n / 50) * 50
            off += bad
            lines.append(f"{row['key']} {got[0][0]} {got[1][0]} ({row['people']})" + (f" MINE {want} {n}" if bad else ""))
        say(f"Figure 3, {option}:", "; ".join(lines))
        mine = {name: left_out(rows, lambda p, k=k: k in cases_of(answers[p], source) and excludes(k, option), draws)
                for k, name in enumerate(cr.CASES, 1)}
        mine["all left out"] = left_out(rows, lambda p: p not in rank, draws)
        printed = block["left_out_percent"]
        wrong = {k: (printed[k], v) for k, v in mine.items() if printed[k] != v and printed[k] != cr.WITHHELD}
        off += bool(wrong)
        say("   left out:", list(printed.values()) if len(str(printed)) < 900 else "", "differ", wrong or 0)
    say("   not printed:", {k: list(v) for k, v in tables[cr.FIG3]["not_printed"].items()})
    ages = {"age_50_61": (50, 61), "age_62_64": (62, 64), "age_65_69": (65, 69), "age_70_79": (70, 79), "age_80_plus": (80, 200)}
    block = tables[cr.FIG2]["groups"][0]
    say("Figure 2:", "; ".join(
        f"{r['key']} " + (f"{[x['percent'] for x in r['results'].values()]} ({r['people']})" if "results" in r else "hidden")
        for r in block["rows"]))
    for row in block["rows"]:
        low, high = ages[row["key"]]
        want, n, _ = figures(rows, lambda p: low <= 2030 - born[p] <= high, draws)
        if "results" in row:
            got = [(r["percent"], r["draw_sd"]) for r in row["results"].values()]
            shown += 1
            off += got != want or row["people"] != round(n / 50) * 50
        else:
            hidden += 1
    say(f"printed rows {shown}, hidden {hidden}, blocks or rows that differ from my sums {off}")
    # Every option's fifths, also those that the file drops.
    for b in results.blocks:
        if b.table != cr.FIG3:
            continue
        source = b.option if b.option in (cr.ALL, cr.OWN_ONLY) else "main"
        values = {p: a[source]["shared"] for p, a in answers.items()}
        rank = oracle.fifths(values, weights, dict.fromkeys(values, 0) if b.option == cr.POOLED else decade)
        people = pop.frame.person_id.to_numpy()
        differ = sum(int(np.sum(cell.mask != np.array([rank.get(int(p)) == i for p in people])))
                     for i, cell in enumerate(b.cells, 1))
        unrounded = 0
        for i, cell in enumerate(b.cells, 1):
            want, n, _ = figures(rows, lambda p: rank.get(p) == i, draws)
            if want is None:
                continue
            got = [(round(e.value, 1), None if e.spread is None else round(e.spread, 2)) for e in cell.estimates]
            unrounded += got != want or cell.n != n
        say(f"in memory, {b.option}: places in a fifth that differ {differ}, rows that differ {unrounded}")
    assert replay.result["rows"] == parent["rows"]


def walk(value, path):
    if isinstance(value, dict):
        for k, v in value.items():
            yield from walk(v, f"{path}.{k}")
    elif isinstance(value, (list, tuple)):
        for i, v in enumerate(value):
            yield from walk(v, f"{path}[{i}]")
    else:
        yield path, value


def same(a, b):
    if a is None or pd.isna(b):
        return a is None and bool(pd.isna(b))
    return abs(a - b) <= 1e-10 * max(1.0, abs(a))


def cases_of(answer, source):
    a = answer[source]
    return set(a["cases"]) | ({8} if a["case8"]["page"] else set())


def excludes(k, option):
    return option != cr.OWN_ONLY or k in (1, 2, 4, 7, 8)


def variants(kept, raw, document, config):
    """The same run with other pay for the spouses outside the cohort."""
    replay, inputs = kept["people given"][:2]
    register = compared_tables.load_register()
    pay = raw.observed_earnings
    outside = ~pay.person_id.isin(inputs.cohort.careers)
    loss = pay.earnings < 0
    say(f"rows of pay outside the cohort {int(outside.sum())}, losses among them {int((loss & outside).sum())}, "
        f"losses in the cohort {int((loss & ~outside).sum())}")
    others = {
        "zeros for the losses": pay.assign(earnings=pay.earnings.mask(loss, 0.0)),
        "the losses as unknown years": pay[~loss],
        "no pay outside the cohort": pay[~outside],
    }
    if "VARIANTS" in os.environ:
        others = {k: v for k, v in others.items() if k == os.environ["VARIANTS"]}
    for name, frame in others.items():
        other = replace(raw, observed_earnings=frame, provenance={})
        pop = cr.people(replay, inputs, config=config, raw_inputs={2011: other})
        results = cr.tabulate(pop, cr.SETTINGS[TEST], register)
        made = cr.public_document(results, cr.suppress(results), register, registration=document["registration"])
        cr.check_public(made, results, register, registration=document["registration"])
        made = json.loads(json.dumps(made))
        old, new = document["tables"][cr.FIG3]["groups"][0], made["tables"][cr.FIG3]["groups"][0]
        moved = sum(a != b for a, b in zip(old["rows"], new["rows"], strict=True))
        say(f"{name}: the file is the same {made == document}, Figure 2 the same "
            f"{made['tables'][cr.FIG2] == document['tables'][cr.FIG2]}, main fifths that moved {moved}, "
            f"left out in all {old['left_out_percent']['all left out']} -> {new['left_out_percent']['all left out']}")


if __name__ == "__main__":
    main()
    say(f"{time.time() - START:.0f} s in all")
