"""Plant one fault at a time in this copy, run its test, and put the file back."""
import subprocess
import sys
from pathlib import Path

FAULTS = [
    ('b 1 a benefit before the claim goes through', 'src/populace_dynamics/track_b/ret_years.py', '    if early:\n', '    if early and False:\n', 'tests/test_track_b_ret_years.py', 'test_no_worker_or_widow_is_paid_before_the_claim'),
    ('b 1b only workers are checked', 'src/populace_dynamics/track_b/ret_years.py', '        claim.kind is not ARFBenefitKind.SPOUSE\n        and ARF', '        claim.kind is ARFBenefitKind.RIB\n        and ARF', 'tests/test_track_b_ret_years.py', 'test_no_worker_or_widow_is_paid_before_the_claim'),
    ('b 2 a spouse starts in the month she turns 62', 'src/populace_dynamics/track_b/ret_years.py', '            and _index(first) < by_age\n', '            and _index(first) < by_age - 1\n', 'tests/test_track_b_ret_years.py', 'test_by_age_alone_a_spouse_starts_in_the_first_whole_month_at_62'),
    ('b 3 the state forgets the death', 'src/populace_dynamics/track_b/ret_years.py', '            after[person_id], death=death, last_benefit=last\n', '            after[person_id], death=None, last_benefit=last\n', 'tests/test_track_b_ret_years.py', 'test_the_dead_are_not_paid_in_a_later_year'),
    ('b own a: born on the 1st counts as whole month', 'src/populace_dynamics/track_b/ret_years.py', '    return at_62 + (birth_date.day != 2)\n', '    return at_62 + (birth_date.day > 2)\n', 'tests/test_track_b_ret_years.py', 'test_by_age_alone_a_spouse_starts_in_the_first_whole_month_at_62'),
    ('b own c: the month of death is paid', 'src/populace_dynamics/track_b/ret_years.py', 'month for month in months if month >= _index(death)]', 'month for month in months if month > _index(death)]', 'tests/test_track_b_ret_years.py', 'test_a_claim_s_date_of_death_stops_later_months_of_the_same_year'),
    ('b own d: a disabled widow counts as ordinary', 'src/populace_dynamics/track_b/ret_years.py', '        and ARFUnsupportedReason.DISABLED_WIDOW not in claim.conditions\n', '', 'tests/test_track_b_ret_years.py', 'test_a_disabled_widow_is_paid_before_the_months_that_count'),
    ('b own e: a death before a month already paid', 'src/populace_dynamics/track_b/ret_years.py', '    if last is not None and _index(last) >= _index(death):\n', '    if last is not None and _index(last) < 0:\n', 'tests/test_track_b_ret_years.py', 'test_a_death_before_a_month_already_paid_stops_the_run'),
    ("b own f: a survivors' record tells nothing", 'src/populace_dynamics/track_b/ret_years.py', '            after[record.nh_id] = replace(worker, death=by)\n', '            pass\n', 'tests/test_track_b_ret_years.py', 'test_a_survivors_record_says_that_its_worker_is_dead'),
    ("b own h: the state's death isn't compared with the claim's", 'src/populace_dynamics/track_b/ret_years.py', '    if person.death is not None and person.death != death:\n', '    if False:\n', 'tests/test_track_b_ret_years.py', 'test_a_claim_s_date_of_death_agrees_with_the_state'),
    ("b 4 the first pass's reformed amounts aren't checked", 'src/populace_dynamics/baselines/labelled_run.py', '            for law in _LAWS\n            if not all(', '            for law in _LAWS\n            if (which, law) != ("first", "reform")\n            if not all(', 'tests/baselines/test_labelled_run.py', 'test_an_amount_that_is_no_number_is_refused_in_each_place'),
    ("b 4b the second total isn't checked", 'src/populace_dynamics/baselines/labelled_run.py', '(total[law], *parts[law].values())', 'parts[law].values()', 'tests/baselines/test_labelled_run.py', 'test_an_amount_that_is_no_number_is_refused_in_each_place'),
    ('b 5 int cuts 101.7', 'src/populace_dynamics/baselines/labelled_run.py', '        return float(value).is_integer()\n', '        return math.isfinite(value)\n', 'tests/baselines/test_labelled_run.py', 'test_the_review_s_stranger_in_the_death_log_is_refused'),
    ('b 6 the first year is compared with itself', 'src/populace_dynamics/baselines/labelled_run.py', '                    opening_ids=cohorts[wave].initial_slice["person_id"],\n', '                    opening_ids=result.slices[0]["person_id"],\n', 'tests/baselines/test_labelled_run.py', 'test_the_first_year_is_compared_with_the_cohort_s_own_start'),
    ('b 7 deaths of any year explain a departure', 'src/populace_dynamics/baselines/labelled_run.py', '        year: left - died.get(year, nobody).keys()\n', '        year: left - deaths.keys()\n', 'tests/baselines/test_labelled_run.py', 'test_each_death_is_in_the_year_in_which_the_person_goes'),
    ('b 7b a death needs no departure in its year', 'src/populace_dynamics/baselines/labelled_run.py', '        year: people.keys() - gone.get(year, set())\n', '        year: people.keys() - set().union(*gone.values())\n', 'tests/baselines/test_labelled_run.py', 'test_each_death_is_in_the_year_in_which_the_person_goes'),
    ('b 8 a thousandth of a dollar more', 'src/populace_dynamics/cola_track_a/benefits.py', '    observed = record.observed_annual_amount / _MONTHS\n', '    observed = record.observed_annual_amount / _MONTHS + 0.001\n', 'tests/baselines/test_labelled_run.py', 'test_sixty_people_keep_every_digit_of_the_earlier_module'),
    ('b 8b the yearly amount is rounded to cents', 'src/populace_dynamics/cola_track_a/benefits.py', '                "benefit_reform": _MONTHS * reform,\n', '                "benefit_reform": round(_MONTHS * reform, 2),\n', 'tests/baselines/test_labelled_run.py', 'test_sixty_people_keep_every_digit_of_the_earlier_module'),
    ('b 8c the default keeps what only the cut pays', 'src/populace_dynamics/cola_track_a/benefits.py', '            AuxiliaryRule.DROP_IF_ZERO_WITHOUT_THE_REFORM\n        ),\n', '            AuxiliaryRule.KEEP_IF_PAID_UNDER_EITHER_LAW\n        ),\n', 'tests/baselines/test_labelled_run.py', 'test_sixty_people_keep_every_digit_of_the_earlier_module'),
    ('b own i: True is person 1', 'src/populace_dynamics/baselines/labelled_run.py', '    if isinstance(value, bool | np.bool_):\n        return False\n', '', 'tests/baselines/test_labelled_run.py', 'test_only_whole_numbers_name_people'),
    ('b own j: a person twice in a table', 'src/populace_dynamics/baselines/labelled_run.py', '        _numbers(frame["person_id"], where, once=True)\n', '        _numbers(frame["person_id"], where)\n', 'tests/baselines/test_labelled_run.py', 'test_every_table_with_people_is_checked_at_the_entry'),
    ('b own k: a link to 102.7', 'src/populace_dynamics/baselines/labelled_run.py', '            if link in frame:\n', '            if False:\n', 'tests/baselines/test_labelled_run.py', 'test_every_table_with_people_is_checked_at_the_entry'),
    ('b own l: somebody new in a later year', 'src/populace_dynamics/baselines/labelled_run.py', '        new[after] = years[after].keys() - years[before].keys()\n', '        new[after] = set()\n', 'tests/baselines/test_labelled_run.py', 'test_each_break_in_the_identities_stops_the_run'),
    ('b own m: an increase equal to the cut runs under refuse', 'src/populace_dynamics/baselines/labelled_run.py', 'item.reformed <= 0]', 'item.reformed < 0]', 'tests/baselines/test_labelled_run.py', 'test_refuse_stops_at_an_increase_up_to_the_cut'),
    ('b own n: a log for a year nobody projected', 'src/populace_dynamics/baselines/labelled_run.py', '        for year, people in died.items()\n    }\n', '        for year, people in died.items()\n        if year in gone\n    }\n', 'tests/baselines/test_labelled_run.py', 'test_each_break_in_the_identities_stops_the_run'),
    ('c 4 a spouse alone is paid before the claim', 'src/populace_dynamics/track_b/ret_years.py', '        if alone or _starts_with_first_benefit(claim):\n', '        if _starts_with_first_benefit(claim):\n', 'tests/test_track_b_ret_years.py', 'test_only_a_child_in_care_pays_a_spouse_before_her_claim'),
    ('c 5 a death in the last month paid', 'src/populace_dynamics/track_b/ret_years.py', '    if last is not None and _index(last) >= _index(death):\n', '    if last is not None and _index(last) > _index(death):\n', 'tests/test_track_b_ret_years.py', 'test_a_death_before_a_month_already_paid_stops_the_run'),
    ('c 6 a year without a benefit forgets the last one', 'src/populace_dynamics/track_b/ret_years.py', '        last = _month(months[-1]) if months else after[person_id].last_benefit\n', '        last = _month(months[-1]) if months else None\n', 'tests/test_track_b_ret_years.py', 'test_a_year_without_a_benefit_keeps_the_last_month_paid'),
    ("c 7 the careers' keys aren't checked", 'src/populace_dynamics/baselines/labelled_run.py', '    _numbers(cohort.careers, "the careers")\n', '', 'tests/baselines/test_labelled_run.py', 'test_the_keys_of_careers_and_first_benefits_are_checked'),
    ('c 8 an empty year takes the number of the year before', 'src/populace_dynamics/baselines/labelled_run.py', 'max(out) + 1', 'max(out)', 'tests/baselines/test_labelled_run.py', 'test_a_year_with_nobody_left_is_the_next_year'),
    ("c 9 a component of the cut's side isn't in the second pass's check", 'src/populace_dynamics/baselines/labelled_run.py', '(total[law], *parts[law].values())', '(total[law], *parts["base"].values())', 'tests/baselines/test_labelled_run.py', 'test_an_amount_that_is_no_number_is_refused_in_each_place'),
    ("c 1 care in the month itself doesn't count", 'src/populace_dynamics/track_b/ret_years.py', 'return any(_index(named) <= month for named', 'return any(_index(named) < month for named', 'tests/test_track_b_ret_years.py', 'test_only_a_child_in_care_pays_a_spouse_before_her_claim'),
    ('b own b care in the next month is enough', 'src/populace_dynamics/track_b/ret_years.py', 'return any(_index(named) <= month for named', 'return any(_index(named) <= month + 1 for named', 'tests/test_track_b_ret_years.py', 'test_a_child_in_care_lets_a_spouse_start_in_the_month_she_is_62'),
    ("b own g a worker's whole benefit turns into a reduced one", 'src/populace_dynamics/track_b/ret_years.py', '            and kind in person.paid_whole\n            and _starts', '            and False\n            and _starts', 'tests/test_track_b_ret_years.py', 'test_a_whole_benefit_does_not_become_a_reduced_one'),
    ("m 1 an unpaid entry closes a worker's claim", 'src/populace_dynamics/track_b/ret_years.py', '            and kind in person.paid_whole\n            and _starts', '            and (person_id, kind) in state.claims\n            and _starts', 'tests/test_track_b_ret_years.py', 'test_an_entry_that_nobody_paid_leaves_the_claim_open'),
    ('m 2 any earlier benefit shows a child in care', 'src/populace_dynamics/track_b/ret_years.py', '            and kind not in people[person_id].paid_whole\n', '            and people[person_id].last_benefit is None\n', 'tests/test_track_b_ret_years.py', 'test_an_own_benefit_shows_no_child_in_care'),
    ('m 3 every kind counts as whole', 'src/populace_dynamics/track_b/ret_years.py', 'person.paid_whole | {kind}', 'person.paid_whole | set(ARFBenefitKind)', 'tests/test_track_b_ret_years.py', 'test_a_whole_benefit_before_shows_that_a_spouse_had_a_child_in_care'),
    ("m 4 months before a claim ahead aren't whole", 'src/populace_dynamics/track_b/ret_years.py', '        if claim is None or paid < _index(claim.first_reduction_month):\n            person', '        if claim is None:\n            person', 'tests/test_track_b_ret_years.py', 'test_a_whole_benefit_with_a_claim_ahead_counts_a_year_later_too'),
    ("m 5 the caller's set is kept", 'src/populace_dynamics/track_b/ret_years.py', '        object.__setattr__(self, "paid_whole", whole)\n', '', 'tests/test_track_b_ret_years.py', 'test_a_history_keeps_its_own_kinds_of_whole_benefits'),
    ("m 6 the first benefits' keys aren't checked", 'src/populace_dynamics/baselines/labelled_run.py', '    _numbers(cohort.opening, "the benefits at the start")\n', '', 'tests/baselines/test_labelled_run.py', 'test_the_keys_of_careers_and_first_benefits_are_checked'),
    ("m 7 the years aren't sorted", 'src/populace_dynamics/baselines/labelled_run.py', '        for year in sorted(ids_by_year)\n', '        for year in ids_by_year\n', 'tests/baselines/test_labelled_run.py', 'test_four_lists_that_agree_give_the_counts'),
    ("m 8 an unpaid entry opens a spouse's month at 62", 'src/populace_dynamics/track_b/ret_years.py', '            and kind not in person.paid_whole\n', '            and (person_id, kind) not in state.claims\n', 'tests/test_track_b_ret_years.py', 'test_a_benefit_that_nobody_paid_shows_no_child_in_care'),
]
missed = 0
for title, name, old, new, file, test in FAULTS:
    good = Path(name).read_text()
    if good.count(old) != 1:
        print("CANNOT PLANT", title, flush=True)
        missed += 1
        continue
    Path(name).write_text(good.replace(old, new))
    out = subprocess.run(
        [sys.executable, "-B", "-m", "pytest", "-q", "-p", "no:cacheprovider", "-p", "no:warnings", "--tb=no", "-rf", f"{file}::{test}"],
        capture_output=True,
        text=True,
    ).stdout
    Path(name).write_text(good)
    n = sum(line.startswith("FAILED") for line in out.splitlines())
    missed += not n
    print("caught" if n else "NOT CAUGHT", title, "|", n, "|", out.splitlines()[-1], flush=True)
print(len(FAULTS), "faults,", missed, "missed")
