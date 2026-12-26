"""plant786.py STATE: plant one fault at a time in a copy of the module in memory, and see which test fails. W stays as it is."""
import time
W0 = time.time()
import functools
print = functools.partial(print, flush=True)
import importlib, json, re, sys, types
from pathlib import Path
import pytest
import populace_dynamics.joined as package
from populace_dynamics.joined import lives_book as clean

NAME = "populace_dynamics.joined.lives_book"
FILE = Path(clean.__file__); SOURCE = FILE.read_text()
P = [
 ("word: people unsorted", "parts += sorted(_person(person) for person in people)", "parts += [_person(person) for person in people]", "the_word_and"),
 ("word: draw left out", 'f"{seed}.{draw}" if draw else seed', "seed", "table_of_months|the_word_and"),
 ("drawn_month: last month never", "number % (last - first + 1)", "number % max(last - first, 1)", "stays_among|table_of_months"),
 ("_period: five years less a month", "award <= last.end + _TERMINATION + _NO_WAIT", "award < last.end + _TERMINATION + _NO_WAIT", "awards?_|one_man"),
 ("_period: four months of waiting", "return _Period(award - _WAITING, award", "return _Period(award - _WAITING + 1, award", "first_award_in_january"),
 ("_first_open: second wedding in the month of the first", "None if last.start is None else last.start + 1", "last.start", "no_two_marriages"),
 ("_first_open: award two months after a recovery", "months += [period.end + _TERMINATION for", "months += [period.end + _TERMINATION - 1 for", "award_without_a_month|waits_for"),
 ("_take: December never open", "if month is None and first > last:", "if month is None and first >= last:", "award_without_a_month"),
 ("_take: a refused event keeps a month", "        else:\n            month = None\n", "        else:\n", "a_divorce_from_a_spouse_without|award_without"),
 ("refuse: the last year, not the first", "self.refused.setdefault((rule, person), year)", "self.refused[rule, person] = year", "recovery_before|unknown_order|return"),
 ("refusals: rules without people left out", "return {rule: rules.count(rule) for rule in REFUSALS}", "return {rule: rules.count(rule) for rule in rules}", "table_of_the_refused"),
 ("digest: silent about the refused", "        if len(self.refused):\n", "        if False:\n", "table_of_the_refused"),
 ("Book: the caller's table kept", 'object.__setattr__(self, "refused", refused.copy())', 'object.__setattr__(self, "refused", refused)', "table_of_the_refused"),
 ("silent: from the year after", "year + 1) <= year", "year + 1) < year", "only_the_refused|divorce_from_a_spouse"),
 ("_Reader: the last of two years counts", "key=lambda row: -row[2]", "key=lambda row: row[2]", "only_the_refused"),
 ("book: refusals of later years, too", "            if since <= year\n        )\n        periods", "        )\n        periods", "linked_without|return_after|plan_that_changes"),
 ("book: the last departure counts", "months.setdefault((kind, person), month)", "months[kind, person] = month", "first_departure"),
 ("book: a return is an arrival", 'if kind != "arrival" or when == self._people[person][since]:', "if True:", "return_after|first_departure"),
 ("book: a lost baby stays in people", "if cells[since] <= year and person not in unborn", "if cells[since] <= year", "baby_that_arrives"),
 ("_check_births: lost already in the month of birth", 'if lives.done["arrival", person] < born:', 'if lives.done["arrival", person] <= born:', "baby|comes_and_leaves|newcomer"),
 ("_check_births: also the month of the birth goes", "month < unborn.get(rest[1], 0)", "month <= unborn.get(rest[1], 0)", "baby_that_dies"),
 ("_check_births: a given month before the birth passes", "given.get(person, born) < born", "given.get(person, born) < 0", "baby_that_dies"),
 ("gives_back: whoever is silent counts", 'not reader.silent("presence", person, year) for person in found', "True for person in found", "return_after"),
 ("_returns: back from the dead", 'exits[-1:] == ["departure"]', "bool(exits)", "return_after"),
 ("_check_returns: nobody asks who returns", 'wrong += cells != tuple(people[person][place] for place in places)', "wrong += 0", "return_that_cannot"),
 ("_note_plans: a first plan is a change", "if plans and plans[-1][1] != _NO_PLAN:", "if plans:", "plan_that_changes"),
 ("_check_couples: one unknown partner is enough", "if unknown and all(map(lives.has_partner, couple)):", "if unknown and any(map(lives.has_partner, couple)):", "nothing_explains"),
 ("_check_couples: an undated marriage without its link", "(one in links and two in links and links[one] != two) or any(", "any(", "last_wedding_after"),
 ("_check_couples: two spouses at once", "in_couples.count(person) > 1", "in_couples.count(person) > 2", "spouse_who_leaves"),
 ("_rule: a wedding after one without a month gets one", "        return next(rules, None)\n", "        return None\n", "wedding_after_one"),
 ("_rule: the rule of anybody's wedding", "if couple & {*event.people}", "if couple", "wedding_after_one"),
 ("_rule: the rule from the whole past", "return lives.undated_by[undated] if undated in lives.undated else None", "return lives.first_rule(person, _NO_ORDER, _NO_WEDDING_MONTH) if undated in lives.undated else None", "touches_only"),
 ("_abroad: also a spouse who is here", "return spouse if returned or spouse not in lives.here else None", "return spouse", "needs_no_name"),
 ("_abroad: who comes back is just here", "for one in (person, spouse)", "for one in ()", "needs_no_name"),
 ("_abroad: only the other one can come back", "for one in (person, spouse)", "for one in (spouse,)", "needs_no_name"),
 ("_abroad: any newcomer has left before", "lives.came(one) and (_BACK, one) in lives.refused", "lives.came(one)", "needs_no_name"),
 ("_take: nobody looks for the spouse who left", 'if event.kind == "divorce" and event.other is None:', "if False:", "needs_no_name"),
 ("copy: the rules of the weddings are shared", "self.undated_by.copy()", "self.undated_by", "wedding_after_one"),
 ("_check_couples: whoever left is forgotten", "    couples = [*lives.undated, *unwed]\n", "    couples = [c for c in (*lives.undated, *unwed) if c <= links.keys()]\n", "spouse_who_leaves"),
 ("_unclear: only the pair itself", "found.update(p for p in weddings if people & set(events[p].people))", "pass", "last_wedding_after|one_known_month"),
 ("_unclear: a month missing on one side is no matter", "None in (one.month, two.month) or one.month == two.month", "one.month == two.month", "one_known_month"),
 ("_marries_first: the later one first", "return one.month < two.month\n", "return one.month > two.month\n", "two_weddings_of_one"),
 ("_write: the later of two deaths counts", 'last[0].ended == "death" and last[0].end > month', 'last[0].ended == "death" and last[0].end < month', "both_spouses"),
 ("_check_disability: a refused award is compared", "if lives.first_rule(person, _HEALED, _NO_AWARD_MONTH):", "if lives.first_rule(person, _HEALED):", "award_without"),
 ("_check_new_marriages: a return is a newcomer", "if not lives.came(person) or returned or not last:", "if not lives.came(person) or not last:", "widower_returns"),
 ("_opening: a month of birth later", '(12 * roster["birth_year"] + roster["birth_month"] - 1)', '(12 * roster["birth_year"] + roster["birth_month"])', "younger_ones_birth"),
 ("_opening: healed people keep a period", "        if (_HEALED, person) not in refused\n", "", "recovery_before"),
 ("_projected_pay: pay outside the law is known", 'roster["earnings"].where(known)', 'roster["earnings"]', "outside_the_earnings_law"),
 ("lives: gone in the month itself", "row[name] is None or row[name] > end", "row[name] is None or row[name] >= end", "."),
 ("marriage: an end in this December doesn't count", "if since < one[0] <= end", "if since < one[0] < end", "one_man|widow|december|three_years|month_left|both_spouses"),
 ("marriage: widowed the year after", "deaths = [month // 12 for", "deaths = [(month + 1) // 12 for", "one_man|widow|december|three_years|month_left|both_spouses"),
 ("flow_events: every year's", "rows = [row for row in self._events if row[0] == year]", "rows = [row for row in self._events if row[0] <= year]", "return_after|three_years"),
 ("events_from_2024: any end of a disability", "& ~(recovered | converted)", "& False", "ends_for_a_reason"),
 ("events_from_2024: a conversion is refused", "& ~(recovered | converted)", "& ~recovered", "conversion_is_no"),
 ("_until: an end after the last month is told", "if end is None or end > last else", "if end is None else", "earlier_year"),
 ("left_by: whoever is here has left", "if person in couple and any(map(self.left, couple - {person})):", "if person in couple:", "month_left|nobody_knows|spouse_who_leaves|partner"),
]
P += [
 ("differences: a return is forgotten", 'or self.silent("presence", person, self.last // 12)', "or False", "another_plan"),
 ("differences: whoever left can have had any plan", "is_last = end == self.last or not (", "is_last = end == self.last and not (", "plan|gives_back|give_back"),
 ("differences: a changed plan before is an error", "is_last or not (changes or plan == [*_NO_PLAN])", "is_last or plan != [*_NO_PLAN]", "plan"),
]
P += [
 ("for the step: the name of a spouse who left stays", "and links.get(person) != other", "and False", "hears_of_nobody"),
 ("for the step: a wedding of this year is no matter", "and frozenset((person, other)) not in weddings", "", "hears_of_nobody"),
 ("for the step: every divorce loses its name", "and links.get(person) != other", "and True", "hears_of_nobody"),
]
P += [
 ("_waits: the divorce that names nobody can come second", "o.kind == \"divorce\" and o.other is None and o.person in people", "False", "two_divorces"),
 ("_check_new_marriages: compared with the marriage before", "last[0].start is not None and any(", "False and any(", "newcomer_whose"),
 ("_check_new_marriages: nobody with an undated wedding is compared", "last[0].start is not None and any(", "any(", "newcomer_whose"),
]
P += [
]
P += [
 ("for the step: the first one named, here or not", "key=lambda one: (one not in links, not lives.came(one)),", "key=lambda one: 0,", "hears_of_nobody"),
 ("for the step: who came back is unknown", "(one not in links, not lives.came(one))", "one not in links", "hears_of_nobody"),
 ("for the step: who came back goes first", "(one not in links, not lives.came(one))", "not lives.came(one)", "hears_of_nobody|needs_no_name"),
 ("_waits: a partner's death before the departure, no month known", "or frozenset((person, o.person)) in lives.undated", "", "nobody_knows|leaves_and_dies|spouse_who_leaves|month_left"),
 ("_waits: a partner's death before the departure", "o.person == spouse\n                or frozenset", "frozenset", "departure|partner|spouse|order"),
 ("_waits: a partner's death can come before the wedding", "later = not lives.has_partner(person) or spouse in lives.here", "later = not lives.has_partner(person)", "two_partners"),
 ("_waits: a partner's death without a partner can come first", "later = not lives.has_partner(person) or spouse in lives.here", "later = spouse in lives.here", "partner|order|nobody_knows|spouse"),
 ("_rule: a newcomer's partner is always unknown", 'kind == "partner_death" and lives.left_by(person)', 'kind == "partner_death" and not lives.has_partner(person) and lives.left_by(person)', "leaves_and_dies"),
]
state = Path(sys.argv[1])


