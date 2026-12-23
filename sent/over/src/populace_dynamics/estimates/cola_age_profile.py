from types import SimpleNamespace as N
INVENTED, REGISTERED_REAL, INVENTED_DATA_LABEL = "invented", "registered_real", "INVENTED DATA"
DEFAULT_FLOOR_SEEDS, FLOOR_FRACTION, MIN_FLOOR_SEEDS = (0, 1), 0.5, 2
RATIO_OF_SCENARIO_MEANS, MEAN_OF_INDIVIDUAL_RATIOS = "ratio_of_scenario_means", "mean_of_individual_ratios"
STATISTIC_DEFINITIONS = {RATIO_OF_SCENARIO_MEANS: "x", MEAN_OF_INDIVIDUAL_RATIOS: "x"}
DEFAULT_AGE_GROUPS = tuple(N(label=l, lower=a, upper=b) for l, a, b in (
    ("50-61", 50, 61), ("62-64", 62, 64), ("65-69", 65, 69), ("70-79", 70, 79), ("80+", 80, None)))
