"""More parts for compare.py: days, quarters, visa classes, marks and the classifier's own unknowns.

All workers are invented. compare_run.py adds these parts to those of compare.py.

    days      a nonprofit's certificate worked out from days, quarter by quarter, 1968 to 1983
    quarters  the $50 test of 1968 to 1977 by the quarters in which the work was done
    visas     the visa classes month by month
    marks     the classifier's mark on credit and tax against the second method's two answers
    own       unknown facts of the classifier's own list, with every filling
"""

import calendar
import itertools
import random
from datetime import date

import compare as C

M, U, UNKNOWN = C.M, C.U, C.UNKNOWN
PAY = 2_000_000


def quarter_end(day):
    return date(day.year, day.month + 2, calendar.monthrange(day.year, day.month + 2)[1])


def month_end(day):
    return date(day.year, day.month, calendar.monthrange(day.year, day.month)[1])


def charity(year, months, waiver, reach, request, cents=PAY):
    """A charity's worker in the classifier's facts."""
    changes = {"employer_exempt_status": "section_501c3", "nonprofit_coverage_waiver": waiver,
               "nonprofit_employee_concurrence": reach, "nonprofit_coverage_request": request}
    return ("wage", True, months, cents,
            {k: v for k, v in changes.items() if v != C.PLAIN[k]})


def reached(answer):
    """Is the work covered but for the quarters that a yearly amount can't show?"""
    status, sure = answer[0], answer[1]
    if status == M.OPEN and sure == PAY - 3 * 4999:
        return M.WAGES
    return status


# --------------------------------------------------- what the meanings of the facts say
# These follow the words of the classifier's fact list, not the second method's functions.

def listed_as_the_meaning_says(filed, hired, signed, work):
    """The value `reached` or `not_reached` for a filed certificate."""
    last = quarter_end(M.quarter(filed))  # the filing quarter's last day
    if signed == "list":
        return "reached"
    if signed is not None:
        month_after = month_end(M.add_months(M.quarter(filed), 3))
        if signed <= month_after:
            return "reached"
        if signed <= month_end(M.add_months(M.quarter(filed), 26)) and (
                work >= M.quarter(signed)):
            return "reached"
    return "reached" if hired > last else "not_reached"


def days_actual(tally, year):
    for filed in (date(1959, 11, 2), date(1962, 5, 10), date(1965, 7, 30), date(1965, 8, 2),
                  date(1970, 2, 10), date(1970, 5, 10), date(1975, 11, 20), date(1979, 2, 5)):
        now = M.quarter(filed)
        after = M.add_months(now, 3)
        for back in (-20, -12, -4, -1, 0, 1):
            start = M.add_months(now, 3 * back)
            if start < M.earliest_start(filed):
                continue
            hires = {date(1950, 1, 2), start, M.add_months(start, 4), M.add_months(now, -1), now,
                     filed, quarter_end(now), after, M.add_months(after, 7),
                     M.add_months(after, 40)}
            signs = (None, "list", month_end(after), M.add_months(after, 1),
                     M.add_months(after, 9), month_end(M.add_months(after, 23)),
                     M.add_months(after, 24))
            for hired, signed, last in itertools.product(
                    sorted(hires), signs, (None, date(1978, 12, 31), date(1983, 3, 31))):
                if signed not in (None, "list") and hired > signed:
                    continue
                if last is not None and last < after:
                    continue
                first = M.certificate_first_day(filed, start, hired, signed)
                for begins in (date(year, m, 1) for m in (1, 4, 7, 10)):
                    ends = quarter_end(begins)
                    if ends < hired:
                        continue
                    work = max(begins, hired)
                    kind = M.certificate_days(first, last, work, ends)
                    facts = dict(M.BASE, employer="nonprofit_501c3", coverage_agreement="yes",
                                 certificate_days=kind)
                    # An end on or after 31 March 1983 has no effect; the value says "in effect".
                    stop = last if last and last < date(1983, 3, 31) else date(1983, 12, 31)
                    waiver = "actual_certificate" if start <= begins and ends <= stop else "none"
                    reach = listed_as_the_meaning_says(filed, hired, signed, work)
                    one(tally, "actual", year, facts, begins, waiver, reach, "none",
                        {"filed": filed, "start": start, "hired": hired, "signed": signed,
                         "last": last, "work": work})


