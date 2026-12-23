"""Plant one fault at a time in the bite check; the tests named for it have to fail."""
import sys

import bite_faults as harness

KEEP = {
    "margin E": "a_miss_in_each_arm_meets_the_check",
    "margin P": "a_miss_in_each_arm_meets_the_check",
    "margins swapped": "each_arm_uses_its_own_margin",
    "cells that don't gate count": "a_long_correlation_that_does_not_gate_cannot_pass",
    "the other arm's list": "a_miss_in_each_arm_meets_the_check",
    "strawman zero": "the_gap_of_a_percentile_is_a_log_ratio",
    "torn line kept": "a_torn_last_line_is_ignored_and_another_broken_line_refuses",
    "refit may differ here": "another_fill_on_the_same_computer_refuses",
    "cells that may change are compared": "after_a_change_only_a_cell_on_the_list_may_differ",
    "seen cells forgotten": "another_computer_and_another_commit_together",
    "amendment's list as a set": "a_changed_program_needs_an_amendment_that_names_the_cells",
    "no partition check": "a_partition_that_does_not_meet_the_lock_rule_refuses",
    "size not compared": "a_file_of_another_size_than_its_record_says_refuses",
    "scorer's error text shown": "an_error_in_the_scorer_keeps_its_text_to_itself",
    "tree for commit": "git_gives_the_commit_and_refuses_a_dirty_tree",
    "changed files pass as clean": "git_gives_the_commit_and_refuses_a_dirty_tree",
    "new files pass as clean": "git_gives_the_commit_and_refuses_a_dirty_tree",
    "no flush": "a_cell_is_synced_before_it_is_printed",
    "no sync": "a_cell_is_synced_before_it_is_printed",
    "git file isn't seen": "the_output_folder_must_be_new_with_a_parent_and_outside_git",
    "link into a work tree": "the_output_folder_must_be_new_with_a_parent_and_outside_git",
    "dangling link as folder": "the_output_folder_must_be_new_with_a_parent_and_outside_git",
    "any number of folds": "cells_other_than_the_records_stop_the_run",
    "true as a value": "cells_other_than_the_records_stop_the_run",
    "true as a count": "cells_other_than_the_records_stop_the_run",
    "interrupt not caught": "an_interrupt_ends_in_one_fixed_sentence",
    "cut header accepted": "a_print_cut_anywhere_in_its_header_refuses",
    "strawman blamed always": "an_undefined_value_in_every_long_correlation_fails",
    "refit from another computer": "the_refits_record_has_to_name_this_computer",
    "amendment names a failure": "an_amendment_with_a_fault_refuses",
    "fills' hashes printed": "it_prints_and_saves_its_commit_computer_and_files",
    "printed difference ignored": "one_changed_saved_value_stops_the_second_start",
    "saved difference ignored": "one_changed_saved_value_stops_the_second_start",
    "arm E's failure forgotten": "a_failed_arm_e_fails_the_check_even_if_arm_p_never_runs a_miss_in_one_arm_does_not_pass_the_other",
    "failed check exits 0": "a_miss_in_another_cell_alone_does_not_pass",
    "lock without lifetime zeros": "every_required_cell_and_alternative_in_the_lock",
    "unlisted file of the floor build": "a_psid_file_of_the_floor_build_that_is_not_listed_refuses",
}
OUT = "    out = options.out_dir\n    out.mkdir()\n    sync_folder(out.parent)\n"
LISTED = '    require(\n        all(entry in files for entry in floor_record["files"]),'
DIFFERS = '        if not same:\n            append(out / DIFFERS_FILE, {"cell": name})\n'
SAVES = "        if not replay:\n            append(out / CELLS_FILE, cell)\n"
START = "    append(out / START_FILE, start)\n"
FIRST = "        for name in ALL_CELLS:\n            append(out / CELLS_FILE, replay.own[name])\n"
VERDICTS = "        for verdict in replay.verdicts.values():\n            append(out / VERDICT_FILE, verdict_entry(verdict))\n"
#: name, tests, edits. The first group are older faults in their new places.
NEW = [
    ("miss at the margin", "exact_five_fold_margin_in_every_judgment", [("beyond = abs(total) > ", "beyond = abs(total) >= ")]),
    ("only positive gaps miss", "a_miss_in_each_arm_meets_the_check", [("beyond = abs(total) > ", "beyond = total > ")]),
    ("sum for mean", "arm_p_takes_the_mean_of_five_gaps", [("return float(total / len(pairs)), beyond", "return float(total), beyond")]),
    ("undefined folds left out", "an_undefined_value_does_not_cancel_a_miss_elsewhere", [("    if any(None in pair for pair in pairs):\n        return None, None\n", "    pairs = [pair for pair in pairs if None not in pair]\n    if not pairs:\n        return None, None\n")]),
    ("true value zero", "the_gap_of_a_percentile_is_a_log_ratio", [("if true <= 0 or value < 0:", "if true < 0 or value < 0:")]),
    ("ten people hidden", "a_cell_of_arm_p_with_1_to_9_people_is_not_shown", [("        and people < fewest\n", "        and people <= fewest\n")]),
    ("arm E hidden", "a_small_cell_of_arm_e_is_shown", [('        saved["cell"][0] == "P"\n        and people < fewest\n', "        people < fewest\n")]),
    ("empty share shown", "a_share_that_nobody_is_in_is_not_shown", [("and (people > 0 or gap is not None)", "and people > 0")]),
    ("small largest shown", "a_failed_arms_largest_miss_from_a_small_cell_is_not_shown", [("largest, small = size, is_small(\n                saved[cell], gap, rules.fewest_shown\n            )", "largest, small = size, False")]),
    ("judged again, failure forgotten", "a_changed_constant_can_only_turn_a_met_check_into_a_failed_one", [("met=verdict.met and arm not in past.failed", "met=verdict.met")]),
    ("hidden cell read as no miss", "a_program_stopped_after_its_third_cell_starts_again", [("all(beyond.get(n) is False for n in group)", "all(beyond.get(n) is not True for n in group)")]),
    ("today's margin for old cells", "earlier_cells_are_judged_by_the_rules_they_were_scored_under", [('measure(entry, entry["tau"], margins[arm])', 'measure(entry, entry["tau"], RULES.margin(arm))')]),
    ("met check, changed program", "a_changed_program_may_run_a_met_check_again_with_an_amendment", [("        not unchanged or not past.finished,\n", "        not past.finished,\n")]),
    ("met check runs again", "a_check_that_was_met_has_nothing_left_to_run", [("        not unchanged or not past.finished,\n", "        True,\n")]),
    ("late file in arm P", "a_file_opened_after_an_arms_first_cell_stops_the_run", [("            check_opened(scorer, files)\n            cell = {", '            if arm == "E":\n                check_opened(scorer, files)\n            cell = {')]),
    ("printed before saved", "a_cell_is_synced_before_it_is_printed", [(SAVES, "        if same:\n            say(text)\n" + SAVES), ("            return 3\n        say(text)\n", "            return 3\n")]),
    ("repeated keys", "a_record_that_is_not_plain_json_refuses", [("if len(page) != len(pairs):", "if False:")]),
    ("difference saved last", "a_difference_is_saved_before_its_cell", [(DIFFERS, ""), (SAVES, SAVES + DIFFERS)]),
    ("gaps compared, not values", "one_changed_saved_value_stops_the_second_start", [('entry["values"] == saved["values"]', "measure(entry, None, 1.0) == measure(saved, None, 1.0)")]),
    ("folder made too early", "a_file_that_is_missing_or_differs_refuses", [(OUT, "    out = options.out_dir\n"), (LISTED, "    options.out_dir.mkdir()\n" + LISTED)]),
    ("failed verdict line ignored", "a_verdict_line_that_says_failed_is_enough", [('        if not v["met"]:\n            past.failed.add(arm)\n', "")]),
    ("verdict without its cells", "a_folder_that_has_lost_saved_cells_refuses", [("require(set(counted) <= past.own.keys(), broken)", "pass")]),
    ("no empty cells file", "another_commit_before_any_cell_needs_no_amendment", [("    (out / CELLS_FILE).touch()\n    sync_folder(out)\n", "")]),
    ("judged again on carried cells", "judging_again_uses_only_the_cells_the_start_has_scored", [("needed <= past.own.keys(),", "needed <= past.cells.keys(),"), ("judge_arm(arm, past.own, floor, rules)", "judge_arm(arm, past.cells, floor, rules)")]),
    ("failed arm with a hidden cell", "a_miss_in_a_small_cell_still_counts", [("complete and not any(beyond[n] for n in group)", "False")]),
    ("failed check starts again", "a_check_that_failed_never_starts_again", [("require(replay or not past.failed, FAILED_BEFORE)", "pass")]),
    ("verdict at the arm's end", "the_verdict_is_saved_and_printed_after_the_last_cell_that_counts", [("(counts[arm] or CELLS[arm])[-1]", "CELLS[arm][-1]")]),
    ("carried cells not printed", "the_last_start_is_enough_after_several", [('        say(f"earlier {show(name, entry)}")\n', "        show(name, entry)\n")]),
    # The builder's nineteen, planted again without looking at its edits.
    ("1 floats, not fractions", "exact_five_fold_margin_in_every_judgment", [("total = sum(Fraction(value) - Fraction(true) for value, true in pairs)", "total = Fraction(math.fsum(value - true for value, true in pairs))")]),
    ("2a header not held to its lines", "a_changed_header_cannot_erase_a_failed_arm", [('        if self.counts != yes_or_no(counts) or (counts and self.gates == "no"):\n            return False\n', "")]),
    ("2b decision not held to its numbers", "printed_decisions_must_agree_with_the_header", [("return self.beyond == yes_or_no(gap > limit)", 'return self.beyond in ("yes", "no")')]),
    ("3 people not compared", "a_changed_count_cannot_uncover_a_saved_gap", [('        entry["people"] == saved["people"]\n        and ', "        ")]),
    ("4a two copies not compared", "two_saved_copies_must_agree_even_without_the_marker", [("is_same(self.cells[name], entry, text), DIFFERED_BEFORE", "True, DIFFERED_BEFORE")]),
    ("4b a name twice", "earlier_names_must_be_unique", [("require(name not in self.cells, broken)", "pass")]),
    ("4c a name not seen", "seen_must_cover_every_earlier_cell", [("require(name in self.seen, broken)", "pass")]),
    ("5 no verdict needed", "a_revised_partition_cannot_finish_an_unjudged_arm", [('past.verdicts.keys() == {"E", "P"},', "True,")]),
    ("6a warnings pass", "scorer_output_stays_private_and_warnings_stop_the_run", [('warnings.simplefilter("error")', 'warnings.simplefilter("ignore")')]),
    ("6b nothing hidden", "scorer_output_stays_private_and_warnings_stop_the_run no_other_text_gets_out", [("    os.dup2(nowhere, 1)\n    os.dup2(nowhere, 2)\n", "")]),
    ("7a no start only prints", "a_stop_before_the_last_cell_prints_again_without_scoring", [("unchanged and not past.finished and len(past.own) == len(ALL_CELLS)", "False")]),
    ("7b saved verdict not used", "a_saved_failure_stands_when_printing_again", [("if replay and arm in replay.verdicts:", "if False:")]),
    ("8 a fill not opened", "the_scorer_must_open_both_fills_before_any_cell", [('all(f in opened for f in checked if f[0] == "fill")', "True")]),
    ("9 amendment's hash dropped", "given_names_and_hashes_the_source_and_amendment_separately", [('given["amendment_sha256"] = amendment_hash', 'given["amendment_sha256"] = None')]),
    ("10 removed within its limit", "a_removed_correlation_must_have_exceeded_its_limit", [("        and (not removed or not numeric or tau > limit)\n", "")]),
    ("11 folders not synced", "each_new_entry_syncs_its_parent", [("        os.fsync(fd)\n", "        pass\n")]),
    ("12a another pandas", "the_six_registered_software_versions", [('("pandas", "3.1.1")', '("pandas", "3.0.0")')]),
    ("12c a file nobody checked", "an_unchecked_fill_stops_the_run_before_a_statistic", [("        opened <= checked,\n", "        True,\n")]),
    # A start that only prints.
    ("first line doesn't say so", "a_start_that_only_prints_says_so_in_its_first_line", [("{PRINTS_ONLY if replay else ''}", "")]),
    ("start file doesn't say so", "a_start_that_only_prints_says_so_in_its_first_line", [('given["prints_only"] = bool(replay)', 'given["prints_only"] = False')]),
    ("its print can't be read", "a_start_that_only_prints_says_so_in_its_first_line", [("first.removesuffix(PRINTS_ONLY).partition", "first.partition")]),
    ("none, prints only", "a_print_needs_a_valid_first_line", [('(source != "none" or not first.endswith(PRINTS_ONLY))', "True")]),
    ("cells saved as they are printed", "a_start_that_only_prints_may_stop_and_start_again", [(FIRST, ""), ("        if not replay:\n            append(out / CELLS_FILE, cell)\n", "        append(out / CELLS_FILE, cell)\n")]),
    ("verdicts not saved first", "a_start_that_only_prints_may_stop_and_start_again", [(VERDICTS, "")]),
    ("start file first", "a_folder_of_a_print_that_never_began_is_refused", [("    if replay:\n" + FIRST, START + "    if replay:\n" + FIRST), (VERDICTS + START, VERDICTS)]),
    ("worked-out verdict not saved", "a_verdict_that_was_not_saved_is_worked_out_and_saved the_verdict_is_saved_and_printed_after_the_last_cell_that_counts", [("                append(out / VERDICT_FILE, verdict_entry(verdict))\n            say", "            say")]),
    # The packages.
    ("loaded packages not checked", "a_package_that_python_loads", [("    check_modules(software)\n", "")]),
    ("loaded version not compared", "a_package_that_python_loads", [("sound = module.__version__ == software[name]", "sound = True")]),
    ("folder not compared", "a_package_that_python_loads", [("            sound = sound and not own_folders.isdisjoint(above)\n", "")]),
    ("one package not looked at", "a_package_that_python_loads", [('    "quantile-forest": "quantile_forest",\n', "")]),
    ("packages checked after a file", "a_package_that_python_loads", [("    check_modules(software)\n", ""), ("    floor = floor_cells(floor_record, rules)\n    refit,", "    floor = floor_cells(floor_record, rules)\n    check_modules(software)\n    refit,")]),
    # The outputs.
    ("output 1 not hidden", "no_other_text_gets_out", [("    os.dup2(nowhere, 1)\n", "")]),
    ("output 2 not hidden", "no_other_text_gets_out", [("    os.dup2(nowhere, 2)\n", "")]),
    ("copies for child processes", "no_other_text_gets_out", [("os.set_inheritable(copy, False)", "os.set_inheritable(copy, True)")]),
    ("closed output not noticed", "an_output_that_is_closed_at_the_start", [("    if sys.__stdout__ is None or sys.__stderr__ is None:\n        raise OSError\n", "")]),
    ("closed errors not noticed", "an_output_that_is_closed_at_the_start", [("sys.__stdout__ is None or sys.__stderr__ is None", "sys.__stdout__ is None")]),
    ("closed output let through", "an_output_that_is_closed_at_the_start", [("        return NO_OUTPUTS\n", "        output, errors = 1, 2\n")]),
    ("one write", "an_output_that_takes_a_few_bytes_at_a_time", [("        rest = rest[written:]\n", '        rest = b""\n')]),
    ("nothing taken not noticed", "an_output_that_fails_in_a_line", [("        if not written:\n            raise OSError\n", "        if not written:\n            return\n")]),
    ("a sentence after a failed line", "an_output_that_fails_in_a_line an_output_that_nobody_reads", [("        self.over = True\n", "")]),
    ("a sentence after the last line", "a_failure_after_the_last_line_writes_nothing_more", [("        self.over = last\n", "        self.over = False\n")]),
    ("nothing ever ends it", "an_output_that_fails_in_a_line a_failure_after_the_last_line_writes_nothing_more", [("    if printer.over:\n        return NOT_PRINTED\n", "")]),
    ("sentence on standard output", "an_interrupt_ends_in_one_fixed_sentence", [('write_lines(errors, [f"stopped: {sentence}"])', 'write_lines(output, [f"stopped: {sentence}"])')]),
    ("lost sentence isn't caught", "a_refusal_that_cannot_be_printed", [("    with contextlib.suppress(BaseException):\n", "    with contextlib.suppress(ValueError):\n")]),
]
old = dict(harness.FAULTS)
harness.FAULTS = [(name, old[name]) for name in KEEP] + [(name, edits) for name, _, edits in NEW]
harness.EXPECTED = {name: tuple(f"test_{test}" for test in tests.split()) for name, tests in [*KEEP.items(), *((name, tests) for name, tests, _ in NEW)]}

if __name__ == "__main__":
    sys.exit(harness.main())
