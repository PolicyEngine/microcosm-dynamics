# Add a yearly record of three kinds of earnings

**Agent-written for Max**, by Claude Code for Max Ghenis.

`earnings_recorder.py` records all pay, covered pay and what the retirement earnings test counts, for everybody, each year from 2010 on. It calls a 0 known only if the earnings model drew it or an input states it. In odd years the model repeats last year's pay, so a 0 that repeats an unknown amount stays unknown. People may be born, immigrate, die or emigrate. `labor_rows` turns a projected year into rows, with covered pay as a range from 0 to all pay. A record is immutable and saves to text exactly.

**It refuses,** with a reason and the people concerned: a skipped year, a missing, unannounced or returning person, a changed weight, events or rows against the rules, a question outside the record, and altered text.

**Tests,** on invented data: 102 pass, among them properties on 20 drawn populations and comparisons with `reconcile_period`, `ForwardEarningsHistory` and `apply_earnings`. Five planted faults were each caught. Ten test files of the modules used: 358 pass, 40 skipped, nearly all for want of `microcosm-graph`.

**Open:**

- It says nothing about real people, and covered pay stays a range until coverage is classified.
- Negative survey pay is refused, by the owner's decision.
- `FlowEvent` accepts an event without a weight; this record doesn't.
- Saved text that breaks a rule gives that rule's reason, not `bad_text`.
- Two checks fail until the owner adds the test counts and the birth-evidence line.

It needs an independent review.

## Second check

A second Claude session, which had seen the code, wrote 25 tests from the plan, among them 300 drawn runs against a plain dictionary and over 1,000 altered texts. All pass, and the module needed no repair.

The tests did. They caught none of five faults planted where they looked thin. With two new tests they catch all five. Two more guard the weights' last digits.

The owner then decided that a 0 nobody drew stays unknown when an odd year repeats it. A third session added that rule, with nine tests that catch ten more planted faults. A newcomer's 0 in an odd year is unknown too, as is a projected 0 in a record that opens in one. The 25 tests, adapted to it, pass.

**Open:** of 19 test files that list the source tree, three gave no result within 80 seconds; the rest pass or skip.

Written by Claude Opus 5.6.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