class Kept(dict):
    """A state that is on the disk after every change."""

    def __setitem__(self, key, value):
        super().__setitem__(key, value); state.write_text(json.dumps(self, indent=0))


done = Kept(json.loads(state.read_text()) if state.exists() else {})
only = re.compile(sys.argv[2]) if len(sys.argv) > 2 else None


def cells(module, pattern):
    for name, function in list(vars(module).items()):
        if not name.startswith("test_") or function.__module__ != module.__name__ or not re.search(pattern, name):
            continue
        if "drawn_histories" in name or "projection_from_2024" in name:
            continue
        marks = [m for m in getattr(function, "pytestmark", []) if m.name == "parametrize"]
        if not marks:
            yield name, function, {}; continue
        names, values = marks[0].args[:2]
        names = [n.strip() for n in names.split(",")] if isinstance(names, str) else list(names)
        for i, cell in enumerate(values):
            yield f"{name}[{i}]", function, dict(zip(names, (cell,) if len(names) == 1 else cell, strict=True))


def load(source):
    module = types.ModuleType(NAME); module.__file__ = str(FILE); module.__package__ = "populace_dynamics.joined"
    sys.modules[NAME] = module; package.lives_book = module
    exec(compile(source, str(FILE), "exec"), module.__dict__)
    sys.modules.pop("tests.joined.test_lives_book", None)
    return importlib.import_module("tests.joined.test_lives_book")


