# Chances of dying in the 2026 baselines: repairs after the outside review

Pull request 756, branch `build/repair-baselines`. The review is a comment on the pull request ("Agent review for Max", GPT-6.3 Astra). It approved the change and found eight smaller points. Work each one out yourself before you believe it. If one is wrong, say so in the pull request and leave the code.

1. **Masked values are refused.** `last_birthday_chance` raises `ValueError` if any entry is masked. Test: age 40 at 0.20 and age 41 masked.
2. **A missing age and an age that isn't a whole number are refused** by name before they're turned into integers, in `BaselineYearAwareMortality.lookup` or whatever the direct lookup is called. Test: a man with a missing age, and one of 64.5.
3. **The formula becomes `(here + (1 - here) * following) / (2 - here)`.** It's the same number, and it keeps very small chances. Show in a test that a constant chance of 1e-17 stays 1e-17, and that both forms agree within 1e-15 for 2,000 drawn tables. The docstring keeps the form with L(x) as the reason.
4. **A falling pair as a hand case:** 0.40 followed by 0.20 gives 0.325.
5. **Both factories hand on the disabled workers' specification.** Test each with another one than the default (`death_mode="explicit"`), and see it fail when the default is always loaded.
6. **The maximum for 2027 in the description.** Each baseline keeps its own wages: $190,200 with the Trustees' average wage of $72,025.07 for 2025, and $192,600 with the CBO's of $72,851.83. A run that takes the increase announced for December 2026 takes the announced maximum of $192,300 on either baseline, and says so. Work the three numbers out from 42 U.S.C. 430(b): 60,600 times the wage index of 2025 (72,800.33 is the announced one) over 22,935.42, to the nearest $300.
7. **Rename the test** of deaths from 65 on: deaths among people who start the year aged 65 or older equal the people aged 65 at the end of the year.
8. **Two sentences in the description** claim too much. Give the ages for which "3 to 6 percent too low" and "to four decimals" were tested.

Plant five faults of your own in what you changed. Then the description, under 300 words, with one line: "The outside review of 8a3da5afe069 approved the change; its eight points are repaired in COMMIT."

Pull requests 724 and 767 stand on this branch. Leave them alone.
