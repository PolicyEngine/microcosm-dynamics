"""Ten small cases with the cells typed by hand. Increases 2, 3 and 5 percent.

A person: birth year, sex, status, and what isn't zero. Expected: the four
amounts by year (None: no row), and the lines of the change log.
"""

U = 1.02
UU = 1.02 * 1.03
UUU = 1.02 * 1.03 * 1.05

# name: (people, deaths {year: names}, recoveries, unlinked deaths, expected)
CASES = {
    "a couple who die in one year": (
        {"a": dict(b=1950, s="male", ret=1000, mate="b"),
         "b": dict(b=1952, s="female", ret=800, mate="a")},
        {2026: "ab"}, {}, {},
        {"a": {2025: (1020, 0, 0, 0), 2026: None, 2027: None},
         "b": {2025: (816, 0, 0, 0), 2026: None, 2027: None}}, []),
    "a wife with her own and a wife's amount": (
        {"a": dict(b=1948, s="male", ret=2000, mate="b"),
         "b": dict(b=1950, s="female", ret=500, dep=500, mate="a")},
        {2025: "a"}, {}, {},
        {"b": {2025: (510, 0, 1530, 0), 2026: (525.30, 0, 1575.90, 0),
               2027: (551.565, 0, 1654.695, 0)}},
        [("b", 2025, "survivors", "widowed", 0, 1530),
         ("b", 2025, "dependents", "worker_died", 510, 0)]),
    "he converts in 2025 and dies in 2026": (
        {"a": dict(b=1958, s="male", dis=1000, mate="b"),
         "b": dict(b=1961, s="female", dep=300, mate="a")},
        {2026: "a"}, {}, {},
        {"a": {2025: (1020, 0, 0, 0), 2026: None},
         "b": {2025: (0, 0, 0, 306),
               # 22 of 82 months early: 1,050.60 less 7.6463 percent
               2026: (0, 0, 970.2675365853659, 0),
               2027: (0, 0, 1018.7809134146341, 0)}},
        [("a", 2025, "retirement", "converted", 0, 1020),
         ("a", 2025, "disability", "converted", 1020, 0),
         ("b", 2026, "survivors", "widowed", 0, 970.2675365853659),
         ("b", 2026, "dependents", "worker_died", 315.18, 0)]),
    "a child turns 18 in 2026": (
        {"a": dict(b=2008, s="male", surv=500, role="child",
                   status="never_married")},
        {}, {}, {},
        {"a": {2025: (0, 0, 510, 0), 2026: (0, 0, 0, 0),
               2027: (0, 0, 0, 0)}},
        [("a", 2026, "survivors", "reached_18", 525.30, 0)]),
    "a separated wife two years younger dies in 2027": (
        # asked for (2027, 69, "female")
        {"a": dict(b=1955, s="male", ret=1000, why="separated")},
        {}, {}, {(2027, 69, "female"): 1.0},
        {"a": {2025: (1020, 0, 0, 0), 2026: (1050.60, 0, 0, 0),
               2027: (1103.13, 0, 0, 0)}}, []),
    "somebody born in 2024": (
        {"a": dict(b=2024, s="female", status="never_married")},
        {}, {}, {},
        {"a": {2025: (0, 0, 0, 0), 2026: (0, 0, 0, 0),
               2027: (0, 0, 0, 0)}}, []),
    "he dies and she recovers in one year": (
        {"a": dict(b=1962, s="male", ret=900, factor=0.7, mate="b"),
         "b": dict(b=1980, s="female", dis=800, mate="a")},
        {2025: "a"}, {2025: "b"}, {},
        {"b": {2025: (0, 0, 0, 0), 2026: (0, 0, 0, 0),
               2027: (0, 0, 0, 0)}},
        [("b", 2025, "disability", "recovered", 816, 0)]),
    "a widow of the run dies a year later": (
        {"a": dict(b=1938, s="male", ret=1500, mate="b"),
         "b": dict(b=1940, s="female", mate="a")},
        {2025: "a", 2026: "b"}, {}, {},
        {"b": {2025: (0, 0, 1530, 0), 2026: None, 2027: None}},
        [("b", 2025, "survivors", "widowed", 0, 1530)]),
    "both parents die, one after the other": (
        {"a": dict(b=1970, s="male", dis=1200, mate="b"),
         "b": dict(b=1972, s="female", mate="a"),
         "c": dict(b=2012, s="male", dep=300, role="child",
                   status="never_married")},
        {2025: "a", 2026: "b"}, {}, {},
        {"b": {2025: (0, 0, 0, 0), 2026: None},
         "c": {2025: (0, 0, 0, 306), 2026: (0, 0, 0, 315.18),
               2027: (0, 0, 0, 330.939)}}, []),
    # Somebody of 119 in 2024 whom no draw takes is 120 in 2025, the last
    # age that the table allows. In 2026 the run has to stop.
    "somebody of 119": (
        {"a": dict(b=1905, s="female", ret=100, status="widowed")}, {}, {}, {}, "stops", []),
}