def one(tally, name, year, facts, begins, waiver, reach, request, story, open_too=False):
    theirs = C.second(year, facts)
    ours = C.classify(year, charity(year, tuple(range(begins.month, begins.month + 3)),
                                    waiver, reach, request))
    a, b = reached(theirs), ours[0]
    tally.add("%s: compared" % name)
    tally.add("%s: %s / %s" % (name, a, b))
    if a != b:
        tally.add("differ")
        if (open_too and b == M.OPEN):
            label = "taxes paid for some later hires only"
        else:
            label = "DAYS " + name
        tally.differ("%s | %s, %s, %s" % (label, waiver, reach, request), year,
                     facts, theirs, ours)
        kept = tally.kinds["%s | %s, %s, %s | %s | %s" % (
            label, waiver, reach, request, theirs[0], ours[0])]
        kept.setdefault("story", {k: str(v) for k, v in story.items()})


def days_deemed(tally, year):
    """(k)(4): the organization paid the taxes, and nobody had them refunded."""
    for began in (date(1965, 4, 1), date(1969, 2, 15), date(1971, 1, 1), date(1973, 1, 10),
                  date(1974, 1, 1), date(1975, 7, 1)):
        now = M.quarter(began)
        after = M.add_months(now, 3)
        hires = (date(1960, 1, 4), now, quarter_end(now), after, M.add_months(after, 5),
                 date(1975, 2, 3), date(1976, 11, 1), date(1978, 8, 1))
        ends = (None, date(1973, 9, 30), date(1975, 12, 31), date(1976, 6, 30),
                date(1976, 9, 30), date(1976, 12, 31))
        for hired, ended, taxed, others, late, asked in itertools.product(
                hires, ends, (False, True), (False, True), (False, True), (False, True)):
            # `others`: did the organization pay in the period for some other later hire?
            if ended is not None and ended < M.add_months(now, 6):
                continue
            if taxed and ended is not None and hired > ended:
                continue
            newcomer = hired >= after
            if others and (taxed or not newcomer):
                continue
            first = M.deemed_first_day(began, hired, taxed)
            running = ended is None or ended >= date(1976, 10, 1)
            for begins in (date(year, m, 1) for m in (1, 4, 7, 10)):
                stop = quarter_end(begins)
                if stop < hired:
                    continue
                for paid in {stop, date(1977, 7, 15)} if stop == date(1977, 6, 30) else {stop}:
                    in_period = begins >= now and (ended is None or stop <= ended)
                    # Paid with the quarterly return if this worker's taxes were paid then.
                    tax_paid = None
                    if in_period and taxed:
                        tax_paid = M.add_months(begins, 4) if stop < date(1976, 7, 1) else (
                            date(1976, 10, 15) if stop == date(1976, 9, 30)
                            else date(1977, 4, 30))
                    elif late:
                        tax_paid = date(1977, 4, 30)
                    work = max(begins, hired)
                    kind = M.certificate_days(first, None, work, stop)
                    gap = kind == "inside" and M.in_deemed_gap(
                        paid, began, None if running else ended, hired, taxed, tax_paid)
                    facts = dict(M.BASE, employer="nonprofit_501c3", coverage_agreement="yes",
                                 certificate_days=kind, deemed_gap="all" if gap else "none")
                    # The classifier's meanings
                    waiver, reach, request = "deemed_certificate", "reached", "none"
                    if begins < now:
                        waiver = "none"
                    elif not newcomer and not taxed:
                        reach = "not_reached"
                    unpaid = tax_paid is None or date(1976, 10, 19) < tax_paid < date(
                        1977, 12, 20)
                    if waiver != "none" and reach == "reached" and paid < date(
                            1977, 7, 1) and unpaid:
                        after_end = not running and paid > ended
                        if after_end or (newcomer and not taxed and not others):
                            waiver = "deemed_certificate_inapplicable"
                        elif newcomer and not taxed:
                            waiver = "deemed_later_hires_partly_paid"
                    if asked:
                        if not gap:
                            continue
                        facts["coverage_request"] = "title_ii_and_tax"
                        request = "section_312c"
                    one(tally, "deemed (k)(4)", year, facts, begins, waiver, reach, request,
                        {"began": began, "ended": ended, "hired": hired, "taxed": taxed,
                         "others": others, "tax_paid": tax_paid, "paid": paid, "work": work},
                        open_too=others)


