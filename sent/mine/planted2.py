"""Twelve faults in a copy of the first program: five from before that the
right prints and people missed then, and seven new ones."""

import subprocess
import sys
import time
from collections import Counter
from pathlib import Path
from shutil import copyfile

import mine
import planted as old
import prints
import prints2
from populace_dynamics.engine.di_entitlement_rates import DIEntitlementSpec
from tools import C, E, attempt, first_tables, np, spread

RATIOS, GROUPS = old.RATIOS, old.GROUPS
FAULTS = [old.FAULTS[i] for i in (2, 3, 4, 6, 9)] + [
    ("the quotient's average there uses that band's sizes", RATIOS,
     "            there = math.fsum(sizes[band, shared] * "
     "printed[other, shared])\n",
     "            there = math.fsum(sizes[other, shared] * "
     "printed[other, shared])\n"),
    ("a band without a value still lends its sizes", RATIOS,
     "        tuple(lower[band] for band in kept),\n"
     "        tuple(upper[band] for band in kept),\n"
     "        values[kept],\n        sizes[kept],\n",
     "        tuple(lower[band] for band in kept),\n"
     "        tuple(upper[band] for band in kept),\n"
     "        values[kept],\n        _lent(sizes)[kept],\n"),
    ("a yearly rate r is the chance 1 - exp(-r)", RATIOS,
     "        chance /= 1 + chance / 2\n",
     "        chance = 1 - math.exp(-chance)\n"),
    ("the power moves from 2010 on, not from the study's last year", RATIOS,
     "power += change * (year - covered) / (LAST_YEAR - covered)",
     "power += change * (year - 2010) / (LAST_YEAR - 2010)"),
    ("earnings are set against the wage of the year of turning 62", GROUPS,
     "_INDEXING_AGE = 60", "_INDEXING_AGE = 62"),
    ("of two equally near printed years, the later lends sizes", RATIOS,
     "                abs(other.year - year),\n                other.year,\n",
     "                abs(other.year - year),\n                -other.year,\n"),
    ("a list of exactly 50 takes its neighbors in", GROUPS,
     "        if people >= MINIMUM_PEOPLE:", "        if people > "
     "MINIMUM_PEOPLE:"),
]
LENT = '''

def _lent(sizes: np.ndarray) -> np.ndarray:
    out = sizes.copy()
    for band, group in np.argwhere(np.isnan(sizes)):
        for other in _outward(band, len(sizes)):
            if not np.isnan(sizes[other, group]):
                out[band, group] = sizes[other, group]
                break
    return out
'''
FEW = (2010, 2012, 2014, 2018, 2022, 2060, 2100)
TESTS = [f"tests/mortality_ses/test_earnings_{x}.py"
         for x in ("ratios", "groups", "model")]


def plant(number):
    old.FAULTS, name = FAULTS, ""
    old.STAND_IN = ""
    made = old.plant(number)
    if number and "_lent(" in FAULTS[number - 1][3]:
        path = old.HERE / RATIOS
        path.write_text(path.read_text() + LENT)
        made = [old.importlib.reload(m) for m in made]
    return made


def draws():
    out = []
    for kind, draw in (("first", prints.draw), ("second", prints2.draw)):
        n = seed = 0
        while n < 60:
            text, _ = draw(f"for faults {seed}")
            seed += 1
            target, _ = attempt(lambda: E.build_target(E.read_copy(text)))
            clean, _ = attempt(lambda: first_tables(text))
            if (target is None) == (clean is None):
                out.append((kind, text, target))
                n += 1
    return out


