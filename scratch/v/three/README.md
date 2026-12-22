# Three small scripts for reading the number scan

They do what `rule.md` says, and nothing about it is set here. Python 3.14, standard library only. Every number on this page is invented.

| Script | Who runs it | What it does |
|---|---|---|
| `build_lists.py` | someone allowed to see the sealed figures | writes 299 made-up lists and the real one |
| `run_scan.py` | the one process | scans the made-up lists, fixes and hashes the cutoffs, then scans the real list |
| `read_scan.py` | two people, one after the other. The whole run folder stays sealed, and only `verdicts.csv` may be passed on. Whoever opens the run folder or the scanned files is treated as having seen the figures. | writes `verdicts.csv`; the second run must match it |

```
python3.14 build_lists.py figures.json LISTS --seed N
python3.14 run_scan.py LISTS TRIAL records/*.csv --time-one
python3.14 run_scan.py LISTS RUN records/*.csv
python3.14 read_scan.py RUN
```

`LISTS`, `TRIAL` and `RUN` must be new folders. Keep all three sealed. `LISTS` holds the real figures, and so does `RUN/work` while the real list is scanned. The rest of `RUN` says where each match is, so anyone with the scanned files could read figures from it.

**Stopping a run.** Ctrl-C, an ordinary `kill`, a closed window or an error ends `run_scan.py` within seconds. It removes `RUN/work` and writes no `finished.json`. Run it again with the same lists and a new run folder. A `kill -9` or a power cut can't be caught. After one, delete `RUN/work` by hand, or all of `TRIAL` if it was a `--time-one` run.

**What the reader needs.** `read_scan.py` takes one folder, `RUN`, with the index and the scanned files' names in it. It never opens `LISTS`. It also hashes the scanned files, the sources and the scripts, and stops if one is missing or has changed. Both readings must use the same copy of the scripts because `hashes.csv` records their absolute paths.

**Ruled:** the reader keeps hashing the held files and the sources where they are, because `rule.md` asks for that and comes first.

**Two choices the rule makes:**

- 100.0 is left out like 100, because the scan compares by value and part 5 leaves out 100.
- The cutoff uses the highest result of any file, as part 3 says, even a file with an always-finding match in that made-up list.

**Spread.** Where a step has two readings, these scripts take the one that counts more. Part 2 compares every other match with chance. Apart from always-finding matches, spread counts each different figure matched at full precision with at least three digits, not counting zeros in front. Limiting spread to three or four printed digits would leave a figure like 43,210 out of that count even though its last zero keeps it out of the always-finding count.

## The sealed figures

One JSON file, UTF-8: a list with one row per figure. Every row needs all nine names, none of them blank.

| Name | What it is |
|---|---|
| `id` | a name for the row, used once |
| `value_text` | Up to 15 digits including decimals and zeros. Optional thousands commas, decimal point, one sign (`+`, `-` or `−`), one currency mark (`$`, `£` or `€`), a final `%` or `percent`, and one pair of parentheses around the figure. No footnote marks, dashes or scale words. |
| `report` | the report's name, the same as in the record tables |
| `table` | the table's name |
| `row`, `column` | the names of its row and column. One figure per cell. |
| `row_number`, `column_number` | where that row and column stand in the printed table: whole numbers from 1, not in quotes |
| `unit` | its unit. If it says `percent`, `per cent`, `pct` or `%`, the figure is a percent. |

**Count `row_number` and `column_number` on the printed table, blank cells included.** They alone set the order, so the rows of the file can come in any order. Neighbors are the next figures along a row or down a column that the scan searches for. Blank, unsealed and left-out cells between them are skipped. The same label can stand at two numbers, since labels repeat under different headings.

```json
[
  {"id": "a1", "value_text": "41.7", "report": "Harbor 2061", "table": "Table 3", "row": "2070", "column": "Rate", "row_number": 4, "column_number": 1, "unit": "percent of tolls"},
  {"id": "a2", "value_text": "$1,284,913", "report": "Harbor 2061", "table": "Table 3", "row": "2070", "column": "Tolls", "row_number": 4, "column_number": 2, "unit": "dollars"}
]
```

The builder stops at a missing or blank entry, a `value_text` that isn't one plain number, a repeated `id`, two figures with the same pair of numbers in one table, or a row or column number with two labels in one table. It gives the row's place in the file, not its contents.

When figures must be redrawn one by one, the builder draws once per value in a table, at the fewest decimals printed for it. For example, 10 and 10.0 can become 17 and 17.0.

## The record tables

One CSV per record. The file's name, without `.csv`, is the record's name.

```
kind,report,path,sha256
file,,/work/notes/tolls.md,<64 hex digits>
source,Harbor 2061,/work/reports/harbor-2061.pdf,<64 hex digits>
```

- `file`: a file to scan. Leave `report` empty.
- `source`: a report this record's brief names. `report` must match the sealed figures' `report`. The scan searches for that report's figures; the file at `path` is only hashed.

Use each file's own absolute path. Write the file name and every folder name exactly as the disk stores them, including capitals and accents. A link anywhere in the path, `..`, another spelling, a missing file or a changed hash stops the run before any scan.

The runner also checks each target for the five forms in [Forms that can hide or add a number](../tool/README.md#forms-that-can-hide-or-add-a-number). It stops with the path and the form even when the number might be harmless. Ordinary text such as `Table 3 - Percent of adults` can match a form, and the run can't continue with that file as it stands. Take the case to the team responsible for the rule and change neither the file nor the pattern.

## What a run leaves

`pairs.csv`, `real-index.csv`, `real-sources.json`, `hashes.csv`, `runs.csv`, `scores.csv`, `cutoffs.csv`, `cutoffs.sha256`, `real-report.json.gz`, and last `finished.json`, with the hash of each. `real-index.csv` gives the table, row and column of each line without its figure. `real-sources.json` gives the SHA-256 of each source text from the real zip in scan order. The runner checks each report's source and target hashes and hit counts. The reader repeats those checks for the real report and checks both file inventories. It refuses an unfinished or changed run, including one that still has `work`. The runner refuses lists made by a different `build_lists.py` and stops if the run folder exceeds 200,000,000 bytes after a list.

`pairs.csv` gives the file numbers in `scores.csv` and `cutoffs.csv`. For spread, exact run and any run in that order, `sums` gives the sum A of the first 100 scores. With B the sum of their squares, `squares` gives D = max(100B − A², 2500). For a score s, set x = 100s − A. Compare x × |x| / D with the cutoff's `signed_square` as exact fractions. Only a strictly greater value passes the cutoff. The decimal `cutoff` is rounded for display.

`verdicts.csv` has a row for each file against every source (`all files`), then each record's files against its own sources, then the record as a whole.

## Tests

`report.md` has the commands. All of them use invented figures only.

| File | What it does |
|---|---|
| `test_three.py` | tests the scripts, almost all of it in one Python process |
| `break_steps.py` | breaks each step on purpose and checks that a test fails. `break_tests.txt` says which tests run for which break. |
| `time_full.py` | times a full run on invented files of a realistic size |
| `stand_in.py` | runs the scan inside the tests' own process, and gives them an invented reading of the free disk |
| `pytest.ini` | keeps the tests from looking for settings elsewhere on the disk |

`break_steps.py` and `time_full.py` take a time limit in seconds and carry on when called again. They exit with 0 when done, 1 if something is wrong, 3 if there is more to do, and 4 if less than 40 GB is free.
