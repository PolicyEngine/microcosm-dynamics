# Feed the yearly program table into the trust fund accounts

**Agent-written for Max**, by Claude Code for Max Ghenis.

This new module, `trust_fund_feed.py`, turns yearly benefit payments, contributions and tax on benefits into reserves, yearly rates and depletion years for the two trust funds. The caller supplies administrative costs, the railroad exchange and other outside amounts, each with its source. No existing file changes.

No rule divides a family's tax when both funds pay its benefits. So everything runs twice: all that tax to one fund, then the other. A year with refused rows runs, but is marked incomplete and never scaled up.

**It refuses** unknown amounts, years that don't match, payroll that disagrees with the table, outside amounts without a source, totals below 0 and interest rates above 1.

**Tests:** 214 new tests and 372 in the called modules' files pass on GitHub.

- Three cases worked by hand match.
- On 40 drawn cases, a separate loop gives the same scheduled closing reserves.
- All five planted faults were caught, and 34 others.

**Open questions**

- How should that tax be divided? The two runs bracket the answer only if no such family's tax is negative.
- How many refused rows are too many? No limit is set, so an incomplete run's depletion year can be too early or late.
- The yearly table hasn't merged, so tests use a stand-in.

It says nothing about the real funds. Two checks fail until the owner lists the new files.

## Second check

A second Claude agent, which built none of this, checked every line against the written plan and worked out the three cases by hand. It wrote 100 tests of its own, after seeing the code. One compares 320 drawn cases with a separate ledger, including payments cut to what the reserves allow. All pass. The code didn't change.

The new tests had gaps. Of five faults planted in the code, they caught one, and now catch all five. Of 12 more, they caught eight, now all. Nine added tests cover plain whole numbers, a refused share of 100 percent, totals below 0 in only one run, a bad first-year interest rate and the odd-year flag.

GitHub ran this code with the first 214 tests. It hasn't run the nine added ones.

Still open: should a refused share without refused rows make a year incomplete? It does now.

Written by Claude Opus 5.6.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
