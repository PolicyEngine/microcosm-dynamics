"""Run the hand cases against mutated copies of the module, held in memory alone."""
import io, contextlib, os, sys, types
from pathlib import Path
import pandas, pytest  # noqa: loaded once, before the forks
import populace_dynamics.open_population as package
import populace_dynamics.open_population.harness  # noqa
import populace_dynamics.joined.lives_book, populace_dynamics.cola_track_a.outside_spouses  # noqa
import populace_dynamics.open_population.relational, populace_dynamics.open_population.gates  # noqa
NAME = "populace_dynamics.open_population.living_marriages"
FILE = Path("src/populace_dynamics/open_population/living_marriages.py")
TEXT = FILE.read_text()
FAULTS = {
 "0 no fault": ("", ""),
 "P1 absent spouse counts as dead": ("    for row in np.flatnonzero(alone):", "    lost.died[alone], lost.year[alone] = True, year\n    for row in ():"),
 "P2 the gap's sign": ("birth_year_gap=self.outside.birth_year_gap,", "birth_year_gap={s: -g for s, g in self.outside.birth_year_gap.items()},"),
 "P3 age on 31 December Y": ("age = year - 1 - born", "age = year - born"),
 "P4 a draw for the spouse abroad": ("            & ~abroad\n", ""),
 "P5 newcomer widowed in the year of arrival": ("rows[row], lost.year[row] = True, when", "rows[row], lost.year[row] = True, year"),
 "P6 a link to an earlier death passes": ("(when is not None and came[row])", "when is not None"),
 "M1 newcomers among the residents": ('"widowed": lost.died & ~came,', '"widowed": lost.died,'),
 "M2 the draw's index is left out": ("year=year, draw=draw)", "year=year)"),
 "M3 a partner of 15 isn't asked": ("age < START_AGE", "age <= START_AGE"),
 "M4 the ledger's future counts": ("        if when > year:\n            continue\n", ""),
 "M5 a chance of 1 isn't certain": ("            < limit * 2.0**64\n", "            / 2**64 < limit\n"),
 "M6 the widow keeps her wedding year": ('for name in ("spouse_person_id", *ROSTER["couple"]):', 'for name in ("spouse_person_id",):'),
 "M7 two widows of one man": ("behind.duplicated(keep=False)", "False"),
 "M8 a partner of 121 lives": ("dies = old.copy()", "dies = np.zeros(len(old), dtype=bool)"),
 "M9 the caller's index is lost": ("        state.index = frame.index\n", ""),
 "N1 a spouse who leaves in a later year": ("        | _known(left > year)\n", ""),
 "N2 a dead man's second widow a year later": ("alone & _known(link.isin(people[\"late_spouse_person_id\"].dropna()))", "alone & False"),
 "N3 a spouse abroad with a row": ("*flows.left, *abroad.dropna()]", "*flows.left]"),
 "N4 the last event of a leaver": ("flows.left[person] = min(when, flows.left.get(person, when))", "flows.left[person] = year"),
 "N5 masked chances": ("np.ma.isMaskedArray(given)", "False"),
 "N6 left counts every year": ("return now, now & ~before", "return now, now"),
 "N7 ended marriages": ('rows = marriages[marriages["end_month"].isna()]', "rows = marriages"),
 "N8 the seed is ignored": ('word(self.seed, "partner', 'word(0, "partner'),
 "N9 a widow keeps the reason": ('    state.loc[rows, "no_link_reason"] = None\n', ""),
 "N10 the chances of the year before": ("self.outside.deaths(table, year)", "self.outside.deaths(table, year - 1)"),
 "N11 a widow without a late spouse": ('    state.loc[rows, "late_spouse_person_id"] = state["spouse_person_id"]\n', ""),
 "N12 weights are not summed": ('math.fsum(people.loc[these, "weight"])', 'float(people.loc[these, "weight"].iloc[0])'),
 "N13 a partner at the chance dies": ("< limit * 2.0**64", "<= limit * 2.0**64"),
 "N14 rows by the order of the frame": ('sorted(people.loc[dies, "person_id"].tolist())', 'people.loc[dies, "person_id"].tolist()'),
 "M10 a guessed wedding counts": ('rows[rows["known"]]', "rows"),
}
only = sys.argv[1:]
class Seen:
    def __init__(self): self.failed, self.passed = [], 0
    def pytest_runtest_logreport(self, report):
        if report.failed: self.failed.append(report.nodeid.split("::")[-1])
        elif report.when == "call": self.passed += 1
for name, (old, new) in FAULTS.items():
    if only and name.split()[0] not in only: continue
    assert not old or TEXT.count(old) == 1, (name, TEXT.count(old))
    sys.stdout.flush()
    if (child := os.fork()) == 0:
        module = types.ModuleType(NAME); module.__file__ = str(FILE); module.__package__ = package.__name__
        sys.modules[NAME] = module; package.living_marriages = module
        exec(compile(TEXT.replace(old, new) if old else TEXT, str(FILE), "exec"), module.__dict__)
        seen, out = Seen(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
            pytest.main(["-q", "-p", "no:cacheprovider", "-p", "no:xdist", "-p", "no:warnings", "--tb=no", "-k", "not drawn_histories", "tests/open_population/test_living_marriages.py"], plugins=[seen])
        short = sorted({n.split("[")[0] for n in seen.failed})
        print(f"{name}: {len(seen.failed)} failed, {seen.passed} passed: {', '.join(short)[:420]}")
        sys.stdout.flush(); os._exit(0)
    os.waitpid(child, 0)
