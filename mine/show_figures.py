"""Print the figures behind the statistical tests and the open choice."""

import math
import subprocess
import sys
from pathlib import Path

import pandas as pd

from populace_dynamics.open_population.acs_reader import ReplicateDesign
from populace_dynamics.open_population.conventions import (
    ConventionSource,
    ConventionStatus,
)
from populace_dynamics.open_population.gate_scoring import (
    Comparison,
    SurveyRule,
    pass_rates,
    plan_gate,
)

SOURCE = ConventionSource("invented record", ConventionStatus.INVENTED)


def true_model_passes(comparison, count):
    """Give the model and the reference the noise of the rule's survey."""
    names = [f"c{i:02d}" for i in range(count)]
    cells = pd.DataFrame({"cell": names}).assign(
        family="toy",
        source_class="survey",
        measure="log_ratio",
        eligible=True,
        reason=None,
    )
    plan = plan_gate(
        cells,
        survey_rules={"log_ratio": SurveyRule(comparison, 4, 9, 0.4, SOURCE)},
        survey_spread=pd.DataFrame({"cell": names}).assign(
            level=1000.0, variance=100.0
        ),
        allowances=pd.DataFrame(
            columns=["cell", "component", "amount", "basis"]
        ),
        design=ReplicateDesign(80, 0.05, SOURCE),
        degrees=math.inf,
        minimum_seeds=1,
        source=SOURCE,
    )
    noise = pd.DataFrame({"cell": names}).assign(
        reference_variance=1e-4, design_variance=1e-4, seed_variance=0.0
    )
    profile = pd.DataFrame({"cell": names}).assign(profile="true", distance=0)
    rates = pass_rates(
        plan, noise, profile, seed_repeats=1, trials=20_000, seed=1
    )
    return rates["share"].tolist()[0]


for comparison in Comparison:
    print(
        comparison.name,
        {n: true_model_passes(comparison, n) for n in (1, 2, 3, 20)},
    )

if len(sys.argv) > 1:
    test = Path("tests/open_population/test_gate_scoring.py")
    copy = test.with_name("test_zz_numbers.py")
    text = test.read_text()
    for line, shown in (
        ("    assert missed <= 20\n", "missed, missed_by_one"),
        ("    root = math.sqrt(4.1)\n", "rates.to_string()"),
        ("    drawn = statistic.mean()", "statistic.mean(), plan.table"),
    ):
        assert text.count(line) == 1, line
        text = text.replace(line, f"    print({shown})\n{line}")
    copy.write_text(text)
    pick = "as_rarely or normal_curve or random_halves"
    words = ["-q", "-s", "-p", "no:cacheprovider", str(copy), "-k", pick]
    subprocess.run([sys.executable, "-m", "pytest", *words])
    copy.unlink()
