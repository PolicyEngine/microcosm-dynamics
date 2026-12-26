"""Which parts of a PSID labor income total were assigned, 1968-2023.

PSID gives most income amounts an accuracy field, which says whether the
amount came from the interview or was assigned. This module holds the
fields that cover the two labor income totals that
:mod:`populace_dynamics.data.family` reads, and one reader,
:func:`family_accuracy_panel`. The reader returns the people, waves and
amounts of :func:`~populace_dynamics.data.family.family_earnings_panel`, in
the same order, with these columns in place of ``earnings_acc``:

* ``any_assigned``: ``"yes"``, ``"no"``, ``"undefined"`` or
  ``"not_calculated"`` for the total as a whole.
* ``code_<part>``: the code of each part in :data:`PARTS`, missing where
  :data:`ACCURACY_FIELDS` has none for that wave and person.

``any_assigned`` sums up the fields in :data:`ACCURACY_FIELDS`. It takes
the first answer that applies, in the order of :data:`ANSWERS`. So ``"no"``
means that none of those fields marks an assignment: each holds a code for
an amount that wasn't assigned, or for no income of that kind. A field that
rates a broader or a shared amount can say ``"yes"`` for a person whose own
share is zero, and nothing can be said about a part that no field covers.
:func:`parts_without_own_field` lists both kinds. No total lacks a field in
any wave, so there is no "no field" answer for a total.

What the codes mean
-------------------
The scheme changes, so compare codes only within a period:

* **1968-1992**: 0 not assigned; 1 a minor and 2 a major assignment.
* **1993**: 0 not assigned; 1 assigned.
* **1994-1996 and 2001-2023**: 0 not assigned. The rest name a method, not
  a size: 1 staff editing, 2 other answers in the interview, 3 the previous
  wave's report, 4 subgroup means, 5 the median of nonzero amounts. For
  commissions, 3 also means that median, except in 2003.
* **1994 and 1995, code 9**: the Latino sample, for which PSID calculated
  no value. That is neither an assigned nor a reported amount, so the
  answer is ``"not_calculated"``.
* **1997 and 1999**: 0 not assigned; 1 assigned. For the reference person
  the codebook also lists 2 and 3, as wild codes. The reference person's
  extra job in 2001 has 0 and 1, and the wild codes 2 and 5. A wild code
  says nothing about the amount, so it answers ``"undefined"``. That is the
  cautious choice: it counts neither as assigned nor as reported, and
  keeping only ``"no"`` leaves it out.

A code that the codebook doesn't list for a field, or a blank, raises an
error, unless the record is blank in every field read. :func:`code_answers`
gives the answer for each listed code.

Which fields cover each total
-----------------------------
* **1968-1975**, both people, **1997 and 1999**, both people, and the
  **spouse in 1976-1992, 1994-1996 and 2001-2013**: one field covers the
  whole total, so it decides alone.
* **1976-1992, reference person**: wages have a field. All other parts
  share one: farm and business labor, bonuses, overtime, commissions,
  practice or trade, roomers and market gardening. The 1982 entry for the
  total lists no parts; the waves around it do.
* **1993**: farm and business each have one field for the couple. Both
  totals include farm and business labor, so both fields count for both
  people, even where only one of them has such income. ``family.py`` left
  them out on purpose. These two and the gardening field rate the whole
  income, but the totals add only its labor part (V21733, V21738 and V21783
  for the reference person, V21803 and V21806 for the spouse). PSID moved
  the reference person's labor income from roomers to rent (V21798, page 43),
  and the codebook doesn't say whether V21799 still fits what is left in the
  total. So the table doesn't use V21799 and has no field for that part.
* **1994-1996 and 2001-2023, reference person**, and **2015-2023,
  spouse**: every part that the codebook lists has its own field. Farm and
  business labor are outside these totals. Market gardening, listed through
  2013, enters whole, and its field rates that whole amount.

Fields left out on purpose
--------------------------
* **Parts of a total that has its own field**, reference person only: wages
  in 1970-1975 (V1192, V1893, V2494, V3047, V3459, V3859), and nine related
  amounts in 1997 (ER12197 to ER12213, odd numbers) and in 1999 (ER16494 to
  ER16510, even numbers). In 1997 they have code 9 for the immigrant sample,
  whose totals PSID did calculate, so they could contradict the total. The
  1997 entry for the total (page 584) doesn't settle which amounts it adds:
  it names roomers, which have no such field, but not the miscellaneous
  income that ER12211 rates.
* **The accuracy of the raw answers, from 2001**, such as ER53936 in 2013
  (page 329). Those fields rate what the interview gave. The fields here
  rate the edited amounts that the total adds.

The 1999 entry for ER16464 (page 1052) contradicts itself: it points to
ER16463, the reference person's total, but describes business labor income.
This module takes it as the total's field, because it names that variable,
follows it directly and matches the spouse's pair, ER16465 and ER16466.
Business labor income is ER16490 (page 1058), which the total leaves out.

What ``family.py`` says wrongly
-------------------------------
``family.py`` and its ``earnings_acc`` stay as they are, because finished
runs hash that column. These statements in it are wrong
(https://github.com/PolicyEngine/microcosm-dynamics/issues/685; pages are
those of each wave's family codebook):

* **1968 and 1969**: that these waves have no accuracy field. They have V85
  and V86 (page 21), and V515 and V517 (page 16).
* **1976, reference person**: that the total has none. V4374 and V4378
  (page 19) cover it.
* **1976-1978, spouse**: that her amount is wages only. V4379 is income
  from work, business labor included (page 20). V5289 and V5788 are labor
  income (page 22 in both waves); the codebooks don't say whether business
  labor is inside.
* **1993, reference person**: that no field covers other labor income.
  V21750 does (page 33). V21766 for practice or trade (page 36) and V21782
  for market gardening (page 40) are missing too.
* **1993, spouse**: that V21808 matches her total. It leaves out her farm
  and business labor.
* **1994-1996 and 2001-2023**: that wages and miscellaneous pay cover the
  reference person's total, and from 2015 the spouse's. Miscellaneous pay is
  one part among several. The other parts have their own fields.
* **Codes**: that 1-9 all mean assigned or edited, that the codes of 1997
  and 1999 are clean, and that the parts of both waves have code 9. Only
  those of 1997 do (pages 648-653).
* **From 2001**: that ``ACCURACY OF WAGES/SALARY-HEAD`` is about the time of
  the interview and has codes 0 and 1 only. It rates last year's pay, as the
  total does (2013, page 329). In 2003 it also has a code 6 (page 291).
* **1977-1992, reference person**: that only wages and other or
  miscellaneous labor income enter. The shared field covers farm and
  business labor too, as the total does.
"""

