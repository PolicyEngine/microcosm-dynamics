import ast
import copy
import dataclasses
import importlib.util
import sys
from fractions import Fraction as F

import numpy as np
import pandas as pd

sys.path.insert(0, "mine")
from support import ssa_params

from populace_dynamics import benefit_rules as r

P = ssa_params()
BEFORE = copy.deepcopy(P)


def value(function, *args, **kwargs):
    try:
        return function(*args, **kwargs)
    except r.BenefitRuleError as error:
        return error.code
    except Exception as error:
        return type(error).__name__


def death(month, insured, known, birth=1960, params=P):
    return value(r.unclaimed_death_factor, month, death_month_known=known, fully_insured_from=insured, birth_year=birth, params=params)


def claim(month, insured=744, birth=1960, params=P, at=False):
    return value(r.retired_factor, month, at_fra=at, fully_insured_from=insured, birth_year=birth, params=params)


wrong = 0


def see(label, got, want):
    global wrong
    if type(got) is not type(want) and not (isinstance(got, F) and want == got) or got != want:
        wrong += 1
        print("DIFFERS", label, "got", repr(got), "want", repr(want))


NO, EARLY = "DEATH_BEFORE_INSURED", "DEATH_BEFORE_62"
for label, args, want in [
    ("estimate 780 from 783", (780, 783, False), 1), ("exact 783", (783, 783, True), 1), ("exact 782", (782, 783, True), NO),
    ("exact 780", (780, 783, True), NO), ("estimate from 791", (780, 791, False), 1), ("estimate from 792", (780, 792, False), NO),
    ("estimate 732 from 743", (732, 743, False), EARLY), ("estimate 732 from 744", (732, 744, False), EARLY),
    ("estimate 733 from 744", (733, 744, False), 1), ("exact 733 from 744", (733, 744, True), EARLY), ("estimate 732 insured", (732, 500, False), EARLY),
    ("estimate 744 from 744", (744, 744, False), 1), ("estimate 804 from 815", (804, 815, False), 1), ("estimate 804 from 803", (804, 803, False), 1),
    ("estimate 816 from 744", (816, 744, False), F(108, 100)), ("estimate 816 from 810", (816, 810, False), F(104, 100)),
    ("estimate 840 from 845", (840, 845, False), 1), ("estimate 852 from 839", (852, 839, False), 1 + F(8, 1200)), ("estimate 852 from 0", (852, 0, False), F(124, 100)),
    ("numpy no", (np.int64(780), np.uint16(783), np.False_), 1), ("numpy yes", (np.int64(780), np.uint16(783), np.True_), NO),
    ("unsigned", (np.uint8(200), np.uint16(783), False), EARLY),
    ("month True", (True, 783, False), "MONTHS_NOT_WHOLE"), ("insured None", (780, None, False), "MONTHS_NOT_WHOLE"), ("insured NA", (780, pd.NA, False), "MONTHS_NOT_WHOLE"),
    ("insured nan", (780, float("nan"), False), "MONTHS_NOT_WHOLE"), ("insured NaT", (780, pd.NaT, False), "MONTHS_NOT_WHOLE"), ("insured masked", (780, np.ma.masked, False), "MONTHS_NOT_WHOLE"),
    *((f"known {bad!r}", (780, 744, bad), "FLAG_INVALID") for bad in (None, pd.NA, pd.NaT, float("nan"), np.ma.masked, 0, 1, np.int64(0), "False", "", [])),
]:
    see(label, death(*args), want)
    see(label + " again", death(*args), want)
row = pd.DataFrame({"m": [780], "i": [783], "k": [False]})
see("a pandas row", death(row.m[0], row.i[0], row.k[0]), 1)
row = row.convert_dtypes()
see("a nullable pandas row", death(row.m[0], row.i[0], row.k[0]), 1)
for birth in range(1900, 1912):
    see(f"span {birth}", value(r.survivor_span, birth, P), "BIRTH_YEAR_NOT_COVERED")
