"""Plants one fault at a time in a copy of the program and says which tests fail."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

TOP = Path.cwd()
P, C, B, R = "price.py", "cover.py", "book.py", "run.py"
CREDITS = "credits or january or records_by_kind"
COVER = "named or disabled or stepchild or spouse or claim_in_that_month or each_law or reason or small_child or own_one or run_stops"
FAMILY = "linked or keep_their_people or another_familys"
YEARLY = "yearly or refused_year or two_families"
FAULTS = [
    # name, file, tests to run, text, replacement
    ("control price", P, CREDITS + " or small_child", "    january = now - now % 12\n", "    # The first month of the year.\n    january = now - now % 12\n"),
    ("control cover", C, COVER, "    age = now - person.born\n", "    # In months.\n    age = now - person.born\n"),
    ("control book", B, FAMILY, "    families = {}\n", "    # Person to family.\n    families = {}\n"),
    ("control run", R, "run_stops or each_law or " + YEARLY, "    lives = invented_lives()\n", "    # Invented.\n    lives = invented_lives()\n"),
    ("credits: not all at 70", P, CREDITS, "worker.retire is None or now - worker.born >= AGE_70", "worker.retire is None"),
    ("credits: all at 71", P, CREDITS, "AGE_70 = 12 * 70", "AGE_70 = 12 * 71"),
    ("credits: all at once", P, CREDITS, "january = now - now % 12", "january = now"),
    ("credits: from the next month", P, CREDITS, "january = now - now % 12", "january = now - 1"),
    ("credits: can be below 0", P, CREDITS, "return max(0, worker.late - max(0, worker.retire - january))", "return worker.late - max(0, worker.retire - january)"),
    ("credits: grow for ever", P, CREDITS, "worker.late - max(0, worker.retire - january)", "worker.late - (worker.retire - january)"),
    ("credits: converted worker", P, CREDITS, "worker.retire is None or now", "now"),
    ("credits: January for the dead too", P, CREDITS, "state.pia, worker.early, worker.late, birth_year, law", "state.pia, worker.early, credits_at(worker, min(now, worker.death)), birth_year, law"),
    ("case stops again", P, "small_child", "    return Case(people, bases, law, increases)\n", "    for w in bases:\n        need(not small_child_year(people, people[w]), f'person {w} had no pay in 2025')\n    return Case(people, bases, law, increases)\n"),
    ("price doesn't stop", P, "small_child", "        need(\n            not year,", "        need(\n            True,"),
    ("family: no marriages", B, FAMILY, "pairs = [lives.marriages[[\"person_id\", \"spouse_person_id\"]]]", "pairs = []"),
    ("family: only present marriages", B, FAMILY, "pairs = [lives.marriages[[\"person_id\", \"spouse_person_id\"]]]", "pairs = [lives.marriages[lives.marriages[\"end_month\"].isna()][[\"person_id\", \"spouse_person_id\"]]]"),
    ("family: no first parent", B, FAMILY, "for column in (\"parent_person_id\", \"second_parent_person_id\"):\n        pairs", "for column in (\"second_parent_person_id\",):\n        pairs"),
    ("family: no second parent", B, FAMILY, "for column in (\"parent_person_id\", \"second_parent_person_id\"):\n        pairs", "for column in (\"parent_person_id\",):\n        pairs"),
    ("family: not through others", B, FAMILY, "        while new:", "        if new:"),
    ("family: highest number", B, FAMILY, "for lowest in sorted(links)", "for lowest in sorted(links, reverse=True)"),
    ("family: by the number", B, FAMILY + " or " + YEARLY, "    return families\n", "    return {p: p // 10 for p in links}\n"),
    ("table: group not compared", R, YEARLY, "(\"person_id\", \"group\")", "(\"group\", \"group\")"),
    ("table: families mixed", R, YEARLY, "paid[paid[\"group\"].map(families) == family]", "paid[paid[\"group\"] == family]"),
    ("run doesn't ask", R, "run_stops or each_law", "    stop_if_not_covered(lives, last=last)\n", ""),
    ("run asks too late", R, "run_stops or each_law", "    stop_if_not_covered(lives, last=last)\n    priced = three_runs(lives, last=last)\n", "    priced = three_runs(lives, last=last)\n    stop_if_not_covered(lives, last=last)\n"),
    ("run asks one law", R, "run_stops or each_law", "dict.fromkeys(LAWS.values())", "[todays_law]"),
    ("run asks the whole span", R, "run_stops or each_law", "stop_if_not_covered(lives, last=last)", "stop_if_not_covered(lives)"),
    ("paid without insurance", C, COVER, "return record_kind(worker, now) if worker.id in case.bases else None", "return record_kind(worker, now)"),
    ("own amount is 0", C, COVER, "    return case.record(person.id, now)[0].pia\n", "    return Fraction(0)\n"),
    ("1: not named", C, COVER, "        if small_child_year(case.people, case.people[w]):", "        if False:"),
    ("1: month before the window", C, COVER, "max(first, case.people[w].disable)", "case.people[w].disable"),
    ("1: the window's first month", C, COVER, "max(first, case.people[w].disable)", "first"),
    ("2: converted too", C, COVER, "if record_kind(person, now) is not FamilyKind.DISABILITY:", "if record_kind(person, now) is None:"),
    ("2: as much as the own one", C, COVER, "return offered > own_amount", "return offered >= own_amount"),
    ("2: smallest amount", C, COVER, "offered = max(", "offered = min("),
    ("2: former spouses in a marriage", C, COVER, "in marriages_to_try(person, now):", "in [m for m in person.marriages[::-1] if m.start <= now]:"),
    ("2: divorce to come", C, COVER, "            married\n            or link.ended", "            link.ended"),
    ("2: 120 months for widows", C, COVER, "            or link.ended != \"divorce\"\n", "            or link.ended == \"\"\n"),
    ("2: any former marriage", C, COVER, "            or link.end - link.start >= TEN_YEARS\n", "            or link.end - link.start >= 0\n"),
    ("2: 121 months", C, COVER, "            or link.end - link.start >= TEN_YEARS\n", "            or link.end - link.start > TEN_YEARS\n"),
    ("2: half from any age", C, COVER, "(long_enough and age >= AGE_62)", "long_enough"),
    ("2: half after 62", C, COVER, "(long_enough and age >= AGE_62)", "(long_enough and age > AGE_62)"),
    ("2: half with a child after a divorce", C, COVER, "(married and child)", "child"),
    ("2: no half with a child", C, COVER, "(long_enough and age >= AGE_62) or (married and child)", "long_enough and age >= AGE_62"),
    ("2: the whole of a living worker's", C, COVER, "yield state.pia / 2", "yield state.pia"),
    ("2: nothing of a living worker's", C, COVER, "yield state.pia / 2", "pass"),
    ("2: no 75 percent", C, COVER, "        if child:\n            yield state.pia * 3 / 4\n", ""),
    ("2: 75 percent with credits", C, COVER, "yield state.pia * 3 / 4", "yield (credited or state.pia) * 3 / 4"),
    ("2: 75 percent without a child", C, COVER, "        if child:\n", "        if True:\n"),
    ("2: 75 percent after 120 months", C, COVER, "        if child:\n", "        if child and long_enough:\n"),
    ("2: widows of any age", C, COVER, "if long_enough and age >= AGE_50:", "if long_enough:"),
    ("2: widows after 50", C, COVER, "if long_enough and age >= AGE_50:", "if long_enough and age > AGE_50:"),
    ("2: widows only from 60", C, COVER, "if long_enough and age >= AGE_50:", "if long_enough and age >= AGE_60:"),
    ("2: widows after a short marriage", C, COVER, "if long_enough and age >= AGE_50:", "if age >= AGE_50:"),
    ("2: 100 percent after 60", C, COVER, "share = 1 if age >= AGE_60", "share = 1 if age > AGE_60"),
    ("2: always 71.5 percent", C, COVER, "share = 1 if age >= AGE_60", "share = 1 if False"),
    ("2: widows without credits", C, COVER, "yield (credited or state.pia) * share", "yield state.pia * share"),
    ("3: at any age", C, COVER, "now - child.born >= AGE_18 or child", "child"),
    ("3: at 18", C, COVER, "now - child.born >= AGE_18", "now - child.born > AGE_18"),
    ("3: married", C, COVER, "now - child.born >= AGE_18 or child.has_married(now)", "now - child.born >= AGE_18"),
    ("3: the own child", C, COVER, "        link.spouse not in child.parents\n        and still_tied", "        still_tied"),
    ("3: a divorce leaves the tie", C, COVER, "dead = link.ended == \"death\" and link.end <= now", "dead = link.ended != \"\" and link.end <= now"),
    ("3: a death ends the tie", C, COVER, "return dead or link.in_force(now)", "return link.in_force(now)"),
    ("3: before the wedding", C, COVER, "        and still_tied(link, now)\n", "        and (still_tied(link, now) or now < link.start)\n"),
    ("3: born after the death", C, COVER, "        and (link.end is None or child.born < link.end)\n", ""),
    ("3: born in the month of the death", C, COVER, "child.born < link.end", "child.born <= link.end"),
    ("3: worker not paid", C, COVER, "        and record_pays(case, case.people[link.spouse], now) is not None\n        for", "        for"),
    ("4: children don't count", C, COVER, "        p.born <= now and {one, other} == set(p.parents)\n", "        False\n"),
    ("4: children to come", C, COVER, "p.born <= now and {one, other} == set(p.parents)", "{one, other} == set(p.parents)"),
    ("4: anybody's children", C, COVER, "{one, other} == set(p.parents)", "{one, other} & set(p.parents)"),
    ("4: child by now, not by the death", C, COVER, "            then = link.end\n            brief = then - link.start", "            brief = link.end - link.start"),
    ("4: any death", C, COVER, "brief = then - link.start < NINE_MONTHS", "brief = True"),
    ("4: a death at nine months", C, COVER, "brief = then - link.start < NINE_MONTHS", "brief = then - link.start <= NINE_MONTHS"),
    ("4: no death", C, COVER, "brief = then - link.start < NINE_MONTHS", "brief = False"),
    ("4: a divorce like a death", C, COVER, "if link.ended == \"death\" and link.end <= now:\n            then", "if link.ended and link.end <= now:\n            then"),
    ("4: divorced spouses", C, COVER, "                link.in_force(now)\n                and now - link.start", "                link.start <= now\n                and now - link.start"),
    ("4: any time after the wedding", C, COVER, "                and now - link.start < ONE_YEAR\n", ""),
    ("4: at twelve months", C, COVER, "and now - link.start < ONE_YEAR", "and now - link.start <= ONE_YEAR"),
    ("4: before the claim", C, COVER, "                and person.retired(now)\n", ""),
    ("4: worker not paid", C, COVER, "                and person.retired(now)\n                and record_pays(case, worker, now) is not None\n", "                and person.retired(now)\n"),
    ("5: from a claim at 62", C, COVER, "replace(worker, retire=now, early=0, late=0)", "replace(worker, retire=worker.born + AGE_62, early=0, late=0)"),
    ("5: worker not insured", C, COVER, "    if basis is None:\n        return Fraction(0)\n", "    if basis is None:\n        return Fraction(9999)\n"),
    ("5: under 62", C, COVER, "        now - person.born < AGE_62\n        or record_kind", "        record_kind"),
    ("5: before the claim", C, COVER, "        or record_kind(person, now) is None\n", ""),
    ("5: disabled left out", C, COVER, "        or record_kind(person, now) is None\n", "        or not person.retired(now)\n"),
    ("5: married again", C, COVER, "        or any(link.in_force(now) for link in person.marriages)\n", ""),
    ("5: marriages to come", C, COVER, "            link.ended == \"divorce\"\n            and link.end - link.start", "            link.end - link.start"),
    ("5: after any marriage", C, COVER, "            and link.end - link.start >= TEN_YEARS\n", ""),
    ("5: soon after the divorce", C, COVER, "            and now - link.end >= TWO_YEARS\n", "            and now >= link.end\n"),
    ("5: after 25 months", C, COVER, "and now - link.end >= TWO_YEARS", "and now - link.end > TWO_YEARS"),
    ("5: worker under 62", C, COVER, "            and now - worker.born >= AGE_62\n", ""),
    ("5: worker after 62", C, COVER, "and now - worker.born >= AGE_62", "and now - worker.born > AGE_62"),
    ("5: worker paid or dead", C, COVER, "            and record_pays(case, worker, now) is None\n", ""),
    ("5: the whole amount", C, COVER, "half = amount_from_a_claim(case, worker, now) / 2", "half = amount_from_a_claim(case, worker, now)"),
    ("5: as much as the own one", C, COVER, "if half > own_amount", "if half >= own_amount"),
    ("the dead too", C, COVER, "if person.lives(n)]", "if person.born <= n]"),
    ("the unborn too", C, COVER, "if person.lives(n)]", "if person.death is None or n < person.death]"),
    ("not the last month", C, COVER, "range(first, last + 1)", "range(first, last)"),
    ("first law only", C, COVER, "    for law in laws:", "    for law in list(laws)[:1]:"),
    ("last law wins", C, COVER, "earliest[key] = min(found, earliest.get(key, found))", "earliest[key] = found"),
    ("latest month", C, COVER, "earliest[key] = min(found, earliest.get(key, found))", "earliest[key] = max(found, earliest.get(key, found))"),
    ("a row for each person", C, COVER, "key = families[found[1]], reason", "key = found[1], reason"),
]


def one(fault):
    name, file, tests, old, new = fault
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder)
        for part in ("scripts", "tests"):
            shutil.copytree(TOP / part, copy / part)
        path = copy / "scripts/joined_run_invented" / file
        text = path.read_text()
        if text.count(old) != 1:
            return name, f"TEXT FOUND {text.count(old)} TIMES", []
        path.write_text(text.replace(old, new))
        found = subprocess.run(
            [sys.executable, "-m", "pytest", "tests/test_joined_run_invented.py", "-q", "--tb=no", "-rfE", "-p", "no:cacheprovider", "-k", tests],
            cwd=copy, capture_output=True, text=True, env=os.environ | {"TMPDIR": folder},
        ).stdout
    failed = re.findall(r"^(?:FAILED|ERROR) \S*::(\S+)", found, re.M)
    return name, found.strip().splitlines()[-1].strip("= "), failed


if __name__ == "__main__":
    if sys.argv[1:] == ["texts"]:
        for name, file, _, old, _ in FAULTS:
            text = (TOP / "scripts/joined_run_invented" / file).read_text()
            if text.count(old) != 1:
                print(name, text.count(old))
        sys.exit()
    names = [f[0] for f in FAULTS]
    assert len(set(names)) == len(names)
    if len(sys.argv) > 1:
        # The controls, the ones named here, and all after the last of them.
        after = names.index(sys.argv[-1])
        FAULTS = [f for n, f in enumerate(FAULTS) if n > after or f[0] in sys.argv[1:] or f[0].startswith("control")]
    with ThreadPoolExecutor(4) as pool:
        missed = 0
        for name, last, failed in pool.map(one, FAULTS):
            control = name.startswith("control")
            bad = bool(failed) == control or "TEXT" in last or "passed" not in last and not failed
            missed += bad
            some = sorted({f.split("[")[0].removeprefix("test_") for f in failed})
            print("MISSED" if bad else "ok", "|", name, "|", last.split(" in ")[0], "|", ", ".join(some[:3]) + (" ..." if len(some) > 3 else ""))
    print(len(FAULTS) - 4, "faults,", missed, "missed or odd")
