"""Families counted over all draws together: does the recount stop it?"""
import hand as h
import mine as m
import numpy as np

p = h.ages((150,) * 5)
p.loc[600:, "family"] = 9000 + np.minimum(np.arange(150), 59)
base = np.full((2, 750), 1000.0)
# In the second draw, the 11 families from 9049 on aren't paid. That leaves 49 families, but too few people.
place = np.arange(150)
p.loc[600:, "family"] = np.where(place < 110, 9000 + place % 49, 9100 + place)
base[1, 600 + 110:] = 0
print("the program:", [r[:2] for r in h.lines(h.projection(p, base, base * 0.9), m.F2, "Age in 2030")])
plain = m.cr.Sample.counts


def loose(self, mask):
    from dataclasses import replace
    return tuple(replace(c, families=self.frame.family_unit_id[mask].nunique()) for c in plain(self, mask))


m.cr.Sample.counts = loose
try:
    print("with the mistake:", h.lines(h.projection(p, base, base * 0.9), m.F2, "Age in 2030"))
except h.Refusal as error:
    print("with the mistake, the program stops:", error)
