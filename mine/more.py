import re

text = open("mine/faults.py").read()
head, rest = text.split("FAULTS = {", 1)
rest = rest.split("\n}\n", 1)[1]
FAULTS = {
    "every masked array refused": ("np.ma.is_masked(year)", "isinstance(year, np.ma.MaskedArray)"),
    "a span of time as a share": ("_NO_SHARES = (bool, np.timedelta64)", "_NO_SHARES = (bool,)"),
    "true as a share": ("_NO_SHARES = (bool, np.timedelta64)", "_NO_SHARES = (np.timedelta64,)"),
    "middle between first and last fit year": ("Fraction(sum(fit_years), len(fit_years))", "Fraction(min(fit_years) + max(fit_years), 2)"),
    "gap turned around": ("given[group] - published[group] for", "published[group] - given[group] for"),
    "conversions kept in the shares": ("percent[group] / claims for", "percent[group] / total for"),
    "whole sum instead of half": ("for gap in difference.values()) / 2", "for gap in difference.values())"),
    "years twice allowed": (" or len(set(checked)) != len(checked)", ""),
    "schedule years by int()": ("year = _whole_year(key)", "year = int(key)"),
    "two fit years are enough": ("at_least=3", "at_least=2"),
    "plain sum of floats": ("(sum if exact else math.fsum)", "sum"),
    "years sorted": ("given = tuple(years)", "given = tuple(sorted(years))"),
    "trend outside is clipped": ("if all(0 <= share <= 1 for share in line.values()):", "line = {g: min(max(s, 0), 1) for g, s in line.items()}\n            if True:"),
    "cached outcome": ("return _read_reference(Path(path))", "return __import__('populace_dynamics.claiming').claiming.load_claim_age_reference(path)"),
}
exec(head + "FAULTS = GIVEN\n" + rest, {"GIVEN": FAULTS})