from __future__ import annotations

from contextlib import suppress
from pathlib import Path

import pandas as pd

from populace_dynamics.data import family, panels, psid

__all__ = [
    "ACCURACY_FIELDS",
    "ANSWERS",
    "PARTS",
    "code_answers",
    "family_accuracy_panel",
    "parts_without_own_field",
]

#: What a code can say about an amount. For a total, the first answer that
#: any of its fields gives applies.
ANSWERS: tuple[str, ...] = ("yes", "undefined", "not_calculated", "no")

#: The parts of a total that a field can cover. ``total`` is the whole
#: total, ``other_than_wages`` everything in it but wages and
#: ``excl_farm_business`` everything but farm and business labor.
#: ``joint_farm`` and ``joint_business`` rate an amount of the couple.
PARTS: tuple[str, ...] = (
    "total",
    "wages",
    "other_than_wages",
    "excl_farm_business",
    "bonus",
    "overtime",
    "tips",
    "commission",
    "other_job",
    "practice",
    "gardening",
    "extra_job",
    "joint_farm",
    "joint_business",
)

#: Wave -> person -> part of the total -> accuracy field and its label in the
#: setup file. ``head`` is the reference person, as in ``family.py``.
ACCURACY_FIELDS: dict[int, dict[str, dict[str, tuple[str, str]]]] = {
    1968: {
        "head": {
            "total": ("V85", "ACCURACY:HD L INC"),
        },
        "spouse": {
            "total": ("V86", "ACCURACY:WIFE INC"),
        },
    },
    1969: {
        "head": {
            "total": ("V515", "ACCRCY LBR INC HD"),
        },
        "spouse": {
            "total": ("V517", "ACCRCY LBR INC WF"),
        },
    },
    1970: {
        "head": {
            "total": ("V1197", "ACC LABOR Y HEAD"),
        },
        "spouse": {
            "total": ("V1199", "ACC LABOR Y WIFE"),
        },
    },
    1971: {
        "head": {
            "total": ("V1898", "ACC LABOR Y HEAD"),
        },
        "spouse": {
            "total": ("V1900", "ACC LABOR Y WIFE"),
        },
    },
    1972: {
        "head": {
            "total": ("V2499", "ACC LABOR Y HEAD"),
        },
        "spouse": {
            "total": ("V2501", "ACC LABOR Y WIFE"),
        },
    },
    1973: {
        "head": {
            "total": ("V3052", "ACC HDS LABOR INC"),
        },
        "spouse": {
            "total": ("V3054", "ACC WFS LABOR INC"),
        },
    },
    1974: {
        "head": {
            "total": ("V3464", "ACC LABOR INC-HD"),
        },
        "spouse": {
            "total": ("V3466", "ACC LABOR INC-WF"),
        },
    },
    1975: {
        "head": {
            "total": ("V3864", "ACC HD LABOR Y"),
        },
        "spouse": {
            "total": ("V3866", "ACC WIFE LABOR Y"),
        },
    },
    1976: {
        "head": {
            "wages": ("V4374", "ACC ANNUAL WAGES"),
            "other_than_wages": ("V4378", "ACC V7"),
        },
        "spouse": {
            "total": ("V4380", "ACC WIFES ANN WAG"),
        },
    },
    1977: {
        "head": {
            "wages": ("V5284", "ACC HEAD 1976 WAGES"),
            "other_than_wages": ("V5288", "ACC HD LABOR Y EXCL WAGE"),
        },
        "spouse": {
            "total": ("V5290", "ACC WIFE 1976 WAGES"),
        },
    },
    1978: {
        "head": {
            "wages": ("V5783", "ACC HEAD 1977 WAGES"),
            "other_than_wages": ("V5787", "ACC HD LABOR Y EXCL WAGE"),
        },
        "spouse": {
            "total": ("V5789", "ACC WIFE 1977 WAGE"),
        },
    },
    1979: {
        "head": {
            "wages": ("V6392", "ACC HEAD 1978 WAGES"),
            "other_than_wages": ("V6397", "ACC HD LABOR Y EXCL WAGE"),
        },
        "spouse": {
            "total": ("V6399", "ACC WF 78 LABOR/WAGE"),
        },
    },
    1980: {
        "head": {
            "wages": ("V6982", "ACC HEAD 1979 WAGES"),
            "other_than_wages": ("V6987", "ACC HD LABOR Y EXCL WAGE"),
        },
        "spouse": {
            "total": ("V6989", "ACC WF 79 LABOR/WAGE"),
        },
    },
    1981: {
        "head": {
            "wages": ("V7574", "ACC HEAD 1980 WAGES"),
            "other_than_wages": ("V7579", "ACC HD LABOR Y EX WAGES"),
        },
        "spouse": {
            "total": ("V7581", "ACC WF 80 LABOR/WAGE"),
        },
    },
    1982: {
        "head": {
            "wages": ("V8266", "ACC HEAD 1981 WAGES"),
            "other_than_wages": ("V8271", "ACC HD LABOR Y EX WAGES"),
        },
        # The label says 80 in the setup file; the field covers 1981.
        "spouse": {
            "total": ("V8274", "ACC WF 80 LABOR/WAGE"),
        },
    },
    1983: {
        "head": {
            "wages": ("V8874", "ACC HEAD 1982 WAGES"),
            "other_than_wages": ("V8879", "ACC HD LABOR Y EX WAGES"),
        },
        "spouse": {
            "total": ("V8882", "ACC WF 82 LABOR/WAGE"),
        },
    },
    1984: {
        "head": {
            "wages": ("V10257", "ACC HEAD 1983 WAGES"),
            "other_than_wages": ("V10262", "ACC HD LABOR Y EXC WAGES"),
        },
        "spouse": {
            "total": ("V10264", "ACC WF 1983 LABOR/Y"),
        },
    },
    1985: {
        "head": {
            "wages": ("V11398", "ACC HEAD 84 WAGES"),
            "other_than_wages": ("V11403", "ACC HD LABOR Y EXC WAGES"),
        },
        "spouse": {
            "total": ("V11405", "ACC WF 84 LABOR/WAGE"),
        },
    },
    1986: {
        "head": {
            "wages": ("V12797", "ACC HEAD 85 WAGES"),
            "other_than_wages": ("V12802", "ACC HD LABOR Y EXC WAGES"),
        },
        "spouse": {
            "total": ("V12804", "ACC WF 85 LABOR/WAGE"),
        },
    },
    1987: {
        "head": {
            "wages": ("V13899", "ACC HEAD 86 WAGES"),
            "other_than_wages": ("V13904", "ACC HD LABOR Y EXC WAGES"),
        },
        "spouse": {
            "total": ("V13906", "ACC WF 86 LABOR/WAGE"),
        },
    },
    1988: {
        "head": {
            "wages": ("V14914", "ACC HEAD 87 WAGES"),
            "other_than_wages": ("V14919", "ACC HD LABOR Y EXC WAGES"),
        },
        "spouse": {
            "total": ("V14921", "ACC WF 87 LABOR/WAGE"),
        },
    },
    1989: {
        "head": {
            "wages": ("V16414", "ACC HEAD 88 WAGES"),
            "other_than_wages": ("V16419", "ACC HD LABOR Y EXC WAGES"),
        },
        "spouse": {
            "total": ("V16421", "ACC WF 88 LABOR/WAGE"),
        },
    },
    1990: {
        "head": {
            "wages": ("V17830", "ACC HEAD 89 WAGES"),
            "other_than_wages": ("V17835", "ACC HD LABOR Y EXC WAGES"),
        },
        "spouse": {
            "total": ("V17837", "ACC WF 89 LABOR/WAGE"),
        },
    },
    1991: {
        "head": {
            "wages": ("V19130", "ACC HEAD 90 WAGES"),
            "other_than_wages": ("V19135", "ACC HD LABOR Y EXC WAGES"),
        },
        "spouse": {
            "total": ("V19137", "ACC WF 90 LABOR/WAGE"),
        },
    },
    1992: {
        "head": {
            "wages": ("V20430", "ACC HEAD 91 WAGES"),
            "other_than_wages": ("V20435", "ACC HD LABOR Y EXC WAGES"),
        },
        "spouse": {
            "total": ("V20437", "ACC WF 91 LABOR/WAGE"),
        },
    },
    1993: {
        "head": {
            "wages": ("V21740", "ACC HD 1992 WAGES"),
            "bonus": ("V21742", "ACC HD 1992 BONUS INCOME"),
            "overtime": ("V21744", "ACC HD 1992 OVERTIME INCOME"),
            "tips": ("V21746", "ACC HD 1992 TIPS INCOME"),
            "commission": ("V21748", "ACC HD 1992 COMMISSION INCOME"),
            "other_job": ("V21750", "ACC HD 1992 OTHER JOB-RELATED INCOME"),
            "practice": ("V21766", "ACC HD 1992 PROF PRACTICE/TRADE"),
            "gardening": ("V21782", "ACC HD 1992 MARKET GARDENING INCOME"),
            "extra_job": ("V21802", "ACC HD 1992 WAGES FROM EXTRA JOB"),
            "joint_farm": ("V21732", "ACC HD AND WF 1992 FARM INCOME"),
            "joint_business": ("V21735", "ACC HD AND WF 1992 BUSINESS INCOME"),
        },
        "spouse": {
            "excl_farm_business": (
                "V21808",
                "ACC WF 1992 LABOR INCOME EXCL BUS/FARM",
            ),
            "joint_farm": ("V21732", "ACC HD AND WF 1992 FARM INCOME"),
            "joint_business": ("V21735", "ACC HD AND WF 1992 BUSINESS INCOME"),
        },
    },
    1994: {
        "head": {
            "wages": ("ER4123", "ACC WAGES AND SALARIES OF HEAD-1993"),
            "bonus": ("ER4125", "ACC BONUS INCOME OF HEAD-1993"),
            "overtime": ("ER4127", "ACC OVERTIME INCOME OF HEAD-1993"),
            "tips": ("ER4129", "ACC TIPS OF HEAD-1993"),
            "commission": ("ER4131", "ACC COMMISSION INCOME OF HEAD-1993"),
            "other_job": ("ER4137", "ACC MISC LABOR INCOME OF HEAD-1993"),
            "practice": ("ER4133", "ACC PROFESSIONL PRACTICE OF HD-1993"),
            "gardening": ("ER4135", "ACC MARKET GARDENING INCOME OF HEAD"),
            "extra_job": ("ER4139", "ACC EXTRA JOB INCOME OF HEAD-1993"),
        },
        "spouse": {
            "total": ("ER4145", "ACC LABOR INCOME OF WIFE-1993"),
        },
    },
    1995: {
        "head": {
            "wages": ("ER6963", "ACC WAGES AND SALARIES OF HEAD-1994"),
            "bonus": ("ER6965", "ACC BONUS INCOME OF HEAD-1994"),
            "overtime": ("ER6967", "ACC OVERTIME INCOME OF HEAD-1994"),
            "tips": ("ER6969", "ACC TIPS OF HEAD-1994"),
            "commission": ("ER6971", "ACC COMMISSION INCOME OF HEAD-1994"),
            "other_job": ("ER6977", "ACC MISC LABOR INCOME OF HEAD-1994"),
            "practice": ("ER6973", "ACC PROFESSIONL PRACTICE OF HD-1994"),
            "gardening": ("ER6975", "ACC MARKET GARDENING INCOME OF HEAD"),
            "extra_job": ("ER6979", "ACC EXTRA JOB INCOME OF HEAD-1994"),
        },
        "spouse": {
            "total": ("ER6985", "ACC LABOR INCOME OF WIFE-1994"),
        },
    },
    1996: {
        "head": {
            "wages": ("ER9214", "ACC WAGES AND SALARIES OF HEAD-1995"),
            "bonus": ("ER9216", "ACC BONUS INCOME OF HEAD-1995"),
            "overtime": ("ER9218", "ACC OVERTIME INCOME OF HEAD-1995"),
            "tips": ("ER9220", "ACC TIPS OF HEAD-1995"),
            "commission": ("ER9222", "ACC COMMISSION INCOME OF HEAD-1995"),
            "other_job": ("ER9228", "ACC MISC LABOR INCOME OF HEAD-1995"),
            "practice": ("ER9224", "ACC PROFESSIONL PRACTICE OF HD-1995"),
            "gardening": ("ER9226", "ACC MARKET GARDENING INCOME OF HEAD"),
            "extra_job": ("ER9230", "ACC EXTRA JOB INCOME OF HEAD-1995"),
        },
        "spouse": {
            "total": ("ER9236", "ACC LABOR INCOME OF WIFE-1995"),
        },
    },
    1997: {
        "head": {
            "total": ("ER12081", "ACC LABOR INCOME-HD"),
        },
        "spouse": {
            "total": ("ER12083", "ACC LABOR INCOME-WF"),
        },
    },
    1999: {
        "head": {
            "total": ("ER16464", "ACC LABOR INCOME-HD"),
        },
        "spouse": {
            "total": ("ER16466", "ACC LABOR INCOME-WF"),
        },
    },
    2001: {
        "head": {
            "wages": ("ER20426", "ACC WAGES AND SALARIES OF HEAD-2000"),
            "bonus": ("ER20428", "ACC BONUS INCOME OF HEAD-2000"),
            "overtime": ("ER20430", "ACC OVERTIME INCOME OF HEAD-2000"),
            "tips": ("ER20432", "ACC TIPS OF HEAD-2000"),
            "commission": ("ER20434", "ACC COMMISSION INCOME OF HEAD-2000"),
            "other_job": ("ER20440", "ACC MISC LABOR INCOME OF HEAD-2000"),
            "practice": ("ER20436", "ACC PROFESSIONL PRACTICE OF HD-2000"),
            "gardening": ("ER20438", "ACC MARKET GARDENING INCOME OF HEAD"),
            "extra_job": ("ER20442", "ACC EXTRA JOB INCOME OF HEAD-2000"),
        },
        "spouse": {
            "total": ("ER20448", "ACC LABOR INCOME OF WIFE-2000"),
        },
    },
    2003: {
        "head": {
            "wages": ("ER24118", "ACC WAGES AND SALARIES OF HEAD LAST YEAR"),
            "bonus": ("ER24120", "ACC BONUS INCOME OF HEAD LAST YEAR"),
            "overtime": ("ER24122", "ACC OVERTIME INCOME OF HEAD LAST YEAR"),
            "tips": ("ER24124", "ACC TIPS OF HEAD LAST YEAR"),
            "commission": (
                "ER24126",
                "ACC COMMISSION INCOME OF HEAD LAST YEAR",
            ),
            "other_job": (
                "ER24134",
                "ACC MISC LABOR INCOME OF HEAD LAST YEAR",
            ),
            "practice": (
                "ER24128",
                "ACC PROFESSIONL PRACTICE OF HD LAST YEAR",
            ),
            "gardening": ("ER24130", "ACC MARKET GARDENING INCOME OF HEAD"),
            "extra_job": ("ER24132", "ACC OF HEAD ADDITIONAL JOB INCOME"),
        },
        "spouse": {
            "total": ("ER24136", "ACC LABOR INCOME OF WIFE LAST YEAR"),
        },
    },
    2005: {
        "head": {
            "wages": ("ER27914", "ACC WAGES AND SALARIES OF HEAD-2004"),
            "bonus": ("ER27916", "ACC BONUS INCOME OF HEAD-2004"),
            "overtime": ("ER27918", "ACC OVERTIME INCOME OF HEAD-2004"),
            "tips": ("ER27920", "ACC TIPS OF HEAD-2004"),
            "commission": ("ER27922", "ACC COMMISSION INCOME OF HEAD-2004"),
            "other_job": ("ER27930", "ACC MISC LABOR INCOME OF HEAD-2004"),
            "practice": ("ER27924", "ACC PROFESSIONL PRACTICE OF HD-2004"),
            "gardening": ("ER27926", "ACC MARKET GARDENING INCOME OF HEAD"),
            "extra_job": ("ER27928", "ACC OF HEAD ADDITIONAL JOB INCOME"),
        },
        "spouse": {
            "total": ("ER27944", "ACC LABOR INCOME OF WIFE-2004"),
        },
    },
    2007: {
        "head": {
            "wages": ("ER40904", "ACC WAGES AND SALARIES OF HEAD-2006"),
            "bonus": ("ER40906", "ACC BONUS INCOME OF HEAD-2006"),
            "overtime": ("ER40908", "ACC OVERTIME INCOME OF HEAD-2006"),
            "tips": ("ER40910", "ACC TIPS OF HEAD-2006"),
            "commission": ("ER40912", "ACC COMMISSION INCOME OF HEAD-2006"),
            "other_job": ("ER40920", "ACC MISC LABOR INCOME OF HEAD-2006"),
            "practice": ("ER40914", "ACC PROFESSIONL PRACTICE OF HD-2006"),
            "gardening": ("ER40916", "ACC MARKET GARDENING INCOME OF HEAD"),
            "extra_job": ("ER40918", "ACC OF HEAD ADDITIONAL JOB INCOME"),
        },
        "spouse": {
            "total": ("ER40934", "ACC LABOR INCOME OF WIFE-2006"),
        },
    },
    2009: {
        "head": {
            "wages": ("ER46812", "ACC WAGES AND SALARIES OF HEAD-2008"),
            "bonus": ("ER46814", "ACC BONUS INCOME OF HEAD-2008"),
            "overtime": ("ER46816", "ACC OVERTIME INCOME OF HEAD-2008"),
            "tips": ("ER46818", "ACC TIPS OF HEAD-2008"),
            "commission": ("ER46820", "ACC COMMISSION INCOME OF HEAD-2008"),
            "other_job": ("ER46828", "ACC MISC LABOR INCOME OF HEAD-2008"),
            "practice": ("ER46822", "ACC PROFESSIONL PRACTICE OF HD-2008"),
            "gardening": ("ER46824", "ACC MARKET GARDENING INCOME OF HEAD"),
            "extra_job": ("ER46826", "ACC OF HEAD ADDITIONAL JOB INCOME"),
        },
        "spouse": {
            "total": ("ER46842", "ACC LABOR INCOME OF WIFE-2008"),
        },
    },
    2011: {
        "head": {
            "wages": ("ER52220", "ACC WAGES AND SALARIES OF HEAD-2010"),
            "bonus": ("ER52222", "ACC BONUS INCOME OF HEAD-2010"),
            "overtime": ("ER52224", "ACC OVERTIME INCOME OF HEAD-2010"),
            "tips": ("ER52226", "ACC TIPS OF HEAD-2010"),
            "commission": ("ER52228", "ACC COMMISSION INCOME OF HEAD-2010"),
            "other_job": ("ER52236", "ACC MISC LABOR INCOME OF HEAD-2010"),
            "practice": ("ER52230", "ACC PROFESSIONL PRACTICE OF HD-2010"),
            "gardening": ("ER52232", "ACC MARKET GARDENING INCOME OF HEAD"),
            "extra_job": ("ER52234", "ACC OF HEAD ADDITIONAL JOB INCOME"),
        },
        "spouse": {
            "total": ("ER52250", "ACC LABOR INCOME OF WIFE-2010"),
        },
    },
    2013: {
        "head": {
            "wages": ("ER58021", "ACC WAGES AND SALARIES OF HEAD-2012"),
            "bonus": ("ER58023", "ACC BONUS INCOME OF HEAD-2012"),
            "overtime": ("ER58025", "ACC OVERTIME INCOME OF HEAD-2012"),
            "tips": ("ER58027", "ACC TIPS OF HEAD-2012"),
            "commission": ("ER58029", "ACC COMMISSION INCOME OF HEAD-2012"),
            "other_job": ("ER58037", "ACC MISC LABOR INCOME OF HEAD-2012"),
            "practice": ("ER58031", "ACC PROFESSIONL PRACTICE OF HD-2012"),
            "gardening": ("ER58033", "ACC MARKET GARDENING INCOME OF HEAD"),
            "extra_job": ("ER58035", "ACC OF HEAD ADDITIONAL JOB INCOME"),
        },
        "spouse": {
            "total": ("ER58051", "ACC LABOR INCOME OF WIFE-2012"),
        },
    },
    2015: {
        "head": {
            "wages": ("ER65201", "ACC WAGES AND SALARIES OF HEAD-2014"),
            "bonus": ("ER65203", "ACC BONUS INCOME OF HEAD-2014"),
            "overtime": ("ER65205", "ACC OVERTIME INCOME OF HEAD-2014"),
            "tips": ("ER65207", "ACC TIPS OF HEAD-2014"),
            "commission": ("ER65209", "ACC COMMISSION INCOME OF HEAD-2014"),
            "other_job": ("ER65215", "ACC MISC LABOR INCOME OF HEAD-2014"),
            "practice": ("ER65211", "ACC PROFESSIONL PRACTICE OF HD-2014"),
            "extra_job": ("ER65213", "ACC OF HEAD ADDITIONAL JOB INCOME"),
        },
        "spouse": {
            "wages": ("ER65229", "ACC WAGES AND SALARIES OF SPOUSE-2014"),
            "bonus": ("ER65231", "ACC BONUS INCOME OF SPOUSE-2014"),
            "overtime": ("ER65233", "ACC OVERTIME INCOME OF SPOUSE-2014"),
            "tips": ("ER65235", "ACC TIPS OF SPOUSE-2014"),
            "commission": ("ER65237", "ACC COMMISSION INCOME OF SPOUSE-2014"),
            "other_job": ("ER65243", "ACC MISC LABOR INCOME OF SPOUSE-2014"),
            "practice": ("ER65239", "ACC PROFESSIONAL PRACTICE OF SP-2014"),
            "extra_job": ("ER65241", "ACC OF SPOUSE ADDITIONAL JOB INCOME"),
        },
    },
    2017: {
        "head": {
            "wages": ("ER71278", "ACC WAGES AND SALARIES OF RP-2016"),
            "bonus": ("ER71280", "ACC BONUS INCOME OF RP-2016"),
            "overtime": ("ER71282", "ACC OVERTIME INCOME OF RP-2016"),
            "tips": ("ER71284", "ACC TIPS OF RP-2016"),
            "commission": ("ER71286", "ACC COMMISSION INCOME OF RP-2016"),
            "other_job": ("ER71292", "ACC MISC LABOR INCOME OF RP-2016"),
            "practice": ("ER71288", "ACC PROFESSIONL PRACTICE OF RP-2016"),
            "extra_job": ("ER71290", "ACC OF RP ADDITIONAL JOB INCOME"),
        },
        "spouse": {
            "wages": ("ER71306", "ACC WAGES AND SALARIES OF SPOUSE-2016"),
            "bonus": ("ER71308", "ACC BONUS INCOME OF SPOUSE-2016"),
            "overtime": ("ER71310", "ACC OVERTIME INCOME OF SPOUSE-2016"),
            "tips": ("ER71312", "ACC TIPS OF SPOUSE-2016"),
            "commission": ("ER71314", "ACC COMMISSION INCOME OF SPOUSE-2016"),
            "other_job": ("ER71320", "ACC MISC LABOR INCOME OF SPOUSE-2016"),
            "practice": ("ER71316", "ACC PROFESSIONAL PRACTICE OF SP-2016"),
            "extra_job": ("ER71318", "ACC OF SPOUSE ADDITIONAL JOB INCOME"),
        },
    },
    2019: {
        "head": {
            "wages": ("ER77300", "ACC WAGES AND SALARIES OF RP-2018"),
            "bonus": ("ER77302", "ACC BONUS INCOME OF RP-2018"),
            "overtime": ("ER77304", "ACC OVERTIME INCOME OF RP-2018"),
            "tips": ("ER77306", "ACC TIPS OF RP-2018"),
            "commission": ("ER77308", "ACC COMMISSION INCOME OF RP-2018"),
            "other_job": ("ER77314", "ACC MISC LABOR INCOME OF RP-2018"),
            "practice": ("ER77310", "ACC PROFESSIONL PRACTICE OF RP-2018"),
            "extra_job": ("ER77312", "ACC OF RP ADDITIONAL JOB INCOME"),
        },
        "spouse": {
            "wages": ("ER77328", "ACC WAGES AND SALARIES OF SPOUSE-2018"),
            "bonus": ("ER77330", "ACC BONUS INCOME OF SPOUSE-2018"),
            "overtime": ("ER77332", "ACC OVERTIME INCOME OF SPOUSE-2018"),
            "tips": ("ER77334", "ACC TIPS OF SPOUSE-2018"),
            "commission": ("ER77336", "ACC COMMISSION INCOME OF SPOUSE-2018"),
            "other_job": ("ER77342", "ACC MISC LABOR INCOME OF SPOUSE-2018"),
            "practice": ("ER77338", "ACC PROFESSIONAL PRACTICE OF SP-2018"),
            "extra_job": ("ER77340", "ACC OF SPOUSE ADDITIONAL JOB INCOME"),
        },
    },
    2021: {
        "head": {
            "wages": ("ER81627", "ACC WAGES AND SALARIES OF RP-2020"),
            "bonus": ("ER81629", "ACC BONUS INCOME OF RP-2020"),
            "overtime": ("ER81631", "ACC OVERTIME INCOME OF RP-2020"),
            "tips": ("ER81633", "ACC TIPS OF RP-2020"),
            "commission": ("ER81635", "ACC COMMISSION INCOME OF RP-2020"),
            "other_job": ("ER81641", "ACC MISC LABOR INCOME OF RP-2020"),
            "practice": ("ER81637", "ACC PROFESSIONL PRACTICE OF RP-2020"),
            "extra_job": ("ER81639", "ACC OF RP ADDITIONAL JOB INCOME"),
        },
        "spouse": {
            "wages": ("ER81655", "ACC WAGES AND SALARIES OF SPOUSE-2020"),
            "bonus": ("ER81657", "ACC BONUS INCOME OF SPOUSE-2020"),
            "overtime": ("ER81659", "ACC OVERTIME INCOME OF SPOUSE-2020"),
            "tips": ("ER81661", "ACC TIPS OF SPOUSE-2020"),
            "commission": ("ER81663", "ACC COMMISSION INCOME OF SPOUSE-2020"),
            "other_job": ("ER81669", "ACC MISC LABOR INCOME OF SPOUSE-2020"),
            "practice": ("ER81665", "ACC PROFESSIONAL PRACTICE OF SP-2020"),
            "extra_job": ("ER81667", "ACC OF SPOUSE ADDITIONAL JOB INCOME"),
        },
    },
    2023: {
        "head": {
            "wages": ("ER85481", "ACC WAGES AND SALARIES OF RP-2022"),
            "bonus": ("ER85483", "ACC BONUS INCOME OF RP-2022"),
            "overtime": ("ER85485", "ACC OVERTIME INCOME OF RP-2022"),
            "tips": ("ER85487", "ACC TIPS OF RP-2022"),
            "commission": ("ER85489", "ACC COMMISSION INCOME OF RP-2022"),
            "other_job": ("ER85495", "ACC MISC LABOR INCOME OF RP-2022"),
            "practice": ("ER85491", "ACC PROFESSIONL PRACTICE OF RP-2022"),
            "extra_job": ("ER85493", "ACC OF RP ADDITIONAL JOB INCOME"),
        },
        "spouse": {
            "wages": ("ER85509", "ACC WAGES AND SALARIES OF SPOUSE-2022"),
            "bonus": ("ER85511", "ACC BONUS INCOME OF SPOUSE-2022"),
            "overtime": ("ER85513", "ACC OVERTIME INCOME OF SPOUSE-2022"),
            "tips": ("ER85515", "ACC TIPS OF SPOUSE-2022"),
            "commission": ("ER85517", "ACC COMMISSION INCOME OF SPOUSE-2022"),
            "other_job": ("ER85523", "ACC MISC LABOR INCOME OF SPOUSE-2022"),
            "practice": ("ER85519", "ACC PROFESSIONAL PRACTICE OF SP-2022"),
            "extra_job": ("ER85521", "ACC OF SPOUSE ADDITIONAL JOB INCOME"),
        },
    },
}

