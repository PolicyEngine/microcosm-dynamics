# Count each woman's earlier births from her own children at home

## 1. What it's for

Live fertility (`open_population/live_fertility.py`) draws births by a woman's age and number of earlier births, and stops without that number. Its `ParitySeed` accepts the method `own_children_in_household`, but nothing counts those children. After this pull request, one survey year gives each woman her own children at home or a named reason why they're unknown.

## 2. What to build

`src/populace_dynamics/open_population/own_children.py`, for `docs/design/open_population.md` §3.1 and §5.4. Files without a folder are in `open_population/`.

**`OwnChildrenRule(couples, source)`**: frozen, no defaults, `source` a `ConventionSource` (`conventions.py`). `relationship` ties a child only to the reference person, and that person to her or his own parents. If only a linked parent's wife or partner can be the mother, `couples`, a new enum `CoupleChildren`, leaves her count unknown (`RECORDED_PARENT_ONLY`) or gives her the child (`WOMAN_OF_THE_COUPLE`).

**`count_own_children(persons, start_ages, rule) -> OwnChildren`.** `persons` is a whole survey year from `AcsYear.persons` (`acs_reader.py`), with `household`, `person_number`, `sex`, `person_weight`, `relationship` and `marital_status`. `start_ages` is each row's age from `attained_ages` (`acs_bridge.py`), the same draw that builds the roster; -1 means not yet born. Count before anybody is dropped: an immigrant's child born here is hers too.

1. `household_links(persons)` (`acs_bridge.py`) gives each person's linked parents, spouse and partner by row position, each link's status, and `stratum`. A child below has a start age of 0 or more.
2. The gap, a woman's start age less the child's, must be at least `FERTILITY_AGE_LO`, 15 (`models/family_transitions/components/fertility.py`). It has no upper limit: a woman over 49 can be a possible mother.
3. Possible mothers are the women with such a gap among the child's linked parents and their linked spouses or partners. If there are two, both counts are unknown. If the only one is a linked parent, the child is hers, unless a woman with such a gap is recorded as her spouse or partner and that link is `unknown`: then both counts are unknown. If the only one is a linked parent's spouse or partner, `couples` decides.
4. If nobody is possible or `couples` leaves her open, any other woman in the household with such a gap may be the mother, so her count is unknown. Exempt are a child whose `parent_link` is `not_in_household`, and the reference person and a linked spouse, because `child` lists all their children at home. Through the links, a woman is never the mother of her own spouse or partner, of her child's spouse or partner, of her child's child, or of somebody who shares a linked parent with her.
5. Somebody tied as a child to her, or to her linked spouse or partner, is no earlier birth if not yet born or at a gap under 15. Count them in `ties_not_yet_born`, else `ties_too_close`, both missing for men.

`OwnChildren` is frozen, with `people`, `rule` and `gaps`. `people` has a row per person in the order of `persons`: `household`, `person_number`, `person_weight`, `start_age`, `status`, `own_children` (nullable `Int64`) and step 5's columns. The first status that fits:

|Status|Who|`own_children`|
|-|-|-|
|`male`||missing|
|`not_yet_born`|age -1|missing|
|`past_birth_ages`|over `FERTILITY_AGE_HI`, 49|missing|
|`under_birth_ages`|under 15|0|
|`group_quarters`|`stratum` not `household`|missing|
|`two_possible_mothers`|step 3|missing|
|`possible_child`|steps 3, 4|missing|
|`counted`|the rest|0 or more; 0 means none at home, not none ever|

**`coverage(counts)`** takes an `OwnChildren` and has a row per `status` and `age_group` (`unborn`, `under_15`, `15_19` to `45_49`, `50_and_over`), with `women`, `weight` and `weighted_children`. Empty cells read 0, and men have no rows. `weighted_children` is missing, never 0, for a status that gives no count.

**`gaps`** is the constant `OWN_CHILDREN_GAPS`, each name with a direction and a sentence. Too low: `left_home`, `died`, `lives_elsewhere`, `birth_before_15`. Too high: `step_or_adopted` (gap 15 or more). Either: `couple_rule`.

**`own_children_seed(counts, person_ids) -> ParitySeed`** takes a table of `household`, `person_number` and `person_id`, and leaves out missing IDs and counts. Its `source` is `rule.source`.

## 3. What it refuses

Subclasses of `OpenPopulationError` (`errors.py`), each with a `code`. `InvalidHousehold` from `household_links` passes through.

- `InvalidOwnChildrenRule`: a malformed rule.
- `InvalidOwnChildrenInput`: a missing column; a sex other than `female` or `male`; a weight that's negative or not finite; start ages other than a whole number from -1 up for each row; in the seed, a repeated person or ID, or somebody outside `people`.

## 4. Tests, written first: `tests/open_population/test_own_children.py`

