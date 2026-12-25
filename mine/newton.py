"""How far the minimizer lies from the fit's Newton method, by group."""
import numpy as np
import sklearn

from populace_dynamics.older_earnings import GROUP_TERMS, fit_older_earnings
from tests import test_older_earnings as t

print("scikit-learn", sklearn.__version__)
panel, group, values, weight, worked, _ = t._known_truth()
law = fit_older_earnings(
    panel, t.INDEX, first_year=2014, age_lead=0, minimum_people=100)
both, last = group == "both", group == "last"
members = {name: group == name for name in t.TRUE_CHANCE}
members |= {"last_unknown": both | last, "none_unknown": ~(both | last)}
worst = 0.0
for name, chosen in members.items():
    terms = GROUP_TERMS[name]
    design = np.column_stack([values[term] for term in terms])[chosen]
    found = t._minimized_logit(design, worked[chosen], weight[chosen])
    ours = np.array([law.groups[name].chance[term] for term in terms])
    print(name, int(chosen.sum()), "people, furthest",
          f"{np.abs(found - ours).max():.1e}")
    worst = max(worst, np.abs(found - ours).max())
print("within 1e-8:", worst < 1e-8)
raise SystemExit(int(worst >= 1e-8))
