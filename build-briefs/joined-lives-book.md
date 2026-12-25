# A month for every event, and the book of a run's lives

## 1. What it's for

Microcosm Dynamics is PolicyEngine's open-source dynamic microsimulation model of US retirement and disability benefits. Its yearly loop says in which **year** somebody dies, marries or recovers from a disability. The law pays by the **month.** This module gives each event its month, once, and turns the lives of a run into a **book.** The payment pieces learn about people from the book and from nowhere else, so two laws can be compared on the same lives. **No date that a law sets gets into it:** no 62nd birthday, no full retirement age, no month in which a disability benefit turns into a retirement benefit. Everybody is made up for now.

Pull request 740 has a first form (`scripts/joined_run_invented/`: `book.py`, `history.py` 103, `word` and `event_month` in `opening.py` 64 and 89). It knows no recoveries, departures, arrivals or partners without a row. Take the newest version of its branch.

## 2. What to build

`src/populace_dynamics/joined/lives_book.py`. Tables come from `joined/yearly_table.py` (pull request 774), months from `joined/run_calendar.py` (773). A month is 12 × year + month − 1.

**Three new tables.** Add them to `TABLES`, `KEYS` and `WORDS` of `yearly_table.py`, and one good row for each to `ROWS` in `tests/joined/test_yearly_table.py`. There `test_wrong_columns` takes `people` for a table that doesn't exist: let it ask for `nobody`. Change nothing else there, and nothing at all if the tables are in already.

| Table | Columns | Key |
|---|---|---|
| `people` | `person_id`, `birth_year`, `birth_month`, `birth_day` int64; `birth_date_drawn` bool; `sex` text; `weight` float64; `entry_kind` text; `parent_person_id`, `second_parent_person_id` Int64; `first_year` int64; `first_status` text; `first_reason` text?; `first_widowhood_year` Int64; `arrival_month`, `departure_month`, `death_month` Int64; `claim_plan` text?; `claim_age_months` Int64; `claim_at_fra` boolean | person |
| `disability_periods` | `person_id`, `start_month`, `award_month` int64; `end_month` Int64; `ended` text: "", recovery; `source` text: file, drawn, given | person, award month |
| `homes` | `person_id`, `year`, `household_id` int64 | person, year |

The words are the roster's. The three `first_…` columns hold `marital_status`, `no_link_reason` and `widowhood_year` of the person's first roster: a separated man whose wife has no row has no marriage in the book. A missing month means that it didn't happen.

**`Book`** (frozen): `people`, `disability_periods`, `homes`; `marriages` and `events`, as in `yearly_table.py`; `pay`, in the form of its table `past_pay`; `known_through`, December of the last closed year. It checks each table with `check_rows`, so an extra column is refused. `digest()` is a hash of all values that doesn't depend on the order of rows.

**`EventBook`** collects a run's events:

- `start(roster, *, groups, marriages, awards, past_pay, seed, draw=0)`: the first roster and the past. `groups` goes to `check_year`, here and in `close_year`.
- `add(kind, year, person_id, other_person_id=None, *, month=None, source=None) -> int` returns the month. Without `month` it's drawn, `source` "drawn"; with one, "given" unless the caller says "file". A wedding and a divorce name the other spouse, a birth the mother. All others name nobody. Add somebody's death or departure last.
- `add_rows(events) -> DataFrame`: a year's table `events`, months missing or given, in any order. It returns the table with its months.
- `close_year(roster, newcomers=None)`: the year's roster, after all its events. `newcomers` holds the roster's cells for whoever came in this year and left again.
- `flow_events(year) -> tuple[FlowEvent, ...]`: births, arrivals, deaths and departures with weights, for the earnings recorder (`open_population/events.py` 31 on the main branch).
- `book(through=None) -> Book`: up to a closed year, by default the last. What came later isn't in it.

**Three functions beside it:**

