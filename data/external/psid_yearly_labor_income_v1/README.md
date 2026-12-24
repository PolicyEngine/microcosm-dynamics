# PSID fields for a person's yearly labor income

`fields.json` lists the PSID family-file fields that make up a year of labor income. It covers the reference person and the spouse in the 37 interview waves with a direct income year. PSID use follows the project's data-access record.

## What it holds

- **Sources:** each wave's setup and codebook, by path and SHA-256.
- **Fields:** variable, setup label, columns, codebook page, unit, codes, kind of pay and use.
- **Formulas:** each person's total, its parts and the rule for them. `open_parts` names the parts that the total might leave out, because its entry doesn't clearly count them.
- **Evidence:** whether a codebook entry states it, or it's open.
- **Points:** what bears on a field or formula, with a status of "open" or "read".

Fields marked "Not used" never enter a result. They include the job amounts, because no entry says what those amounts include.

## Where it comes from

- **Labels and columns** come from the setups. The tests check them against the staged files.
- **Codes, formulas and points** come from reading each field's codebook entry at the page given.
- **Text** is ours, apart from the setup labels. The table holds no codebook sentence, count or observed range.

`codes.unprinted` lists the largest codes that fit a field's columns but that its entry doesn't print. The module refuses them. If a field allows losses but has no lowest code, the largest losses that fit are listed too.

## Changing it

`psid_yearly_labor_income_registry.py` pins the file's SHA-256. Update the pin with the file, and check each change against the codebook page.
