"""A stand-in with the names that other modules import. The real module is
closed to this job, and every function here refuses to run."""

from dataclasses import dataclass
from typing import Any


def _closed(*args: Any, **kwargs: Any) -> Any:
    raise NotImplementedError("closed to this job")


FALLBACK_ROW = "closed"
HEADLINE_RULE = "closed"
PRIMARY_ROW = "closed"
REGISTERED_ROWS = {}
SPECIFICATION_PATH = "closed"


@dataclass(frozen=True)
class TrackURow:
    row_id: Any = None
    field_changed: Any = None
    description: Any = None
    age67: Any = None
    income: Any = None
    built: Any = None
    not_built_reason: Any = None
    awaiting: Any = None


check_rows_against_block = _closed
check_rulings_against_block = _closed
specification_block = _closed
