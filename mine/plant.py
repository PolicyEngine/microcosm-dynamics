"""Put one fault after the other in, and name the tests that fail."""
import re
import subprocess
import sys

M = "src/populace_dynamics/joined/abroad_paid.py"
F = {
 "month_dropped": ('    payments = _checked(payments)\n    check_rows("record', '    payments = _checked(payments)\n    payments = payments[(payments["benefit_month"] != _left(payments["person_id"], book)).fillna(True).astype(bool)].reset_index(drop=True)\n    check_rows("record', "no_longer_stops"),
 "up_to_leaving": ('payments["benefit_month"] + 1 > _left', 'payments["benefit_month"] > _left', "months_around"),
 "wife_goes_too": ('+ 1 > _left(people, book)', '+ 1 > _left(payments["worker_id"], book)', "no_longer_stops"),
 "records_as_were": ('record_months=_fewer_people(record_months, abroad)', 'record_months=record_months', "people_fall"),
 "january_after": ('if left is None or year < left // 12:', 'if True:', "goes_on or nobody_asks"),
 "january_too_early": ('year < left // 12:', 'year < left // 12 - 1:', "nobody_asks"),
 "unpaid_missing": ('    rows = abroad[abroad["paid_year"] == year]\n', '    rows = abroad[abroad["paid_year"] == year]\n    people = people[ids.isin(rows["person_id"])].reset_index(drop=True)\n    ids, left = people["person_id"], people["departure_month"].astype("int64")\n', "list_holds"),
 "book_changed": ('    return replace(book, people=book.people.assign(departure_month=nobody))', '    book.people["departure_month"] = nobody\n    return book', "only_the_people_here"),
 "no_cap": ('ask = self._ask if up_to is None else up_to(left)', 'ask = self._ask', "as_of_the_month"),
 "month_not_capped": ('question(ask, min(month, left))', 'question(ask, month)', "goes_by_the_month"),
 "later_record_kept": ('if isinstance(found, Mapping) and _starts_after(found, left):', 'if False:', "record_from_after"),
 "rows_counted": ('sorted(set(_cells(touched, _TOUCHED)))', 'sorted(_cells(touched, _TOUCHED))', "counts_of"),
 "file_on_record": ('(abroad["source"] == "rules") & abroad["worker_id"].notna()', 'abroad["worker_id"].notna()', "known_worker"),
 "refused_first": ('"person_id"]) & ~paid', '"person_id"])', "three_states or another_kind"),
 "here_not_read": ('for person, *_ in _rights(rows) - old]', 'for person, *_ in _rights(rows) - _rights(abroad[abroad["benefit_month"] == _left(abroad["person_id"], book)])]', "month_of_leaving_is_new"),
 "own_death_only": ('            dead.add(one)', '            pass', "death_abroad"),
 "refusal_uncounted": ('self._touched.add((CLAIM_AFTER_LEAVING, person_id))', 'pass', "goes_by_the_month or counts_of"),
 "one_too_many": ('"months_abroad": december - left,', '"months_abroad": december - left + 1,', "list_holds"),
 "rights_for_ever": ('_rights(rows) - old', '_rights(abroad) - old', "62_abroad or another_kind"),
 "people_are_rows": ('_cells(each, [*_FUND_YEAR, "weight"])', '_cells(add_up(abroad, [*_FUND_YEAR, "person_id", "weight", "benefit_month"], **kind), [*_FUND_YEAR, "weight"])', "funds_are_too_low"),
 "as_before": ('return replace(book, people=book.people.assign(departure_month=nobody))', 'return book', "no_longer_stops"),
 "insured_in_the_end": ('        if isinstance(found, str) and found == _NOT_INSURED:\n            return found\n', '', "stays_not_insured"),
 "early_month": ('        if month > left:\n', '        if isinstance(found, Mapping) and _starts_after(found, left):\n            return _NOT_INSURED\n        if month > left:\n', "later_first_month"),
 "weights_free": ('    _stop("TWO_WEIGHTS", weights != payments["weight"], people)\n', '', "what_split_abroad"),
 "refused_is_zero": ('dollars.mask(refused)', 'dollars', "three_states"),
 "only_years_before": ('people["departure_month"] <= december', 'people["departure_month"] < december', "list_holds"),
 "nothing_checked": ('    _check_nothing_lost(payments, split)\n', '    split.here.drop(index=split.here.index[:1], inplace=True)\n', "nothing_gets_lost"),
 "asked_at_70": ('return found  # price_group', 'return CLAIM_AFTER_LEAVING  # price_group', "no_answer"),
 "lost_unchecked": ("    _check_nothing_lost(payments, split)\n", "", "last_check"),
 'death_in_the_month_of_leaving': ('and left[one] <= end', 'and left[one] < end', "not nothing_gets_lost"),
 'ever_had_is_old': ('here["benefit_month"] == _left', 'here["benefit_month"] <= _left', "not nothing_gets_lost"),
 'unknown_kind_ignored': ('kind = {"unknown_kind": unknown_kind}', 'kind = {"unknown_kind": "retirement"}', "not nothing_gets_lost"),
 'laws_of_abroad_alone': ('pd.concat([abroad[names], here[names]])', 'abroad[names]', "not nothing_gets_lost"),
 'up_to_the_month_asked': ('else up_to(left)', 'else up_to(max(month, left))', "not nothing_gets_lost"),
 'float_weights': ('append(exact_weight(weights[person]))', 'append(Fraction(weights[person]))', "not nothing_gets_lost"),
 'float_weights_of_years': ('append(exact_weight(weight))', 'append(Fraction(weight))', "not nothing_gets_lost"),
 'one_law_for_records': ('rows.groupby(_RECORD_MONTH)', 'rows.assign(law=rows["law"].max()).groupby(_RECORD_MONTH)', "not nothing_gets_lost"),
 'age_a_year_late': ('year - people["birth_year"]', 'year - people["birth_year"] - 1', "not nothing_gets_lost"),
 'year_of_the_month': ('abroad[abroad["paid_year"] == year]', 'abroad[abroad["benefit_month"] // 12 == year]', "not nothing_gets_lost"),
 'refused_rights_do_not_count': ('_rights(rows) - old', '_rights(rows[rows["reason"].isna()]) - old', "not nothing_gets_lost"),
 'in_the_books_order': ('.sort_values("person_id")', '', "not nothing_gets_lost"),
 'death_row_not_read': ('if None not in (left[p], died[p])', 'if False', "not nothing_gets_lost"),
 'worker_not_looked_up': ('    _find(payments["worker_id"], book)\n', '', "not nothing_gets_lost"),
 'zero_is_paid': ('(dollars > 0)', '(dollars >= 0)', "not nothing_gets_lost"),
 'refused_in_any_year': ('rows.loc[rows["reason"].notna(), "person_id"]', 'abroad.loc[abroad["reason"].notna(), "person_id"]', "not nothing_gets_lost"),
 'any_death_of_a_spouse': ('and end not in (died[one], died.get(other))', 'and end != died[one]', "not nothing_gets_lost"),
 'january_touches_everybody_who_left': ('        if left is None or year < left // 12:\n', '        if left is not None:\n            self._touched.add((NO_NEW_PAY_FROM_THE_YEAR_OF_LEAVING, worker))\n        if left is None or year < left // 12:\n', "not nothing_gets_lost"),
 'not_insured_is_touched': ('found == _NOT_INSURED:\n', 'found == _NOT_INSURED:\n            self._touched.add((CLAIM_AFTER_LEAVING, person_id))\n', "not nothing_gets_lost"),
}
print(len(F), "faults")
clean = open(M).read()
for name in F:
    old, new, tests = F[name]
    if clean.count(old) != 1:
        print(name, "DOES NOT FIT", clean.count(old))
        continue
    try:
        open(M, "w").write(clean.replace(old, new))
        out = subprocess.run([sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider", "--tb=no", "-x", "tests/joined/test_abroad_paid.py", "-k", tests], capture_output=True, text=True).stdout
    finally:
        open(M, "w").write(clean)
    failed = sorted(set(re.findall(r"^(?:FAILED|ERROR) \S+?::(\S+)", out, re.M)))
    print(name, "| caught by", " ".join(failed)[:80] or "NOBODY")
