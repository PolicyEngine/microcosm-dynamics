"""One group of records, all its months, under one law."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from populace_dynamics.joined.run_calendar import JoinedRunError, plain_int
from populace_dynamics.joined.yearly_table import _refuse, check_rows

__all__ = ["GroupYear"]


@dataclass(frozen=True, eq=False)
class GroupYear:
    """What one group is due in a calendar year of benefit months.

    ``amounts``, ``record_months``, ``rules_used`` and ``records`` are tables
    of :data:`~.yearly_table.TABLES`. ``rules_used`` has whom a rule touched
    for the first time in this year. ``records`` are as they stand in
    December or in the last month priced.
    """

    law: str
    year: int
    amounts: pd.DataFrame
    record_months: pd.DataFrame
    rules_used: pd.DataFrame
    records: pd.DataFrame

    def __post_init__(self) -> None:
        if not isinstance(self.law, str) or not self.law:
            raise JoinedRunError("NO_NAME", "a law needs a name")
        object.__setattr__(self, "year", plain_int(self.year, "year"))
        months = {
            "amounts": "benefit_month",
            "record_months": "benefit_month",
            "rules_used": "first_month",
        }
        for name in (*months, "records"):
            table = getattr(self, name)
            check_rows(name, table)
            object.__setattr__(self, name, table.copy())
        faults = {}
        for name, month in months.items():
            table = getattr(self, name)
            faults[f"TWO_LAWS ({name})"] = table["law"] != self.law
            faults[f"WRONG_YEAR ({name})"] = table[month] // 12 != self.year
        due = self.amounts["due_dimes"]
        answered = due.notna()
        faults["AMOUNT_OR_REASON"] = answered == self.amounts["reason"].notna()
        faults["AMOUNT_BELOW_ZERO"] = due.fillna(0) < 0
        faults["PEOPLE_BELOW_ZERO"] = self.record_months["people"] < 0
        _refuse(faults)