def days_refunded(tally, year):
    """(k)(5): the taxes were refunded before 9 September 1976."""
    for refunded in (date(1970, 1, 1), date(1972, 2, 10), date(1973, 7, 1), date(1974, 1, 1),
                     date(1975, 4, 1)):
        hires = (date(1960, 1, 4), date(1972, 8, 1), date(1975, 5, 1), date(1977, 2, 1),
                 date(1978, 4, 3), date(1978, 6, 30), date(1978, 7, 1), date(1980, 1, 2))
        for hired, taxed, asked in itertools.product(hires, (False, True), (False, True)):
            if taxed and hired > date(1976, 6, 30):
                continue
            first = M.deemed_first_day(date(1970, 1, 1), hired, taxed, refunded)
            start = max(M.quarter(refunded), date(1973, 7, 1))
            for begins in (date(year, m, 1) for m in (1, 4, 7, 10)):
                stop = quarter_end(begins)
                if stop < hired:
                    continue
                work = max(begins, hired)
                facts = dict(M.BASE, employer="nonprofit_501c3", coverage_agreement="yes",
                             certificate_days=M.certificate_days(first, None, work, stop))
                waiver, request = "deemed_certificate", "none"
                reach = "reached" if taxed or hired > date(1978, 6, 30) else "not_reached"
                if begins < start:
                    refund = taxed and begins >= M.quarter(refunded)
                    waiver = "deemed_prior_refunded_period" if refund else "none"
                if asked:
                    if waiver != "deemed_prior_refunded_period":
                        continue
                    facts["coverage_request"] = "title_ii_and_tax"
                    request = "section_3"
                one(tally, "deemed (k)(5)", year, facts, begins, waiver, reach, request,
                    {"refunded": refunded, "hired": hired, "taxed": taxed, "work": work})


# ---------------------------------------------------------------- the quarters of the work

