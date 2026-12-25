# How to check and correct these builds

Other sessions have built the pieces beside this file, each on a branch `build/NAME` with a draft pull request. You've built none of them. You read each of yours once as somebody who wants to find what's wrong, and you repair what you find. An independent reviewer comes after you, and should find nothing that you could have found.

Read `README.md` beside this file first. Its rules for all pieces hold for you too: invented data only, no request to a government site, the closed files, and the two checks on GitHub that fail for a known reason. The pull requests stay drafts. You approve and merge nothing.

## For each piece, one after the other

1. **Is it there and finished?** `git fetch origin build/NAME`, and find its pull request. If the branch isn't there, or its last commit is less than 45 minutes old and the pull request says that work is missing, go on to the next piece and come back at the end. If it's still not finished then, finish it yourself by the brief, and say so.
   **If the brief ends with the section "Added on 24 December, after all pieces were read together", that change isn't in the branch yet.** Make it first, in a commit of its own, with a test that fails before it, and bring the pull request's text up to date. If it names a function that isn't on `master` yet, let the caller pass in what that function returns, or list in the pull request what the change waits for.
2. **Read the brief, and not the code yet.** Write at least six tests of your own from it: two of its worked cases, worked out again by hand from the law or formula that it quotes; one ordinary case that it doesn't name; one at a boundary (a first or last year, an age reached on a birthday, a value exactly on a line); one input that has to be refused; and one property over a few hundred drawn inputs. Run them.
3. **Now read the change, every line.** Look for:
   - a rule that differs from the brief or from the law that it quotes
   - an unknown that counts as zero or as "no", a person who gets lost between input and output, a year too many or too few
   - a refusal that the brief names and the code doesn't raise, or one that also catches ordinary people
   - a test that would pass with the code broken: plant five faults of your own, one at a time, and see which tests fail
   - an existing file that changed although the brief doesn't say so
   - a sentence in the pull request that isn't true, or claims more than the tests show
4. **Repair each fault in a commit of its own,** with a test that fails before it. Make the smallest change that's right. Don't restructure, rename or add features. If the brief itself is wrong or leaves two readings, change nothing: put the question into the pull request.
5. **Run** the piece's tests, your own, and the test files of the modules that it calls. Black at 79 characters, and Ruff.
6. **Add a section "Second check"** to the end of the pull request's description, above its last line, at most 150 words: what you checked, each fault that you found and repaired, how many of your five faults the tests caught before and after, and what stays open. If you found nothing, say what you tried.

Push after each step: this account may stop without a warning, and only what you pushed survives. If a piece's description has a "Second check" already, skip that part and make only the added change. Commit messages end with `Co-Authored-By: Claude Opus 5.6 <noreply@anthropic.com>`. Don't comment on pull requests or issues, and stop when your pieces are done. Don't wait for GitHub's checks: run the tests here, push, and stop.
