import re, subprocess, sys
from pathlib import Path
F = Path("src/populace_dynamics/joined/lives_book.py"); good = F.read_text()
P = [
 ("dead abroad: any end counts", 'm.ended == "death" and (m.spouse, m.end)', '(m.spouse, m.end)'),
 ("dead abroad: only closed years", "in (*self._events, *lives.events)", "in self._events"),
 ("dead abroad: never", "            and not self._died_abroad(lives, person)\n", ""),
 ("a couple that arrives isn't named", "    for couple in unwed:\n        lives.refuse(_NO_WEDDING, couple, year)\n\n\ndef _check_dis", "\n\ndef _check_dis"),
 ("an unknown spouse passes", "wrong += not known", "wrong += 0"),
 ("the end of an unknown marriage passes", "if len(ends) != 1:", "if not last:"),
 ("year None is open", 'self._need_open(plain_int(year, "year"))', "self._need_open(year)"),
 ("a mother's arrival doesn't count", "for one in event.people for k in _CAME]", "for one in event.people[:1] for k in _CAME]"),
 ("the wait goes by the first period", "_period(month, source, before[-1:])", "_period(month, source, before[:1])"),
 ("a book of 2025 has weddings of 2026", "if m.start is not None and m.start <= end", "if m.start is not None"),
 ("the later death ends a marriage", 'last[0].ended == "death" and last[0].end > month', 'last[0].ended == "death" and last[0].end < month'),
 ("a death can come before another event", "lives.latest[one] = max(month, lives.latest.get(one, month))", "lives.latest[one] = month"),
 ("a refused award lets the next one in", "return lives.first_rule(person, _HEALED, _NO_AWARD_MONTH)", "return lives.first_rule(person, _HEALED)"),
 ("a wedding doesn't wait for the arrival", "    if any(o.kind in _CAME and o.person in people for o in others):\n        return True\n", ""),
 ("widowhood: the first death", "deaths[-1] if deaths", "deaths[0] if deaths"),
 ("an equal month is an order", "or one.month == two.month)", ")"),
]
for name, old, new in P:
    if good.count(old) != 1: print("NOT PLANTED", name, good.count(old)); continue
    F.write_text(good.replace(old, new))
    out = subprocess.run([sys.executable, "-m", "pytest", "-x", "-q", "-p", "no:cacheprovider", "--tb=no", "tests/joined/test_lives_book.py", "-k", "not drawn_histories"], capture_output=True, text=True).stdout
    hit = re.findall(r"FAILED \S+::(\S+)", out)
    print("caught" if hit else "LIVES", name, *hit[:1])
F.write_text(good)
