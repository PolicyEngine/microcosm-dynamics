"""Second method for steps 1 to 8, written from the statute captures and page.md.

One earnings component's facts go in. One status comes out:
    covered_wages, covered_self_employment, not_covered, unresolved
A set of facts that contradicts itself gives "contradiction".
That is the answer for benefits, from 42 U.S.C. 409-411. With tax=True, decide() gives the
answer for the tax of 26 U.S.C. 3101(a), 3111(a) and 1401(a), where the two laws differ.

Every fact is a value from FACTS, "unknown", or a list of the values still possible.
decide() tries every way to fill what isn't known, drops fillings that contradict
themselves, and returns a status only when all the others agree. The one exception is
mixed_work: if the record doesn't say, the page reads the work as all of one kind, and a
reason says so. facts.md defines each fact. notes.md has the yes/no tables, the dropped
fillings and the open points. changes.md, changes-3.md and changes-4.md list what changed
from second_method-v1.py, second_method-v2.py and second_method-v3.py.
certificate_first_day(), deemed_first_day(), in_deemed_gap() and certificate_days() turn
the days of a nonprofit's certificate into the facts that decide() reads.

Section numbers without a title are 42 U.S.C. No prior and no statistic is used.
Run the self-test with:  python3 -I second_method.py
Add --short to leave out the exact counts, which take most of the time.
"""

import itertools
import sys
import time
from datetime import date

WAGES = "covered_wages"
SELF = "covered_self_employment"
NOT = "not_covered"
OPEN = "unresolved"
BAD = "contradiction"
UNKNOWN = "unknown"

FIRST_YEAR, LAST_YEAR = 1968, 2026
MAIN_YEARS = (1970, 1980, 1985, 1990, 1992, 2020)

YN = ("no", "yes")
FACTS = {
    "role": ("employee", "own_business"),
    "mixed_work": YN,
    "pay_period_split": ("half_or_more", "under_half", "varies"),
    "job_months": ("before", "after", "both"),
    "place": ("us", "american_vessel", "foreign_vessel", "abroad", "northern_marianas"),
    "status": ("citizen", "resident_alien", "nonresident_alien"),
    "visa": ("none", "f_or_j", "m", "q", "temporary_farm", "guam_philippine"),
    "visa_purpose": YN,
    "age": ("under_18", "turned_18", "18_to_20", "21_or_over"),
    "employer": (
        "private_person", "business", "nonprofit_501c3", "other_exempt", "church",
        "federal", "state_local", "dc_guam_samoa", "tribe", "railroad",
        "foreign_government", "foreign_instrumentality", "international_org",
    ),
    "american_employer": YN,
    "communist_org": YN,
    "coverage_agreement": YN,
    "certificate_days": ("inside", "outside", "split"),
    "deemed_gap": ("none", "all", "part"),
    "coverage_request": ("none", "title_ii_only", "title_ii_and_tax"),
    "exempt_law": ("section_501", "section_521", "section_401a"),
    "earned_when": ("this_year", "other_year"),
    "work": (
        "ordinary", "minister", "religious_order", "student_nurse", "club_domestic",
        "domestic", "farm_domestic", "casual", "farm", "homework", "share_farmer",
        "fishing_crew", "newspaper_delivery", "newspaper_vendor", "election_worker",
        "tribal_council", "real_estate_or_direct_sales",
    ),
    "second_kind": ("none", "farm", "homework", "election_worker"),
    "farm_for_profit": YN,
    "student": ("no", "elsewhere", "at_employer", "at_supported_school"),
    "relation": ("none", "child_of_employer", "spouse_of_employer", "parent_of_employer"),
    "parent_care_exception": YN,
    "principal_occupation": YN,
    "fed_role": ("civilian", "legislative_staff", "elected", "inmate_trainee_emergency",
                 "active_duty", "inactive_duty_training"),
    "student_employee": ("no", "named", "designated", "intern_or_resident"),
    "fed_1983_exclusion": YN,
    "fed_continuing": YN,
    "fed_exception": YN,
    "uniformed_exception": ("none", "unpaid_leave", "railroad_service"),
    "peace_corps": YN,
    "foreign_system_only": YN,
    "us_system_agreement": YN,
    "public_office": ("no", "employee", "not_employee"),
    "agreement_election_limit": ("none", "statute", "year_100", "quarter_50"),
    "sl_member": YN,
    "sl_service": ("ordinary", "relief_inmate_emergency", "fee_basis"),
    "foreign_instr_certified": YN,
    "intl_transfer": YN,
    "order_vow": YN,
    "order_election": YN,
    "church_election": YN,
    "church_unrelated": YN,
    "fishing_terms": ("share_only", "share_and_small_cash", "share_and_kind", "other"),
    "fishing_taxed": YN,
    "seller_words": ("none", "general", "newspaper", "both"),
    "contract_3508": YN,
    "se_exemption": YN,
    "pay_form": ("cash", "noncash", "cash_tips", "noncash_tips"),
    "cash_equivalent": YN,
    "transfer_months": ("before", "after", "both"),
    "one_employer": YN,
    "other_pay": ("none", "other_work", "other_form", "cash_tips", "several"),
    "farm_second_test": YN,
    # "annual_pay" is a whole number of cents. Its values for "unknown" come from pay_cells().
}
ALL_NAMES = tuple(FACTS) + ("annual_pay",)

# Employment coverage thresholds in dollars (26 U.S.C. 3121(x); 418(c)(8)(B); captured table).
DOMESTIC = dict(zip(range(1994, 2027), (
    1000, 1000, 1000, 1000, 1100, 1100, 1200, 1300, 1300, 1400, 1400, 1400, 1500, 1500,
    1600, 1700, 1700, 1700, 1800, 1800, 1900, 1900, 2000, 2000, 2100, 2100, 2200, 2300,
    2400, 2600, 2700, 2800, 3000)))
ELECTION = dict(zip(range(1994, 2027), (
    100, 1000, 1000, 1000, 1000, 1000, 1100, 1100, 1200, 1200, 1200, 1200, 1300, 1300,
    1400, 1500, 1500, 1500, 1500, 1600, 1600, 1600, 1700, 1800, 1800, 1800, 1900, 2000,
    2000, 2200, 2300, 2400, 2500)))
ELECTION.update({1991: 100, 1992: 100, 1993: 100})

GOVERNMENT = ("federal", "state_local", "dc_guam_samoa")
FOREIGN = ("foreign_government", "foreign_instrumentality", "international_org")
EXEMPT = ("nonprofit_501c3", "other_exempt", "church")
UNIFORMED = ("active_duty", "inactive_duty_training")
# The kinds of work that can also meet a second definition, and which one (notes.md).
PAIRS = {
    "domestic": ("farm",),
    "farm_domestic": ("farm",),
    "casual": ("farm", "homework"),
    "farm": ("homework",),
    "homework": ("farm", "election_worker"),
    "election_worker": ("homework",),
    "tribal_council": ("election_worker",),
}
UNSTATED_MIX = "410(b): the record doesn't say whether the work is mixed; read as one kind"


def pay_cells(year):
    """One amount in cents for each range of annual pay that the year's limits can tell apart."""
    cuts = {2000, 24000}  # tips: under one month's limit, or twelve times it
    cuts |= {5000, 20000, 15000}  # $50 a quarter, and farm pay
    if year >= 1978:
        cuts.add(10000)
    if year >= 1994:
        cuts.add(DOMESTIC[year] * 100)
    if year >= 1991:
        cuts.add(ELECTION[year] * 100)
    return (1,) + tuple(sorted(cuts))


class Need(Exception):
    """Raised when a rule reads a fact that isn't filled yet."""


class Job:
    """One set of facts for one year."""

    __slots__ = ("year", "known", "tax", "why", "sure")

    def __init__(self, year, known, tax=False):
        self.year, self.known, self.tax = year, known, tax
        self.why, self.sure = None, None

    def __getitem__(self, name):
        try:
            return self.known[name]
        except KeyError:
            raise Need(name) from None

    def yes(self, name):
        return self[name] == "yes"

    def is_kind(self, kind):
        """Does the work meet this definition, as its first kind or its second?"""
        work = self["work"]
        if work == kind:
            return True
        return kind in PAIRS.get(work, ()) and self["second_kind"] == kind

    def changed(self, change_year):
        """Is the later rule in force, for a rule that changes inside change_year?

        True, False, or None when the job runs over the date (choice C on the page).
        """
        if self.year != change_year:
            return self.year > change_year
        return {"before": False, "after": True, "both": None}[self["job_months"]]

    def handed_over(self):
        """changed(), by the day that the pay was handed over."""
        return {"before": False, "after": True, "both": None}[self["transfer_months"]]

    def in_us(self):
        """Is the work done in the United States, as 410(i) uses the words?

        The Covenant's section 606(b), as Pub. L. 98-213 9 changed it, brings in the Northern
        Mariana Islands on 1 January 1987, as the laws "apply to Guam".
        """
        place = self["place"]
        return place == "us" or (place == "northern_marianas" and self.year >= 1987)


# ---------------------------------------------------------------- a nonprofit's certificate
# Former 26 U.S.C. 3121(k) and 26 CFR 31.3121(k)-1 and -4. The answers go into the facts
# certificate_days and deemed_gap. All days are datetime.date.