law = {y: 60 for y in range(1912, 1940)} | {y: 72 for y in range(1945, 1957)} | {y: 84 for y in range(1962, 1990)}
law |= {1940 + i: 62 + 2 * i for i in range(5)} | {1957 + i: 74 + 2 * i for i in range(5)}
for birth, want in law.items():
    see(f"span {birth}", value(r.survivor_span, np.int16(birth), P), want)


def bundle(ages=None, credits=None):
    given = {"fra_months_by_birth_year": ages, "delayed_credit_by_birth_year": credits}
    return dataclasses.replace(P, **{k: v for k, v in given.items() if v is not None})


ORDER = "SCHEDULE_OUT_OF_ORDER"
three = [(1941, 0.075), (1945, 0.08), (1943, 0.08)]
see("three rows", claim(816, params=bundle(credits=three)), ORDER)
see("as tuples", claim(816, params=bundle(credits=((1941, 0.075), (1943, 0.08)))), F(108, 100))
print("claims with credits in the wrong order, by month:", {m: str(claim(m, params=bundle(credits=three))) for m in (744, 804, 816)})
print("a death at 780 with them:", death(780, 744, True, params=bundle(credits=three)))
print("a spouse with them:", value(r.spouse_excess, 2000, 600, 600, 600, 0, bundle(credits=three), own_benefit_first=True))
nan, na = float("nan"), pd.NA
for name, rows in [("year None", [(None, 804)]), ("year nan", [(nan, 804)]), ("year NA", [(na, 804)]), ("second year None", [(1900, 780), (None, 804)]),
                   ("second year nan", [(1900, 780), (nan, 804)]), ("age nan", [(1900, nan)]), ("age None", [(1900, None)]), ("age NA", [(1900, na)]), ("age 804.5", [(1900, 804.5)]), ("text year", [("1900", 804)])]:
    b = bundle(ages=rows)
    print("retirement ages,", name, "| 744:", claim(744, params=b), "| 804:", claim(804, params=b), "| 816:", claim(816, params=b), "| death 816:", death(816, 744, True, params=b), "| span:", value(r.survivor_span, 1960, b))
for name, rows in [("year None", [(None, 0.08)]), ("second year None", [(1941, 0.075), (None, 0.08)]), ("rate nan", [(1917, nan)]), ("rate None", [(1917, None)]), ("rate NA", [(1917, na)])]:
    b = bundle(credits=rows)
    print("credits,", name, "| 744:", claim(744, params=b), "| 816:", claim(816, params=b), "| death 816:", death(816, 744, True, params=b))
see("parameters unchanged", P == BEFORE, True)

spec = importlib.util.spec_from_file_location("guard", "tests/test_old_benefit_rules.py")
guard = importlib.util.module_from_spec(spec)
spec.loader.exec_module(guard)
h = guard.HELPER
S = "import populace_dynamics.other as o\n"
for source, want in [
    (S + f"early = o.{h}", True), (S + f"o.{h}(63)", True), (S + f"o.{h}(63, span=3)", False), (f"from a import b as o\nx = [o.{h}]", True),
    (f"import a.{h}", False), (f"from a import {h}\n__all__ = ['{h}']", False), (f"from a import {h}\nclass A:\n    early = staticmethod({h})", True),
    (f"from a import {h}\ndef early(age, span):\n    return {h}(age, span=span)", False), (f"def f():\n    from a import {h} as e\n    return e", True),
    (f"from a import {h}\nfrom functools import partial\nearly = partial({h}, span=72)", True),
    (f"import a\nmodule = a\nearly = module.{h}", True), (f"import importlib\nm = importlib.import_module('x')\nearly = m.{h}", True), (f"from a import {h}\n{h}.early = 3", True),
]:
    got = guard._strangers(source)
    print("as wanted" if got == want else "DIFFERS", "guard", repr(source.replace(h, "HELPER"))[:110], got)
print("cases that differ:", wrong)