_OTHER_THAN_WAGES = (
    "farm",
    "business",
    "bonus",
    "overtime",
    "commission",
    "practice",
    "roomers",
    "gardening",
)


def parts_without_own_field(wave: int, role: str) -> dict[str, str | None]:
    """The parts of a total with no field of their own in this table.

    Maps each part to the field in :data:`PARTS` that covers it, or to
    ``None`` if no field does. That field can rate more than the part: in
    1993 ``farm``, ``business`` and ``gardening_labor`` are labor parts, and
    their fields rate the whole income. ``{"all": "total"}`` means that one
    field covers the whole total; the module's text says where PSID rates
    parts of such a total too. An empty dict means that every part the
    codebook lists has its own field.
    """
    fields = ACCURACY_FIELDS[wave][role]
    if "total" in fields:
        return {"all": "total"}
    if "other_than_wages" in fields:
        return dict.fromkeys(_OTHER_THAN_WAGES, "other_than_wages")
    if wave == 1993:
        shares = {"farm": "joint_farm", "business": "joint_business"}
        if role == "head":
            shares |= {"gardening_labor": "gardening", "roomers": None}
        return shares
    return {}


def code_answers(wave: int, role: str, part: str) -> dict[int, str]:
    """The codes that the codebook lists for a field, with their answers.

    Each answer is one of :data:`ANSWERS`. Raises :class:`KeyError` if the
    table has no such field for that wave and person.
    """
    if part not in ACCURACY_FIELDS[wave][role]:
        raise KeyError(f"Wave {wave} has no {part!r} field for the {role}.")
    if wave <= 1992:
        return {0: "no", 1: "yes", 2: "yes"}
    if wave == 1993:
        return {0: "no", 1: "yes"}
    if wave in (1997, 1999):
        answers = {0: "no", 1: "yes"}
        if role == "head":
            answers |= {2: "undefined", 3: "undefined"}
        return answers
    if (wave, role, part) == (2001, "head", "extra_job"):
        return {0: "no", 1: "yes", 2: "undefined", 5: "undefined"}
    answers = {0: "no"} | dict.fromkeys(range(1, 6), "yes")
    if wave in (1994, 1995):
        answers[9] = "not_calculated"
    return answers


