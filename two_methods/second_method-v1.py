"""Second method for steps 1 to 8, written from the statute captures and page.md.

One earnings component's facts go in. One status comes out:
    covered_wages, covered_self_employment, not_covered, unresolved
A set of facts that contradicts itself gives "contradiction".

Every fact is a value from FACTS, "unknown", or a list of the values still possible.
decide() tries every way to fill what isn't known, drops fillings that contradict
themselves, and returns a status only when all the others agree. facts.md defines each
fact. notes.md has the yes/no tables, the dropped fillings and the open points.

Section numbers without a title are 42 U.S.C. No prior and no statistic is used.
Run the self-test with:  python3 -I second_method.py
"""

import itertools
import sys
import time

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
    "job_months": ("before", "after", "both"),
    "place": ("us", "american_vessel", "foreign_vessel", "abroad"),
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
    "work": (
        "ordinary", "minister", "religious_order", "student_nurse", "club_domestic",
        "domestic", "farm_domestic", "casual", "farm", "homework", "share_farmer",
        "fishing_crew", "newspaper_delivery", "newspaper_vendor", "election_worker",
        "tribal_council", "real_estate_or_direct_sales",
    ),
    "student": ("no", "elsewhere", "at_employer"),
    "relation": ("none", "child_of_employer", "spouse_of_employer", "parent_of_employer"),
    "parent_care_exception": YN,
    "principal_occupation": YN,
    "fed_role": ("civilian", "legislative_staff", "elected", "inmate_trainee_emergency",
                 "active_duty", "inactive_duty_training"),
    "fed_1983_exclusion": YN,
    "fed_continuing": YN,
    "fed_exception": YN,
    "sl_member": YN,
    "sl_service": ("ordinary", "relief_inmate_emergency", "fee_basis"),
    "foreign_instr_certified": YN,
    "intl_transfer": YN,
    "order_vow": YN,
    "order_election": YN,
    "church_election": YN,
    "church_unrelated": YN,
    "fishing_terms": ("share_only", "share_and_small_cash", "other"),
    "fishing_taxed": YN,
    "contract_3508": YN,
    "se_exemption": YN,
    "pay_form": ("cash", "noncash", "cash_tips", "noncash_tips"),
    "one_employer": YN,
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


def pay_cells(year):
    """One amount in cents for each range of annual pay that the year's limits can tell apart."""
    cuts = {15000}
    if year >= 1978:
        cuts.add(10000)
    if year <= 1993:
        cuts |= {5000, 20000}
    else:
        cuts.add(DOMESTIC[year] * 100)
    if year >= 1991:
        cuts.add(ELECTION[year] * 100)
    return (1,) + tuple(sorted(cuts))


class Need(Exception):
    """Raised when a rule reads a fact that isn't filled yet."""


class Job:
    """One set of facts for one year."""

    __slots__ = ("year", "known", "why", "sure")

    def __init__(self, year, known):
        self.year, self.known, self.why, self.sure = year, known, None, None

    def __getitem__(self, name):
        try:
            return self.known[name]
        except KeyError:
            raise Need(name) from None

    def yes(self, name):
        return self[name] == "yes"

    def changed(self, change_year):
        """Is the later rule in force, for a rule that changes inside change_year?

        True, False, or None when the job runs over the date (choice C on the page).
        """
        if self.year != change_year:
            return self.year > change_year
        return {"before": False, "after": True, "both": None}[self["job_months"]]


# ---------------------------------------------------------------- the exclusions, 410(a)
# Each returns True (excluded), False (not excluded) or None (the text or the page leaves
# it open). The order of the list sets only which reason comes first.

def fed(j):  # 410(a)(5)-(6), now and as they stood in January 1983
    if j["employer"] != "federal":
        return False
    role = j["fed_role"]
    if role == "inmate_trainee_emergency":
        return True  # former (6)(C)(iii)-(v); now (6)(A)-(C)
    if role == "inactive_duty_training":
        return False if j.year >= 1988 else None  # 410(l)(1)(B)
    if role == "elected":
        return j.year <= 1983  # former (6)(C)(i); now (5)(C) and (F)
    if role == "civilian" and not j.yes("fed_1983_exclusion"):
        return False  # (5)(A) fails
    if j.year <= 1983:
        return True
    return j.yes("fed_continuing") and not j.yes("fed_exception")  # (5)(B), (C)-(H)


