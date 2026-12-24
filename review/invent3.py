"""The invented couples of the first check, with losses and more people whose
birth year only their age in the wave gives. Nothing here is from a survey."""

import os

import invent1 as base
import numpy as np
import oracle3 as oracle

NEW = ("wave_age_mine", "wave_age_no_sex")
KINDS = (*base.KINDS, "late", "left", "late", "seedbirth", "seedbirth", *NEW)
KINDS = tuple(os.environ.get("ONLY", " ".join(KINDS)).split())
OLD = {"wave_age_mine": "late", "wave_age_no_sex": "unknown_sex"}


class World(base.World):
    def __init__(self, seed, per_kind, births=None, first=5_000_000):
        base.KINDS = KINDS
        super().__init__(seed, per_kind, births, first)
        self.everybody = births is not None
        self.lost = {}
        if per_kind:
            self.lose(np.random.default_rng([seed, 99]))

    def family(self, kind):
        me = self.next
        super().family(OLD.get(kind, kind))
        if kind not in NEW:
            return
        self.kind[me] = kind
        # Take every other birth year or age away from one of the two.
        whom = me if kind == "wave_age_mine" else me + 1
        for row in self.history.get(whom, ()):
            row["birth"] = None
        self.pay[whom] = [(y, v, None) for y, v, _ in self.pay.get(whom, ())]

    def pool(self):
        """The opening cohort, whose losses stop the finished tests."""
        ages = {p: a["age"] for p, a in self.anchor.items() if a["weight"] > 0}
        born = {
            p: oracle.birth_year(p, self.pay, self.history, ages) for p in ages
        }
        return {
            p
            for p, b in born.items()
            if b is not None and b <= 1980 and self.sex[p] != "unknown"
        }

    def lose(self, rng):
        safe = set() if self.everybody else self.pool()
        for pid, rows in sorted(self.pay.items()):
            told = [i for i, (_, v, _) in enumerate(rows) if v is not None]
            if pid in safe or not told or rng.random() < 0.35:
                continue
            style = int(rng.integers(5))
            beside = [i for i in told if 1996 <= rows[i][0] <= 2010]
            if style == 1:
                hit = [i for i in told if rng.random() < 0.15]
            elif style == 2:
                hit = told
            elif style == 3 and beside:
                hit = [int(rng.choice(beside))]
            else:
                hit = [int(rng.choice(told))]
            for i in hit:
                size = (0.01, float(rng.integers(1, 60_000)), 9e6)
                loss = size[int(rng.choice(3, p=(0.1, 0.8, 0.1)))]
                rows[i] = (rows[i][0], -loss, rows[i][2])
            if style == 4:
                self.pay[pid] = [rows[hit[0]]]  # Nothing else on record.
            if hit:
                self.lost[pid] = {rows[i][0] for i in hit}