def _read_fields(wave: int, data_dir: Path | None) -> pd.DataFrame:
    """One wave's family numbers, amounts and accuracy fields, as text.

    These are all the fields that the old reader reads and the added ones.
    So a record that it would read is checked here first.
    """
    sps_path, txt_path = family._family_paths(wave, data_dir)
    labels = psid.parse_sps_labels(sps_path)
    if wave in family._PRE94:
        entry = family._PRE94[wave]
        interview, head, spouse = (
            family._verified(labels, *entry[name], wave)
            for name in ("interview", "head", "wife")
        )
    else:
        number = rf"^{wave} (INTERVIEW #|FAMILY INTERVIEW \(ID\) NUMBER)$"
        interview = family._single(labels, number, wave, "interview number")
        head = family._single(labels, family._HEAD_LABOR, wave, "head labor")
        spouse = family._single(
            labels, family._SPOUSE_LABOR, wave, "spouse labor"
        )
    expected = {
        variable: label
        for fields in ACCURACY_FIELDS[wave].values()
        for variable, label in fields.values()
    }
    psid.verify_labels(labels, expected, context=f"Family wave {wave}")
    layout = psid.parse_sps_layout(sps_path).set_index("name")
    names = [interview, head, spouse, *expected]
    raw = None
    with suppress(UnicodeDecodeError):
        raw = pd.read_fwf(
            txt_path,
            colspecs=[
                (int(layout.loc[n, "start"]) - 1, int(layout.loc[n, "end"]))
                for n in names
            ],
            names=names,
            header=None,
            dtype=str,
            encoding="ascii",
            keep_default_na=False,
        )
    # The errors are raised down here, so that none carries a record with it.
    if raw is None:
        raise ValueError(f"Family wave {wave}: the data file isn't all ASCII.")
    if raw.empty:
        raise ValueError(f"Family wave {wave}: the data file holds no record.")
    if not raw[interview].str.fullmatch(r"\d+").all():
        raise ValueError(
            f"Family wave {wave}: a family number is blank or not a whole "
            "number."
        )
    for amount in (head, spouse):
        if not raw[amount].str.fullmatch(r"(-?\d+)?").all():
            raise ValueError(
                f"Family wave {wave}: variable {amount} holds an amount "
                "that isn't a whole number."
            )
    return raw.rename(columns={interview: "interview"})