def election_pay_low(j):  # 410(a)(7)(F)(iv)
    return below(j, ELECTION[j.year] * 100)


def state(j):  # 410(a)(7); a service under an agreement never gets here
    if j["employer"] != "state_local":
        return False
    new = j.changed(1991)  # (7)(F): service after 1 July 1991
    if new is False:
        return True
    service = j["sl_service"]
    if service != "ordinary" or j.yes("sl_member"):
        return True  # excluded under both rules
    if j["work"] == "election_worker":
        low = election_pay_low(j)
        if low is not False:
            return low
    return False if new else None


def dc(j):  # 410(a)(7)(C)-(E). The page leaves all of it unresolved; notes.md has the text.
    return None if j["employer"] == "dc_guam_samoa" else False


def tribal(j):  # 410(a)(22), from 20 September 2018
    if j["work"] != "tribal_council":
        return False
    return True if j.changed(2018) else None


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
    return not j.yes("coverage_agreement")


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
    return True if j["work"] in ("farm", "farm_domestic") else None


def share_farmer(j):  # 410(a)(16)
    return j["work"] == "share_farmer"


def fishing(j):  # 410(a)(20) and its effective-date notes
    if j["work"] != "fishing_crew" or j["fishing_terms"] == "other":
        return False
    if j["fishing_terms"] == "share_only":
        # Pub. L. 94-455 1207(f)(4)(B): the carve-out ends on 4 October 1976.
        if j.year <= 1975:
            return not j.yes("fishing_taxed")
        if j.year == 1976 and j.yes("fishing_taxed"):
            return None
        return True
    if j.year <= 1984:
        return False  # the old text allowed no cash besides the share
    return True if j.year >= 1995 else not j.yes("fishing_taxed")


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
    return j["visa"] == "guam_philippine"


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
    return {"us": True, "abroad": False}.get(j["place"])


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


def quarterly(j, limit):
    """Choice D. True: under the limit in every quarter. "part": at least four times it."""
    if not j.yes("one_employer"):
        return None
    if j["annual_pay"] < limit:
        return True
    return "part" if j["annual_pay"] >= 4 * limit else None


def pay_limits(j):
    """Each limit that applies: True (not wages), False (met), None (open) or "part"."""
    form, work, old = j["pay_form"], j["work"], j.year <= 1977
    if form == "noncash_tips":
        yield "tips 409(a)(10)(A)", True
        return
    if form == "cash_tips":
        yield "tips 409(a)(10)(B)", None  # a monthly limit; the page gives no annual form
    home = work == "domestic" or (work == "farm_domestic" and j.year >= 1994)
    land = work == "farm" or (work == "farm_domestic" and j.year <= 1993)
    if form == "noncash" and (home or land or work == "casual"):
        yield "pay other than cash 409(a)(6)(A), (7)(A)", True
        return
    if home:
        low = quarterly(j, 5000) if j.year <= 1993 else below(j, DOMESTIC[j.year] * 100)
        if low is True and j.year == 1994 and j["annual_pay"] >= 5000:
            low = None  # POMS RS 01402.216 still gives credit; no captured law says how
        yield "domestic 409(a)(6)(B)", low
    if work == "casual":
        yield "casual 409(a)(6)(C)", quarterly(j, 5000) if old else below(j, 10000)
    if land:
        if j.yes("farm_second_test"):
            yield "farm 409(a)(7)(B)", False
        else:
            yield "farm 409(a)(7)(B)", below(j, 15000)
    if work == "homework":
        yield "homework 409(a)(8)", quarterly(j, 5000) if old else below(j, 10000)
    if j["employer"] in EXEMPT:
        yield "nonprofit pay 409(a)(14), former 410(a)(10)(A)", (
            quarterly(j, 5000) if old else below(j, 10000))


