"""Plant one fault at a time in the bite check; the tests named for it have to fail."""
import sys

import bite_faults as harness

KEEP = {
    "margin E": "a_miss_in_each_arm_meets_the_check",
    "margin P": "a_miss_in_each_arm_meets_the_check",
    "margins swapped": "each_arm_uses_its_own_margin",
    "cells that don't gate count": "a_long_correlation_that_does_not_gate_cannot_pass",
    "strawman zero": "the_gap_of_a_percentile_is_a_log_ratio",
    "cells that may change are compared": "after_a_change_only_a_cell_on_the_list_may_differ",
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
    "strawman blamed always": "an_undefined_value_in_every_long_correlation_fails",
    "refit from another computer": "the_refits_record_has_to_name_this_computer",
    "amendment names a failure": "lost_cells_need_an_amendment",
    "fills' hashes printed": "it_prints_and_saves_its_commit_computer_and_files",
    "saved difference ignored": "a_difference_is_saved_before_its_cell",
    "failed check exits 0": "a_miss_in_another_cell_alone_does_not_pass",
    "lock without lifetime zeros": "every_required_cell_and_alternative_in_the_lock",
    "unlisted file of the floor build": "a_psid_file_of_the_floor_build_that_is_not_listed_refuses",
}
SAYS = """        gates, can_count = floor[name]["gates"], name in counts[arm]
        say(cell_text(cell, gates, can_count, page["fewest_shown"], result))
"""
MID = """        if not same:
            say(f"differs: {name}", last=True)
            return 3
"""
OUT = "    out = options.out_dir\n    out.mkdir()\n    sync_folder(out.parent)\n"
LISTED = '    require(\n        all(entry in files for entry in floor_record["files"]),'
DIFFERS = '        if not same:\n            save(DIFFERS_FILE, {"cell": name})\n'
SAVES = "        if not replay:\n            save(CELLS_FILE, cell)\n"
START = "    save(START_FILE, start)\n"
FIRST = "        for name in ALL_CELLS:\n            save(CELLS_FILE, replay.own[name])\n"
VERDICTS = "        for verdict in verdicts.values():\n            save(VERDICT_FILE, verdict_entry(verdict))\n"
#: name, tests, edits. The first group are older faults in their new places.
NEW = [
    ('miss at the margin', 'exact_five_fold_margin_in_every_judgment', [('beyond = abs(total) > ', 'beyond = abs(total) >= ')]),
    ("only positive gaps miss", "a_miss_in_each_arm_meets_the_check", [("beyond = abs(total) > ", "beyond = total > ")]),
    ("sum for mean", "arm_p_takes_the_mean_of_five_gaps", [("return float(total / len(pairs)), beyond", "return float(total), beyond")]),
    ("undefined folds left out", "an_undefined_value_does_not_cancel_a_miss_elsewhere", [("    if any(None in pair for pair in pairs):\n        return None, None\n", "    pairs = [pair for pair in pairs if None not in pair]\n    if not pairs:\n        return None, None\n")]),
    ("true value zero", "the_gap_of_a_percentile_is_a_log_ratio", [("if true <= 0 or value < 0:", "if true < 0 or value < 0:")]),
    ("ten people hidden", "a_cell_of_arm_p_with_1_to_9_people_is_not_shown", [("        and people < fewest\n", "        and people <= fewest\n")]),
    ("arm E hidden", "a_small_cell_of_arm_e_is_shown", [('        saved["cell"][0] == "P"\n        and people < fewest\n', "        people < fewest\n")]),
    ("empty share shown", "a_share_that_nobody_is_in_is_not_shown", [("and (people > 0 or gap is not None)", "and people > 0")]),
    ('small largest shown', 'a_failed_arms_largest_miss_from_a_small_cell_is_not_shown', [('            small = is_small(saved[cell], gap, page["fewest_shown"])\n', '')]),
    ('judged again, failure forgotten', 'a_changed_constant_can_only_turn_a_met_check_into_a_failed_one', [('judge_arm(arm, past.own, floor, page, past.failed)', 'judge_arm(arm, past.own, floor, page)')]),
    ('missing cell read as no miss', 'a_program_stopped_after_its_third_cell_starts_again', [('        if saved.keys() >= set(names)\n', ''), ('    for cell in page["can_count"][arm]:\n', '    for cell in [n for n in page["can_count"][arm] if n in saved]:\n')]),
    ("today's margin for old cells", 'earlier_cells_are_judged_by_the_rules_they_were_scored_under', [('failed = failures(cells, cells, page)', 'failed = failures(cells, cells, {**page, "margins": {a: RULES.margin(a) for a in "EP"}})')]),
    ("met check, changed program", "a_changed_program_may_run_a_met_check_again_with_an_amendment", [("        not unchanged or not past.finished,\n", "        not past.finished,\n")]),
    ("met check runs again", "a_check_that_was_met_has_nothing_left_to_run", [("        not unchanged or not past.finished,\n", "        True,\n")]),
    ("late file in arm P", "a_file_opened_after_an_arms_first_cell_stops_the_run", [("            check_opened(scorer, files)\n            cell = {", '            if arm == "E":\n                check_opened(scorer, files)\n            cell = {')]),
    ('printed before saved', 'a_cell_is_synced_before_it_is_printed', [(SAVES + MID + SAYS, SAYS + SAVES + MID)]),
    ("repeated keys", "a_record_that_is_not_plain_json_refuses", [("if len(page) != len(pairs):", "if False:")]),
    ("difference saved last", "a_difference_is_saved_before_its_cell", [(DIFFERS, ""), (SAVES, SAVES + DIFFERS)]),
    ('gaps compared, not values', 'one_changed_saved_value_stops_the_second_start', [('    return all(one[part] == other[part] for part in ("people", "values"))\n', '    return one["people"] == other["people"] and measure(one, None, 1.0) == measure(other, None, 1.0)\n')]),
    ("folder made too early", "a_file_that_is_missing_or_differs_refuses", [(OUT, "    out = options.out_dir\n"), (LISTED, "    options.out_dir.mkdir()\n" + LISTED)]),
    ('failed verdict line ignored', 'a_verdict_line_that_says_failed_is_enough', [('        if not verdict["met"]:\n            failed.add(arm)\n', '')]),
    ('verdict without its cells', 'a_folder_that_has_lost_saved_cells_refuses', [('        require(own.keys() >= set(page["can_count"][arm]), broken)\n', '')]),
    ("no empty cells file", "another_commit_before_any_cell_needs_no_amendment", [("    (out / CELLS_FILE).touch()\n    sync_folder(out)\n", "")]),
    ('judged again on carried cells', 'judging_again_uses_only_the_cells_the_start_has_scored', [('all(past.own.keys() >= set(n)', 'all(past.cells.keys() >= set(n)'), ('judge_arm(arm, past.own, floor, page, past.failed)', 'judge_arm(arm, past.cells, floor, page, past.failed)')]),
    ('failed check starts again', 'a_check_that_failed_never_starts_again', [('    require(replay or not failed, FAILED_BEFORE)\n', '')]),
    ("verdict at the arm's end", "the_verdict_is_saved_and_printed_after_the_last_cell_that_counts", [("(counts[arm] or CELLS[arm])[-1]", "CELLS[arm][-1]")]),
    # The builder's nineteen, planted again without looking at its edits.
    ("1 floats, not fractions", "exact_five_fold_margin_in_every_judgment", [("total = sum(Fraction(value) - Fraction(true) for value, true in pairs)", "total = Fraction(math.fsum(value - true for value, true in pairs))")]),
    ('3 people not compared', 'a_changed_count_cannot_uncover_a_saved_gap', [('for part in ("people", "values"))', 'for part in ("values",))')]),
    ('4a two copies not compared', 'two_saved_copies_must_agree_even_without_the_marker a_carried_cell_and_a_new_one_must_agree', [('            name in allowed or is_same(cell, own[name])\n', '            True\n')]),
    ("5 no verdict needed", "a_revised_partition_cannot_finish_an_unjudged_arm", [('past.judged.keys() == {"E", "P"},', 'True,')]),
    ("6a warnings pass", "scorer_output_stays_private_and_warnings_stop_the_run", [('warnings.simplefilter("error")', 'warnings.simplefilter("ignore")')]),
    ("6b nothing hidden", "scorer_output_stays_private_and_warnings_stop_the_run no_other_text_gets_out", [("    os.dup2(nowhere, 1)\n    os.dup2(nowhere, 2)\n", "")]),
    ('7a no start only prints', 'a_stop_before_the_last_cell_prints_again_without_scoring', [('len(past.own) == len(ALL_CELLS)', 'False')]),
    ('7b saved verdict not used', 'a_saved_failure_stands_when_printing_again', [('arm, replay.own, floor, page, replay.failed\n', 'arm, replay.own, floor, page\n')]),
    ("8 a fill not opened", "the_scorer_must_open_both_fills_before_any_cell", [('all(f in opened for f in checked if f[0] == "fill")', "True")]),
    ("9 amendment's hash dropped", "given_names_and_hashes_the_source_and_amendment_separately", [('given["amendment_sha256"] = amendment_hash', 'given["amendment_sha256"] = None')]),
    ("10 removed within its limit", "a_removed_correlation_must_have_exceeded_its_limit", [("        and (not removed or not numeric or tau > limit)\n", "")]),
    ("11 folders not synced", "each_new_entry_syncs_its_parent", [("        os.fsync(fd)\n", "        pass\n")]),
    ("12a another pandas", "the_six_registered_software_versions", [('("pandas", "3.1.1")', '("pandas", "3.0.0")')]),
    ("12c a file nobody checked", "an_unchecked_fill_stops_the_run_before_a_statistic", [("        opened <= checked,\n", "        True,\n")]),
    # A start that only prints.
    ("first line doesn't say so", "a_start_that_only_prints_says_so_in_its_first_line", [('        source += ", prints only"\n', '        pass\n')]),
    ("start file doesn't say so", "a_start_that_only_prints_says_so_in_its_first_line", [('given["prints_only"] = bool(replay)', 'given["prints_only"] = False')]),
    ("cells saved as they are printed", "a_start_that_only_prints_may_stop_and_start_again", [(FIRST, ""), ("        if not replay:\n            save(CELLS_FILE, cell)\n", "        save(CELLS_FILE, cell)\n")]),
    ("verdicts not saved first", "a_start_that_only_prints_may_stop_and_start_again", [(VERDICTS, "")]),
    ("start file first", "a_start_that_only_prints_saves_its_start_file_last", [("    if replay:\n" + FIRST, START + "    if replay:\n" + FIRST), (VERDICTS + START, VERDICTS)]),
    ("worked-out verdict not saved", "the_verdict_is_saved_and_printed_after_the_last_cell_that_counts", [('                save(VERDICT_FILE, verdict_entry(verdicts[arm]))\n', '')]),
    ("arm E's failure forgotten", "a_miss_in_one_arm_does_not_pass_the_other", [("met = all(verdict.met for verdict in verdicts.values())", 'met = verdicts["P"].met')]),
    ('saved met believed', 'a_saved_met_that_its_cells_contradict_is_not_believed', [('arm, replay.own, floor, page, replay.failed\n            )', 'arm, replay.own, floor, page, replay.failed\n            )._replace(met=replay.judged.get(arm, arm not in replay.failed))')]),
    # An earlier start against the floor's record.
    ('record not compared', 'a_damaged_record_cannot_hide_a_failure every_saved_tolerance_is_the_floors', [('        all(c["tau"] == floor[name]["tau"] for name, c in past.cells.items())\n        and all(floor[name]["gates"] for name in names)\n        and (old == page or not same_program),\n', '        True,\n')]),
    ('saved tolerance not compared', 'a_damaged_record_cannot_hide_a_failure every_saved_tolerance_is_the_floors', [('        all(c["tau"] == floor[name]["tau"] for name, c in past.cells.items())\n        and all(floor', '        all(floor')]),
    ("a list with a cell that doesn't gate", 'a_name_that_does_not_gate_cannot_be_on_a_list', [('        and all(floor[name]["gates"] for name in names)\n', '')]),
    ('other margins, same program', 'an_unchanged_program_has_the_same_rules', [('(old == page or not same_program)', '(old["can_count"] == page["can_count"] or not same_program)')]),
    ('other lists, same program', 'an_unchanged_program_has_the_same_rules a_damaged_record_cannot_hide_a_failure', [('(old == page or not same_program)', '(old["margins"] == page["margins"] or not same_program)')]),
    ("today's rules not applied", 'after_a_change_failing_by_either_rule_is_enough a_shorter_list_today_judges_the_old_cells_too a_saved_gap_on_todays_margin_is_no_miss a_damaged_record_cannot_hide_a_failure', [('    failed = past.failed | failures(past.cells, floor, page)\n', '    failed = past.failed\n')]),
    ('old margins today', 'after_a_change_failing_by_either_rule_is_enough a_saved_gap_on_todays_margin_is_no_miss', [('failures(past.cells, floor, page)', 'failures(past.cells, floor, {**page, "margins": old["margins"]})')]),
    ('kind of gap not compared', 'a_saved_cell_has_its_own_kind_of_gap', [('has_its_pairs(name, cell["values"]) and cell["gap"] == gap_kind(\n        name\n    )\n', 'has_its_pairs(name, cell["values"])\n')]),
    ("the other arm's list", 'a_miss_in_each_arm_meets_the_check', [('in rules.long(arm)\n', 'in rules.long("E")\n')]),
    ('refit may differ here', 'another_fill_on_the_same_computer_refuses', [('moved and (f[0] == "fill" or f[:2] == ("record", REFIT_NAME))', '(f[0] == "fill" or f[:2] == ("record", REFIT_NAME))')]),
    ('seen cells forgotten', 'another_computer_and_another_commit_together', [('past.cells.keys() | set(past.start["cells_seen"])', 'past.cells.keys()')]),
    ('old rules not applied', 'after_a_change_failing_by_either_rule_is_enough earlier_cells_are_judged_by_the_rules_they_were_scored_under', [('failed = failures(cells, cells, page)', 'failed = set()')]),
    ('own cells alone today', 'a_shorter_list_today_judges_the_old_cells_too', [('failures(past.cells, floor, page)', 'failures(past.own, floor, page)')]),
    ('small cells left out of the verdict', 'a_miss_in_a_small_cell_still_counts after_a_change_a_small_cells_miss_still_counts', [('        met = met or bool(beyond)\n', '        met = met or bool(beyond) and not is_small(saved[cell], gap, page["fewest_shown"])\n')]),
    ("given folder's name of two words", 'the_given_name_must_print_as_one_word', [('    require(plain_name(options.earlier.name), ONE_WORD)\n', '')]),
    ('pairs of a saved cell not counted', 'cells_that_no_program_here_would_save_are_refused', [('has_its_pairs(name, cell["values"]) and cell', 'cell')]),
    ('saved cells in any order', 'cells_that_no_program_here_would_save_are_refused', [('    require([c["cell"] for c in scored] == ALL_CELLS[: len(scored)], broken)\n', '')]),
    ('output folder of two words', 'the_output_folders_name_must_print_as_one_word', [('    require(plain_name(out_dir.name), ONE_WORD)\n', '')]),
    ("every file in the folder", "another_file_in_the_earlier_folder_is_left_out", [("for name in (START_FILE, CELLS_FILE, VERDICT_FILE, FINISHED_FILE)\n", "for name in sorted({p.name for p in folder.iterdir()} | {START_FILE, CELLS_FILE})\n")]),
    # The packages.
    ("loaded packages not checked", "a_package_that_python_loads", [("    check_modules(software)\n", "")]),
    ("loaded version not compared", "a_package_that_python_loads", [("sound = module.__version__ == software[name]", "sound = True")]),
    ("folder not compared", "a_package_that_python_loads", [("            sound = sound and not own_folders.isdisjoint(above)\n", "")]),
    ("one package not looked at", "a_package_that_python_loads", [('    "quantile-forest": "quantile_forest",\n', "")]),
    ("packages checked after a file", "a_package_that_python_loads", [("    check_modules(software)\n", ""), ("    floor = floor_cells(floor_record, rules)\n    refit,", "    floor = floor_cells(floor_record, rules)\n    check_modules(software)\n    refit,")]),
    # The outputs.
    ("output 1 not hidden", "no_other_text_gets_out", [("    os.dup2(nowhere, 1)\n", "")]),
    ("output 2 not hidden", "no_other_text_gets_out", [("    os.dup2(nowhere, 2)\n", "")]),
    ('torn line kept', 'a_torn_last_line_is_ignored_and_another_broken_line_refuses', [('        with contextlib.suppress(ValueError):\n            json.loads(last)\n            rows.append(last)\n', '        if last:\n            rows.append(last)\n')]),
    ('a last line without its line end dropped', 'a_last_line_without_its_line_end_counts a_last_line_can_break_off_anywhere', [('        with contextlib.suppress(ValueError):\n            json.loads(last)\n            rows.append(last)\n', '')]),
    ('a changed last line without its line end dropped', 'a_changed_last_line_without_its_line_end_is_refused', [('        with contextlib.suppress(ValueError):\n            json.loads(last)\n            rows.append(last)\n', '        with contextlib.suppress(ValueError):\n            json.loads(last)\n            if json.loads(last)["seal"] == seal_of(name, json.loads(rows[-1])["seal"], json.loads(last)["saved"]):\n                rows.append(last)\n')]),
    ('no seal checked', 'a_changed_line_is_refused edited_values_cannot_undo_a_failure edited_values_and_verdict_cannot_undo_a_printed_failure a_name_on_the_old_list_cannot_hide_a_failure an_edited_true_value_cannot_undo_a_failure an_edited_tolerance_and_verdict_cannot_be_judged_again', [('        require(line["seal"] == seal_of(name, before, line["saved"]), broken)\n', '')]),
    ("the start file's seal not checked", 'a_changed_line_is_refused a_name_on_the_old_list_cannot_hide_a_failure', [('        require(line["seal"] == seal_of(name, before, line["saved"]), broken)\n', '        fits_it = line["seal"] == seal_of(name, before, line["saved"])\n        require(fits_it or name == START_FILE, broken)\n')]),
    ("the verdicts' seals not checked", 'a_changed_line_is_refused', [('        require(line["seal"] == seal_of(name, before, line["saved"]), broken)\n', '        fits_it = line["seal"] == seal_of(name, before, line["saved"])\n        require(fits_it or name == VERDICT_FILE, broken)\n')]),
    ('a seal without the one before it', 'the_seals_of_a_whole_run_worked_out_again verdicts_in_another_order_are_refused a_file_of_another_start_is_refused', [('json.dumps([name, before, value],', 'json.dumps([name, value],')]),
    ("a seal without the file's name", 'the_seals_of_a_whole_run_worked_out_again', [('json.dumps([name, before, value],', 'json.dumps([before, value],')]),
    ("cells that don't follow from the start file", 'a_file_of_another_start_is_refused', [('        saved, seal = [], first\n', '        saved, seal = [], ""\n'), ('        seal_of(START_FILE, "", start),\n    )\n', '        "",\n    )\n')]),
    ('a print-only start with fewer cells', 'a_start_that_only_prints_has_every_cell', [('        not start["given"]["prints_only"] or len(own) == len(ALL_CELLS), broken\n', '        True, broken\n')]),
    ('earlier starts forgotten', 'every_start_names_the_files_of_all_before_it', [('            *start["given"]["starts"],\n', '')]),
    ('a failed check that counts as true', 'a_check_counts_as_what_it_says', [('        return self.met\n', '        return True\n')]),
    ("copies for child processes", "no_other_text_gets_out", [('fcntl.fcntl(1, fcntl.F_DUPFD_CLOEXEC, 200)', 'fcntl.fcntl(1, fcntl.F_DUPFD, 200)'), ('fcntl.fcntl(2, fcntl.F_DUPFD_CLOEXEC, 200)', 'fcntl.fcntl(2, fcntl.F_DUPFD, 200)')]),
    ("private copies at low numbers", "a_log_stream_whose_descriptor_is_closed", [('fcntl.fcntl(1, fcntl.F_DUPFD_CLOEXEC, 200)', 'fcntl.fcntl(1, fcntl.F_DUPFD_CLOEXEC, 3)'), ('fcntl.fcntl(2, fcntl.F_DUPFD_CLOEXEC, 200)', 'fcntl.fcntl(2, fcntl.F_DUPFD_CLOEXEC, 3)')]),
    ("closed output not noticed", "a_file_that_took_the_number_of_an_output", [("    if sys.__stdout__ is None or sys.__stderr__ is None:\n        raise OSError\n", "")]),
    ("closed errors not noticed", "a_file_that_took_the_number_of_an_output", [("sys.__stdout__ is None or sys.__stderr__ is None", "sys.__stdout__ is None")]),
    ("closed output let through", "an_output_that_is_closed_at_the_start", [("    except OSError:\n        return NO_OUTPUTS\n", "    except OSError:\n        output, errors = 1, 2\n")]),
    ('other descriptors let through', 'another_descriptor_that_leads_to_an_output', [('            raise SharedOutput(descriptor)\n', '            pass\n')]),
    ('descriptor 0 let through', 'another_descriptor_that_leads_to_an_output', [('descriptor not in (1, 2) and', 'descriptor > 2 and')]),
    ('output 1 alone looked at', 'another_descriptor_that_leads_to_an_output', [('    outputs = file_of(1), file_of(2)\n', '    outputs = file_of(1), file_of(1)\n')]),
    ('output 2 alone looked at', 'another_descriptor_that_leads_to_an_output', [('    outputs = file_of(1), file_of(2)\n', '    outputs = file_of(2), file_of(2)\n')]),
    ('only low numbers', 'another_descriptor_that_leads_to_an_output', [('for descriptor in map(int, os.listdir("/dev/fd")):', 'for descriptor in range(64):')]),
    ('device alone compared', 'a_miss_in_each_arm_meets_the_check', [('return about.st_dev, about.st_ino', 'return about.st_dev, 0')]),
    ('unreadable list let through', 'descriptors_that_cannot_be_read', [('    outputs = file_of(1), file_of(2)\n', '    outputs = file_of(1), file_of(2)\n    try:\n        os.listdir("/dev/fd")\n    except OSError:\n        return os.dup(1), os.dup(2)\n')]),
    ('unreadable descriptor let through', 'descriptors_that_cannot_be_read', [('            if error.errno != errno.EBADF:\n                raise\n', '            assert error.errno is not None\n')]),
    ('no sentence for a shared output', 'another_descriptor_that_leads_to_an_output a_log_handler_with_its_own_copy', [('            write_lines(2, [f"stopped: {sentence}"])\n', '')]),
    ("one write", "an_output_that_takes_a_few_bytes_at_a_time", [("        rest = rest[written:]\n", '        rest = b""\n')]),
    ("nothing taken not noticed", "an_output_that_fails_in_a_line", [("        if not written:\n            raise OSError\n", "        if not written:\n            return\n")]),
    ("a sentence after a failed line", "an_output_that_fails_in_a_line an_output_that_nobody_reads", [("        self.over = True\n", "")]),
    ("a sentence after the last line", "a_failure_after_the_last_line_writes_nothing_more", [("        self.over = last\n", "        self.over = False\n")]),
    ("nothing ever ends it", "an_output_that_fails_in_a_line a_failure_after_the_last_line_writes_nothing_more", [("    if printer.over:\n        return NOT_PRINTED\n", "")]),
    ("sentence on standard output", "an_interrupt_ends_in_one_fixed_sentence", [('write_lines(errors, [f"stopped: {sentence}"])', 'write_lines(output, [f"stopped: {sentence}"])')]),
    ("lost sentence isn't caught", "a_lost_sentence_raises_nothing", [("        return NOT_PRINTED\n    with contextlib.suppress(BaseException):\n", "        return NOT_PRINTED\n    with contextlib.suppress(ValueError):\n")]),
]
old = dict(harness.FAULTS)
harness.FAULTS = [(name, old[name]) for name in KEEP] + [(name, edits) for name, _, edits in NEW]
harness.EXPECTED = {name: tuple(f"test_{test}" for test in tests.split()) for name, tests in [*KEEP.items(), *((name, tests) for name, tests, _ in NEW)]}

if __name__ == "__main__":
    sys.exit(harness.main())
