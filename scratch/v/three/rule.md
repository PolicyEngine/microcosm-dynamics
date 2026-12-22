# How to read the scan's result

Written 22 December 2026, before any scan. **It treats some matches as chance, so it needs Fleet ops' yes first.**

## 1. What the scan can show

The scan looks in the held files for each sealed figure of two or more digits: as printed, rounded, moved by a thousand or as a fraction. It gives places, never figures. It can show that a file matches more than chance explains, but not that a file is clean. It misses figures in words, pictures or sums.

## 2. The rule

**Always a finding:** one full-precision match to a figure of five or more digits, not counting zeros at either end. The thousand and fraction forms count.

**Compared with chance:** every other match. The same scan runs on 299 made-up lists shaped like the real one, and each file gets three scores per list:

- **Spread:** how many different figures of three or four digits match at full precision.
- **Exact run:** the longest chain of neighbors in one table, along a row or down a column, that match at full precision in the same order. Each must be on the same line as the last or within the next two.
- **Any run:** the same, with rounded matches allowed.

Two-digit figures match almost everywhere, so only their order means anything.

## 3. From output to verdict

`scan_values.py` doesn't change. Three small new scripts need the same review: a builder (part 5), a runner and a reader. The runner is the one process. It runs this once per list, the real list last:

`python3.14 scan_values.py sources.txt targets.txt --list-all --report report.json`

Without `--list-all`, most two-digit matches have no location. A report may reach 100 MB, so made-up ones are deleted once scored.

**Save:** `pairs.csv`, written first, with each record's files and the sources its brief names; hashes of every script, list and held file; each run's exit code and summary; `scores.csv`; `cutoffs.csv`, hashed before the real list runs; the real report; `verdicts.csv`.

**One file**

1. Listed under `no_numbers` or `unreadable`: **not searched**.
2. Has an always-finding match: **finding**.
3. Otherwise, take each score's average and standard deviation for that file over lists 1–100 (divide by 100). Raise a deviation under 0.5 to 0.5.
4. The file's result is the highest of its three values of (score − average) ÷ deviation.
5. For each of lists 101–299, note the highest result of any file. The cutoff is the 10th highest of those 199.
6. Above the cutoff: **finding**. Otherwise: **no more than chance**.

**One record:** do the same with only its own files and sources. Its cutoff is the 2nd highest of its own 199. Any finding makes the record a finding. Failing that, any unsearched file makes it not searched. "No more than chance" clears that record, for those sources only.

Two people run the reader, and their verdicts must match. If a held file changes, a source can't be read, or `numbers_searched` differs from the builder's count, repeat the run with the same lists, never new ones.

| A clean set is flagged by | By design | In my trials |
|---|---|---|
| any file's cutoff | 5% for all files together | 10 of 78 sets |
| a record's cutoff | 1% each, up to 5% for five | 5 of 390 records |
| an always-finding match | not set | about 1 list in 4 |

The trials used invented files and 149 made-up lists. Together, a clean set would be flagged about two times in five. Real files will differ, so report the share of the 299 lists with an always-finding match.

## 4. Mistakes it can make

- **Missing a leak.** One or two copied short figures look just like chance. **The scan can't see them.** In trials, the file cutoff needed about five in a row in prose, four in a small table and six in a file full of numbers. A record's needed about one fewer in the first two. Twelve scattered through the full file went unseen.
- **Flagging a clean file.** Chance does it at the rates above. So can a file that lawfully holds the same fact, or a list of ages.

## 5. What the made-up lists need

Someone allowed to see the sealed file runs the builder, with a seed fixed beforehand. It reads each figure as printed, its report, table, row and column, and whether it's a percent. If any is missing, it stops. Then it:

1. Leaves out 0, 100 and one-digit figures, and counts them.
2. Writes a `.txt` file per table, one figure per line and no other number. Percents get their own files, which start with the word `percent`.
3. Makes 299 copies. Each row or column, whichever way has smaller average steps, moves by one random amount that keeps every digit count: between a tenth of a step and three steps in the first digit of its longest figures. Figures with different decimals move separately.
4. With under five possible moves, redraws the figures one by one, keeping first digits, equal figures and the table's range.
5. Writes the reader an index for each list, without figures: file, line, table, row, column, digit count, whether it's long, and a code that equal figures share.

Moving figures together keeps their smooth steps. In trials, redrawing each one flagged more clean sets: 13 of 48, against 8. The made-up lists sit close to the real figures, so they're sealed too.

## 6. What happens to a flagged file

- **Held:** the file, whatever was built from it, and any claim that its readers hadn't seen the figures. An unsearched file is held too.
- **Told:** Fleet ops and the file's owner, by file name and verdict. Line numbers stay with Fleet ops, since anyone with the file could read the figure from them.
- **Who looks:** nobody, until Fleet ops names one reader who has already seen the reports and doesn't build or judge the model. That reader sees only the matched lines and their sealed figures, and answers "copied", "another source" or "can't tell".
- **Release:** Fleet ops decides. "Can't tell" stays held. "Another source" still means readers saw the figure.