def add_months(day, months):
    """The first day of the month that comes so many months after day's month."""
    count = day.year * 12 + day.month - 1 + months
    return date(count // 12, count % 12 + 1, 1)


def quarter(day):
    """The first day of day's calendar quarter."""
    return date(day.year, (day.month - 1) // 3 * 3 + 1, 1)


def earliest_start(filed):
    """The first quarter that a certificate filed on this day can be made effective for."""
    now = quarter(filed)
    if filed > date(1965, 7, 30):  # Pub. L. 89-97 316(a)
        return add_months(now, -60)
    if filed >= date(1960, 1, 1):  # Pub. L. 85-840 405(a)
        return add_months(now, -12)
    if filed > date(1958, 8, 28):
        return date(1956, 1, 1)
    return now if filed >= date(1957, 1, 1) else add_months(now, 3)


def reached_from(filed, start, hired, listed):
    """The earliest of the days on which clauses (i) and (ii) reach a worker, or None.

    listed: the day from which the list counts for this worker, or None.
    """
    days = []
    if hired >= add_months(quarter(filed), 3):  # former 410(a)(8)(B)(ii)
        days.append(hired)
    if listed is not None:  # (i)
        days.append(max(start, listed, hired))
    return min(days) if days else None


def certificate_first_day(filed, start, hired, signed=None):
    """The first day of a worker's service that a filed certificate covers, or None.

    start: the first day of the quarter that the organization chose. hired: the day the
    worker entered its employ, or last came back to it; if the certificate is for one of the
    two groups in (k)(1)(E), the day the worker joined that group. signed: None, "list" for the list
    filed with the certificate, or the day that a later list with the signature was filed.
    """
    after = add_months(quarter(filed), 3)
    if start != quarter(start) or not earliest_start(filed) <= start <= after:
        raise ValueError("a certificate filed then can't start on that day")
    listed = None
    if signed == "list":
        listed = start
    elif signed is not None and signed < add_months(after, 24):  # (k)(1)(A)
        # (k)(1)(C): a list filed after the first month counts from its own quarter
        listed = start if signed < add_months(after, 1) else quarter(signed)
    return reached_from(filed, start, hired, listed)


def deemed_first_day(began, hired, taxed, refunded_from=None):
    """The same for a certificate deemed filed under former 3121(k)(4) or (5).

    began: the first day of the period for which the taxes were paid. taxed: were they paid
    for this worker in that period? refunded_from: a day in the first quarter whose taxes
    were refunded or credited before 9 September 1976, for (k)(5), or None for (k)(4).
    """
    if refunded_from is None:
        filed, start = began, quarter(began)
    else:
        filed = date(1978, 4, 1)  # Pub. L. 95-216 312(a)
        start = max(quarter(refunded_from), date(1973, 7, 1))
    return reached_from(filed, start, hired, start if taxed else None)


def in_deemed_gap(paid, began, ended, hired, taxed, tax_paid=None):
    """Does former 3121(k)(4)(C) take this pay's service out of a (k)(4) certificate?

    paid: the day of the pay. ended: the last day of the tax-paying period, or None if it
    was still running on 1 October 1976. tax_paid: the day that this pay's tax was paid.
    """
    if paid >= date(1977, 7, 1):
        return False
    if tax_paid is not None and tax_paid <= date(1976, 10, 19):
        return False
    stopped = ended is not None and ended < date(1976, 10, 1) and paid > ended
    newcomer = hired >= add_months(quarter(began), 3) and not taxed
    return stopped or newcomer


def certificate_days(first, last, work_began, work_ended):
    """The fact certificate_days for work between two days.

    last: the last day of the quarter with which the certificate was ended, or None.
    """
    if last is None or last >= date(1983, 3, 31):  # Pub. L. 98-21 102(d)
        last = date(1983, 12, 31)
    if first is None or first > work_ended or last < work_began:
        return "outside"
    return "inside" if first <= work_began and work_ended <= last else "split"


# ---------------------------------------------------------------- the exclusions, 410(a)
# Each returns True (excluded), False (not excluded) or None (the text or the page leaves
# it open). The order of the list sets only which reason comes first.

def hospital_student(j):
    """A student-employee under 5 U.S.C. 5351(2), other than an intern or a resident."""
    return j["student_employee"] in ("named", "designated")


def fed(j):  # 410(a)(5)-(6), now and as they stood in January 1983
    if j["employer"] != "federal":
        return False
    role = j["fed_role"]
    if role == "inmate_trainee_emergency":
        return True  # former (6)(C)(iii)-(v); now (6)(A)-(C)
    if role in UNIFORMED:
        return None  # only when 410(l)(1) doesn't reach it; no capture settles this
    if role == "elected":
        return j.year <= 1983  # former (6)(C)(i); now (5)(C) and (F)
    if role == "civilian" and hospital_student(j):
        return True  # former (6)(C)(iv); now (6)(B)
    if role == "civilian" and not j.yes("fed_1983_exclusion"):
        return False  # (5)(A) fails
    if j.year <= 1983:
        return True
    return j.yes("fed_continuing") and not j.yes("fed_exception")  # (5)(B), (C)-(H)


def election_pay_low(j):  # 410(a)(7)(F)(iv)
    return with_other(j, below(j, ELECTION[j.year] * 100), ("other_form",))


def state(j):  # 410(a)(7), for service that no agreement includes
    if j["employer"] != "state_local":
        return False
    new = j.changed(1991)  # (7)(F): service after 1 July 1991
    if new is False:
        return True
    service = j["sl_service"]
    if service == "fee_basis" and not j.yes("sl_member") and j.yes("se_exemption"):
        # (7)(F)(v) needs a position "treated pursuant to section 411(c)(2)(E)" as a
        # business. The text doesn't say whether one is after the 1968 election.
        return None
    if service != "ordinary" or j.yes("sl_member"):
        return True  # excluded under both rules
    if j.is_kind("election_worker"):
        low = election_pay_low(j)
        if low is not False:
            return low
    return False if new else None


def dc(j):  # 410(a)(7)(C)-(E). The page leaves the rest unresolved; notes.md has the text.
    if j["employer"] != "dc_guam_samoa":
        return False
    return True if hospital_student(j) else None  # (7)(D)(ii), and (7) before (D) began


def tribal(j):  # 410(a)(22); before 20 September 2018, POMS RS 01901.700 C.1
    return j["work"] == "tribal_council"


def railroad(j):  # 410(a)(9)
    return j["employer"] == "railroad"


def foreign_gov(j):  # 410(a)(11)-(12)
    e = j["employer"]
    return e == "foreign_government" or (
        e == "foreign_instrumentality" and j.yes("foreign_instr_certified"))


def intl_org(j):  # 410(a)(15); the 410(r) transfers are settled before this
    return j["employer"] == "international_org"


def nonprofit_old(j):  # former 410(a)(8)(B)
    if j.year >= 1984 or j["employer"] not in ("nonprofit_501c3", "church"):
        return False
    out, certificate = True, j.yes("coverage_agreement")
    if certificate:
        out = {"inside": False, "outside": True, "split": None}[j["certificate_days"]]
        if out is False and j.year <= 1977:  # former 3121(k)(4)(C)
            out = {"none": False, "all": True, "part": None}[j["deemed_gap"]]
    if out is not False:
        request = j["coverage_request"]
        # Pub. L. 86-778 105(b): "for purposes of title II", in a certificate's period
        if request == "title_ii_only" and certificate and not j.tax:
            return False
        # Pub. L. 94-563 3 and Pub. L. 95-216 312(c)
        if request == "title_ii_and_tax" and j.year <= 1977:
            return False
    return out


def clergy(j):  # 410(a)(8)(A)
    if j["work"] == "minister":
        return True
    return j["work"] == "religious_order" and not (
        j.yes("order_vow") and j.yes("order_election"))


def church(j):  # 410(a)(8)(B), service after 1983
    return (j.year >= 1984 and j["employer"] == "church"
            and j.yes("church_election") and not j.yes("church_unrelated"))


def club(j):  # 410(a)(2)
    return j["work"] == "club_domestic" and j["student"] != "no"


def student(j):  # 410(a)(10)
    if j["student"] == "at_supported_school":
        return j.year >= 1973  # (B), added by Pub. L. 92-603 129
    return j["student"] == "at_employer"


def nurse(j):  # 410(a)(13)
    return j["work"] == "student_nurse"


def family(j):  # 410(a)(3)
    if j["employer"] != "private_person" or j["relation"] == "none":
        return False
    who = j["relation"]
    home_or_casual = j["work"] in ("domestic", "farm_domestic", "casual")
    if who == "child_of_employer":
        if j["age"] == "under_18":
            return True
        if j["age"] == "21_or_over":
            return False
        return j.year <= 1987 or home_or_casual
    if who == "spouse_of_employer":
        return j.year <= 1987 or home_or_casual
    if not home_or_casual:
        return False
    return not (j["work"] != "casual" and j.yes("parent_care_exception"))


def domestic_minor(j):  # 410(a)(21), service after 1994
    return (j.year >= 1995 and j["work"] in ("domestic", "farm_domestic")
            and j["age"] in ("under_18", "turned_18")
            and not j.yes("principal_occupation"))


def foreign_farm(j):  # 410(a)(1)
    if j["visa"] != "temporary_farm":
        return False
    # Pub. L. 108-203 423(c) took domestic service out of 410(f)(5) in 2004
    farm = j.is_kind("farm") or (j["work"] == "farm_domestic" and j.year <= 2003)
    return True if farm else None


def share_farmer(j):  # 410(a)(16)
    return j["work"] == "share_farmer"


def fishing(j):  # 410(a)(20) and its effective-date notes
    if j["work"] != "fishing_crew" or j["fishing_terms"] == "other":
        return False
    terms = j["fishing_terms"]
    if terms == "share_and_small_cash":
        if j.year <= 1984:
            return False  # the old text allowed no cash besides the share
        return True if j.year >= 1995 else not j.yes("fishing_taxed")
    if terms == "share_and_kind" and j.year >= 1985 and not j.tax:
        # Pub. L. 104-188 1116(a): "any additional compensation" in 410(a)(20)(A), but "any
        # cash remuneration" in 26 U.S.C. 3121(b)(20)(A), as in both before
        return False if j.year >= 1995 else j.yes("fishing_taxed")
    # Pub. L. 94-455 1207(f)(4)(B): shares received before 4 October 1976
    if j.year <= 1976 and j.yes("fishing_taxed"):
        return False if j.year <= 1975 else j.handed_over()
    return True


def newspapers(j):  # 410(a)(14)
    return j["work"] == "newspaper_vendor" or (
        j["work"] == "newspaper_delivery" and j["age"] == "under_18")


def communist(j):  # former 410(a)(17), repealed 19 December 2014
    if j.year > 2014 or not j.yes("communist_org"):
        return False
    gone = j.changed(2014)
    return None if gone is None else not gone


def foreign_ship(j):  # 410(a)(4)
    return j["place"] == "foreign_vessel" and (
        j["status"] != "citizen" or not j.yes("american_employer"))


def guam(j):  # 410(a)(18)
    if j["visa"] != "guam_philippine":
        return False
    # The Covenant applies the law "as" to Guam, but the paragraph names Guam alone
    return None if j["place"] == "northern_marianas" else True


def exchange_visa(j):  # 410(a)(19)
    v = j["visa"]
    if v not in ("f_or_j", "m", "q") or (v == "m" and j.year <= 1986):
        return False
    if v == "q" and j.year < 1994:
        return False
    if j["status"] != "nonresident_alien" or not j.yes("visa_purpose"):
        return False
    if v == "q" and j.changed(1994) is not True:
        return j.changed(1994)
    # "the period he is temporarily present in the United States"
    answer = True if j.in_us() else None if j["place"].endswith("vessel") else False
    if answer and v == "m" and j.year <= 1988:
        return None  # added in November 1988, reaching back by the date of a grant
    return answer


EXCLUSIONS = [
    (1, "federal 410(a)(5)-(6)", fed),
    (1, "state or local 410(a)(7)", state),
    (1, "D.C., Guam or Samoa 410(a)(7)(C)-(E)", dc),
    (1, "tribal council 410(a)(22)", tribal),
    (1, "railroad 410(a)(9)", railroad),
    (1, "foreign government 410(a)(11)-(12)", foreign_gov),
    (1, "international organization 410(a)(15)", intl_org),
    (1, "nonprofit before 1984, former 410(a)(8)(B)", nonprofit_old),
    (2, "minister or order 410(a)(8)(A)", clergy),
    (2, "electing church 410(a)(8)(B)", church),
    (3, "college club 410(a)(2)", club),
    (3, "student 410(a)(10)", student),
    (3, "student nurse 410(a)(13)", nurse),
    (4, "family 410(a)(3)", family),
    (4, "domestic worker under 18 410(a)(21)", domestic_minor),
    (5, "foreign farm worker 410(a)(1)", foreign_farm),
    (5, "share farmer 410(a)(16)", share_farmer),
    (5, "fishing crew 410(a)(20)", fishing),
    (5, "newspapers 410(a)(14)", newspapers),
    (5, "Communist organization, former 410(a)(17)", communist),
    (6, "foreign ship or aircraft 410(a)(4)", foreign_ship),
    (6, "Philippine worker in Guam 410(a)(18)", guam),
    (6, "F, J, M or Q visa 410(a)(19)", exchange_visa),
]


# ---------------------------------------------------------------- step 7, pay too low

def below(j, limit):
    """Is a year's pay from one employer under an annual limit? None without that fact."""
    if not j.yes("one_employer"):
        return None
    return j["annual_pay"] < limit


def by_period(j, limit, periods):
    """Choice D, for a limit that applies to each quarter (4 periods) or month (12).

    True: under the limit in every period. A number: the pay is at least the limit times
    the periods, so at least one period meets it. At most that many cents fall in periods
    under the limit: one period fewer, times the largest amount under the limit.
    """
    if not j.yes("one_employer"):
        return None
    if j["annual_pay"] < limit:
        return True
    return (periods - 1) * (limit - 1) if j["annual_pay"] >= periods * limit else None


def quarterly(j, limit):
    return by_period(j, limit, 4)


def with_other(j, low, counted):
    """Pay under a limit stays open if the limit also counts other pay from the employer."""
    if low is True and j["other_pay"] in counted + ("several",):
        return None
    return low


def casual_low(j, low):
    """Casual pay under the limit. POMS RS 01901.520 A: "never work for a corporation"."""
    return None if low is True and j["employer"] != "private_person" else low


def farm_cash(j):
    """Does farm pay count as cash? POMS RS 01402.020 A and D, on SSA Ruling 95-3p."""
    if j["pay_form"] == "cash":
        return True
    if j.year < 1995 or not j.yes("cash_equivalent"):
        return False
    if j.year == 1995:  # from 7 August, by the date of the transfer
        return j.handed_over()
    return True


def exempt_limits(j, form):
    """The limit for an exempt organization or a farmers' cooperative."""
    law = j["exempt_law"] if j["employer"] == "other_exempt" else "section_501"
    if law == "section_401a" and (j.tax or j.year <= 1977):
        # 26 U.S.C. 3121(a)(16) and former (b)(10)(A) leave these trusts out. So did
        # section 101 of the 1939 Code, which former 410(a)(10)(A) named.
        return
    if j.year <= 1978 and j["earned_when"] == "other_year":
        # 26 CFR 31.3121(b)(10)-1(a): "earned during a calendar quarter", not paid in it
        yield "exempt employer, former 410(a)(10)(A), by the quarter of the work", None
    elif j.year <= 1977:  # "the remuneration for such service", whoever pays it
        yield "exempt employer, former 410(a)(10)(A)", with_other(
            j, quarterly(j, 5000), ("other_work", "other_form", "cash_tips"))
    elif form != "cash_tips":  # "paid in such year by the organization"
        low = with_other(j, below(j, 10000), ("other_work", "other_form"))
        if low is True and law == "section_521" and not j.tax:
            low = None  # 409(a)(14)(A) names section 501 only; 26 U.S.C. 521(a), end
        yield "exempt employer 409(a)(14)(A)", low


def job_limits(j):
    """The limits that count pay for all of the job's work: tips and exempt employers."""
    form = j["pay_form"]
    if form == "noncash_tips":
        yield "tips 409(a)(10)(A)", True
        return
    if form == "cash_tips":
        yield "tips 409(a)(10)(B)", with_other(j, by_period(j, 2000, 12), ("cash_tips",))
    # 409(g) values an electing order's pay at $100 a month or more
    if j["employer"] in EXEMPT and j["work"] != "religious_order":
        yield from exempt_limits(j, form)


def household(j):
    """The limit for cash pay in the employer's home, 409(a)(6)(B)."""
    if j.year <= 1993:
        return quarterly(j, 5000)
    low = below(j, DOMESTIC[j.year] * 100)
    if low is True and j.year == 1994 and not j.tax:
        # Pub. L. 103-387 2(a)(4): credit as if the limit hadn't changed. On a farm run for
        # profit, the old text left the work to the farm limit.
        if j["work"] == "domestic":
            return quarterly(j, 5000)
        return False if j.yes("farm_second_test") else below(j, 15000)
    return low


def kind_limits(j):
    """The limits that count only one kind of work, and only what the employer pays."""
    form, work, old = j["pay_form"], j["work"], j.year <= 1977
    if form not in ("cash", "noncash"):
        return
    home = work == "domestic" or (work == "farm_domestic" and j.year >= 1994)
    land = j.is_kind("farm") or (work == "farm_domestic" and j.year <= 1993)
    # 409(a)(6)(C), last sentence: the paragraph leaves out work described in 410(f)(5)
    casual = work == "casual" and not (land and j.yes("farm_for_profit"))
    if form == "noncash" and (home or casual):
        yield "pay other than cash 409(a)(6)(A)", casual_low(j, True) if casual else True
    if home:
        yield "domestic 409(a)(6)(B)", household(j)
    if casual:
        yield "casual 409(a)(6)(C)", casual_low(
            j, quarterly(j, 5000) if old else below(j, 10000))
    if land:
        counts = farm_cash(j)
        if counts is not True:
            yield "farm pay other than cash 409(a)(7)(A)", None if counts is None else True
        elif j.yes("farm_second_test"):
            yield "farm 409(a)(7)(B)", False
        else:
            # Pay in the other form can count as cash too, from the ruling on
            more = ("other_form",) if j.year >= 1995 else ()
            yield "farm 409(a)(7)(B)", with_other(j, below(j, 15000), more)
    if j.is_kind("homework") and form == "noncash":
        # With no cash at all, the cash is under the limit
        counted = land and farm_cash(j) is not False
        yield "homework 409(a)(8)", (
            None if counted else with_other(j, True, ("other_form",)))
    elif j.is_kind("homework"):
        yield "homework 409(a)(8)", quarterly(j, 5000) if old else below(j, 10000)


def pay_limits(j):
    """Each limit that applies: True (not wages), False (met), None (open) or a number.

    A number is the most cents that the limit can take out; the rest is covered.
    """
    yield from job_limits(j)
    yield from kind_limits(j)


def named_pay_limits(j, service):
    """Pay for a uniformed member or a Peace Corps volunteer, 409(d) and (e)."""
    form = j["pay_form"]
    clause = "409(d)" if service == "410(l)" else "409(e)"
    if form in ("cash_tips", "noncash_tips"):
        yield clause + ": tips aren't the pay that it names", True
    elif form == "noncash":
        # POMS NL 00902.500 MSV516: basic pay leaves out "food, clothing and shelter"
        active = service == "410(l)" and j["fed_role"] == "active_duty"
        yield clause + ": pay other than cash", True if active else None
    elif service == "410(o)" and j.year >= 1990 and not j.tax:
        # 26 U.S.C. 3121(i)(3), for the tax, is subject to (a)(1) alone.
        # 409(e) is "subject to the provisions of subsection (a)". Until Pub. L. 101-239
        # renumbered section 409, subsection (a) was the yearly maximum alone. 409(d) is
        # subject to (a)(1), the same maximum, so no limit here touches basic pay.
        yield from pay_limits(j)


def take_limits(j, limits, excluded, reason):
    """Apply limits to pay that isn't excluded yet: (excluded, reason, most cents out)."""
    most = None
    for name, low in limits:
        if low is True:
            return True, "step 7: " + name, None
        if low is None and excluded is False:
            excluded, reason = None, "step 7 open: " + name
        if low is not None and low is not False:
            most = max(most or 0, low)
    return excluded, reason, most


# ---------------------------------------------------------------- step 8, 411(b)-(c)

def named_in_411(j, agreement, transfer=False):
    """Employee service that 411(c)(2) or (4) treats as a trade or business."""
    work, employer = j["work"], j["employer"]
    if employer == "railroad":
        return False  # (c)(3), whatever (c)(2) and (4) name
    if not agreement and officer(j):
        return j["sl_service"] == "fee_basis"  # (c)(1), the functions of a public office
    if work == "share_farmer" or work == "minister":
        return True  # (c)(2)(B); (c)(2)(D) with (c)(4)
    if work == "religious_order":
        return not j.yes("order_vow")  # (c), last sentence
    if work == "newspaper_vendor" and j["age"] != "under_18":
        return True  # (c)(2)(A)
    if ((foreign_gov(j) or (intl_org(j) and not transfer))
            and j.in_us() and j["status"] == "citizen"):
        return True  # (c)(2)(C)
    if employer == "state_local" and not agreement and j["sl_service"] == "fee_basis":
        return True  # (c)(2)(E), fees received after 1967
    if church(j) and not clergy(j):
        return True  # (c)(2)(G)
    if fishing(j) is not False:  # (c)(2)(F)
        child = (employer == "private_person" and j["relation"] == "child_of_employer"
                 and (j["age"] == "under_18"
                      or (j.year <= 1987 and j["age"] != "21_or_over")))
        # Pub. L. 99-272 13303(c)(2), enacted 7 April 1986; Pub. L. 100-647 8016(a)(4), (b)(2)
        later = j.changed(1986) if child else False
        return fishing(j) if later is False else None if later is None else False
    return False


def self_employment(j, named, employee=False):
    if named is False:
        return NOT
    if j["status"] == "nonresident_alien" and not us_system(j):
        return NOT  # 411(b)
    if j.yes("se_exemption"):  # 411(c)(4)-(6)
        # Pub. L. 99-514 1882(a), without a date of its own, was enacted on 22 October 1986.
        # Pub. L. 101-239 10204(a) turned it round for taxable years beginning after 1989.
        if not (employee and 1986 <= j.year <= 1989 and church(j) and not clergy(j)):
            return NOT
        if j.year == 1986:
            return OPEN
    return SELF if named else OPEN


# ---------------------------------------------------------------- one complete set of facts

def agreement_covers(j):
    """418(a)(2) and 418a(a)(2): included service is employment whatever 410(a) says.

    True or False. For election work, None if the agreement's own pay limit leaves it open,
    or a number: the most cents that can fall in quarters under a limit by quarter.
    """
    if j["employer"] == "state_local":
        if not j.yes("coverage_agreement"):
            return False
        if not j.is_kind("election_worker"):
            return True
        kind = j["agreement_election_limit"]
        if kind == "none":
            return True
        if kind == "quarter_50" or (kind == "statute" and j.year <= 1977):
            low = quarterly(j, 5000)
        elif kind == "year_100" or j.year <= 1994:
            low = below(j, 10000)
        else:
            low = below(j, ELECTION[j.year] * 100)
        low = with_other(j, low, ("other_form",))
        return not low if isinstance(low, bool) else low
    # 418a(c)(2): a tribe's agreement can reach back to service whose taxes were paid
    return j["work"] == "tribal_council" and j.yes("coverage_agreement")


def officer(j):
    """A state or local officer whom 410(j) doesn't make an employee."""
    return j["employer"] == "state_local" and j["public_office"] == "not_employee"


def us_system(j):
    """410(a)(C) and 411(b): an agreement under section 433 puts the work under this system."""
    return j.year >= 1978 and j.yes("us_system_agreement")


def outside_definition(j):
    """Why the opening words of 410(a) don't reach the work, or None."""
    if officer(j):
        return "410(a), (j): an officer who isn't an employee"
    if j["place"] in ("abroad", "northern_marianas") and not j.in_us():
        # (B): a citizen, or from 1984 a resident, of an American employer. (C): an
        # agreement designates the work. Either is enough.
        who = ("citizen",) if j.year <= 1983 else ("citizen", "resident_alien")
        if not (j["status"] in who and j.yes("american_employer")) and not us_system(j):
            return "410(a): work abroad outside the definition"
    return None


def not_an_employee(j):
    """26 U.S.C. 3508 through 410(q): True, False, or None where its words leave it open."""
    work = j["work"]
    if work == "real_estate_or_direct_sales":
        return j.year >= 1983 and j.yes("contract_3508")
    if work not in ("newspaper_delivery", "newspaper_vendor") or j.year < 1983:
        return False
    words = j["seller_words"]
    if j.year >= 1996 and words in ("newspaper", "both"):  # (b)(2)(A)(iii)
        return j.yes("contract_3508")
    if words in ("general", "both") and j.yes("contract_3508"):
        return None  # (i)-(ii): no capture says whether a paper is a "consumer product"
    return False


def named_service(j):
    """Service that 410(l) or (o) makes employment "notwithstanding" 410(a), or None."""
    if j["employer"] != "federal":
        return None
    role = j["fed_role"]
    if role == "civilian" and j.yes("peace_corps"):
        return "410(o)"
    if role == "active_duty" or (role == "inactive_duty_training" and j.year >= 1988):
        if j["uniformed_exception"] != "railroad_service":  # (l)(4)(A)
            return "410(l)"
    return None


def all_excluded(j):
    """Does a paragraph exclude all the worker's service for this employer, of any kind?"""
    if j["employer"] == "foreign_government" or nonprofit_old(j) or communist(j) or guam(j):
        return True
    if j["employer"] == "international_org":
        return not (j.year >= 1995 and j.yes("intl_transfer"))
    if j["employer"] != "private_person":
        return False
    if j["relation"] == "child_of_employer":
        return j["age"] == "under_18" or (j.year <= 1987 and j["age"] != "21_or_over")
    return j["relation"] == "spouse_of_employer" and j.year <= 1987


def clash(j, exclusions=EXCLUSIONS):
    """The first contradiction in a filling, or None. notes.md gives the reasons."""
    e, w = j["employer"], j["work"]
    if j["role"] == "own_business":
        if e == "railroad":
            return "own business, but employed as the railroad paragraph defines"
        if j.yes("mixed_work"):
            return "own business, but a job that mixes kinds of employee work"
        if e == "state_local" and j["public_office"] != "no":
            return "own business, but a public office"
    elif j.yes("mixed_work") and all_excluded(j):
        return "a job that is partly employment, but a paragraph that excludes all of it"
    elif e == "railroad" and not_an_employee(j):
        return "a railroad employee whom section 3508 says isn't an employee"
    if j.yes("foreign_system_only"):
        if j.year <= 1977:
            return "an agreement under section 433 before that section existed"
        if j.yes("us_system_agreement"):
            return "work that agreements put under this system and under another alone"
    if j["visa"] != "none" and j["status"] == "citizen":
        return "a citizen with an alien's visa"
    if j["visa"] == "guam_philippine" and not j.in_us():
        return "the Guam paragraph's worker is in Guam, which is in the United States"
    if e != "private_person":
        if w in ("domestic", "farm_domestic"):
            return "work in the employer's private home, but the employer isn't a person"
        if j["relation"] != "none":
            return "a relative of the employer, but the employer isn't a person"
    elif j["communist_org"] == "yes":
        return "a registered organization, but the employer is a person"
    if e in GOVERNMENT + FOREIGN and j["communist_org"] == "yes":
        return "a registered organization, but the employer is a government or its body"
    if e in GOVERNMENT and j["american_employer"] == "no":
        return "a U.S. government that isn't an American employer"
    if e in FOREIGN and j["american_employer"] == "yes":
        return "a foreign government or international body as an American employer"
    if w in PAIRS and j["second_kind"] not in ("none",) + PAIRS[w]:
        return "two kinds of work that one service can't be"
    if (w == "tribal_council") and e != "tribe":
        return "tribal council work for another employer"
    if j.is_kind("election_worker") and e not in ("state_local", "dc_guam_samoa", "tribe"):
        return "election work for an employer that isn't a government"
    if j["student"] == "at_supported_school" and e == "private_person":
        return "a school's supporting organization that is a person"
    if w == "student_nurse" and j["student"] == "no":
        return "a student nurse who isn't a student"
    if j["student"] == "at_employer" and w in ("domestic", "farm_domestic"):
        return "a home as the student's school"
    if w == "religious_order" and j["order_election"] == "yes" and j["order_vow"] == "no":
        return "an electing order's member without a vow of poverty"
    if e == "state_local" and j["coverage_agreement"] == "yes" and j["role"] == "employee":
        if j["sl_service"] == "relief_inmate_emergency":
            return "an agreement can't include relief, inmate or emergency work"
        if (j.year <= 1977 and j.is_kind("election_worker")
                and j["agreement_election_limit"] == "year_100"):
            return "an agreement with the yearly election limit before 418(c)(8) had one"
        if j["student"] == "no" and w != "share_farmer" and not j.is_kind("farm"):
            for _, _, rule in exclusions:
                if rule is not state and rule(j):
                    return "an agreement can't include service that another paragraph excludes"
    return None


def mixed(j, exclusions):
    """410(b), for a job that is partly employment. The facts describe the other part."""
    e = j["employer"]
    if not_an_employee(j) is not False or officer(j):
        j.why = "410(b) weighs only an employee's services, and some aren't"
        return OPEN
    if e == "railroad":
        j.why = "410(b), last sentence: it doesn't apply with railroad service"
        return OPEN
    if named_service(j):
        j.why = "410(b) against 410(l) or (o)"  # those set aside subsection (a) only
        return OPEN
    split = j["pay_period_split"]
    if split == "varies" or e == "dc_guam_samoa":
        j.why = "410(b): the split varies" if split == "varies" else "page: D.C. and others"
        return OPEN
    if split == "half_or_more":
        out, reason, most = take_limits(
            j, job_limits(j), False, "410(b): every pay period is employment")
        if not out:
            for name, _ in kind_limits(j):
                # The limit counts only this kind's pay, and the job has other pay
                out, reason, most = None, "410(b), step 7 open: " + name, None
                break
        if out is None or most is not None:
            j.why = reason if out is None else "step 7: a limit met in at least one period"
            j.sure = j["annual_pay"] - most if out is False else None
            return OPEN
        if out is False:
            j.why = reason
            return WAGES
    else:
        if e in ("state_local", "tribe", "international_org"):
            # 418(a)(2) and 418a(a)(2) set aside subsection (a), not (b)
            j.why = "410(b): the smaller part may be under an agreement or 410(r)"
            return OPEN
        if not outside_definition(j) and not any(rule(j) for _, _, rule in exclusions):
            j.why = "410(b): the facts don't show which paragraph excludes the larger part"
            return OPEN
        reason = "410(b): no pay period is employment"
    # What 411(c)(2) names stays a business; the job's other work is an employee's
    rest = self_employment(j, named_in_411(j, False), employee=True)
    j.why = reason if rest == NOT else "410(b), 411(c)(2): self-employment in part"
    return NOT if rest == NOT else OPEN


def one_filling(j, exclusions=EXCLUSIONS):
    """Status for facts that are filled in as far as the rules read them."""
    if j.yes("foreign_system_only"):
        j.why = "433(c)(1)(B)"
        return NOT  # a period of coverage under one system, "but not under both"
    if j["role"] == "own_business":
        vow = j["work"] == "religious_order" and j.yes("order_vow")
        j.why = "411(b)-(c), own business"
        return NOT if vow else self_employment(j, True)
    if j.yes("mixed_work"):
        return mixed(j, exclusions)
    seller = not_an_employee(j)  # 410(q): "any other provision of this subchapter"
    if seller is False:
        return as_employee(j, exclusions)
    alone = self_employment(j, True)
    if seller is None and as_employee(j, exclusions) != alone:
        j.why, j.sure = "26 U.S.C. 3508(b)(2)(A)(i)-(ii) open for papers", None
        return OPEN
    j.why, j.sure = "26 U.S.C. 3508", None
    return alone


def as_employee(j, exclusions):
    """Status for service that section 3508 leaves alone."""
    inside = agreement_covers(j)
    if isinstance(inside, bool):
        return by_steps(j, inside, exclusions)
    # An election worker whose pay may be under the agreement's own limit
    out = by_steps(j, False, exclusions)
    covered = by_steps(j, True, exclusions)
    if out == covered != OPEN:
        return out
    if inside is None or not (covered == WAGES or j.sure is not None):
        j.sure = None
    else:
        # Both limits, if there are two, are $50 a quarter on the same pay
        rest = j["annual_pay"] - inside
        j.sure = rest if j.sure is None else min(rest, j.sure)
    j.why = "418(c)(8): the agreement's limit for election work"
    return OPEN


def by_steps(j, agreement, exclusions):
    """Steps 1 to 8 for one service, once it's known whether an agreement includes it."""
    employer = j["employer"]
    j.sure = None
    service = named_service(j)
    transfer = employer == "international_org" and j.year >= 1995 and j.yes("intl_transfer")
    excluded, reason = False, "no exclusion applies"
    if service:
        reason = service
        if (service == "410(l)" and j["fed_role"] == "active_duty"
                and j["uniformed_exception"] == "unpaid_leave"):
            excluded, reason = True, "410(l)(1)(A): on leave without pay"
    elif agreement:
        reason = "418(a)(2) or 418a(a)(2)"
    elif transfer:
        reason = "410(r)"
        if any(rule is not intl_org and rule(j) is not False for _, _, rule in exclusions):
            j.why = "410(r) and another exclusion"  # it doesn't say "notwithstanding"
            return OPEN
    else:
        for step, name, rule in exclusions:
            answer = rule(j)
            if answer:
                excluded, reason = True, "step %d: %s" % (step, name)
                break
            if answer is None and excluded is False:
                excluded, reason = None, "step %d open: %s" % (step, name)
        if not excluded:
            outside = outside_definition(j)
            if outside:
                excluded, reason = True, outside
    most = None
    if not excluded:
        excluded, reason, most = take_limits(
            j, named_pay_limits(j, service) if service else pay_limits(j), excluded, reason)
    j.why = reason
    if excluded:
        return self_employment(j, named_in_411(j, agreement, transfer), employee=True)
    if excluded is None:
        return OPEN
    if most is not None:
        # Two such limits on the same pay: the larger number holds for both (notes.md).
        j.why = "step 7: a limit by quarter or month met in at least one of them"
        j.sure = j["annual_pay"] - most
        return OPEN
    return WAGES


# ---------------------------------------------------------------- unknown facts

def split_facts(year, facts):
    """Check the facts. Return what is known and what each other fact can still be."""
    if type(year) is not int or not FIRST_YEAR <= year <= LAST_YEAR:
        raise ValueError("year outside %d-%d" % (FIRST_YEAR, LAST_YEAR))
    known, choices = {}, {}
    for name, value in facts.items():
        if name not in ALL_NAMES:
            raise ValueError("unknown fact name: %s" % name)
        if isinstance(value, str) and value == UNKNOWN:
            continue
        values = tuple(value) if isinstance(value, (list, tuple, set, frozenset)) else (value,)
        for v in values:
            if name == "annual_pay":
                if type(v) is not int or v <= 0:
                    raise ValueError("annual_pay must be cents above zero")
            elif v not in FACTS[name]:
                raise ValueError("%s can't be %r" % (name, v))
        if not values:
            raise ValueError("no value left for %s" % name)
        if len(values) == 1:
            known[name] = values[0]
        else:
            choices[name] = values
    for name in ALL_NAMES:
        if name not in known and name not in choices:
            choices[name] = pay_cells(year) if name == "annual_pay" else FACTS[name]
    return known, choices


def fillings(year, facts, exclusions=EXCLUSIONS, tax=False):
    """Yield (status, facts read, job, weight) for every group of fillings that read alike.

    A rule that reads an unfilled fact stops, and the search goes on once per value. A fact
    that no rule reads can't change the answer, so its values count together in the weight.
    """
    known, choices = split_facts(year, facts)
    total = 1
    for values in choices.values():
        total *= len(values)
    stack = [(known, total)]
    while stack:
        filled, weight = stack.pop()
        j = Job(year, filled, tax)
        try:
            status = one_filling(j, exclusions)
            problem = clash(j, exclusions)
        except Need as need:
            name = need.args[0]
            values = choices[name]
            for v in values:
                more = dict(filled)
                more[name] = v
                stack.append((more, weight // len(values)))
            continue
        if problem:
            j.why = problem
            status = BAD
        yield status, filled, j, weight


def decide(year, facts, exclusions=EXCLUSIONS, tax=False):
    """Return {"status", "reasons", "covered_in_any_case"} for facts with unknowns.

    With tax=True, covered_wages and covered_self_employment say which tax applies.

    "A recorded fact describes all of the job's work unless the record says that the work
    is mixed. When the record doesn't say, the result carries a reason code for that."
    """
    stated = facts.get("mixed_work", UNKNOWN)
    if not (isinstance(stated, str) and stated == UNKNOWN):
        return search(year, facts, exclusions, tax)
    found = search(year, dict(facts, mixed_work="no"), exclusions, tax)
    if facts.get("role") != "own_business" and found["status"] != BAD:
        found["reasons"].append(UNSTATED_MIX)
    return found


def search(year, facts, exclusions, tax=False):
    """decide() for facts that say whether the work is mixed, or list what's possible."""
    seen, reasons, sure, bad = set(), [], [], []
    for status, _, j, _ in fillings(year, facts, exclusions, tax):
        if status == BAD:
            if j.why not in bad:
                bad.append(j.why)
            continue
        seen.add(status)
        if j.why not in reasons:
            reasons.append(j.why)
        sure.append(j.sure)
        if len(seen) > 1 or (OPEN in seen and j.sure is None):
            return {"status": OPEN, "reasons": reasons, "covered_in_any_case": None}
    if not seen:
        return {"status": BAD, "reasons": bad, "covered_in_any_case": None}
    amount = None
    if seen == {OPEN} and all(s is not None for s in sure):
        amount = min(sure)
    return {"status": seen.pop(), "reasons": reasons, "covered_in_any_case": amount}


# ---------------------------------------------------------------- self-test

BASE = {
    "role": "employee", "mixed_work": "no", "pay_period_split": "varies",
    "second_kind": "none", "farm_for_profit": "yes", "us_system_agreement": "no",
    "public_office": "no", "agreement_election_limit": "none", "seller_words": "newspaper",
    "cash_equivalent": "no", "transfer_months": "after", "other_pay": "none",
    "job_months": "after", "place": "us",
    "status": "citizen", "visa": "none", "visa_purpose": "no", "age": "21_or_over",
    "employer": "business", "american_employer": "yes", "communist_org": "no",
    "coverage_agreement": "no", "work": "ordinary", "student": "no", "relation": "none",
    "parent_care_exception": "no", "principal_occupation": "yes", "fed_role": "civilian",
    "fed_1983_exclusion": "no", "fed_continuing": "no", "fed_exception": "no",
    "uniformed_exception": "none", "peace_corps": "no", "foreign_system_only": "no",
    "sl_member": "no", "sl_service": "ordinary", "foreign_instr_certified": "no",
    "intl_transfer": "no", "order_vow": "no", "order_election": "no",
    "church_election": "no", "church_unrelated": "no", "fishing_terms": "share_only",
    "fishing_taxed": "no", "contract_3508": "no", "se_exemption": "no", "pay_form": "cash",
    "one_employer": "yes", "farm_second_test": "no", "annual_pay": 2000000,
    "certificate_days": "inside", "deemed_gap": "none", "coverage_request": "none",
    "exempt_law": "section_501", "earned_when": "this_year", "student_employee": "no",
}

# Small groups of facts for a full comparison: every value and "unknown" for the facts
# named, with the fixed values given and BASE for the rest.
BLOCKS = {
    "federal": ({"employer": "federal"},
                ("fed_role", "fed_1983_exclusion", "fed_continuing", "fed_exception")),
    "named": ({"employer": "federal", "annual_pay": 9999},
              ("fed_role2", "uniformed_exception", "peace_corps", "work7", "student",
               "pay_form", "foreign_system_only")),
    "transfer": ({"employer": "international_org", "american_employer": "no"},
                 ("intl_transfer", "work3", "student", "place", "status", "pay_form")),
    "state": ({"employer": "state_local"},
              ("work2", "coverage_agreement", "sl_member", "sl_service", "job_months")),
    "foreign": ({"american_employer": "no"},
                ("employer3", "foreign_instr_certified", "status", "intl_transfer",
                 "se_exemption")),
    "church": ({"employer": "church"},
               ("work3", "coverage_agreement", "church_election", "church_unrelated",
                "se_exemption")),
    "order": ({"work": "religious_order"},
              ("employer4", "order_vow", "order_election", "se_exemption")),
    "student": ({}, ("employer4", "work4", "student", "coverage_agreement")),
    "family": ({"employer": "private_person"},
               ("work5", "relation", "age", "parent_care_exception", "principal_occupation")),
    "newspaper": ({}, ("work6", "age", "contract_3508", "se_exemption")),
    "fishing": ({"employer": "private_person", "work": "fishing_crew"},
                ("fishing_terms", "fishing_taxed", "relation", "age")),
    "visa": ({}, ("work7", "status", "visa", "visa_purpose", "job_months")),
    "place": ({}, ("employer5", "place", "status", "american_employer")),
    "pay": ({}, ("employer4", "work8", "pay_form", "one_employer", "annual_pay",
                 "farm_second_test")),
    "two_kinds": ({"employer": "private_person"},
                  ("work9", "second_kind", "farm_for_profit", "pay_form", "cash_equivalent",
                   "farm_second_test", "annual_pay2")),
    "farm_pay": ({"employer": "business", "work": "farm"},
                 ("pay_form", "cash_equivalent", "transfer_months", "other_pay", "annual_pay2",
                  "farm_second_test")),
    "seller": ({}, ("work6", "age", "seller_words", "contract_3508", "se_exemption")),
    "office": ({"employer": "state_local"},
               ("public_office", "coverage_agreement", "sl_member", "sl_service",
                "job_months")),
    "election": ({"employer": "state_local", "work": "election_worker"},
                 ("coverage_agreement", "agreement_election_limit", "sl_member", "other_pay",
                  "annual_pay", "one_employer")),
    "mix": ({}, ("mixed_work", "pay_period_split", "employer6", "work10", "student",
                 "pay_form2", "annual_pay2")),
    "agreements": ({}, ("employer5", "place", "status", "american_employer",
                        "us_system_agreement", "foreign_system_only")),
    "count": ({}, ("employer4", "work8", "pay_form", "other_pay", "annual_pay2")),
    "certificate": ({"employer": "nonprofit_501c3"},
                    ("coverage_agreement", "certificate_days", "deemed_gap",
                     "coverage_request", "student", "annual_pay2")),
    "exempt": ({"employer": "other_exempt"},
               ("exempt_law", "earned_when", "pay_form", "other_pay", "annual_pay2")),
    "trainee": ({}, ("employer7", "student_employee", "fed_1983_exclusion",
                     "fed_continuing")),
    "household": ({"employer": "private_person"},
                  ("work11", "pay_form", "farm_second_test", "one_employer", "annual_pay")),
    "islands": ({}, ("employer8", "place", "status", "american_employer", "visa3",
                     "visa_purpose")),
    "crew": ({"employer": "private_person", "work": "fishing_crew"},
             ("fishing_terms", "fishing_taxed", "transfer_months", "relation2", "age",
              "job_months")),
    "sect": ({"employer": "church"},
             ("work3", "church_election", "church_unrelated", "se_exemption")),
}
BOTH_LAWS = ("named", "certificate", "exempt", "household", "crew")  # also run with tax=True
SHORT = {  # shortened value lists for facts that would make a group too large
    "work2": ("ordinary", "election_worker", "minister"),
    "fed_role2": ("civilian",) + UNIFORMED,
    "employer3": FOREIGN,
    "work3": ("ordinary", "minister"),
    "employer4": ("private_person", "nonprofit_501c3", "state_local"),
    "work4": ("ordinary", "club_domestic", "student_nurse", "farm"),
    "work5": ("ordinary", "domestic", "casual", "farm"),
    "work6": ("newspaper_delivery", "newspaper_vendor", "ordinary"),
    "work7": ("ordinary", "farm"),
    "employer5": ("business", "state_local", "federal"),
    "work8": ("ordinary", "domestic", "casual", "farm", "homework"),
    "work9": ("domestic", "farm_domestic", "casual", "farm", "homework"),
    "work10": ("ordinary", "share_farmer", "farm", "club_domestic"),
    "employer6": ("business", "nonprofit_501c3", "railroad", "foreign_government"),
    "pay_form2": ("cash", "noncash_tips"),
    "annual_pay2": (9999, 14999, 2000000),
    "employer7": ("federal", "dc_guam_samoa", "state_local"),
    "employer8": ("business", "foreign_government", "international_org"),
    "work11": ("domestic", "farm_domestic"),
    "visa3": ("none", "f_or_j", "guam_philippine"),
    "relation2": ("none", "child_of_employer"),
}


MORE_YEARS = {  # years when a rule in the group changes
    "state": (1991,), "office": (1991,), "farm_pay": (1995,), "student": (1973,),
    "two_kinds": (1995,), "seller": (1996,), "election": (1978, 1995), "mix": (1973,),
    "certificate": (1977, 1978, 1983, 1984), "exempt": (1977, 1978),
    "household": (1993, 1994, 1995), "islands": (1986, 1987),
    "crew": (1976, 1977, 1984, 1986, 1987, 1995), "sect": (1984, 1986, 1987, 1989),
}


def block_values(year, name):
    if name in SHORT:
        return name.rstrip("0123456789"), SHORT[name]
    return name, pay_cells(year) if name == "annual_pay" else FACTS[name]


def run_block(year, name, tax=False):
    """Compare decide() with a plain product over the group, unknowns included."""
    fixed, names = BLOCKS[name]
    axes = [block_values(year, n) for n in names]
    whole = {}
    for combo in itertools.product(*(values for _, values in axes)):
        facts = dict(BASE, **fixed)
        facts.update((real, v) for (real, _), v in zip(axes, combo))
        j = Job(year, facts, tax)
        whole[combo] = one_filling(j)
        if one_filling(Job(year, facts, tax), EXCLUSIONS[::-1]) != whole[combo]:
            raise AssertionError(("order", year, combo))
        if clash(j):
            whole[combo] = BAD
    counts = {}
    for combo in itertools.product(*(values + (UNKNOWN,) for _, values in axes)):
        pools = [values if v == UNKNOWN else (v,) for v, (_, values) in zip(combo, axes)]
        left = {whole[c] for c in itertools.product(*pools)} - {BAD}
        want = BAD if not left else left.pop() if len(left) == 1 else OPEN
        facts = dict(BASE, **fixed)
        for (real, values), v in zip(axes, combo):
            facts[real] = values if v == UNKNOWN else v
        got = decide(year, facts, tax=tax)["status"]
        if got != want:
            raise AssertionError((year, name, tax, combo, got, want))
        counts[got] = counts.get(got, 0) + 1
    return counts


def check_examples():
    """Expected answers worked by hand from the clause named, not from this program."""
    p = "private_person"
    child = {"employer": p, "relation": "child_of_employer"}
    home_farm = {"employer": "business", "work": "farm", "second_kind": "homework"}
    in_kind = {"employer": "business", "work": "farm", "pay_form": "noncash",
               "cash_equivalent": "yes"}
    poll = {"employer": "state_local", "work": "election_worker"}
    under = dict(poll, coverage_agreement="yes", sl_member="yes")
    office = {"employer": "state_local", "public_office": "not_employee"}
    most = {"mixed_work": "yes", "pay_period_split": "half_or_more"}
    least = {"mixed_work": "yes", "pay_period_split": "under_half"}
    abroad = {"place": "abroad", "american_employer": "no"}
    paper = {"work": "newspaper_vendor", "contract_3508": "yes"}
    small = {"employer": "other_exempt", "annual_pay": 9999}
    cases = [
        ("410(a)", 2020, {}, WAGES),
        ("410(b)", 2020, {"mixed_work": "yes"}, OPEN),
        ("page, 410(b)", 2020, {"mixed_work": UNKNOWN}, WAGES),
        ("410(b)", 2020, {"mixed_work": ["no", "yes"]}, OPEN),
        ("410(b)", 2020, {"mixed_work": "yes", "role": "own_business"}, BAD),
        ("433(c)(1)(B)", 2020, {"foreign_system_only": "yes"}, NOT),
        ("433(c)(1)(B)", 2020, {"foreign_system_only": "yes", "role": "own_business"}, NOT),
        ("433, added 1977", 1970, {"foreign_system_only": "yes"}, BAD),
        ("(o)", 1970, {"employer": "federal", "peace_corps": "yes", "place": "abroad",
                       "fed_1983_exclusion": "yes"}, WAGES),
        ("(o), 409(e)", 2020, {"employer": "federal", "peace_corps": "yes",
                               "pay_form": "cash_tips"}, NOT),
        ("former (6)(A)", 1980, {"employer": "federal", "fed_1983_exclusion": "yes"}, NOT),
        ("former (6)(A)", 1970, {"employer": "federal"}, WAGES),
        ("(5)(B)", 1985, {"employer": "federal", "fed_1983_exclusion": "yes",
                          "fed_continuing": "yes"}, NOT),
        ("(5)(B)", 1985, {"employer": "federal", "fed_1983_exclusion": "yes"}, WAGES),
        ("(5)(H)", 1990, {"employer": "federal", "fed_1983_exclusion": "yes",
                          "fed_continuing": "yes", "fed_exception": "yes"}, WAGES),
        ("(5)(F)", 1985, {"employer": "federal", "fed_role": "elected"}, WAGES),
        ("former (6)(C)(i)", 1980, {"employer": "federal", "fed_role": "elected"}, NOT),
        ("(l)(1)(A)", 1970, {"employer": "federal", "fed_role": "active_duty"}, WAGES),
        ("(l)(1)(B)", 1985, {"employer": "federal", "fed_role": "inactive_duty_training"}, OPEN),
        ("(l)(1)(B)", 2020, {"employer": "federal", "fed_role": "inactive_duty_training",
                             "student": "at_employer"}, WAGES),
        ("(l)(1)(B)", 1987, {"employer": "federal", "fed_role": "inactive_duty_training",
                             "student": "at_employer"}, NOT),
        ("(l)(1)(A)", 2020, {"employer": "federal", "fed_role": "active_duty",
                             "uniformed_exception": "unpaid_leave"}, NOT),
        ("(l)(4)(A)", 2020, {"employer": "federal", "fed_role": "active_duty",
                             "uniformed_exception": "railroad_service"}, OPEN),
        ("409(d)", 2020, {"employer": "federal", "fed_role": "active_duty",
                          "pay_form": "noncash_tips"}, NOT),
        ("409(d)", 2020, {"employer": "federal", "fed_role": "active_duty",
                          "pay_form": "noncash"}, NOT),
        ("409(d), (a)(6)(C)", 2020, {"employer": "federal", "fed_role": "active_duty",
                                     "work": "casual", "annual_pay": 9999}, WAGES),
        ("(q) over (l)", 2020, {"employer": "federal", "fed_role": "active_duty",
                                "work": "real_estate_or_direct_sales",
                                "contract_3508": "yes"}, SELF),
        ("(7)", 1990, {"employer": "state_local", "sl_member": "no"}, NOT),
        ("(7)(F)", 1992, {"employer": "state_local", "sl_member": "no"}, WAGES),
        ("(7)(F)", 1992, {"employer": "state_local", "sl_member": "yes"}, NOT),
        ("(7)(F)", 1992, {"employer": "state_local", "sl_member": UNKNOWN}, OPEN),
        ("(7)(F)", 1991, {"employer": "state_local", "job_months": "before"}, NOT),
        ("(7)(F)", 1991, {"employer": "state_local", "job_months": "after"}, WAGES),
        ("(7)(F)", 1991, {"employer": "state_local", "job_months": "both"}, OPEN),
        ("(7)(F)", 1991, {"employer": "state_local", "job_months": "both",
                          "sl_member": "yes"}, NOT),
        ("(7)(A)", 1970, {"employer": "state_local", "coverage_agreement": "yes",
                          "sl_member": "yes"}, WAGES),
        ("411(c)(2)(E)", 1980, {"employer": "state_local", "sl_service": "fee_basis"}, SELF),
        ("1968 election", 1980, {"employer": "state_local", "sl_service": "fee_basis",
                                 "se_exemption": "yes"}, NOT),
        ("(7)(F)(v)", 2020, {"employer": "state_local", "sl_service": "fee_basis",
                             "se_exemption": "yes"}, OPEN),
        ("(7)(F)(v)", 2020, {"employer": "state_local", "sl_service": "fee_basis",
                             "se_exemption": "yes", "sl_member": "yes"}, NOT),
        ("(7)(F)(iv)", 2020, {"employer": "state_local", "work": "election_worker",
                              "annual_pay": 189999}, NOT),
        ("(7)(F)(iv)", 2020, {"employer": "state_local", "work": "election_worker",
                              "annual_pay": 190000}, WAGES),
        ("page", 2020, {"employer": "dc_guam_samoa"}, OPEN),
        ("(9), 411(c)(3)", 2020, {"employer": "railroad"}, NOT),
        ("411(c)(3)", 2020, {"employer": "railroad", "work": "minister"}, NOT),
        ("3508, 411(c)(3)", 2020, {"employer": "railroad", "contract_3508": "yes",
                                   "work": "real_estate_or_direct_sales"}, BAD),
        ("(22)", 2020, {"employer": "tribe", "work": "tribal_council"}, NOT),
        ("418a(a)(2)", 2020, {"employer": "tribe", "work": "tribal_council",
                              "coverage_agreement": "yes"}, WAGES),
        ("RS 01901.700", 1992, {"employer": "tribe", "work": "tribal_council"}, NOT),
        ("218A(c)(2)", 1992, {"employer": "tribe", "work": "tribal_council",
                              "coverage_agreement": "yes"}, WAGES),
        ("page, (10)", 2020, {"employer": "dc_guam_samoa", "student": "at_employer"}, NOT),
        ("page, 409(a)(10)", 2020, {"employer": "dc_guam_samoa",
                                    "pay_form": "noncash_tips"}, NOT),
        ("410(r), 409(a)(10)", 2020, {"employer": "international_org",
                                      "american_employer": "no", "intl_transfer": "yes",
                                      "pay_form": "noncash_tips"}, NOT),
        ("411(c)(2)(C)", 1985, {"employer": "foreign_government",
                                "american_employer": "no"}, SELF),
        ("411(c)(2)(C)", 1985, {"employer": "foreign_government", "american_employer": "no",
                                "status": UNKNOWN}, OPEN),
        ("(11)", 1985, {"employer": "foreign_government", "american_employer": "no",
                        "status": "resident_alien"}, NOT),
        ("(12)", 1985, {"employer": "foreign_instrumentality",
                        "american_employer": "no"}, WAGES),
        ("410(r)", 2020, {"employer": "international_org", "american_employer": "no",
                          "intl_transfer": "yes"}, WAGES),
        ("410(r), (10)", 2020, {"employer": "international_org", "american_employer": "no",
                                "intl_transfer": "yes", "student": "at_employer"}, OPEN),
        ("former (8)(B)", 1980, {"employer": "nonprofit_501c3"}, NOT),
        ("former (8)(B)", 1980, {"employer": "nonprofit_501c3",
                                 "coverage_agreement": "yes"}, WAGES),
        ("Pub. L. 98-21 102", 1985, {"employer": "nonprofit_501c3"}, WAGES),
        ("411(c)(4)", 1970, {"employer": "church", "work": "minister"}, SELF),
        ("411(c)(4)", 1970, {"employer": "church", "work": "minister",
                             "se_exemption": "yes"}, NOT),
        ("411(c), end", 1990, {"employer": "church", "work": "religious_order",
                               "order_vow": "yes"}, NOT),
        ("3121(r)", 1990, {"employer": "church", "work": "religious_order",
                           "order_vow": "yes", "order_election": "yes"}, WAGES),
        ("411(c)(2)(G)", 1985, {"employer": "church", "church_election": "yes"}, SELF),
        ("1402(g)(1)", 1985, {"employer": "church", "church_election": "yes",
                              "se_exemption": "yes"}, NOT),
        ("1402(g)(5)", 1988, {"employer": "church", "church_election": "yes",
                              "se_exemption": "yes"}, SELF),
        ("1402(g)(3)", 1990, {"employer": "church", "church_election": "yes",
                              "se_exemption": "yes"}, NOT),
        ("(8)(B)", 1985, {"employer": "church", "church_election": "yes",
                          "church_unrelated": "yes"}, WAGES),
        ("(10)", 2020, {"employer": "nonprofit_501c3", "student": "at_employer"}, NOT),
        ("(10)", 2020, {"employer": "nonprofit_501c3", "student": "elsewhere"}, WAGES),
        ("418(a)(2)", 2020, {"employer": "state_local", "student": "at_employer",
                             "coverage_agreement": "yes"}, WAGES),
        ("(3)(A)", 1985, dict(child, age="18_to_20"), NOT),
        ("(3)(A)", 1990, dict(child, age="18_to_20"), WAGES),
        ("(3)(A)", 1990, dict(child, age="under_18"), NOT),
        ("(3)(B)", 1990, dict(child, age="18_to_20", work="domestic"), NOT),
        ("(3)", 1985, {"employer": p, "relation": "spouse_of_employer"}, NOT),
        ("(3)", 1990, {"employer": p, "relation": "spouse_of_employer"}, WAGES),
        ("(3)(B)", 1970, {"employer": p, "relation": "parent_of_employer"}, WAGES),
        ("(3)(B)", 1992, {"employer": p, "relation": "parent_of_employer",
                          "work": "domestic"}, NOT),
        ("(21)", 2020, {"employer": p, "work": "domestic", "age": "turned_18",
                        "principal_occupation": "no"}, NOT),
        ("(21)", 1992, {"employer": p, "work": "farm", "age": "under_18",
                        "principal_occupation": "no"}, WAGES),
        ("(16)", 1980, {"employer": p, "work": "share_farmer"}, SELF),
        ("(1)", 1980, {"employer": "business", "work": "farm", "visa": "temporary_farm",
                       "status": "nonresident_alien"}, NOT),
        ("(1), (f)(5)", 2000, {"employer": p, "work": "farm_domestic",
                               "visa": "temporary_farm", "status": "nonresident_alien"}, NOT),
        ("(1), (f)(5)", 2020, {"employer": p, "work": "farm_domestic",
                               "visa": "temporary_farm", "status": "nonresident_alien"}, OPEN),
        ("(20)", 1980, {"work": "fishing_crew"}, SELF),
        ("(20), 1976 Act", 1970, {"work": "fishing_crew", "fishing_taxed": "yes"}, WAGES),
        ("(20)", 1980, {"work": "fishing_crew", "fishing_terms": "share_and_small_cash"}, WAGES),
        ("(20)", 2020, {"work": "fishing_crew", "fishing_terms": "share_and_small_cash"}, SELF),
        ("(20) against (3)(A)", 1990, dict(child, age="under_18", work="fishing_crew"), NOT),
        ("(14)(A)", 1980, {"work": "newspaper_delivery", "age": "under_18"}, NOT),
        ("(14)(A)", 1980, {"work": "newspaper_delivery", "age": "18_to_20"}, WAGES),
        ("(14)(B)", 1980, {"work": "newspaper_vendor", "age": "under_18"}, NOT),
        ("411(c)(2)(A)", 1980, {"work": "newspaper_vendor"}, SELF),
        ("411(c)(2)(A)", 1980, {"work": "newspaper_vendor", "age": UNKNOWN}, OPEN),
        ("3508", 2020, {"work": "newspaper_delivery", "contract_3508": "yes"}, SELF),
        ("3508", 1980, {"work": "real_estate_or_direct_sales", "contract_3508": "yes"}, WAGES),
        ("former (17)", 1970, {"communist_org": "yes"}, NOT),
        ("(17) repealed", 2020, {"communist_org": "yes"}, WAGES),
        ("(4)", 1980, {"place": "foreign_vessel", "status": "resident_alien"}, NOT),
        ("(4)", 1980, {"place": "foreign_vessel"}, WAGES),
        ("410(a)(B)", 1980, {"place": "abroad", "status": "resident_alien"}, NOT),
        ("410(a)(B)", 1985, {"place": "abroad", "status": "resident_alien"}, WAGES),
        ("(19)", 1985, {"visa": "m", "status": "nonresident_alien",
                        "visa_purpose": "yes"}, WAGES),
        ("(19)", 1987, {"visa": "m", "status": "nonresident_alien",
                        "visa_purpose": "yes"}, OPEN),
        ("(19)", 1990, {"visa": "m", "status": "nonresident_alien",
                        "visa_purpose": "yes"}, NOT),
        ("(19)", 2020, {"visa": "f_or_j", "status": "resident_alien",
                        "visa_purpose": "yes"}, WAGES),
        ("409, quarterly", 1980, {"employer": p, "work": "domestic", "annual_pay": 4999}, NOT),
        ("409, quarterly", 1980, {"employer": p, "work": "domestic", "annual_pay": 5000}, OPEN),
        ("409, quarterly", 1980, {"employer": p, "work": "domestic", "annual_pay": 90000}, OPEN),
        ("409(a)(6)(B)", 2020, {"employer": p, "work": "domestic", "annual_pay": 219999}, NOT),
        ("409(a)(6)(B)", 2020, {"employer": p, "work": "domestic", "annual_pay": 220000}, WAGES),
        ("409(a)(6)(A)", 2020, {"employer": p, "work": "domestic", "pay_form": "noncash"}, NOT),
        ("409(a)(7)(B)", 1970, {"employer": p, "work": "farm", "annual_pay": 14999}, NOT),
        ("409(a)(7)(B)", 1970, {"employer": p, "work": "farm", "annual_pay": 14999,
                                "farm_second_test": "yes"}, WAGES),
        ("409(a)(14)", 1980, {"employer": "other_exempt", "annual_pay": 9999}, NOT),
        ("409(a)(10)(B)", 2020, {"pay_form": "cash_tips", "annual_pay": 1999}, NOT),
        ("409(a)(10)(B)", 2020, {"pay_form": "cash_tips", "annual_pay": 2000}, OPEN),
        ("page, choice D", 2020, {"pay_form": "cash_tips", "annual_pay": 1999,
                                  "one_employer": "no"}, OPEN),
        ("409(a)(8)", 2020, {"work": "homework", "pay_form": "noncash"}, NOT),
        ("409(a)(6)(C)", 2020, {"employer": p, "work": "casual", "annual_pay": 9999}, NOT),
        ("RS 01901.520", 2020, {"work": "casual", "annual_pay": 9999}, OPEN),
        ("409(a)(6)(C)", 2020, {"work": "casual", "annual_pay": 10000}, WAGES),
        # two kinds of work at once
        ("409(a)(7)(B), (8)", 2020, dict(home_farm, annual_pay=9999,
                                         farm_second_test="yes"), NOT),
        ("409(a)(7)(B), (8)", 2020, dict(home_farm, annual_pay=14999), NOT),
        ("409(a)(7)(B), (8)", 2020, dict(home_farm, annual_pay=10000,
                                         farm_second_test="yes"), WAGES),
        ("409(a)(8)", 2020, {"work": "farm", "annual_pay": 9999,
                             "farm_second_test": "yes"}, WAGES),
        ("same, the other way", 2020, {"work": "homework", "second_kind": "farm",
                                       "annual_pay": 14999}, NOT),
        ("(3)(B), (f)(5)", 1990, dict(child, age="18_to_20", work="casual",
                                      second_kind="farm"), NOT),
        ("409(a)(6)(C), end", 2020, {"employer": p, "work": "casual", "second_kind": "farm",
                                     "annual_pay": 9999, "farm_second_test": "yes"}, WAGES),
        ("409(a)(6)(C)", 2020, {"employer": p, "work": "casual", "second_kind": "farm",
                                "farm_for_profit": "no", "annual_pay": 9999,
                                "farm_second_test": "yes"}, NOT),
        ("(f)(1), 409(a)(6)(B)", 2020, {"employer": p, "work": "domestic",
                                        "second_kind": "farm", "annual_pay": 200000}, NOT),
        ("(f)(1), 409(a)(7)(B)", 2020, {"employer": p, "work": "domestic",
                                        "second_kind": "farm", "annual_pay": 220000}, WAGES),
        ("(1), (f)(1)", 2020, {"employer": p, "work": "domestic", "second_kind": "farm",
                               "visa": "temporary_farm", "status": "nonresident_alien"}, NOT),
        ("(7)(F)(iv), 409(a)(8)", 2020, dict(poll, second_kind="homework",
                                             pay_form="noncash"), NOT),
        ("(7)(F)(iv)", 2020, dict(poll, pay_form="noncash"), WAGES),
        ("(22), 418a(a)(1)", 2020, {"employer": "tribe", "work": "tribal_council",
                                    "second_kind": "election_worker"}, NOT),
        ("418a(a)(2)", 2020, {"employer": "tribe", "work": "tribal_council",
                              "second_kind": "election_worker", "annual_pay": 5000,
                              "coverage_agreement": "yes"}, WAGES),
        ("(7)(F)(iv), states only", 2020, {"employer": "tribe", "work": "election_worker",
                                           "annual_pay": 5000}, WAGES),
        ("definitions", 2020, {"employer": p, "work": "domestic",
                               "second_kind": "homework"}, BAD),
        # section 3508 and newspapers
        ("3508(b)(2)(A)(iii)", 1995, {"work": "newspaper_delivery",
                                      "contract_3508": "yes"}, WAGES),
        ("3508(b)(2)(A)(iii)", 1996, {"work": "newspaper_delivery",
                                      "contract_3508": "yes"}, SELF),
        ("3508, under 18", 1996, dict(paper, age="under_18"), SELF),
        ("3508, under 18", 1995, dict(paper, age="under_18"), NOT),
        ("3508(b)(2)(A)(ii)", 1985, dict(paper, age="under_18", seller_words="general"), OPEN),
        ("3508(b)(2)(A)(ii)", 1985, dict(paper, seller_words="general"), SELF),
        ("3508(b)(2)(A)(ii)", 1982, dict(paper, age="under_18", seller_words="general"), NOT),
        ("3508(b)(2)(A)(i)", 2020, {"work": "newspaper_delivery", "contract_3508": "yes",
                                    "seller_words": "general"}, OPEN),
        ("3508(b)(2)(C)", 2020, dict(paper, age="under_18", contract_3508="no"), NOT),
        # officers and agreements
        ("418(b)(3)", 1980, dict(office, coverage_agreement="yes"), WAGES),
        ("411(c)(1)", 1980, office, NOT),
        ("410(a), (j)", 2020, office, NOT),
        ("411(c)(1)", 2020, dict(office, sl_service="fee_basis"), SELF),
        ("(7)(F)", 2020, dict(office, public_office="employee"), WAGES),
        ("411(c)(1)", 2020, dict(office, role="own_business"), BAD),
        ("418a(b)(1)", 2020, {"employer": "tribe", "work": "tribal_council",
                              "coverage_agreement": "yes"}, WAGES),
        # an agreement's limit for election work
        ("418(c)(8)", 2020, dict(under, annual_pay=5000), WAGES),
        ("418(c)(8)", 2020, dict(under, annual_pay=189999,
                                 agreement_election_limit="statute"), NOT),
        ("418(c)(8)", 2020, dict(under, annual_pay=190000,
                                 agreement_election_limit="statute"), WAGES),
        ("SL 30001.357 C", 2020, dict(under, annual_pay=10000,
                                      agreement_election_limit="year_100"), WAGES),
        ("SL 30001.357 C", 2020, dict(under, annual_pay=9999,
                                      agreement_election_limit="year_100"), NOT),
        ("418(c)(8), 1977 text", 1985, dict(under, annual_pay=9999,
                                            agreement_election_limit="statute"), NOT),
        ("418(c)(8), 1968 text", 1970, dict(under, annual_pay=4999,
                                            agreement_election_limit="statute"), NOT),
        ("SL 30001.357 C", 2020, dict(under, annual_pay=190000, sl_member="no",
                                      agreement_election_limit="quarter_50"), WAGES),
        ("418(c)(8), such service", 2020, dict(under, annual_pay=5000, other_pay="other_form",
                                               agreement_election_limit="statute"), OPEN),
        ("418(c)(8), such service", 2020, dict(under, annual_pay=5000, other_pay="other_work",
                                               agreement_election_limit="statute"), NOT),
        # two clauses that count work in
        ("410(a)(B), (C)", 2020, {"place": "abroad", "us_system_agreement": UNKNOWN}, WAGES),
        ("410(a)(C)", 2020, dict(abroad, us_system_agreement="yes"), WAGES),
        ("410(a)(C)", 2020, dict(abroad, us_system_agreement="yes",
                                 american_employer=UNKNOWN, status=UNKNOWN), WAGES),
        ("410(a)(C)", 2020, dict(abroad, us_system_agreement=UNKNOWN), OPEN),
        ("410(a)(C)", 2020, abroad, NOT),
        ("410(a), except that", 2020, dict(abroad, us_system_agreement="yes",
                                           student="at_employer"), NOT),
        ("411(b)", 2020, {"role": "own_business", "status": "nonresident_alien",
                          "us_system_agreement": "yes"}, SELF),
        ("433(c)(1)(B)", 2020, {"foreign_system_only": "yes",
                                "us_system_agreement": "yes"}, BAD),
        ("418(a)(2)", 2020, {"employer": "state_local", "coverage_agreement": "yes",
                             "sl_member": UNKNOWN}, WAGES),
        ("(7)(F), 418(a)(2)", 2020, {"employer": "state_local",
                                     "coverage_agreement": UNKNOWN}, WAGES),
        ("409(a)(7)(B)(i)-(ii)", 2020, {"work": "farm", "annual_pay": 15000,
                                        "farm_second_test": UNKNOWN}, WAGES),
        # one job with mixed work
        ("410(b)", 2020, dict(most, work="share_farmer"), WAGES),
        ("410(b)", 2020, dict(least, student="at_employer"), NOT),
        ("410(b), 411(c)(2)(B)", 2020, dict(least, work="share_farmer"), OPEN),
        ("410(b), 1402(g)", 2020, dict(least, work="share_farmer", se_exemption="yes"), NOT),
        ("410(b)", 2020, least, OPEN),
        ("410(b)", 2020, dict(most, pay_period_split=UNKNOWN), OPEN),
        ("410(b), last sentence", 2020, dict(most, employer="railroad"), OPEN),
        ("410(b), 409(a)(10)(A)", 2020, dict(most, pay_form="noncash_tips"), NOT),
        ("410(b), 409(a)(14)(A)", 2020, dict(most, **small), NOT),
        ("410(b), 409(a)(7)(B)", 2020, dict(most, work="farm"), OPEN),
        ("410(b), (11)", 2020, dict(most, employer="foreign_government",
                                    american_employer="no"), BAD),
        ("410(b), 418(a)(2)", 2020, dict(least, employer="state_local",
                                         student="at_employer"), OPEN),
        # which pay a limit adds up
        ("409(a)(14)(A)", 2020, dict(small, other_pay="other_work"), OPEN),
        ("409(a)(14)(A)", 2020, dict(small, other_pay="other_form"), OPEN),
        ("409(a)(14)(A), paid by", 2020, dict(small, other_pay="cash_tips"), NOT),
        ("409(a)(14)(A), paid by", 1980, dict(small, pay_form="cash_tips",
                                              annual_pay=1999), NOT),
        ("409(a)(14)(A), tips", 2020, dict(small, pay_form="cash_tips",
                                           annual_pay=5000), OPEN),
        ("former (10)(A), tips", 1970, dict(small, pay_form="cash_tips",
                                            annual_pay=4999), NOT),
        ("409(a)(6)(B), such service", 2020, {"employer": p, "work": "domestic",
                                              "annual_pay": 219999,
                                              "other_pay": "several"}, NOT),
        ("409(a)(7)(B), such labor", 2020, {"work": "farm", "annual_pay": 14999,
                                            "other_pay": "other_work"}, NOT),
        ("409(a)(10)(B)", 2020, {"pay_form": "cash_tips", "annual_pay": 1999,
                                 "other_pay": "cash_tips"}, OPEN),
        ("409(a)(8), cash also paid", 2020, {"work": "homework", "pay_form": "noncash",
                                             "other_pay": "other_form"}, OPEN),
        ("409(a)(6)(B), paid by", 2020, {"employer": p, "work": "domestic",
                                         "pay_form": "cash_tips", "annual_pay": 1999}, NOT),
        # schools and their supporting organizations
        ("(10)(B)", 1973, {"employer": "nonprofit_501c3", "coverage_agreement": "yes",
                           "student": "at_supported_school"}, NOT),
        ("(2)", 2020, {"employer": "other_exempt", "work": "club_domestic",
                       "student": "elsewhere"}, NOT),
        ("(2)", 2020, {"employer": "other_exempt", "work": "club_domestic"}, WAGES),
        # farm pay in kind
        ("RS 01402.020", 1994, in_kind, NOT),
        ("RS 01402.020", 1995, dict(in_kind, transfer_months="before"), NOT),
        ("RS 01402.020", 1995, in_kind, WAGES),
        ("RS 01402.020", 1995, dict(in_kind, transfer_months="both"), OPEN),
        ("RS 01402.020", 2020, in_kind, WAGES),
        ("RS 01402.020", 2020, dict(in_kind, annual_pay=14999), NOT),
        ("RS 01402.020", 2020, dict(in_kind, annual_pay=14999, other_pay="other_form"), OPEN),
        ("409(a)(7)(A)", 2020, dict(in_kind, cash_equivalent="no"), NOT),
        # basic pay, volunteers and electing orders
        ("409(d)", 1980, {"employer": "federal", "fed_role": "active_duty",
                          "work": "farm", "annual_pay": 100}, WAGES),
        ("409(e), before renumbering", 1989, {"employer": "federal", "peace_corps": "yes",
                                              "work": "farm", "annual_pay": 100}, WAGES),
        ("409(e)", 1990, {"employer": "federal", "peace_corps": "yes", "work": "farm",
                          "annual_pay": 100}, NOT),
        ("409(g)", 2020, {"employer": "church", "work": "religious_order",
                          "order_vow": "yes", "order_election": "yes",
                          "annual_pay": 9999}, WAGES),
        ("411(b)", 2020, {"role": "own_business", "status": "nonresident_alien"}, NOT),
        ("411(c)", 2020, {"role": "own_business"}, SELF),
    ]
    for clause, year, change, want in cases:
        got = decide(year, dict(BASE, **change))
        if got["status"] != want:
            raise AssertionError((clause, year, change, got, want))
    exempt = {"employer": "other_exempt"}
    poll = {"employer": "state_local", "work": "election_worker", "sl_member": "yes",
            "coverage_agreement": "yes"}
    amounts = [
        (1980, {"employer": p, "work": "domestic", "annual_pay": 90000}, 75003),
        (2020, {"pay_form": "cash_tips", "annual_pay": 23999}, None),
        (2020, {"pay_form": "cash_tips", "annual_pay": 24000}, 2011),
        (1970, dict(exempt, pay_form="noncash", annual_pay=20000), 5003),
        (1970, dict(exempt, work="homework", annual_pay=20000), 5003),
        (1970, dict(exempt, pay_form="cash_tips", annual_pay=24000), 2011),
        # Pub. L. 92-603 129(b): not excluded yet, so only the quarterly limit is left
        (1972, {"employer": "nonprofit_501c3", "coverage_agreement": "yes",
                "student": "at_supported_school"}, 1985003),
        (1970, dict(poll, annual_pay=20000, agreement_election_limit="statute"), 5003),
        (2020, dict(poll, annual_pay=300000, agreement_election_limit="quarter_50"), 285003),
        (1970, dict(exempt, mixed_work="yes", pay_period_split="half_or_more",
                    annual_pay=20000), 5003),
    ]
    for year, change, want in amounts:
        got = decide(year, dict(BASE, **change))
        if got["status"] != OPEN or got["covered_in_any_case"] != want:
            raise AssertionError((year, change, got, want))
    for change, said in (({"mixed_work": UNKNOWN}, True), ({}, False),
                         ({"mixed_work": UNKNOWN, "role": "own_business"}, False)):
        if (UNSTATED_MIX in decide(2020, dict(BASE, **change))["reasons"]) != said:
            raise AssertionError(("reason for an unstated mix", change))
    listed = decide(1985, dict(BASE, status=["citizen", "resident_alien"]))
    if listed["status"] != WAGES:
        raise AssertionError(listed)
    for year, facts in ((1967, BASE), (2020, {"typo": "yes"}), (2020, {"role": "mixed"}),
                        (2020, {"annual_pay": 0})):
        try:
            decide(year, facts)
        except ValueError:
            continue
        raise AssertionError(("not refused", year, facts))
    return len(cases) + len(amounts) + 3 + 5


def check_days():
    """The days of certificates, worked by hand from former 26 U.S.C. 3121(k)."""
    old, spring = date(1960, 3, 1), date(1970, 4, 1)
    filed = date(1970, 5, 10)
    cases = [
        # (k)(1)(A)-(C) and former 410(a)(8)(B)(i)-(ii): filed on 10 May 1970
        (certificate_first_day(filed, spring, old, "list"), spring),
        (certificate_first_day(filed, spring, old), None),
        (certificate_first_day(filed, spring, date(1970, 6, 15)), None),
        (certificate_first_day(filed, spring, date(1970, 7, 1)), date(1970, 7, 1)),
        (certificate_first_day(filed, spring, date(1974, 9, 3)), date(1974, 9, 3)),
        (certificate_first_day(filed, spring, old, date(1970, 7, 31)), spring),
        (certificate_first_day(filed, spring, old, date(1970, 8, 3)), date(1970, 7, 1)),
        (certificate_first_day(filed, spring, old, date(1972, 6, 30)), date(1972, 4, 1)),
        (certificate_first_day(filed, spring, old, date(1972, 7, 1)), None),
        (certificate_first_day(filed, date(1970, 7, 1), old, "list"), date(1970, 7, 1)),
        (certificate_first_day(filed, date(1968, 1, 1), date(1969, 2, 1), "list"),
         date(1969, 2, 1)),
        # 26 CFR 31.3121(k)-1(c)(2)(i)(c) and (ii)(c), the regulation's own examples
        (certificate_first_day(date(1965, 12, 9), date(1960, 10, 1), old, "list"),
         date(1960, 10, 1)),
        (certificate_first_day(date(1960, 1, 9), date(1959, 1, 1), date(1950, 1, 2), "list"),
         date(1959, 1, 1)),
        # (k)(4): taxes paid from 15 February 1971, without a certificate
        (deemed_first_day(date(1971, 2, 15), old, True), date(1971, 1, 1)),
        (deemed_first_day(date(1971, 2, 15), old, False), None),
        (deemed_first_day(date(1971, 2, 15), date(1971, 3, 31), False), None),
        (deemed_first_day(date(1971, 2, 15), date(1971, 4, 5), False), date(1971, 4, 5)),
        # (k)(5): refunded before 9 September 1976, so deemed filed on 1 April 1978
        (deemed_first_day(date(1971, 1, 1), old, True, date(1974, 1, 1)), date(1974, 1, 1)),
        (deemed_first_day(date(1971, 1, 1), old, True, date(1972, 2, 10)), date(1973, 7, 1)),
        (deemed_first_day(date(1971, 1, 1), date(1975, 5, 1), False, date(1974, 1, 1)), None),
        (deemed_first_day(date(1971, 1, 1), date(1978, 6, 30), False, date(1974, 1, 1)), None),
        (deemed_first_day(date(1971, 1, 1), date(1978, 7, 1), False, date(1974, 1, 1)),
         date(1978, 7, 1)),
    ]
    began, ended, pay = date(1971, 1, 1), date(1975, 12, 31), date(1976, 3, 15)
    cases += [
        # (k)(4)(C): payments that stopped, and later workers whose taxes were never paid
        (in_deemed_gap(pay, began, ended, old, True), True),
        (in_deemed_gap(pay, began, ended, old, True, date(1977, 1, 31)), True),
        (in_deemed_gap(pay, began, ended, old, True, date(1976, 4, 30)), False),
        (in_deemed_gap(date(1975, 12, 30), began, ended, old, True), False),
        (in_deemed_gap(date(1977, 6, 30), began, ended, old, True), True),
        (in_deemed_gap(date(1977, 7, 1), began, ended, old, True), False),
        (in_deemed_gap(pay, began, None, old, True), False),
        (in_deemed_gap(pay, began, None, date(1971, 4, 1), False), True),
        (in_deemed_gap(pay, began, None, date(1971, 4, 1), True), False),
    ]
    first, year = date(1970, 7, 1), lambda y: (date(y, 1, 1), date(y, 12, 31))
    cases += [
        (certificate_days(first, None, *year(1969)), "outside"),
        (certificate_days(first, None, *year(1970)), "split"),
        (certificate_days(first, None, *year(1971)), "inside"),
        (certificate_days(None, None, *year(1971)), "outside"),
        (certificate_days(first, date(1979, 6, 30), *year(1979)), "split"),
        (certificate_days(first, date(1982, 12, 31), *year(1983)), "outside"),
        # Pub. L. 98-21 102(d): no certificate ends on or after 31 March 1983
        (certificate_days(first, date(1983, 3, 31), *year(1983)), "inside"),
        (certificate_days(first, None, *year(1984)), "outside"),
    ]
    for number, (got, want) in enumerate(cases):
        if got != want:
            raise AssertionError(("days", number, got, want))
    refused = (
        (filed, date(1965, 1, 1)),  # 21 quarters before
        (filed, date(1970, 10, 1)),  # two quarters after
        (filed, date(1970, 4, 2)),  # not the first day of a quarter
        (date(1965, 7, 30), date(1964, 4, 1)),  # five quarters before
    )
    for day, start in refused:
        try:
            certificate_first_day(day, start, old, "list")
        except ValueError:
            continue
        raise AssertionError(("not refused", day, start))
    return len(cases) + len(refused)


def check_both_laws():
    """Answers for benefits and for the tax, worked by hand from the act named."""
    p = "private_person"
    charity = {"employer": "nonprofit_501c3", "coverage_agreement": "yes"}
    outside = dict(charity, certificate_days="outside")
    lodge = {"employer": "other_exempt"}
    coop = dict(lodge, exempt_law="section_521")
    trust = dict(lodge, exempt_law="section_401a")
    federal = {"employer": "federal"}
    district = {"employer": "dc_guam_samoa"}
    visitor = {"status": "nonresident_alien", "visa_purpose": "yes"}
    home = {"employer": p, "work": "domestic"}
    farm_home = {"employer": p, "work": "farm_domestic"}
    corps = dict(federal, peace_corps="yes", work="farm", annual_pay=100)
    saipan = {"place": "northern_marianas"}
    alien = dict(saipan, status="nonresident_alien")
    embassy = dict(saipan, employer="foreign_government", american_employer="no")
    sect = {"employer": "church", "church_election": "yes", "se_exemption": "yes"}
    crew = {"employer": p, "work": "fishing_crew"}
    taxed = dict(crew, fishing_taxed="yes")
    kind = dict(crew, fishing_terms="share_and_kind")
    son = dict(crew, relation="child_of_employer", age="under_18")
    same = [
        # nonprofit employers before 1984
        ("former (8)(B)(i)-(ii)", 1979, charity, WAGES),
        ("former (8)(B)", 1970, outside, NOT),
        ("former (8)(B)", 1970, dict(charity, certificate_days="split"), OPEN),
        ("former 3121(k)(4)(C)", 1976, dict(charity, deemed_gap="all"), NOT),
        ("former 3121(k)(4)(C)", 1977, dict(charity, deemed_gap="part"), OPEN),
        ("former 3121(k)(4)(C)", 1978, dict(charity, deemed_gap="all"), WAGES),
        ("94-563 3", 1978, {"employer": "nonprofit_501c3",
                            "coverage_request": "title_ii_and_tax"}, NOT),
        ("86-778 105(b)(5)", 1970, {"employer": "nonprofit_501c3",
                                    "coverage_request": "title_ii_only"}, NOT),
        ("(k)-1(c)(1), (10)(B)", 1970, dict(charity, student="at_employer"), NOT),
        ("(k)-1(c)(1), (10)(A)", 1970, dict(charity, annual_pay=4999), NOT),
        ("98-21 102(a), (c)", 1983, {"employer": "nonprofit_501c3"}, NOT),
        ("98-21 102(a), (c)", 1984, outside, WAGES),
        # the $50 test of exempt employers and farmers' cooperatives
        ("former (10)(A)", 1977, dict(lodge, annual_pay=4999), NOT),
        ("former (10)(A)", 1977, dict(coop, annual_pay=4999), NOT),
        ("former (10)(A)", 1977, dict(trust, annual_pay=4999), WAGES),
        ("(b)(10)-1(a)", 1977, dict(lodge, annual_pay=4999, earned_when="other_year"), OPEN),
        ("(b)(10)-1(a)", 1970, dict(lodge, earned_when="other_year"), OPEN),
        ("95-216 351(d)", 1978, dict(lodge, annual_pay=9999, earned_when="other_year"), OPEN),
        ("409(a)(14)(A)", 1979, dict(lodge, annual_pay=9999, earned_when="other_year"), NOT),
        ("409(a)(14)(A)", 1979, dict(coop, annual_pay=10000), WAGES),
        # students in hospitals, clinics and laboratories of the United States and D.C.
        ("former (6)(C)(iv)", 1970, dict(federal, student_employee="named"), NOT),
        ("former (6)(C)(iv)", 1983, dict(federal, student_employee="designated"), NOT),
        ("(6)(B)", 1984, dict(federal, student_employee="designated"), NOT),
        ("(6)(B)", 2023, dict(federal, student_employee="named"), NOT),
        ("(6)(B)", 1990, dict(federal, student_employee="intern_or_resident"), WAGES),
        ("former (6)(C)(iv)", 1970, dict(federal, student_employee="intern_or_resident"), WAGES),
        ("former (6)(A)", 1980, dict(federal, student_employee="intern_or_resident",
                                     fed_1983_exclusion="yes"), NOT),
        ("(7)(D)(ii)", 1990, dict(district, student_employee="named"), NOT),
        ("page", 1990, dict(district, student_employee="intern_or_resident"), OPEN),
        # the subparagraphs of 8 U.S.C. 1101(a)(15)
        ("(19), (F) and (J)", 1968, dict(visitor, visa="f_or_j"), NOT),
        ("(19), (F) and (J)", 2023, dict(visitor, visa="f_or_j"), NOT),
        ("(19), a spouse", 2000, dict(visitor, visa="f_or_j", visa_purpose="no"), WAGES),
        ("(19), (M)", 1986, dict(visitor, visa="m"), WAGES),
        ("100-647 1001(d), 1019", 1988, dict(visitor, visa="m"), OPEN),
        ("(19), (M)", 1989, dict(visitor, visa="m"), NOT),
        ("(19), (Q)", 1993, dict(visitor, visa="q"), WAGES),
        ("103-296 320(c)", 1994, dict(visitor, visa="q", job_months="before"), WAGES),
        ("103-296 320(c)", 1994, dict(visitor, visa="q", job_months="after"), NOT),
        ("103-296 320(c)", 1994, dict(visitor, visa="q", job_months="both"), OPEN),
        ("(19), (Q)", 1995, dict(visitor, visa="q"), NOT),
        # the years beside 1994, and pay at the limit
        ("former 409(a)(6)(B)", 1993, dict(home, annual_pay=4999), NOT),
        ("409(a)(7)(B)", 1993, dict(farm_home, annual_pay=15000), WAGES),
        ("103-387 2(a)(4)", 1994, dict(home, annual_pay=4999), NOT),
        ("409(a)(6)(B)", 1994, dict(home, annual_pay=100000), WAGES),
        ("409(a)(6)(B)", 1994, dict(farm_home, annual_pay=100000), WAGES),
        ("103-387 2(a)(4)", 1994, dict(farm_home, annual_pay=14999), NOT),
        ("409(a)(6)(B)", 1995, dict(home, annual_pay=99999), NOT),
        ("409(a)(6)(B)", 1995, dict(farm_home, annual_pay=99999), NOT),
        # the Northern Mariana Islands
        ("410(a)(B)", 1986, saipan, WAGES),
        ("410(a)(B)", 1986, dict(saipan, american_employer="no"), NOT),
        ("410(a)(B)", 1986, alien, NOT),
        ("98-213 9, 410(a)(A)", 1987, dict(alien, american_employer="no"), WAGES),
        ("98-213 9, 410(a)(A)", 2023, dict(saipan, american_employer="no"), WAGES),
        ("411(b)", 1987, dict(alien, role="own_business"), NOT),
        ("411(b)", 1987, dict(saipan, role="own_business", status="resident_alien"), SELF),
        ("411(c)(2)(C)", 1986, embassy, NOT),
        ("411(c)(2)(C)", 1987, embassy, SELF),
        ("(19)", 1990, dict(alien, visa="f_or_j", visa_purpose="yes"), NOT),
        ("(18)", 1990, dict(alien, visa="guam_philippine"), OPEN),
        ("(18)", 1986, dict(alien, visa="guam_philippine"), BAD),
        # church income of members of a sect
        ("1402(g)(1)", 1984, sect, NOT),
        ("99-514 1882(a)", 1986, sect, OPEN),
        ("1402(g)(5)", 1987, sect, SELF),
        ("1402(g)(5)", 1989, sect, SELF),
        ("101-239 10204(a)(2)", 1990, sect, NOT),
        ("(8)(B)", 1988, dict(sect, church_unrelated="yes"), WAGES),
        ("1402(g)(5), (8)(A)", 1988, dict(sect, work="minister"), NOT),
        # a child on a parent's fishing boat
        ("411(c)(2)(F)", 1985, son, SELF),
        ("99-272 13303(c)(2)", 1986, dict(son, job_months="before"), SELF),
        ("99-272 13303(c)(2)", 1986, dict(son, job_months="after"), NOT),
        ("99-272 13303(c)(2)", 1986, dict(son, job_months="both"), OPEN),
        ("(20), former (3)(A)", 1987, dict(son, age="18_to_20"), NOT),
        ("(20), (3)(A)", 1988, dict(son, age="18_to_20"), SELF),
        # fishing crews
        ("94-455 1207(f)(4)(A)", 1968, crew, SELF),
        ("94-455 1207(f)(4)(B)", 1968, taxed, WAGES),
        ("94-455 1207(f)(4)(B)", 1976, dict(taxed, transfer_months="before"), WAGES),
        ("94-455 1207(f)(4)(B)", 1976, dict(taxed, transfer_months="after"), SELF),
        ("94-455 1207(f)(4)(B)", 1976, dict(taxed, transfer_months="both"), OPEN),
        ("94-455 1207(f)(4)(B)", 1977, taxed, SELF),
        ("1976 text of (20)(A)", 1984, kind, SELF),
        ("104-188 1116(a)(3)(A)(ii)", 1988, dict(kind, fishing_taxed="yes"), SELF),
        ("104-188 1116(a)(3)(A)(ii)", 1988, dict(taxed, fishing_terms="share_and_small_cash"),
         WAGES),
    ]
    apart = [  # benefits first, then the tax
        ("86-778 105(b)(1)", 1979, dict(outside, coverage_request="title_ii_only"), WAGES, NOT),
        ("409(a)(14)(A), 521(a)", 1980, dict(coop, annual_pay=9999), OPEN, NOT),
        ("3121(a)(16), 401(a)", 1978, dict(trust, annual_pay=9999), NOT, WAGES),
        ("3121(a)(16), 401(a)", 2023, dict(trust, annual_pay=100), NOT, WAGES),
        ("3121(a)(16), 401(a)", 2023, dict(trust, annual_pay=10000), WAGES, WAGES),
        ("103-387 2(a)(4)", 1994, dict(home, annual_pay=5000), OPEN, NOT),
        ("103-387 2(a)(4)", 1994, dict(home, annual_pay=99999), OPEN, NOT),
        ("103-387 2(a)(4)", 1994, dict(farm_home, annual_pay=15000), WAGES, NOT),
        ("103-387 2(a)(4)", 1994, dict(farm_home, annual_pay=5000, farm_second_test="yes"),
         WAGES, NOT),
        ("409(e), 3121(i)(3)", 1989, corps, WAGES, WAGES),
        ("409(e), 3121(i)(3)", 1990, corps, NOT, WAGES),
        ("104-188 1116(a)", 1988, kind, WAGES, SELF),
        ("104-188 1116(a)", 2000, kind, WAGES, SELF),
        ("1402(g)(5), 402(v)", 1988, sect, SELF, SELF),
    ]
    count = 0
    for clause, year, change, *want in same + apart:
        for tax in (False, True):
            got = decide(year, dict(BASE, **change), tax=tax)
            if got["status"] != want[tax and len(want) > 1]:
                raise AssertionError((clause, year, change, tax, got))
            count += 1
    amounts = [
        # reached, so only the $50 test by quarter is left: 2,000,000 less three times 4,999
        (1970, charity, 1985003),
        (1976, dict(charity, deemed_gap="all", coverage_request="title_ii_and_tax"), 1985003),
        (1973, {"employer": "nonprofit_501c3", "coverage_request": "title_ii_and_tax"}, 1985003),
        (1970, dict(outside, coverage_request="title_ii_only"), 1985003),
        (1994, dict(home, annual_pay=19999), None),
        (1994, dict(home, annual_pay=20000), 5003),
        (1994, dict(home, annual_pay=60000), 45003),
        (1994, dict(home, annual_pay=99999), 85002),
        (1970, dict(lodge, earned_when="other_year"), None),
    ]
    for year, change, want in amounts:
        got = decide(year, dict(BASE, **change))
        if got["status"] != OPEN or got["covered_in_any_case"] != want:
            raise AssertionError((year, change, got, want))
    return count + len(amounts)


def count_all(year):
    """Exact counts of statuses over every combination of every fact's values."""
    counts, groups = {}, 0
    for status, _, _, weight in fillings(year, {}):
        counts[status] = counts.get(status, 0) + weight
        groups += 1
    total = len(pay_cells(year))
    for values in FACTS.values():
        total *= len(values)
    if sum(counts.values()) != total:
        raise AssertionError("weights don't add up")
    return counts, groups, total


def main():
    start = time.time()
    order = (WAGES, SELF, NOT, OPEN, BAD)
    print("hand-worked examples passed:", check_examples())
    print("days of certificates passed:", check_days())
    print("answers for benefits and tax passed:", check_both_laws())
    print("groups of facts, unknowns included (year, %s)" % ", ".join(order))
    for name in BLOCKS:
        for year in MAIN_YEARS + MORE_YEARS.get(name, ()):
            for tax in (False, True) if name in BOTH_LAWS else (False,):
                c = run_block(year, name, tax)
                print("  %-11s %d %-4s %s" % (
                    name, year, "tax" if tax else "", "  ".join(str(c.get(s, 0)) for s in order)))
    print("seconds: %.1f" % (time.time() - start))
    if "--short" in sys.argv[1:]:
        return
    print("every combination of every fact's values (year, %s)" % ", ".join(order), flush=True)
    for year in MAIN_YEARS:
        c, groups, total = count_all(year)
        print("  %d  %s" % (year, "  ".join(str(c.get(s, 0)) for s in order)))
        print("        total %d, read as %d groups" % (total, groups), flush=True)
    print("seconds: %.1f" % (time.time() - start))


if __name__ == "__main__":
    sys.exit(main())
