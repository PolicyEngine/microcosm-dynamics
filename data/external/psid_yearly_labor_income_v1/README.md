# PSID fields for a person's yearly labor income

`fields.json` lists the PSID family-file fields that make up a year of labor income. It covers the reference person and the spouse in the 37 interview waves with a direct income year. PSID use follows the project's data-access record.

## What it holds

- **Sources:** each wave's setup and codebook, by path and SHA-256.
- **Fields:** variable, setup label, columns, codebook page, unit, codes, kind of pay, owner and use. `shares` names the fields that a joint amount stands in for.
- **Formulas:** each person's total, its parts and the rule for them. `open_parts` names the parts that the total might leave out, because its entry doesn't clearly count them. The 1982 entry prints no list. Other entries of that wave count all its parts, so none is in `open_parts`, and a point says so.
- **Evidence:** whether a codebook entry states it, or it's open. For two farm fields, what's open is whether the amount covers one person or both. Their entries name the reference person alone. In 1997 the entry also has a rule for halving the amount with the spouse, and in 2003 the waves around it name both people.
- **Points:** what bears on a field or formula, with a status of "open" or "read".

Fields marked "Not used" never enter a result. They include the job amounts, because no entry says what those amounts include. Of the unused fields, 24 questions and 12 counts of further jobs have no codes in the table, so the module refuses to decode them. A whole amount whose parts are listed isn't used either, and the module doesn't compare it with them.

The farm and gardening asset fields of 1976–1978 also name the reference person alone. They count as that person's own, because every entry for these amounts from 1970 to 1978 names that person alone. From 1979 to 1992 the entries name both people, and the amounts count as the couple's. A point on each of the 1976–1978 fields says that the business asset entry beside it names both people.

## Where it comes from

- **Labels and columns** come from the setups. The tests check them against the staged files.
- **Codes, formulas and points** come from reading each field's codebook entry at the page given.
- **Text** is ours, apart from the setup labels. The table holds no codebook sentence, count or observed range.

`codes.unprinted` lists the largest codes that fit a field's columns but that its entry doesn't print. The module refuses them. If a field allows losses but has no lowest code, the largest losses that fit are listed too.

Any other amount that fits the columns, lies within the lowest and highest codes and has an allowed sign is read as an amount. In a few early fields the entry shows no loss of that size. There, reading it is an assumption, and a point on the field says so.

## Changing it

`psid_yearly_labor_income_registry.py` pins the file's SHA-256. Update the pin with the file, and check each change against the codebook page.
