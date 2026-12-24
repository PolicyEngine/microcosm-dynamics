"""Print what cases 1 to 3 give with the module as it stands."""
import importlib.util
import tempfile
from fractions import Fraction
from pathlib import Path

spec = importlib.util.spec_from_file_location(
    "cases", "tests/test_award_share_score.py"
)
cases = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cases)


def simple(number):
    if number is None:
        return None
    return str(Fraction(number).limit_denominator(10**6))


with tempfile.TemporaryDirectory() as folder:
    folder = Path(folder)
    result = cases._case(folder)
    men = result.rows[0]
    print("  case 1: misplaced", simple(men.misplaced), "mean age gap",
          simple(men.mean_age_gap))
    print("  case 2: mean misplaced", simple(result.mean_misplaced))
    trend = cases.score.trend_forecast(
        cases._trend_table(folder / "trend.json"),
        fit_years=(2020, 2021, 2022),
        years=(2023, 2025, 2027, 2028),
    )
    print("  case 3: share at 62", {
        year: simple(row["age62"])
        for (sex, year), row in trend.shares.items() if sex == "male"
    }, "refused", sorted(year for sex, year in trend.refused if sex == "male"))
