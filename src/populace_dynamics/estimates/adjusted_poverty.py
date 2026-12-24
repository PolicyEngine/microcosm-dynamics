"""A stand-in with the names that other modules import. The real module is
closed to this job, and every function here refuses to run."""

from dataclasses import dataclass
from typing import Any


def _closed(*args: Any, **kwargs: Any) -> Any:
    raise NotImplementedError("closed to this job")


DATA_PROVENANCES = ("invented", "registered_real")
INVENTED = "invented"
INVENTED_LIFE_TABLE = "invented"


@dataclass(frozen=True)
class LifeTable:
    name: Any = None
    qx: Any = None
    source: Any = None


NCHS_2000_SHA256 = "closed"
OUTPUT_LABELS = (
    "PSID-realized outcomes (not a projection)",
    "Python income concept (not Axiom)",
    "mechanical incidence",
)


@dataclass(frozen=True)
class PendingDecision:
    field: Any = None
    default: Any = None
    alternatives: Any = None
    default_basis: Any = None
    awaiting: Any = None


@dataclass(frozen=True)
class PovertyThresholds:
    weighted_average: Any = None
    matrix: Any = None
    provenance: Any = None


REGISTERED_REAL = "registered_real"
SSI_PARAMETERS_SHA256 = "closed"


@dataclass(frozen=True)
class SsiParameters:
    fbr_individual_monthly: Any = None
    fbr_couple_monthly: Any = None
    general_income_exclusion_monthly: Any = None
    earned_income_exclusion_monthly: Any = None
    earned_income_share_excluded: Any = None
    resource_limit_individual: Any = None
    resource_limit_couple: Any = None
    provenance: Any = None


THRESHOLDS_SHA256 = "closed"
THRESHOLD_ROW_KEYS = "closed"
adjusted_incomes = _closed
load_nchs_2000_life_table = _closed
load_poverty_thresholds = _closed
load_ssa_period_2004_life_table = _closed
load_ssi_parameters = _closed
pending_decisions = _closed
