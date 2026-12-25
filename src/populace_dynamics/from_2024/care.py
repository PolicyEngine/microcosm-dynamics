"""Who has a child in care, and whether the child is known as the partner's.

A widow(er)'s cut for age stops at three quarters of the full benefit in a
month with a child of the late partner in care who is entitled to a child's
benefit, 42 U.S.C. 402(q)(5)(D). That doesn't ask whether the widow(er) was
paid anything before, so ``care_child_person_id`` is kept apart from the
amounts. It names a child for each carer and for each adult with a linked
spouse, if a child under 16 is at home.

The survey names no parents. ``care_record`` says what the table shows:

* "partner": the carer is paid as a dependent, which takes a child of the
  partner in care, 402(b)(1). Or the child is paid as a dependent, the partner
  has a benefit of their own, and nobody else at home has one, apart from the
  carer. The child is then taken for the partner's.
* "unknown": anything else. No amount rests on such a child, and the run
  counts the widows and widowers concerned.

The words of 402(q)(5)(D) aren't in the repository and have not been read
here. The reading is that of the outside review, and the agency's manual
agrees with it (RS 00615.340, in ``tests/data/track_b``).
"""

from __future__ import annotations

import pandas as pd

__all__ = ["IN_CARE_UNTIL", "care_records", "children_at_home", "with_care"]

#: A child counts as in care until this age, or while disabled, 402(s)(1).
IN_CARE_UNTIL = 16
_ADULT_FROM = 18


def children_at_home(table: pd.DataFrame) -> pd.Series:
    """The child under 16 of each row's home, or a missing number.

    One who is paid comes before one who isn't, then the youngest, and of two
    of the same age the one with the lower number.
    """
    young = table[table["age"].lt(IN_CARE_UNTIL)]
    paid = young["monthly_survivors"] + young["monthly_dependents"] > 0
    first = (
        young.assign(unpaid=~paid)
        .sort_values(["unpaid", "age", "person_id"])
        .drop_duplicates("household_id")
        .set_index("household_id")["person_id"]
    )
    return table["household_id"].map(first.astype("Int64")).astype("Int64")


def care_records(table: pd.DataFrame, child: pd.Series) -> pd.Series:
    """Whether each row's ``child`` is known as the partner's.

    The partner is the linked spouse or, after a death in the run, the late
    one, whose last record is on the row.
    """
    people = table.set_index("person_id")
    own = people["monthly_retirement"] + people["monthly_disability"] > 0

    def is_paid(numbers: pd.Series) -> pd.Series:
        found = numbers.map(own).astype("boolean").fillna(False)
        return found.astype(bool)

    partner_paid = is_paid(table["spouse_person_id"])
    workers = own.groupby(people["household_id"]).sum()
    others = table["household_id"].map(workers).astype("int64")
    homes = people["household_id"]
    at_home = table["spouse_person_id"].map(homes).eq(table["household_id"])
    others -= is_paid(table["person_id"]).astype("int64")
    others -= (partner_paid & at_home.fillna(False)).astype("int64")
    if "partner_claim_state" in table:
        late = table["late_spouse_person_id"].notna()
        partner_paid |= late & table["partner_claim_state"].eq("paid").fillna(
            False
        )
    dependents = child.map(people["monthly_dependents"]).astype("float64")
    shown = dependents.gt(0) & partner_paid & others.eq(0)
    shown |= table["family_role"].eq("carer") & table["monthly_dependents"].gt(
        0
    )
    records = pd.Series("unknown", index=table.index, dtype=object)
    return records.mask(shown, "partner").where(child.notna(), None)


def with_care(table: pd.DataFrame) -> pd.DataFrame:
    """The table of 2024 with the child in each carer's and couple's care."""
    role, linked = table["family_role"], table["spouse_person_id"].notna()
    adult = table["age"].ge(_ADULT_FROM) & ~role.isin(["child", "adult_child"])
    child = children_at_home(table).where(
        role.eq("carer") | (linked & adult), pd.NA
    )
    return table.assign(
        care_child_person_id=child, care_record=care_records(table, child)
    )
