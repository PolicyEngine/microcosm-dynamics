# All new tables of the joined run in one small pull request

Five pages of this folder add tables or columns to `src/populace_dynamics/joined/yearly_table.py` (pull request 774) and to its test: `joined-lives-book.md`, `joined-price-group.md`, `joined-payments.md`, `joined-covered-pay.md` and `joined-pay-start-2024.md`. If each builder did that alone, all five would change the same lines. So this piece adds them all, once, and nothing else.

## What to build

1. Take the newest version of pull request 774's branch and start a branch `build/joined-tables` on it.
2. Read the part "What to build" of the five pages. Add every table, every column and every word list that they name to `TABLES`, `KEYS` and `WORDS`, and the group `pay_memory` from `joined-pay-start-2024.md`. Use their names, types and allowed words to the letter.
3. Add one good row for each new table to `ROWS` in `tests/joined/test_yearly_table.py`. There, `test_wrong_columns` takes `people` for a table that doesn't exist: let it ask for `nobody`.
4. No table is registered when a module is imported. No function changes, unless one of the five pages says so for these two files.

## If two pages differ

The same table can stand in two pages. Compare them column by column. If they differ in a name, a type or a word, take the page of the piece that **writes** the table, and list the difference under "Open" in the pull request, with both versions.

## Tests

- Each new table passes with its good row, and fails with a missing column, a wrong type and a word that isn't on its list.
- A key given twice is refused in each new table.
- All older tests of 774 pass unchanged, apart from the one named above.

## The pull request

A draft on 774's branch, title "Add the tables that the joined yearly run hands from piece to piece". Under 200 words, with a list of the tables and who writes and reads each. When 774 changes, merge its newest version.