- `word(seed, kind, *people, year=None, draw=0) -> int` and `drawn_month(seed, kind, year, *people, draw=0, first=None, last=None) -> int`, see part 3.
- `events_from_2024(before, after) -> DataFrame` reads a year's events off two tables of the projection from 2024 (pull request 742), by column name and without an import. Dead: in `before` and not in `after`. `partner_death`: `partner_died_year` is this year and `before` has no `spouse_person_id`. Recovery: `di_recovery_year` is this year. Conversions aren't events. Months stay missing.
- `gives_back(book, rosters) -> int`: from the book alone, who lives here in December of each year, with birth date, sex, weight, parents, marital status, linked spouse, `widowhood_year`, an open period of disability (the roster's `di_entitled`, or a known `di_conversion_year`), plan, home and, where the book knows it, pay. It returns how many people and years it compared.

## 3. How it works

**The month.** `word` is the first eight bytes, as a number, of the sha256 of `joined_run|SEED|KIND|YEAR|PEOPLE`: people in rising order, no year if there's none. With `draw` above 0 SEED reads `10.1`. The month is first + word modulo the number of months open. For a whole year that's the month that #740 draws. Three kinds go by #740's words: a wedding is `marriage` and a divorce `divorce`, **each with both ids,** and a birth is `newborn` with the **mother's** id alone, so twins share a month. All others: their own name and the person's id.

**Which months are open:** those of the year, but

| Event | Not before |
|---|---|
| any | the month in which that person, or the mother, was born or arrived this year |
| wedding | a divorce of either one this year, or the death of either one's last spouse, `partner_death` too |
| award | the third month after an earlier period ended, because benefits go on for two months (42 U.S.C. 423(a)(1)) |
| death, departure | any other event of that person this year |

**Marriages.** One row for each side. A death ends both rows in the month of the **first** death of the two, a divorce in its own month. A departure ends nothing. Two marriages of the same two people stay two, with their gap: the law joins some of them, and another piece decides that.

**Disability.** A period starts five months before the award month, rule `BEGAN_FIVE_MONTHS_BEFORE_AWARD` (423(c)(2)), a constant whose text is its name in small letters. An award at most 60 months after the third month after a recovery needs no waiting, so that period starts in the award month, rule `NO_WAIT_WITHIN_FIVE_YEARS` (423(a)(1)(iii)). `end_month` is the month in which the disability ends, not the last paid one. A death or full retirement age leaves the row open: `death_month` and the birth date tell it.

**Everything else** in `people` is from the person's first roster, only the plan from the last. `homes` starts with the first roster. After the start a year's pay is the roster's `earnings`, origin "projected"; whoever died in the year has none. Where the roster has a column `earnings_domain` and it's false, nobody knows this pay: `labor` is missing, origin "unknown", note `outside_earnings_law`. Only the payment piece's stand-in reads `Book.pay`; later pieces take pay from the earnings recorder.

## 4. What it refuses

`JoinedRunError`; the detail counts, and names nobody. `start`, `close_year`: every code of `check_year`, `check_step` and `check_rows`. Besides:

| Code | When |
|---|---|
| `YEAR_ORDER`, `YEAR_NOT_CLOSED` | an event or a roster of another year than the next one; a book beyond the last closed year |
| `UNKNOWN_PERSON`, `OTHER_PERSON_WRONG` | nobody has this id; the other is missing, or there and not wanted |
| `EVENT_TWICE` | a second birth, arrival, death, departure, award or recovery of a person in a year |
| `WRONG_ORDER` | a given month outside the open ones; `add` for somebody, a birth's mother too, whose death or departure this year is in already |
| `AWARD_DURING_A_PERIOD`, `RECOVERY_WITHOUT_A_PERIOD` | – |
| `AWARD_MISSING`, `MARRIAGES_DISAGREE` | somebody disabled or converted at the start without an award; linked couples and open marriages differ, or the two sides of one |
| `EVENT_DISAGREES` | the roster's `di_award_year`, `di_recovery_year` or birth date and the events differ |
| `MARK_WITHOUT_A_DEATH`, `UNEXPECTED_CHANGE` | `events_from_2024`: `partner_died_year` is this year, and the linked spouse is still there; a new person, award, wedding or divorce |
| `FACTS_MISSING`, `BOOK_DISAGREES` | somebody came and left without cells; `gives_back` finds a difference |

## 5. Tests first: `tests/joined/test_lives_book.py`

**The first test that fails** is the table of months, before anything else exists. Seed 10, months by hand from the hash:

| Kind and year | Ids | Draw 0 | Draw 1 |
|---|---|---|---|
| death, 2025 | 1; 2 | July (24,306); December (24,311) | December; July |
| death, 2026 | 14 | October (24,321) | January |
| `partner_death`, 2026 | 16 | December (24,323) | September |
| recovery, 2026 | 5 | September (24,320) | February |
| birth, 2025; 2026; 2028 | mother 5 | March; May; July | – |
| wedding, 2026 | 4 and 8, in either order | August (24,319) | – |
| divorce, 2025; 2026 | 1 and 2, in either order | November (24,310); August (24,319) | – |

**The village** is that of `tests/joined/test_yearly_table.py`, with a wedding of 1 and 2 in June 1975 and an award of 7 in March 2019. Seed 10.

| Year | What happens | Right |
|---|---|---|
| 2025 | 2 dies; 5 has a daughter, 9 | December (24,311), and it ends both rows of 1 and 2; March, which becomes 9's `birth_month` |
| 2026 | 4 and 8 marry | August: one marriage, two rows |
| 2027 | 8 dies; 7 recovers | February (24,325) ends the marriage, "death"; January (24,324) ends 7's period, and now his plan counts |

`gives_back` compares 8 + 8 + 8 + 7 = 31.

Two other years 2025: **1 and 2 both die,** in July and December, and both rows end in July (24,306). Or 2 dies, and **his widow 1 marries 8** in the same year: only December (24,311) is open, the month of the death. Without the rule it's September, while 2 is alive.

**One man, number 7, seed 10,** disabled since an award in March 2019:

| Then | Periods |
|---|---|
| nothing | starts October 2018, open |
| recovers in April 2027 | ends April 2027 (24,327), "recovery" |
| and has a new award in March 2030 | a second one, starts March 2030 |
| or in July 2032, 60 months after July 2027; in August 2032 | starts July 2032; March 2032 |
| recovers in December 2027, award drawn for 2028 | open are March to December; it's November (24,346). In a whole year it would be September |
| reaches full retirement age in February 2029, and that year's roster has him as `di_converted` | one, from October 2018, still open, `ended` "" |
| never disabled before, award in January 2026 | starts August **2025,** not in the award's year as in #740 |

**More by hand:** twins: one month. 1 and 2 marry in January 1990, divorce in January 1996, marry again in January 1997 and divorce in January 2003: four rows, two marriages. A divorce of 1 in September 2026 and a wedding of 1 and 8 in that year: September, not January. #742's table in which a living husband's wife has `partner_died_year` of this year: `MARK_WITHOUT_A_DEATH`. Ids of 5.5: `WRONG_COLUMNS`.

**Independent,** with `pytest.importorskip("populace_dynamics.from_2024.families")`: the worked example of #742, run as in `test_the_projection_from_2024_to_2027`. Everybody was born on 2 July. Couples married in January 2000, awards of Carl, Dora and Frank in September 2020. Eleven events in three years, 75 people and years given back, 14 rows of marriages of which 12 ended, 3 periods of which 2 ended. With seed 10 Ada and Bert's marriage ends in July 2025. Carl turns 66 years and 10 months in 2026, and his period stays open.

**Independent,** if #740's `scripts/` are there: for 1,000 drawn years, kinds and ids `drawn_month` is `event_month`.

**Properties,** on 200 drawn histories of six years and up to 12 people, with every kind of event: the book gives back each December; shuffled rows of every table and of `add_rows` give the same `digest()`; another `draw` changes drawn months and nothing else; `book(through=Y)` is the book of a run that stopped at Y; nobody's marriage starts before the last one ended, and no two periods of one person share a month.

| Fault to plant | Test that catches it |
|---|---|
| the month comes from kind and year alone | the table of months |
| the later of two deaths ends the marriage | 1 and 2 both die |
| a divorce's month comes from one person's id | the table of months, in either order |
| a recovery leaves its period open | the one man; the worked example |
| the draw isn't in the hash | draw 1 |
| the period of a converted man gets an end | the one man in 2029 |

## 6. What it leaves out

- When a claim starts, and whether somebody is insured: the payment pieces ask that, month by month.
- What a year of birth, a second marriage or a recovery means for a benefit.
- Two births of one mother in December and the January after can happen.

**Before it:** pull requests 773 and 774.

**How to work.** Branch `build/lives-book` from `build/yearly-table` or, if that's merged, from the newest `master`. Push within ten minutes, then after each step. Tests first, then the code, then the faults one by one, each with the named test failing and passing again. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your tests and those of `joined/`, not the whole suite. Black at 79 characters, Ruff. Besides `yearly_table.py` and its test no existing file changes. Don't open or edit `scripts/first_estimates_birth_evidence.py` or `tests/tier_counts.json`: the owner adds the lines for new files before merging, and until then two GitHub checks fail for that reason alone. Invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md`, `paper/` or `benchmarks/`. If the law or this page leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. Leave out this page's own labels. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.
