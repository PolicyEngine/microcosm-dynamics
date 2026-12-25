# Public sources instead of a closed audit: repairs after the outside review

Pull request 694 (look at it for the branch). It takes seven files off the main branch and puts a list of public sources in their place, `docs/design/mortality_group_sources.md`. The review is the newest comment there ("Agent review for Max"). It asked for changes: two serious points and six smaller ones. Text only; no program changes.

**Never open the seven files that the pull request deletes,** neither on the main branch nor in the history, and don't look for what they held. If a sentence of the review can't be settled without them, leave the sentence as it is and say so. Don't look up what any study found: this list is for people who must not know the results.

1. **Two titles say what the study found.** Name them neutrally, as the review proposes: author, series, number, date. Then read every title and every note in the list once more with this one question: could somebody guess a direction or a size from it? Do the same with file names and web addresses. Name what you changed only by its number in the list, here and in the pull request.
2. **Small survey cells.** The rule in section 4.3 of `mortality_groups_financing.md` has to be at least as strict as the one that it cites. Write:

   > Every published PSID cell carries its unweighted count. If any row for a characteristic rests on fewer than 100 people in the unweighted sample, every row for that characteristic is suppressed. In a column that shows a share of people, the share and its count are suppressed if the unweighted number behind it is 1 to 9. A share of zero may stand if the rows may. Further cells are suppressed wherever subtraction could give back a suppressed one, also across two tables or two releases. These rules hold for every file that reaches GitHub. A gate's record may set stricter limits, never looser ones.

   Both limits are SSA's (section 6 of the list). Check the example: rows of 99, 120 and 150 people without a total, and nothing may appear.
3. **Marital status.** Say that the list gives little on it, and add the review's leads, marked as unchecked: NCHS's report on deaths of adults by marital status for 2010 to 2017, the yearly death reports before 2023, and the public file of the National Longitudinal Mortality Study. Neutral names, no findings.
4. **"Fitted"** becomes "Planned use" where nothing has been fitted yet, and the entry on education says: fit on 2018 to 2022, 2010 to 2017 for checks.
5. **Ages 100 and over:** the published last interval gives no chance for single ages from 100 to 120, and the design has to say how it handles them.
6. **The dated note in the financing document:** the review's three sentences on what still comes first (section 3 of the review).
7. **The pointer** at the general disclosure rule goes to section 4.3.
8. **The description** names the three historical JSON files that keep their references, and the 160 lines in `.test_durations` that wait for the next refresh.

Afterwards compare the changed documents with the main branch once more: no other rule may have changed. The description stays under 300 words.