A letter is a household; then come relationship, sex with start age, and weight (`R` reference person, `S` spouse, `P` unmarried partner, `C` child, `T` the reference person's parent, `O` other member):

```
A1 R F34 100   A2 S M36 90   A3 C F7 80   A4 C M0 70
B1 R M50 60    B2 S F41 50   B3 C M12 40  B4 C M30 45
C1 R F48 30    C2 C F20 35   C3 O F1 25
D1 R M30 20    D2 P F29 22   D3 C M3 24   D4 O M6 26
E1 R F35 10    E2 S F33 11   E3 C M5 12
G1 R F45 15    G2 O M22 16   G3 C F-1 17
J1 R M25 6     J2 S F24 42   J3 T F48 44
K1 R M45 9     K2 C F20 7    K3 C M3 4
```

Add F1, a `noninstitutional_resident`, F19, 5, and H1, R F60 8. The couples in A, B, E and J are married, all others never married.

1. **Recorded parent only.** A1 has 2; C1 and J3 have 1; G1, J2, K2, A3 and C3 have 0. B2, C2 and D2 are `possible_child`, E1 and E2 `two_possible_mothers`, also if E2 is recorded as never married. `coverage` gives, counted: 6 women, weight 238, 274 weighted children; `possible_child`: 3 women, 107.
2. **Woman of the couple.** B2 has 1; B4, 11 years younger, is too close. Counted: 7 women, 288, 324. `possible_child`: 2 women, 57. D4 may be D2's, so she stays unknown.
3. **Seed.** Case 2, IDs for all but A4 and G3. On a roster of 2013 (`birth_year` 2013 less start age) with chances of 1 for birth decades 1960 to 1990 and draws of 0.5, `LiveRosterFertility.generate_events` for 2014 stops with `ParitySeedMissing`. With `out_of_domain_fertility` true for C2, D2, E1, E2 and F1, it gives births of order 3 (A1), 2 (B2, C1, J3) and 1 (G1, J2, K2).

**Properties,** on 200 drawn files of eight households, `numpy.random.default_rng(20261224)`:

- A count known under the first rule is the same under the second. A household's counts sum to at most its people with a linked parent.
- Shuffled rows change nothing. An added `other_member` of age 0 only turns counts into `possible_child`, never a reference person's or linked spouse's.

**Independent comparison.** The generator calls nothing from the package. It draws births and each child's fate (at home, left, died, elsewhere), adds stepchildren, same-sex couples, the reference person's mother, grown daughters and children recorded as `other_member`, and writes only ties to the reference person. Age ranges by household type fix whose count those ties leave open. Under the second rule, exactly those women are unknown, and each counted woman has births - left - died - elsewhere + stepchildren at a gap of 15 or more. At least 200 women must be counted and 100 unknown.

**Faults, a named test each:** B2 reads 0 under the first rule; E3 counts for both women; the unborn G3 counts (G1 reads 1); J3 is unknown because of her son's wife; K2 is unknown because of her brother; D2 enters the seed as 0.

## 5. What it must not touch

Existing files stay as they are: those under `src/populace_dynamics` are sealed unless `POST_REVIEW_SOURCE_EXCLUSIONS` in `scripts/first_estimates_birth_evidence.py` lists them. Don't edit that script or `tests/tier_counts.json`: the owner adds both lines before merging, and until then two GitHub checks fail for that reason alone.

## 6. What stays open

- **The method.** `docs/design/open_population_op0_1.md` recommends a 2012 survey's children ever born instead. The owner chooses, and picks the rule for couples. `gaps` gives directions, not sizes.
- **Subfamilies.** The survey's subfamily fields `SFN` and `SFR` (same note) might settle women such as a daughter with her own child. This piece doesn't read them.
- **The code map** isn't registered. `child` must hold the reference person's biological, adopted and stepchildren, and `other_member` grandchildren, foster children and a partner's children.
- **Where it fits.** A national start, built separately, will supply `person_ids`; don't wait for it. Arriving immigrants get new IDs, so their counts go onto the donors by `household` and `person_number` first.

**How to work.** Branch from `master`. Python 3.14, NumPy, pandas, pytest; no new dependency. Run your new tests and the test files of the modules that you call, not the whole suite. Format with Black at 79 characters and Ruff. Use invented data only: no survey file, no download, no result of the project's own comparisons, and don't open `runs/`, `gates.yaml`, `docs/analysis/`, `docs/parity-ledger.md` or `paper/`. If the law, a table or this brief leaves two readings, take none: raise a named refusal, and list the question in the pull request. Open a draft pull request with a plain title of at most ten words, and a description of at most 250 words: what it does, what it refuses, how it was tested with the numbers, what stays open, and which AI model wrote it. It needs an independent review before it merges, so leave it a draft and stop when its tests pass.
