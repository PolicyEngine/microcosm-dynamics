"""The widow(er)'s monthly benefit from 42 U.S.C. 402(e), (f), (k)(3), (q) and 416(l), in exact fractions."""
from fractions import Fraction as F

CENT = F(1, 100)
RISES = {2024: F(2, 100), 2025: F(3, 100), 2026: F(5, 100)}


def span(born):
    """Months from 60 to the survivor's full retirement age: 65 until 1939, 66 for 1945-1956, 67 from 1962."""
    if born <= 1939:
        return 60
    if born <= 1944:
        return 60 + 2 * (born - 1939)
    if born <= 1956:
        return 72
    if born <= 1961:
        return 72 + 2 * (born - 1956)
    return 84


def widows(full, factor, born, age):
    """Before the own benefit comes off. 28.5 percent less at 60, in equal steps to nothing at the full age."""
    months, after_60 = span(born), 12 * (age - 60)
    cut = F(285, 1000) * max(0, months - after_60) / months
    if factor > 1:
        return full * factor * (1 - cut)  # 402(e)(2)(C): the late claimer's credits count
    amount = full * (1 - cut)
    if factor < 1:  # 402(e)(2)(D): not above what he'd be paid, or 82.5 percent of the full benefit
        amount = min(amount, max(full * factor, F(825, 1000) * full))
    return amount


def answer(*, late, state, full, factor, born, age, own, earlier):
    if late is None:
        return earlier, "no_link"
    if state != "paid":
        return earlier, "partner_not_paid"
    if full is None:
        return earlier, "no_full_benefit"
    if age < 60:
        return earlier, "waiting"
    top = widows(full, factor, born, age) - own
    if top < CENT:
        return earlier, "own_is_larger"
    if top - earlier < CENT:
        return earlier, "earlier_is_larger"
    return top, "started"
