import time
from tests.joined.test_living_homes import *
r = random.Random(1); people = []
for h in range(15000):
    i = 10 * h
    people += [(i, F, 1980, h, i + 1, None, None), (i + 1, M, 1980, h, i, None, None)]
    people += [(i + k, F, 2010, h, None, i, i + 1) for k in (2, 3)]
town = Years(people); t = time.time()
town.go(*(("divorce", 10 * h, 10 * h + 1) for h in range(0, 9000, 3)))
print("60,000 people, a year:", round(time.time() - t, 1), "s")
t = time.time(); census_families(town.frame()); print("families", round(time.time() - t, 1), "s")
