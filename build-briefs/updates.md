# Three small updates to checked pieces

The pieces are built and checked. A plan has since looked at all pieces together and found places where one would take or give the wrong thing at its edge. For each piece, make exactly the change below. `build-briefs/README.md` holds the rules for code, tests and data.

For each one: read the module and its tests on its branch. Write the test first and see it fail. Plant one fault of your own that a named test catches. Run the piece's tests and those of the modules that it calls, then Black at 79 characters and Ruff. Push. Then bring the pull request's text up to date: the number of tests, and one sentence where the text states the rule. Leave out the history of versions, and leave the pull request a draft.

## 1. `earnings-record`, pull request 746, branch `build/earnings-record`

`weight` is an `int` or a `Fraction` of 0 or more. Today the module refuses a weight of 0. Somebody of weight 0 stays in `rows` and adds nothing to a sum. A Boolean, a float, a negative number and a missing weight are refused by name. A share over a group whose weights add up to 0 has no value and says why; it isn't 0.

## 2. `earnings-growth-score`, pull request 745, branch `build/earnings-growth-score`

`people_reference`, `people_candidate` and `min_people` count different respondents, not rows of drawn people. If a set's rows have the column `source_person_id`, that column says who a respondent is; otherwise `person_id` does. In a set of drawn careers one respondent can stand behind ten people, and ten copies are no evidence of ten careers. Weights and the statistics themselves stay as they are. A column `source_person_id` with a missing value is refused by name. Show it with a set in which 40 rows come from 4 respondents and `min_people` is 10.

## 3. `death-checks`, branch `build/death-checks`, no pull request yet

Two changes:

- **One footing.** In `disabled_worker_deaths_check.py` the rate `moved` is the study's rate times everybody's chance in the year over everybody's chance in 2000. Both chances have to be on one footing: either both are for people of age x on 31 December, or both are for people exactly x years old. The caller says for each table which one it is, without a default, and a mix is refused as `footing_differs`. The 2000 table inside `DIEntitlementRates` is by exact age. Pull request 756 adds `last_birthday_chance`, which converts a table from exact age to age at the last birthday; it isn't on the main branch yet, so let the caller pass in the converted 2000 table and don't build the conversion here. The hand numbers for `moved` in the tests belong to exact ages: keep them, and say so there. `scripts/report_disabled_worker_deaths.py` uses exact ages on both sides and says so in its output.
- **People who come in during a year.** In `projected_deaths_check.py`, whoever got the year's chance of dying counts in that year, whole. The loop adds arrivals before that year's mortality step, so they count in the year they arrive. Say this in the module's text and prove it with a case: 100 people at the start of the year and 20 arrivals of the same age and sex, with 12 deaths at a chance of 10 percent, come out exactly as expected.

Then open a draft pull request from the branch with the title "Compare projected and disabled workers' deaths with published numbers". Its description starts from `build-briefs/updates-death-checks-text.md`; correct in it what your change makes untrue, and drop its last question, which is answered here.
