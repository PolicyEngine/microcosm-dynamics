"""Replace the slow tabulator by the plain weighted share, for trying things here."""
from types import SimpleNamespace as NS
import numpy as np
from cutlib import cr, REGISTER
def quick(frame, assignment, **kw):
    w = frame.weight.to_numpy()
    def cell(group, key):
        m = assignment.mask(group, key)
        def stat(s):
            y = frame["poor_baseline" if s == cr.POVERTY_STATS[cr.T19][0] else "poor_reform"].to_numpy(float)
            v = 100 * (w[m] @ y[m]) / w[m].sum() if w[m].sum() else None
            return NS(statistic=s, value=v, uncertainty=dict(design_se=dict(se=1.0), floor=dict(mean=1.0)))
        return NS(statistic=stat)
    return NS(cell=cell)
cr.gb.tabulate_poverty_breakdown = quick