def main():
    import crowds
    import crowds2

    clock = time.time()
    Path("kept").mkdir(exist_ok=True)
    for name in (RATIOS, GROUPS, old.MODEL):
        copyfile(old.HERE / name, Path("kept") / name)
    rights = {n: (C.write_copy(c), E.build_target(c))
              for n, c in C.right_copies().items()}
    random_ones = draws()
    people, presence = C.invented_people()
    at = E.youngest_band_sizes(C.right_copy())
    since = people["first_disability_year"]
    facts = people.rename(columns={"insured_at_62": "insured"})
    facts["disability"] = (since <= people["birth_year"] + 62).astype(
        object).where(since.notna(), None)
    lots = []
    for seed in range(12):
        who, there, marks, wages = (
            crowds.crowd(f"f{seed}") if seed % 2 else crowds2.edgy(seed))
        text = crowds2.a_print(seed)
        lots.append((who, there, marks, wages, text,
                     mine.sort(who, there, text, wages)))
    which = [int(x) for x in sys.argv[1:]] or range(len(FAULTS) + 1)
    for number in which:
        R, G, M = plant(number)

        def tables(text):
            copy = R.parse_printed_copy(text, source="invented")
            return dict(R.engine_tables(copy).coefficients)

        seen = {}
        for source, (text, target) in rights.items():
            made, why = attempt(lambda: tables(text))
            if made is None:
                seen.setdefault(why[:60], []).append(source)
                continue
            for run in target:
                if source != "ratios" and run != "main":
                    continue
                engine = M.earnings_mortality(
                    made[run], weight_column="weight",
                    di_configuration=DIEntitlementSpec())
                for v in E.check_engine(engine, target[run], FEW):
                    if not v.passed:
                        seen.setdefault(v.rule[:40], []).append(
                            f"{source} {run} {v.size:.1e}")
        stop = C.prove_stop("it", tables)
        apart = Counter()
        for kind, text, target in random_ones:
            made, _ = attempt(lambda: tables(text))
            if made is None or target is None:
                apart[kind] += (made is None) != (target is None)
                continue
            apart[kind] += set(made) != set(target) or any(
                np.abs(np.exp(spread(made[r], target[r].groups)
                              - np.log(target[r].ratio)) - 1).max()
                > E.CHANCE_LIMIT for r in target)
        sizes = R.sorting_sizes(R.parse_printed_copy(
            rights["ratios"][0], source="invented"))
        given, _ = crowds.first_sorting(
            facts, presence, sizes, M.average_wages(), G)
        verdicts = E.check_sorting(given, people, presence, at)
        lost = refused = 0
        for who, there, marks, wages, text, right in lots:
            one, _, table = crowds.frames(who, there, marks)
            got, _ = attempt(lambda: crowds.first_sorting(
                one, table, R.sorting_sizes(R.parse_printed_copy(
                    text, source="invented")), wages, G)[0])
            if got is None:
                refused += 1
                continue
            lost += sum(g != right[y, i]
                        for i, y, g in got.itertuples(index=False))
        run = subprocess.run(
            [sys.executable, "-m", "pytest", *TESTS, "-q", "-p",
             "no:warnings", "-p", "no:cacheprovider", "--tb=no", "-o",
             "tmp_path_retention_policy=none"],
            capture_output=True, text=True, check=False).stdout.splitlines()
        failed = [x.split("::")[1].split(" ")[0] for x in run
                  if x.startswith("FAILED")]
        name = FAULTS[number - 1][0] if number else "NO FAULT"
        by_rule = {k: f"{len(v)}: {v[0]}" for k, v in seen.items()}
        print(f"{number:2d} {name} [{time.time() - clock:.0f} s]\n"
              f"     right prints in the engine: {by_rule or 'pass'}\n"
              f"     refuses both prints with U,1: {stop.passed}\n"
              f"     random prints apart, of 60 each: {dict(apart)}\n"
              f"     the check's people: {verdicts[0].failures} person-years,"
              f" other crowds: {lost}, refused {refused} of {len(lots)}\n"
              f"     its own tests: {len(failed)} fail {failed[:3]}"
              f" | {run[-1] if run else 'no output'}", flush=True)
    plant(0)


if __name__ == "__main__":
    main()
