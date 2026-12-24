"""Invented people for the comparison. Nothing here is from a survey."""

import numpy as np

KINDS = (
    "both late left young old nobirth conflict agebirth seedbirth seedcode "
    "nopay never_back never_back_nopay elsewhere elsewhere_nopay nohistory "
    "focal_nohistory two_same_year overlap undated spouse_na never only_after "
    "only_before dates_differ ghost separated shared_ex unknown_sex "
    "zero_weight focal_nopay thin_spouse spouse_undated very_young"
).split()


class World:
    def __init__(self, seed, per_kind, births=None, first=5_000_000):
        self.births = births
        self.rng = np.random.default_rng(seed)
        self.next = first
        self.pay, self.history = {}, {}
        self.anchor, self.sex, self.kind = {}, {}, {}
        for i in range(per_kind * len(KINDS)):
            self.family(KINDS[i % len(KINDS)])

    def person(self, birth, *, anchor=True, weight=None, age=None, sex=None):
        pid = self.next
        self.next += 1
        self.sex[pid] = sex or ("male", "female")[int(self.rng.integers(2))]
        if anchor:
            self.anchor[pid] = dict(
                age=2011 - birth if age is None else age,
                weight=(
                    float(self.rng.integers(1, 40)) / 8
                    if weight is None
                    else weight
                ),
            )
        return pid

    def earn(self, pid, birth, *, first=1965, last=2012, share=0.8, age=True):
        rng, rows = self.rng, []
        level = float(np.exp(rng.normal(9, 0.6)))
        gap = int(rng.integers(1968, 2008)) if rng.random() < 0.5 else None
        for year in range(max(first, birth + 16), min(last, birth + 72) + 1):
            if year >= 1997 and year % 2 and rng.random() < 0.97:
                continue
            if rng.random() > share or (gap and gap <= year < gap + 6):
                continue
            pay = round(level * float(np.exp(rng.normal(0, 0.4))), 2)
            draw = rng.random()
            if draw < 0.08:
                pay = 0.0
            elif draw < 0.10:
                pay = None
            rows.append((year, pay, year - birth if age else None))
        self.pay[pid] = rows

    def report(self, pid, birth, order, start, how, end, separation, spouse):
        self.history.setdefault(pid, []).append(
            dict(birth=birth, marriage=True, order=order, start=start,
                 how=how, end=end, separation=separation, spouse=spouse)
        )

    def never(self, pid, birth):
        self.history[pid] = [
            dict(birth=birth, marriage=False, order=None, start=None,
                 how="never_married", end=None, separation=None, spouse=None)
        ]

    def family(self, kind):
        rng = self.rng
        whole = lambda a, b: int(rng.integers(a, b + 1))
        birth = whole(1916, 1978)
        if kind == "old":
            birth = whole(1910, 1930)
        if kind in ("young", "seedbirth", "very_young"):
            birth = whole(1960, 1980)
        if self.births:
            birth = whole(*self.births)
        theirs = birth + whole(-6, 6)
        if kind == "old":
            theirs = whole(1885, 1909)
        if kind == "young" or kind == "seedbirth":
            theirs = whole(1981, 1988)
        if kind == "very_young":
            theirs = whole(1987, 1994)
        me = self.person(birth)
        self.kind[me] = kind
        start = min(max(birth, theirs) + whole(17, 32), 2009)
        end = min(start + whole(0, 35), 2011)
        how = ("intact", "divorce", "widowhood")[whole(0, 2)]
        if kind == "late":
            how = "widowhood"
        if kind == "left":
            how = ("divorce", "intact")[whole(0, 1)]
        sep = None
        if how == "divorce" and rng.random() < 0.4:
            sep = max(start, end - whole(0, 3))
        if kind == "separated":
            how, sep, end = "separated", end, None
            if rng.random() < 0.2:
                sep = None
        stop = end if how != "intact" else None
        if kind != "focal_nopay":
            self.earn(me, birth, share=(0.9, 0.5, 0.15)[whole(0, 2)])
        elif rng.random() < 0.5:
            self.earn(me, birth, first=2011)
        if kind == "never":
            self.never(me, birth)
            return
        if kind == "focal_nohistory":
            return
        # The spouse, and what the survey knows of them.
        inside = kind in (
            "both never_back never_back_nopay elsewhere elsewhere_nopay "
            "nohistory dates_differ separated thin_spouse nopay two_same_year "
            "overlap undated spouse_undated focal_nopay"
        ).split() and rng.random() < 0.5
        inside = inside or kind == "both"
        if kind in ("young", "very_young", "seedbirth"):
            inside = rng.random() < 0.7 or kind == "seedbirth"
        extra = {}
        if kind == "seedcode":
            inside, extra = True, dict(age=999)
        if kind == "unknown_sex":
            inside, extra = True, dict(sex="unknown")
        if kind == "zero_weight":
            inside, extra = True, dict(weight=0.0)
        you = self.person(theirs, anchor=inside, **extra)
        if kind == "ghost":
            self.sex.pop(you)
        known = kind not in ("nobirth", "agebirth", "seedbirth", "seedcode")
        aged = kind not in ("nobirth", "seedbirth", "seedcode")
        said = theirs if known else None
        if kind not in ("nopay", "never_back_nopay", "elsewhere_nopay", "ghost"):
            limits = {}
            if kind == "late":
                limits = dict(last=end)
            elif kind == "left":
                limits = dict(last=whole(start, 2010))
            elif kind == "only_after":
                limits = dict(first=2011)
            elif kind == "only_before":
                limits = dict(last=max(1967, theirs + 21))
            elif kind == "thin_spouse":
                limits = dict(share=0.12)
            else:
                limits = dict(share=(0.95, 0.6)[whole(0, 1)])
            self.earn(you, theirs, age=aged, **limits)
        mine = dict(start=start, how=how, end=stop, separation=sep)
        if kind == "undated":
            change = whole(0, 2)
            if change == 0:
                mine["start"] = None
            elif change == 1:
                mine.update(how=("divorce", "widowhood")[whole(0, 1)], end=None)
            else:
                mine.update(how=("other", "unknown")[whole(0, 1)], end=None)
        named = None if kind == "spouse_na" else you
        self.report(me, birth, 1, spouse=named, **mine)
        if kind == "ghost" or kind == "nohistory":
            return
        yours = dict(start=start, how=how, end=stop, separation=sep)
        if kind == "conflict":
            self.report(you, theirs + 1, 2, start=None, how="unknown",
                        end=None, separation=None, spouse=None)
        if kind.startswith("never_back"):
            self.never(you, said)
        elif kind.startswith("elsewhere"):
            other = self.person(theirs, anchor=False)
            self.earn(other, theirs)
            self.report(you, said, 1, spouse=other, **yours)
        elif kind == "dates_differ":
            yours["start"] = start + whole(-2, 2)
            if stop is not None:
                yours["end"] = max(yours["start"], stop + whole(-2, 2))
            self.report(you, said, 1, spouse=me, **yours)
        elif kind == "spouse_undated":
            yours["start"] = None
            self.report(you, said, 1, spouse=me, **yours)
        else:
            self.report(you, said, 1, spouse=me, **yours)
        if kind in ("two_same_year", "overlap", "shared_ex") or (
            kind in ("late", "left") and how != "intact" and rng.random() < 0.3
        ):
            # A second marriage, in the year the first ended or before that.
            if how == "intact":
                self.history[me][0].update(how="divorce", end=end)
                self.history[you][-1].update(how="divorce", end=end)
            again = end if kind != "overlap" else max(start, end - whole(1, 4))
            if kind == "two_same_year" and rng.random() < 0.3:
                again = start  # Two weddings in one year, too.
            third_birth = birth + whole(-5, 5)
            third = self.person(third_birth, anchor=bool(whole(0, 1)))
            self.earn(third, third_birth)
            second = dict(start=min(again, 2010), how="intact", end=None,
                          separation=None)
            self.report(me, birth, 2, spouse=third, **second)
            if rng.random() < 0.9:
                self.report(third, third_birth, 1, spouse=me, **second)
            if kind == "shared_ex":
                # The first spouse marries somebody else of the cohort.
                fourth_birth = theirs + whole(-3, 3)
                fourth = self.person(fourth_birth)
                self.kind[fourth] = "shared_ex"
                self.earn(fourth, fourth_birth)
                later = dict(start=min(end + whole(0, 3), 2010), how="intact",
                             end=None, separation=None)
                self.report(you, said, 2, spouse=fourth, **later)
                self.report(fourth, fourth_birth, 1, spouse=you, **later)