def _family_accuracy(wave: int, data_dir: Path | None) -> pd.DataFrame:
    """One wave's codes and answers, a row for each family and person."""
    if wave not in ACCURACY_FIELDS:
        first, last = min(ACCURACY_FIELDS), max(ACCURACY_FIELDS)
        raise ValueError(
            f"Wave {wave} is not in the table, which holds the family "
            f"waves from {first} to {last}."
        )
    raw = _read_fields(wave, data_dir)
    interview = raw["interview"].astype("int64")
    if interview.duplicated().any():
        raise ValueError(f"Family wave {wave}: a family number repeats.")
    frames = []
    for role, fields in ACCURACY_FIELDS[wave].items():
        frame = pd.DataFrame(
            {"interview": interview, "period": wave - 1, "role": role}
        )
        frame["any_assigned"] = "no"
        for part in PARTS:
            frame[f"code_{part}"] = pd.array([pd.NA] * len(raw), dtype="Int8")
        answers = pd.DataFrame(index=raw.index)
        for part, (variable, _) in fields.items():
            listed = code_answers(wave, role, part)
            codes = raw[variable].map({str(code): code for code in listed})
            if codes.isna().any():
                found = {
                    ascii(code) if code else "a blank"
                    for code in raw.loc[codes.isna(), variable]
                }
                raise ValueError(
                    f"Family wave {wave}: variable {variable} holds "
                    f"{', '.join(sorted(found))}, but the codebook "
                    f"lists only {', '.join(map(str, sorted(listed)))}."
                )
            frame[f"code_{part}"] = codes.astype("Int8")
            answers[part] = codes.map(listed)
        for answer in reversed(ANSWERS):
            given = answers.eq(answer).any(axis=1)
            frame.loc[given, "any_assigned"] = answer
        frames.append(frame)
    return pd.concat(frames, ignore_index=True)


