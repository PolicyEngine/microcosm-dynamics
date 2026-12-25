# The faults that outside reviewers keep finding: look for them before they do

Outside reviewers have read 28 drafts so far. The same dozen kinds of fault came back in almost every one, whoever wrote it. This page lists them with real cases. **You take the drafts that your piece names, look for each kind in each module, and repair what you find.** You've built none of it.

## How

1. Fetch the newest version of each branch. If an open review comment ("Agent review for Max") isn't answered by a later commit yet, that comes first.
2. For each module, write a small script that tries the cases below. A case that gives a wrong number, or an error without a name, becomes a test first. Then repair it.
3. Look at the same rule in the sister functions of the same file. In nine of ten reviews a repair closed one place and left its twin open.
4. Plant ten faults of your own in each module, at least one in every function that does arithmetic, and add the test that's missing.
5. One commit for each draft, pushed as soon as its tests pass. The description gets one line: "Swept for the faults that earlier reviews found; repaired: …". Keep it under 300 words, and take out what's no longer true.

Repair faults, not style. No new feature, no new parameter unless a fault needs it. If the right answer is open, refuse by name and write it under "Open".

## The kinds

1. **Identifiers.** `True`, `1.0`, `"1"`, `None`, `NaN`, `pd.NA` and a blank all passed as a person's number somewhere. So did a person who stands twice, or in one table and not in the other. Check with the project's one function, before anything is matched or counted, and refuse with a count, not with the number.
2. **NumPy's narrow numbers.** `Fraction(np.int16(40)) * 1800` is 6,464, not 72,000. Rebuild fractions and integers with `operator.index`. A `Decimal` becomes a `Fraction` directly, a float as it prints.
3. **Kinds of value.** NumPy counts a length of time as an integer, and Python counts a yes as one. Text, `NaN`, infinity and `120.5` got through checks that ran after a cap or a conversion. Name what's allowed instead of what's refused, and look before you convert, cap or round.
4. **`NaN` in comparisons.** `value <= 0` is false for `NaN`. Ask for a finite number first.
5. **Masks.** `np.asarray` hands out what stands behind a mask.
6. **Weights.** All weights of a cell zero; a weight of zero in one year; one common factor for a group. And a share that's zero because one person's weight is zero still tells something about that person.
7. **Blank words.** `" "` and a tab counted as a source.
8. **Inputs that the caller keeps.** Change the list, the dictionary, the table or the object after you handed it over. The answer mustn't change. And your function mustn't change the caller's table.
9. **Order.** Shuffle rows, people, records and dictionary keys, use an index that isn't 0, 1, 2, and give one label twice. Same answer, same reason for a refusal.
10. **Labels that don't agree.** Two tables whose categories have the same names in another order, or one name that only one of them has.
11. **Edges.** Exactly at a limit (a difference of one point against a limit of one point, in exact numbers); the first and the last year; December to January; born on the 1st of a month; ages 0, 61, 62, 120 and 121; an empty table; one person; a group that's missing in one year; a sex without anybody at risk.
12. **Two steps that ask twice.** A provider, a law or a random stream that's called a second time and answers differently.
13. **Events that hide each other.** A death later in the year hid an earlier end of a benefit. A second right that starts when the first one ends. Look for "unless", "except" and "or" in the code and try both at once.
14. **What isn't said counts as "no".** An input that the caller left out has to be a refusal by name, not a silent zero, "none" or "never".
15. **Errors.** A bare `KeyError`, `TypeError` or `IndexError`; a message that prints a person's number, weight or amounts.
16. **Texts.** Each sentence of the description and the docstrings that says "always", "never", "every", "all" or gives a number: is there a test? If not, add it or narrow the sentence.

## What stays closed

Everything that `README.md` lists. Made-up people only. No seal file, no `gates.yaml`, no hash that another test pins. If your repair changes a file that such a test compares, leave the test alone and name it under "Open".