# ---------------------------------------------------------------- step 8, 411(b)-(c)

def named_in_411(j, agreement, transfer=False):
    """Employee service that 411(c)(2) or (4) treats as a trade or business."""
    work, employer = j["work"], j["employer"]
    if work == "share_farmer" or work == "minister":
        return True  # (c)(2)(B); (c)(2)(D) with (c)(4)
    if work == "religious_order":
        return not j.yes("order_vow")  # (c), last sentence
    if work == "newspaper_vendor" and j["age"] != "under_18":
        return True  # (c)(2)(A)
    if ((foreign_gov(j) or (intl_org(j) and not transfer))
            and j["place"] == "us" and j["status"] == "citizen"):
        return True  # (c)(2)(C)
    if employer == "state_local" and not agreement and j["sl_service"] == "fee_basis":
        return True  # (c)(2)(E), fees received after 1967
    if church(j) and not clergy(j):
        return True  # (c)(2)(G)
    if fishing(j) is not False:  # (c)(2)(F)
        child = (employer == "private_person" and j["relation"] == "child_of_employer"
                 and (j["age"] == "under_18"
                      or (j.year <= 1987 and j["age"] != "21_or_over")))
        if j.year <= 1985 or not child:
            return fishing(j)
        return None if j.year == 1986 else False
    return False


def self_employment(j, named):
    if named is False:
        return NOT
    if j["status"] == "nonresident_alien" or j.yes("se_exemption"):
        return NOT  # 411(b); 411(c)(4)-(6)
    return SELF if named else OPEN


# ---------------------------------------------------------------- one complete set of facts

def agreement_covers(j):
    """418(a)(2) and 418a(a)(2): included service is employment whatever 410(a) says."""
    if j["employer"] == "state_local":
        return j.yes("coverage_agreement")
    # 418a(c)(2): a tribe's agreement can reach back to service whose taxes were paid
    return j["work"] == "tribal_council" and j.yes("coverage_agreement")


def not_an_employee(j):
    """26 U.S.C. 3508 through 410(q)."""
    start = {"real_estate_or_direct_sales": 1983,
             "newspaper_delivery": 1996, "newspaper_vendor": 1996}.get(j["work"])
    return start is not None and j.year >= start and j.yes("contract_3508")


def clash(j, exclusions=EXCLUSIONS):
    """The first contradiction in a filling, or None. notes.md gives the reasons."""
    e, w = j["employer"], j["work"]
    if j["role"] == "own_business":
        if e == "railroad":
            return "own business, but employed as the railroad paragraph defines"
    if j["visa"] != "none" and j["status"] == "citizen":
        return "a citizen with an alien's visa"
    if j["visa"] == "guam_philippine" and j["place"] != "us":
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
    if (w == "tribal_council") and e != "tribe":
        return "tribal council work for another employer"
    if w == "election_worker" and e not in ("state_local", "dc_guam_samoa"):
        return "election work for an employer that isn't a government"
    if w == "student_nurse" and j["student"] == "no":
        return "a student nurse who isn't a student"
    if j["student"] == "at_employer" and w in ("domestic", "farm_domestic"):
        return "a home as the student's school"
    if w == "religious_order" and j["order_election"] == "yes" and j["order_vow"] == "no":
        return "an electing order's member without a vow of poverty"
    if (1986 <= j.year <= 1989 and e == "church" and j["se_exemption"] == "yes"
            and church(j) and not clergy(j)):
        return "a sect exemption for a church employee in 1986-1989"
    if e == "state_local" and j["coverage_agreement"] == "yes" and j["role"] == "employee":
        if j["sl_service"] == "relief_inmate_emergency":
            return "an agreement can't include relief, inmate or emergency work"
        if j["student"] == "no" and w not in ("farm", "share_farmer"):
            for _, _, rule in exclusions:
                if rule is not state and rule(j):
                    return "an agreement can't include service that another paragraph excludes"
    return None