def first_failure(source, pattern, skip=0):
    tests, ran = load(source), 0
    for ran, (name, function, named) in enumerate(cells(tests, pattern), 1):
        if ran <= skip:
            continue
        if time.time() - W0 > 700:
            return None, ran - 1
        patch = pytest.MonkeyPatch()
        if "monkeypatch" in function.__code__.co_varnames:
            named = named | {"monkeypatch": patch}
        try:
            function(**named)
        except pytest.skip.Exception:
            pass
        except BaseException as error:
            patch.undo()
            return f"{name} ({type(error).__name__}: {str(error).splitlines()[0][:90] if str(error) else ''})", ran
        patch.undo()
    return "", ran


for label, old, new, pattern in P:
    if only and not only.search(label):
        continue
    now = done.get(label, {})
    if now.get("caught") or now.get("lives"):
        continue
    if time.time() - W0 > 700:
        break
    if SOURCE.count(old) != 1:
        print("NO PLACE", SOURCE.count(old), label); done[label] = {"lives": "no place"}; continue
    failure, ran = first_failure(SOURCE.replace(old, new), pattern, now.get("ran", 0))
    if failure is None:
        done[label] = now | {"ran": ran}; break
    if not ran:
        print("NO TESTS", label); done[label] = {"lives": "no tests"}; continue
    if failure:
        print("caught  ", label, "->", failure); done[label] = now | {"caught": failure}
    else:
        print("LIVES   ", label, f"after {ran} tests of {pattern}"); done[label] = now | {"lives": pattern}
print(f"{sum('caught' in d for d in done.values())} caught, {sum('lives' in d for d in done.values())} live, of {len(P)}; {time.time()-W0:.1f} s")
