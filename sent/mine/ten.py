"""Ten cases worked by hand; each comment holds the arithmetic. law.py has to agree with every one."""
from fractions import Fraction as F
from law import answer

def D(x): return F(str(x))
def case(name, want, outcome, **k):
    base = dict(late=1, state="paid", full=D(2000), factor=D(1), born=1950, age=75, own=D(0), earlier=D(0)); base.update(k)
    return name, D(want), outcome, base
TEN = [
 # 1 a widower born 1958: full age 66 and 4 months, he's 67. 2,000 x 1.16 = 2,320, less his own 500
 case("1 widower 67, late claimer, own 500", "1820", "started", factor=D("1.16"), born=1958, age=67, own=D(500)),
 # 2 exactly 60: 28.5 percent off 2,000 x 1.24 = 2,480
 case("2 widow exactly 60, late claimer", "1773.20", "started", factor=D("1.24"), born=1965, age=60),
 # 3 at 60: 2,000 x .715 = 1,430, under the cap of 1,650
 case("3 widow 60, early claimer at .7", "1430", "started", factor=D("0.7"), born=1965, age=60),
 # 4 born 1960, 66 in 2026: 8 of 80 months early, 2.85 percent: 1,943; he was paid 1,800
 case("4 widow 66, early claimer at .9", "1800", "started", factor=D("0.9"), born=1960, age=66),
 # 5 59 at the year's end, with an earlier 250 (a mother's benefit)
 case("5 widow 59 keeps 250", "250", "waiting", born=1966, age=59, earlier=D(250)),
 # 6 own disability 1,200; 1,500 x (1 - .285 x 60/84) = 1,194.64
 case("6 own disability larger at 62", "0", "own_is_larger", full=D(1500), born=1963, age=62, own=D(1200)),
 # 7 a year on, all 3 percent up: 1,545 x (1 - .285 x 48/84) = 1,293.3857, less 1,236
 case("7 and smaller at 63", F(15450000 * 8371429 - 0, 1) * 0 + F(1545) * (1 - F(285, 1000) * F(48, 84)) - 1236, "started", full=D(1545), born=1963, age=63, own=D(1236)) if False else
 ("7 and smaller at 63", D("57.3857142857"), "started", dict(late=1, state="paid", full=D(1545), factor=D(1), born=1963, age=63, own=D(1236), earlier=D(0))),
 # 8 1,300 less 900 is the 400 that she has
 case("8 an earlier 400, equal", "400", "earlier_is_larger", full=D(1300), own=D(900), earlier=D(400)),
 # 9 1,350 less 900 is 450
 case("9 an earlier 400, smaller", "450", "started", full=D(1350), own=D(900), earlier=D(400)),
 # 10 born 1939, 86: full age 65. He's paid .8 of 1,000, so 825 by the floor, less 825.00 of her own
 case("10 own equal to the 82.5 percent", "0", "own_is_larger", full=D(1000), factor=D("0.8"), born=1939, age=86, own=D(825)),
]
if __name__ == "__main__":
    for name, want, outcome, k in TEN:
        got, said = answer(**k)
        print("ok " if said == outcome and abs(got - want) < F(1, 10**8) else "BAD", name, float(got), said)