def one_filling(j, exclusions=EXCLUSIONS):
    """Status for facts that are filled in as far as the rules read them."""
    if j["role"] == "own_business":
        vow = j["work"] == "religious_order" and j.yes("order_vow")
        j.why = "411(b)-(c), own business"
        return NOT if vow else self_employment(j, True)
    if j.yes("mixed_work"):
        j.why = "410(b): no facts by pay period"
        return OPEN
    employer = j["employer"]
    if employer == "federal" and j["fed_role"] == "active_duty":
        j.why = "410(l)(1)(A)"
        return WAGES  # "notwithstanding the provisions of subsection (a)"
    if not_an_employee(j):
        j.why = "26 U.S.C. 3508"
        return self_employment(j, True)
    agreement = agreement_covers(j)
    transfer = employer == "international_org" and j.year >= 1995 and j.yes("intl_transfer")
    excluded, part, reason = False, False, "no exclusion applies"
    if agreement:
        reason = "418(a)(2) or 418a(a)(2)"
    elif transfer:
        reason = "410(r)"
    else:
        for step, name, rule in exclusions:
            answer = rule(j)
            if answer:
                excluded, reason = True, "step %d: %s" % (step, name)
                break
            if answer is None and excluded is False:
                excluded, reason = None, "step %d open: %s" % (step, name)
        if not excluded and j["place"] == "abroad":
            # 410(a)(B): a citizen, or from 1984 a resident, of an American employer
            who = ("citizen",) if j.year <= 1983 else ("citizen", "resident_alien")
            if not (j.yes("american_employer") and j["status"] in who):
                excluded, reason = True, "410(a): work abroad outside the definition"
    if not excluded:
        for name, low in pay_limits(j):
            if low is True:
                excluded, reason = True, "step 7: " + name
                break
            if low is None and excluded is False:
                excluded, reason = None, "step 7 open: " + name
            part = part or low == "part"
    j.why = reason
    if excluded:
        return self_employment(j, named_in_411(j, agreement, transfer))
    if excluded is None:
        return OPEN
    if part:
        j.why = "step 7: a quarterly limit met in at least one quarter"
        if j["pay_form"] == "cash":
            j.sure = j["annual_pay"] - 3 * 5000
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


def fillings(year, facts, exclusions=EXCLUSIONS):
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
        j = Job(year, filled)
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


def decide(year, facts, exclusions=EXCLUSIONS):
    """Return {"status", "reasons", "covered_in_any_case"} for facts with unknowns."""
    seen, reasons, sure, bad = set(), [], [], []
    for status, _, j, _ in fillings(year, facts, exclusions):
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
    "role": "employee", "mixed_work": "no", "job_months": "after", "place": "us",
    "status": "citizen", "visa": "none", "visa_purpose": "no", "age": "21_or_over",
    "employer": "business", "american_employer": "yes", "communist_org": "no",
    "coverage_agreement": "no", "work": "ordinary", "student": "no", "relation": "none",
    "parent_care_exception": "no", "principal_occupation": "yes", "fed_role": "civilian",
    "fed_1983_exclusion": "no", "fed_continuing": "no", "fed_exception": "no",
    "sl_member": "no", "sl_service": "ordinary", "foreign_instr_certified": "no",
    "intl_transfer": "no", "order_vow": "no", "order_election": "no",
    "church_election": "no", "church_unrelated": "no", "fishing_terms": "share_only",
    "fishing_taxed": "no", "contract_3508": "no", "se_exemption": "no", "pay_form": "cash",
    "one_employer": "yes", "farm_second_test": "no", "annual_pay": 2000000,
}