def by_hand(year, employer, months, cents, whole):
    """(status, sure cents) for an exempt employer's worker, from the acts.

    Former 410(a)(10)(A): service in a calendar quarter is out if its pay is under $50. Pay
    of n quarters' work can fall short of $50 in at most n - 1 of them once it passes n times
    $49.99. From 1978 409(a)(14)(A): pay under $100 in the year is out.
    """
    if employer == "trust" and year <= 1977:
        return M.WAGES, 0
    if year >= 1978:
        if cents >= 10000:
            return M.WAGES, 0
        if employer == "cooperative":
            return M.OPEN, 0
        return (M.NOT if whole else M.OPEN), 0
    n = 4 if months is UNKNOWN else len({(m - 1) // 3 for m in months})
    if not whole:
        return M.OPEN, 0
    if cents < 5000:
        return M.NOT, 0
    if n == 1:
        return M.WAGES, 0
    return M.OPEN, max(0, cents - (n - 1) * 4999) if cents > n * 4999 else 0


def part_quarters(year, tally):
    kinds = {"exempt": {"employer_exempt_status": "other_501a"},
             "cooperative": {"employer_exempt_status": "section_521_cooperative"},
             "trust": {"employer_exempt_status": "section_401a_trust"},
             "charity": {"employer_exempt_status": "section_501c3",
                         "nonprofit_coverage_waiver": "actual_certificate"},
             "charity, deemed": {"employer_exempt_status": "section_501c3",
                                 "nonprofit_coverage_waiver": "deemed_certificate"}}
    spans = [UNKNOWN, *((m,) for m in range(1, 13)), (3, 4), (2, 3), (1, 3), (6, 7), (1, 12),
             (3, 6, 9), (1, 2, 3, 4), (4, 5, 6, 7, 8, 9), (1, 4, 7, 10), tuple(range(1, 13)),
             (9, 10, 11, 12)]
    amounts = [0, 1, 4998, 4999, 5000, 5001, 9998, 9999, 10000, 14997, 14998, 15000, 19996,
               19997, 20000, 24000, 60000, PAY]
    for (employer, facts), months, cents, whole in itertools.product(
            kinds.items(), spans, amounts, (True, False)):
        if employer.startswith("charity") and year >= 1984:
            facts = {"employer_exempt_status": "section_501c3"}
        for noncash in (False, True):
            want = by_hand(year, employer.split(",")[0], months, cents, whole)
            if want[0] == M.OPEN and not whole and year <= 1977:
                want = (M.OPEN, 0)
            got = C.classify(year, ("wage", whole, months, cents, dict(
                facts, **({"pay_form": "noncash"} if noncash else {}))))
            tally.add("compared")
            if got[:2] == want:
                tally.add("both " + want[0])
                continue
            tally.add("differ")
            tally.differ("QUARTERS %s, months %s, %s cents, whole %s" % (
                employer, "unknown" if months is UNKNOWN else months, cents, whole), year,
                dict(M.BASE), (*want, "by hand"), got)


# ------------------------------------------------------------------- visa classes by month

def class_by_hand(year, month, visa):
    """Is authorized work for the class's purpose out? None: open. "bad": no such class yet.

    410(a)(19) names (F) and (J) from 1962, (M) from 1989 (100-647 s. 1001(d)(2)(E)) and (Q)
    from October 1994. (M) begins on 1 June 1982 and (Q) on 1 October 1991.
    """
    when = date(year, month, 15)
    if visa in ("f1", "j1"):
        return True
    if visa == "m1":
        if when < date(1982, 6, 1):
            return "bad"
        return False if year <= 1986 else None if year <= 1988 else True
    if visa == "q1":
        if when < date(1991, 10, 1):
            return "bad"
        return when >= date(1994, 10, 1)
    return False


def part_visas(year, tally):
    spans = [*((m,) for m in range(1, 13)), (5, 6), (9, 10), (1, 12), UNKNOWN]
    for visa, months, purpose, alien, place in itertools.product(
            ("f1", "j1", "m1", "q1", "other_nonimmigrant", "not_nonimmigrant"), spans,
            (True, False, UNKNOWN), (True, False), ("united_states", "guam")):
        if visa == "not_nonimmigrant" and purpose is not False:
            continue
        answers = {class_by_hand(year, m, visa) if purpose is not False and alien else
                   (class_by_hand(year, m, visa) if class_by_hand(year, m, visa) == "bad"
                    else False) for m in (range(1, 13) if months is UNKNOWN else months)}
        if months is not UNKNOWN and "bad" in answers:
            want = "bad"
        else:
            answers.discard("bad")
            if purpose is UNKNOWN and answers - {False}:
                answers.add(False)
            want = (M.OPEN if None in answers or len(answers) > 1 else
                    "bad" if not answers else M.NOT if answers == {True} else M.WAGES)
        got = C.classify(year, ("wage", True, months, PAY, {
            "visa_status": visa, "visa_purpose_service": purpose, "place_of_work": place,
            "citizenship": "not_us_citizen",
            "nonresident_alien_status": "nonresident_alien" if alien
            else "not_nonresident_alien"}))
        seen = "bad" if got[2] and got[2][0].startswith("facts_contradict") else got[0]
        tally.add("compared")
        tally.add("%s / %s" % (want, seen))
        if want != seen:
            tally.add("differ")
            tally.differ("VISAS %s, purpose %s, alien %s" % (visa, purpose, alien), year,
                         dict(M.BASE), (want, 0, "months %s, %s" % (months, place)), got)


# --------------------------------------------------------------------- credit against tax

MARK_BLOCKS = ("household", "exempt employers", "sects", "nonprofit certificates", "crews",
               "Peace Corps", "islands")


def part_marks(year, tally, name):
    """The mark against the second method's answers for benefits and for the tax."""
    fixed, axes, _ = C.own_axes(year, name, False)
    names = [n for n, _ in axes]
    seen = set()
    for combo in itertools.product(*(v for _, v in axes)):
        facts = dict(M.BASE, **fixed)
        facts.update(zip(names, combo))
        credit, tax = C.second(year, facts), C.second(year, facts, True)
        if M.BAD in (credit[0], tax[0]):
            continue
        ours = C.classify(year, C.made(year, facts))
        if ours[2] and ours[2][0].startswith("facts_contradict"):
            tally.add("contradictory to the classifier")
            continue
        part = C.made(year, facts)
        mark = (C.key_of(year, part), credit[:2], tax[:2])
        if mark in seen:
            continue
        seen.add(mark)
        tally.add("compared")
        want = "not_established"
        exempt = facts["se_exemption"] == "yes" and facts["work"] not in (
            "minister", "religious_order")
        if exempt and credit[0] != M.NOT:
            want = "a sect member's"
        elif credit[0] != M.NOT and tax[0] == M.NOT:
            want = "credited_not_taxed"
        elif credit[0] == M.NOT and tax[0] in (M.WAGES, M.SELF):
            want = "taxed_not_credited"
        elif credit[0] != tax[0]:
            want = "differ otherwise"
        label = "MARK %s: second method %s, classifier %s" % (name, want, ours[3])
        tally.add(label)
        if want != ours[3]:
            tally.add("differ")
            tally.differ(label, year, facts, (credit[0] + ", tax " + tax[0], credit[1], tax[2]),
                         ours)


# ------------------------------------------------------- the classifier's own unknown facts

#: Values to try for a fact that is a number.
NUMBERS = {"age": (12, 16, 17, 18, 19, 20, 21, 40), "days_of_agricultural_work": (0, 19, 20, 200),
           "farm_employer_payroll_cents": (0, 100, 249999, 250000, 10**8)}
SPANS = (*((m,) for m in range(1, 13)), (3, 4), (5, 6), (6, 7), (9, 10), (11, 12),
         (1, 2, 3, 4), (4, 5, 6, 7, 8, 9), tuple(range(1, 13)))
#: The facts that the last changes touched are drawn more often.
TOUCHED = ("nonprofit_coverage_waiver", "nonprofit_employee_concurrence",
           "nonprofit_coverage_request", "employer_exempt_status", "visa_status",
           "visa_purpose_service", "place_of_work", "country_of_residence",
           "nonresident_alien_status", "federal_service_kind", "fishing_catch_share_arrangement",
           "payor_treated_as_fica", "sect_exemption_1402g", "electing_church_service",
           "work_setting", "tip_income", "mixed_work_in_job", "election_worker_agreement_term",
           "section_218_coverage", "family_relationship", "incorporation",
           "social_security_agreement_coverage", "agricultural_service", "JOB_MONTHS", "WHOLE")


def values_of(name):
    if name == "JOB_MONTHS":
        return SPANS
    if name == "WHOLE":
        return (True, False)
    if name in NUMBERS:
        return NUMBERS[name]
    return tuple(C.FACTS[name].domain())


def with_value(part, name, value):
    kind, whole, months, cents, changes = part
    if name == "JOB_MONTHS":
        return kind, whole, value, cents, changes
    if name == "WHOLE":
        return kind, value, months, cents, changes
    return kind, whole, months, cents, {**changes, name: value}


def part_own(year, tally, draws=2500, most=1200, seed=13000):
    """One to three of the classifier's own facts unknown, and every filling.

    A status must hold for every filling that isn't contradictory, a sure amount can't pass
    what a filling covers, and a mark on credit and tax must hold too. An unrecorded mix of
    work and, for the mark, an unrecorded sect exemption are read as none, as the module says.
    """
    pick = random.Random(seed + year)
    names = [n for n in C.PLAIN if n not in C.LEFT_UNKNOWN] + 2 * list(TOUCHED)
    for _ in range(draws):
        facts, _ = C.any_setting(year, pick)
        part = C.made(year, facts)
        # Move some recorded facts to values that the second method has no name for.
        for name in pick.sample(TOUCHED, pick.randint(0, 3)):
            part = with_value(part, name, pick.choice(values_of(name)))
        amounts = (4999, 5000, 9999, 10000, 14999, 15000, 60000, 99999, 100000, PAY)
        part = (*part[:3], pick.choice(amounts), part[4])
        first = C.classify(year, part)
        if first[2] and first[2][0].startswith("facts_contradict"):
            tally.add("contradictory")
            continue
        unknown = sorted(set(pick.choice(names) for _ in range(pick.randint(1, 3))))
        ways = 1
        for name in unknown:
            ways *= len(values_of(name))
        if ways > most:
            tally.add("too many fillings")
            continue
        blank = part
        for name in unknown:
            blank = with_value(blank, name, UNKNOWN)
        ours = C.classify(year, blank)
        tally.add("records")
        if ours[2] and ours[2][0].startswith("facts_contradict"):
            tally.add("contradictory with the fact unknown")
        settled = ours[0] != M.OPEN
        marked = ours[3] != "not_established"
        if settled:
            tally.add("settled")
        if marked:
            tally.add("marked")
        for combo in itertools.product(*(values_of(n) for n in unknown)):
            chosen = dict(zip(unknown, combo))
            if chosen.get("mixed_work_in_job", "one_kind") != "one_kind":
                continue
            full = blank
            for name, value in chosen.items():
                full = with_value(full, name, value)
            theirs = C.classify(year, full)
            if theirs[2] and theirs[2][0].startswith("facts_contradict"):
                continue
            tally.add("fillings")
            shown = dict(facts)
            story = {**{k: str(v) for k, v in blank[4].items()}, "months": str(blank[2]),
                     "whole": str(blank[1]), "cents": blank[3], "kind": blank[0],
                     "filling": {k: str(v) for k, v in chosen.items()}}
            problem = None
            if settled and theirs[0] != ours[0]:
                problem = "UNSOUND status"
            sure = {M.WAGES: blank[3], M.SELF: blank[3], M.NOT: 0}.get(theirs[0], theirs[1])
            if not settled and ours[1] > sure:
                problem = "UNSOUND sure amount"
            if marked and theirs[3] != ours[3] and theirs[0] != M.NOT and not chosen.get(
                    "sect_exemption_1402g"):
                problem = "UNSOUND mark"
            if problem:
                label = "%s with unknown %s" % (problem, ",".join(unknown))
                tally.add(problem)
                tally.differ(label, year, shown, theirs, ours)
                kept = tally.kinds["%s | %s | %s" % (label, theirs[0], ours[0])]
                kept.setdefault("story", story)


PARTS = {
    "days": {"actual": lambda y, t: days_actual(t, y), "deemed": lambda y, t: days_deemed(t, y),
             "refunded": lambda y, t: days_refunded(t, y)},
    "quarters": {"all": part_quarters},
    "visas": {"all": part_visas},
    "marks": {"%02d" % i: (lambda y, t, n=n: part_marks(y, t, n))
              for i, n in enumerate(MARK_BLOCKS)},
    "own": {"all": part_own},
}
