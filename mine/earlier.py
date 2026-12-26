"""Plant one fault in a copy and run its test: faults.py NUMBER."""
import os, shutil, subprocess, sys
from pathlib import Path

HERE = Path.cwd()
STORE = HERE / "src/populace_dynamics/joined/year_store.py"
TESTS = "tests/joined/test_year_store.py"
KNOWS = "test_what_the_resumed_run_knows_in_2033"
FIRST = "test_a_run_that_stops_gives_the_same_bytes"
FAULTS = {
    1: ("next number is the highest here plus one", KNOWS, [
        ('allocator.next_id = said["next_number"]', 'allocator.next_id = int(self._frame["person_id"].max()) + 1')]),
    2: ("places counted anew at a resume", KNOWS, [
        ("_give_places(self._places, places)", '_give_places(self._places, sorted(self._frame["person_id"].tolist()))')]),
    3: ("years counted from the restart", KNOWS, [
        ("            period_index=year - self._card.start_year,\n            year=year,\n            draw_index=self._card", '            period_index=year - getattr(self, "_from", self._card.start_year),\n            year=year,\n            draw_index=self._card'),
        ("        self._run.stock = self._frame[", "        self._from = year\n        self._run.stock = self._frame[")]),
    4: ("scheduled people get their place on arrival", "test_the_same_village_through_the_gate", [
        ("        for people in _people(_frames(self._run)).values():\n            everybody.update(people)\n", ""),
        ("        self._run.transitions.clear()\n", "        self._run.transitions.clear()\n        _give_places(self._places, _people(_frames(self._run)).get(year, []))\n")]),
    5: ("text comes back with nan for None", "test_a_text_column_comes_back_as_it_was", [
        ('"none": lambda: None', '"none": lambda: np.nan')]),
    6: ("the plan's word is drawn again after a resume", FIRST, [
        ("        self._broken = False\n        return self\n", "        self._broken = False\n        self._frame = self._frame.assign(plan=pd.Series([None] * len(self._frame), dtype=object))\n        return self\n")]),
    7: ("a .part folder counts as a year", "test_a_write_that_breaks_off", [
        ("        int(one.name)\n", "        int(one.name[:4])\n"),
        ('        if _YEAR.fullmatch(one.name) and (one / "year.json").is_file()\n', '        if _YEAR.fullmatch(one.name.removesuffix(".part"))\n')]),
    8: ("the ledger starts empty", "test_a_newcomer_whose_husband_died_before_the_stop", [
        ("ledger=EventLedger(events)", "ledger=EventLedger()")]),
    9: ("the opening people and weights stay those of the start", FIRST, [
        ("        self._run.stock = self._frame[list(self._run.stock)].copy()\n", "")]),
    10: ("nobody compares the digest of the year before", "test_a_year_from_another_run_is_refused", [
        ('if said["before"] != before:', "if False:")]),
    11: ("a call is written down after it was made", "test_calls_that_are_written_down", [
        ("    given = _tree([args, named], _taking(tables))\n    answer = getattr(kept._target, name)(*args, **named)\n", "    answer = getattr(kept._target, name)(*args, **named)\n    given = _tree([args, named], _taking(tables))\n")]),
    12: ("the schedule's record is forgotten", "test_whoever_leaves_in_the_year_of_arrival", [
        ('record = _value(json.loads(record["record"].iloc[0]))', "record = None")]),
    13: ("a trial writes into the run's own ledger", "test_trying_the_next_years_deaths", [
        ("ledger=EventLedger(list(old.ledger.events))", "ledger=old.ledger")]),
    14: ("newborns get their place before the year ends", "test_past_years_are_asked_in_order", [
        ('        if year == run["start_year"]:\n            _give_places(places, new)\n', "        _give_places(places, new)\n"),
        ('        if year != run["start_year"]:\n            _give_places(places, new)\n', "")]),
    15: ("a changed schedule is forgotten without a word", "test_a_stop_after_the_schedule_changed", [
        ("        self._owed = self._rescheduled\n", "")]),
    16: ("the loop's own generator goes on to the slot", "test_drawn_villages_through_the_gate", [
        ("                own = registry.generator(context.period_index, slot)\n", "                own = rest[-1]\n")]),
    17: ("the slots see only the counter", "test_the_metadata_of_a_run", [
        ("metadata=MappingProxyType(run.shared),", 'metadata=MappingProxyType({k: v for k, v in run.shared.items() if k != "nawi_by_year"}),')]),
    18: ("the lines of newcomers without a spouse pile up", "test_a_newcomer_whose_husband_died_before_the_stop", [
        ("        self._run.without_spouse.clear()\n", "")]),
    19: ("the transitions pile up", "test_a_runner_keeps_only_the_present_year", [
        ("        self._run.transitions.clear()\n", "")]),
    20: ("a past year's context learns of later newborns", "test_a_context_that_somebody_keeps", [
        ("MappingProxyType(dict(places))", "MappingProxyType(places)")]),
    21: ("a year's context learns of its newborns", "test_a_context_that_somebody_keeps", [
        ("MappingProxyType(dict(self._places))", "MappingProxyType(self._places)")]),
    22: ("another version of NumPy passes", "test_another_run_is_refused", [
        ('            "NumPy": np.__version__,\n', "")]),
    23: ("nobody compares the answers of repeated calls", "test_a_repeated_call_that_answers_differently", [
        ("        if not same:\n", "        if False:\n")]),
    24: ("a runner goes on after a year that broke off", "test_a_write_that_breaks_off", [
        ("        self._check_owed(year)\n        self._broken = True\n", "        self._check_owed(year)\n")]),
    25: ("a changed table is read all the same", "test_a_cell_that_somebody_changed", [
        ("if _digest(header, arrays) == digest:", "if True:")]),
    26: ("the store forgets that the tables of a log are tables", "test_logs_come_back_as_they_were", [
        ("return _tree(log[year], _taking(tables))", "return _tree(log[year], _by_digest)")]),
}


number = int(sys.argv[1])
said, test, edits = FAULTS[number]
top = Path("out") / f"fault{number}"
for name in ("src", "tests"):
    shutil.copytree(name, top / name)
file = top / STORE.relative_to(HERE)
bad = file.read_text()
for old, new in edits:
    assert bad.count(old) == 1, (number, bad.count(old), old)
    bad = bad.replace(old, new)
file.write_text(bad)
paths = os.pathsep.join(str((top / one).resolve()) for one in ("src", "."))
command = [sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=short", "-W", "ignore", TESTS, "-k", test]
done = subprocess.run(command, capture_output=True, text=True, cwd=top, env=os.environ | {"PYTHONPATH": paths})
lines = [l for l in done.stdout.splitlines() if l.startswith(("E  ", "FAILED")) or " passed" in l or " failed" in l]
print(f"{number}. {said}\n   " + "\n   ".join(l[:190] for l in [*lines[:1], *lines[-1:]]), flush=True)
shutil.rmtree(top)