# Small groups of facts for a full comparison: every value and "unknown" for the facts
# named, with the fixed values given and BASE for the rest.
BLOCKS = {
    "federal": ({"employer": "federal"},
                ("fed_role", "fed_1983_exclusion", "fed_continuing", "fed_exception")),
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
}
SHORT = {  # shortened value lists for facts that would make a group too large
    "work2": ("ordinary", "election_worker", "minister"),
    "employer3": FOREIGN,
    "work3": ("ordinary", "minister"),
    "employer4": ("private_person", "nonprofit_501c3", "state_local"),
    "work4": ("ordinary", "club_domestic", "student_nurse", "farm"),
    "work5": ("ordinary", "domestic", "casual", "farm"),
    "work6": ("newspaper_delivery", "newspaper_vendor", "ordinary"),
    "work7": ("ordinary", "farm"),
    "employer5": ("business", "state_local", "federal"),
    "work8": ("ordinary", "domestic", "casual", "farm", "homework"),
}


def block_values(year, name):
    if name in SHORT:
        return name.rstrip("0123456789"), SHORT[name]
    return name, pay_cells(year) if name == "annual_pay" else FACTS[name]


def run_block(year, name):
    """Compare decide() with a plain product over the group, unknowns included."""
    fixed, names = BLOCKS[name]
    axes = [block_values(year, n) for n in names]
    whole = {}
    for combo in itertools.product(*(values for _, values in axes)):
        facts = dict(BASE, **fixed)
        facts.update((real, v) for (real, _), v in zip(axes, combo))
        j = Job(year, facts)
        whole[combo] = one_filling(j)
        if one_filling(Job(year, facts), EXCLUSIONS[::-1]) != whole[combo]:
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
        got = decide(year, facts)["status"]
        if got != want:
            raise AssertionError((year, name, combo, got, want))
        counts[got] = counts.get(got, 0) + 1
    return counts


def check_examples():
    """Expected answers worked by hand from the clause named, not from this program."""
    p = "private_person"
    child = {"employer": p, "relation": "child_of_employer"}
    cases = [
        ("410(a)", 2020, {}, WAGES),
        ("410(b)", 2020, {"mixed_work": "yes"}, OPEN),
        ("410(b)", 2020, {"mixed_work": UNKNOWN}, OPEN),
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
        ("(7)(F)(iv)", 2020, {"employer": "state_local", "work": "election_worker",
                              "annual_pay": 189999}, NOT),
        ("(7)(F)(iv)", 2020, {"employer": "state_local", "work": "election_worker",
                              "annual_pay": 190000}, WAGES),
        ("page", 2020, {"employer": "dc_guam_samoa"}, OPEN),
        ("(9), 411(c)(3)", 2020, {"employer": "railroad"}, NOT),
        ("(22)", 2020, {"employer": "tribe", "work": "tribal_council"}, NOT),
        ("418a(a)(2)", 2020, {"employer": "tribe", "work": "tribal_council",
                              "coverage_agreement": "yes"}, WAGES),
        ("no text", 1992, {"employer": "tribe", "work": "tribal_council"}, OPEN),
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
        ("411(b)", 2020, {"role": "own_business", "status": "nonresident_alien"}, NOT),
        ("411(c)", 2020, {"role": "own_business"}, SELF),
    ]
    for clause, year, change, want in cases:
        got = decide(year, dict(BASE, **change))
        if got["status"] != want:
            raise AssertionError((clause, year, change, got, want))
    paid = decide(1980, dict(BASE, employer=p, work="domestic", annual_pay=90000))
    if paid["covered_in_any_case"] != 75000:
        raise AssertionError(paid)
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
    return len(cases) + 6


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
    print("every combination of every fact's values (year, %s)" % ", ".join(order))
    for year in MAIN_YEARS:
        c, groups, total = count_all(year)
        print("  %d  %s" % (year, "  ".join(str(c.get(s, 0)) for s in order)))
        print("        total %d, read as %d groups" % (total, groups))
    print("hand-worked examples passed:", check_examples())
    print("groups of facts, unknowns included (year, %s)" % ", ".join(order))
    for name in BLOCKS:
        for year in MAIN_YEARS + ((1991,) if name == "state" else ()):
            c = run_block(year, name)
            print("  %-10s %d  %s" % (name, year, "  ".join(str(c.get(s, 0)) for s in order)))
    print("seconds: %.1f" % (time.time() - start))


if __name__ == "__main__":
    sys.exit(main())