def family_accuracy_panel(
    *,
    waves: tuple[int, ...] | None = None,
    data_dir: Path | None = None,
) -> pd.DataFrame:
    """The family earnings panel with the codes of every field in the table.

    Rows, their order and every column but ``earnings_acc`` are those of
    :func:`~populace_dynamics.data.family.family_earnings_panel` for the
    same arguments: ``person_id``, ``period`` (``wave - 1``), ``earnings``,
    ``role``, ``age`` and ``weight``. ``any_assigned`` and one
    ``code_<part>`` column for each of :data:`PARTS` follow; the module's
    text explains them. The columns are the same for any choice of waves.

    ``panel[panel.any_assigned == "no"]`` keeps the amounts for which every
    field the table has for that total says that nothing was assigned, or that
    there was no such income. ``!= "yes"`` would also keep undefined and
    uncalculated ones.

    That panel drops the rows whose amount PSID didn't calculate, so
    ``"not_calculated"`` shows up only where such a code stands beside an
    amount. It also has no rows for wave 1968, whose people can't be
    matched. With a later wave beside it, the 1968 fields are checked but
    reach no row. Wave 1968 alone raises an error, as it does there.

    Raises :class:`ValueError` if a label or a record fails a check, also the
    record of a family without people, or if the individual file has nobody in
    a family in a wave asked for from 1969 on. No message shows a value from a
    record, except an unlisted code.

    In a family file, the labels of the accuracy fields, and through 1993 also
    those of the family number and the two amounts, are compared whole, apart
    from the width of the gaps between words. From 1994 the number's label
    must be one of two texts, and an amount's label must begin as expected;
    capitals don't matter in either. If an amount's label ends in a year,
    written 19xx or 20xx, that must be ``wave - 1``. The rest isn't compared.

    The individual file is read for every wave up to the last one asked for,
    if the labels of that wave are found. Text such as ``7X3`` in a field read
    there raises an error, also in a wave that isn't asked for. The labels are
    found by a few words and a year. If the label of a wave's usual weight has
    changed, another weight of that wave can take its place without an error.
    The labels of the 1968 number and the person number aren't compared.

    Some damage passes. A family record that is blank in every field read is
    skipped, and a blank amount leaves out its row, as in that panel. A person
    whose family number is whole but matches no family is left out in that
    wave without an error. In the individual file, a number written like
    ``2e0`` can pass, and a blank or a word such as ``NA`` can pass as a
    missing number. Records that are lost, joined or cut off can pass too, and
    so can wrong numbers, even ``inf`` as a weight.
    """
    use_waves = tuple(waves) if waves is not None else family.FAMILY_WAVES
    last = max(use_waves, default=0)
    if last < 1969:
        raise ValueError(
            "Ask for a wave from 1969 on; the people of 1968 can't be matched."
        )
    # Some errors of the old readers show a value and don't name the wave, so
    # both files are checked before that panel is built.
    accuracy = pd.concat(
        [_family_accuracy(wave, data_dir) for wave in sorted(set(use_waves))],
        ignore_index=True,
    )
    people = None
    # This opens the individual file's setup file and data file but asks for no
    # record, so an error in the setup file comes through.
    with suppress(UnicodeDecodeError):
        panels.demographic_panel(data_dir=data_dir, nrows=0, max_period=last)
    with suppress(TypeError, ValueError):
        people = panels.demographic_panel(data_dir=data_dir, max_period=last)
    numeric = pd.api.types.is_numeric_dtype
    if people is None or not all(map(numeric, people.dtypes)):
        raise ValueError(
            f"Individual file, waves through {last}: it holds no record, or "
            "something that isn't a number."
        )
    people = people.loc[
        people["period"].isin(use_waves), ["person_id", "period", "interview"]
    ]
    for wave in sorted({*use_waves} - {1968}):
        present = people[people["period"] == wave]
        if present.empty:
            problem = "nobody is found. Has a label changed?"
        elif (present["interview"] % 1 != 0).any():
            problem = "a family number is blank or not a whole number."
        elif present["person_id"].duplicated().any():
            problem = "a person repeats."
        else:
            continue
        raise ValueError(f"Individual file, wave {wave}: {problem}")
    panel = family.family_earnings_panel(waves=use_waves, data_dir=data_dir)
    people = people.assign(period=people["period"] - 1)
    return (
        panel.drop(columns="earnings_acc")
        .merge(
            people,
            on=["person_id", "period"],
            how="left",
            validate="many_to_one",
        )
        .merge(
            accuracy,
            on=["interview", "period", "role"],
            how="left",
            validate="many_to_one",
        )
        .drop(columns="interview")
    )
