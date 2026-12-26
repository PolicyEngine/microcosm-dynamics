# PSID fields for a person's yearly labor income

`fields.json` lists the PSID family-file fields that make up a year of labor income. It covers the reference person and the spouse in the 37 interview waves with a direct income year. PSID use follows the project's data-access record.

## What it holds

- **Sources:** each wave's setup and codebook, by path and SHA-256.
- **Fields:** variable, setup label, columns, codebook page, unit, codes, kind of pay, owner and use. `shares` names the fields that hold each person's share of a joint amount. `shares_entry` says whether an entry states that they make it up, and names that entry and its page.
- **Formulas:** each person's total, its parts and the rule for them. `rules` gives that rule in short. The module's description also says when no part passes. `open_parts` names the parts that the total might leave out, because its entry doesn't clearly count them. The 1982 entry prints no list. Other entries of that wave count all its parts, so none is in `open_parts`, and a point says so.
- **Evidence:** whether a codebook entry states it, or it's open. For two farm fields, what's open is whether the amount covers one person or both. Their entries name the reference person alone. In 1997 the entry also has a rule for halving the amount with the spouse, and in 2003 the farm amount entries of the waves around it name both people.
- **Points:** what bears on a field or formula, with a status of "open" or "read". A result carries the points of its terms and of the formula behind it. The mark below is the exception: a refusal has it only for pay that it holds, or might hold. A field that is only named inside a refused total adds none but the mark below.

Fields marked "Not used" never enter a result. They include the job amounts, because no entry says what those amounts include. Of the unused fields, 24 questions and 12 counts of further jobs have no codes in the table, so the module refuses to decode them. A whole amount whose parts are listed isn't used either, and the module doesn't compare it with them. The couple's business income is the exception, in 1993 and for some families in 1997, as set out below.

**Accuracy codes.** Some amounts that pass have none in the table, and their results carry none.

- **1976–1978:** the reference person's two asset parts. Each of these waves has one code for the asset income of both people together (V4387, V5298 and V5797), and the table leaves it out.
- **1993:** the farm, gardening and roomers' parts.
- **From 1993:** each person's labor and asset part of the business income.

**Pay of an unsettled kind.** No entry settles whether pay from roomers, or other job pay, is a wage. All 63 fields for such pay name the point `kind_not_settled`.

- **35 can pass,** with that mark, and count apart: the reference person's dollar amounts, apart from one whole amount.
- **28 never pass:** 13 brackets, 14 amounts for the couple, and the whole 1993 amount for roomers, which repeats its two parts.

A refusal that holds the pay of one of these fields has the mark too. No mark doesn't mean no such pay: a total, or what its parts leave of it, can hold some that no field shows.

**The couple's joint business income.** From 1993 the table has it beside each person's labor and asset part.

| Waves | Do the shares make up the joint amount? | Entry | What the module does |
| --- | --- | --- | --- |
| 1993 | An entry says how it's divided into them | V21738, page 31 | Compares them and refuses a difference as the couple's |
| 1997, if a share has the added-sample code | No entry says so | The joint amount's own | Refuses the joint amount as the couple's, less any share that has dollars |
| 1997 otherwise, 1994–1996, 1999, 2001 and the odd years to 2013 (12 waves) | No entry says so | The joint amount's own | Doesn't compare them, refuses none of the joint amount, and says so |

Before 1993 the table has no such joint amount.

The farm and gardening asset fields of 1976–1978 also name the reference person alone. They count as that person's own, because every entry for these amounts from 1970 to 1978 names that person alone. From 1979 to 1992 the entries name both people, and the amounts count as the couple's. A point on each of the 1976–1978 fields says that the business asset entry beside it names both people.

## Where it comes from

- **Labels and columns** come from the setups. The tests check them against the staged files.
- **Codes, formulas and points** come from reading each field's codebook entry at the page given.
- **Text** is ours, apart from the setup labels. The table holds no codebook sentence, count or observed range.

`codes.unprinted` lists the largest codes that fit a field's columns but that its entry doesn't print. The module refuses them. If a field allows losses but has no lowest code, the largest losses that fit are listed too.

Any other amount that fits the columns, lies within the lowest and highest codes and has an allowed sign is read as an amount. In a few early fields the entry shows no loss of that size. There, reading it is an assumption, and a point on the field says so.

## Changing it

`psid_yearly_labor_income_registry.py` pins the file's SHA-256. Update the pin with the file, and check each change against the codebook page.
