"""Who has a child in care, and whether the child is known as the partner's.

A widow(er)'s cut for age stops at a mother's or father's part, three quarters
of the full benefit, in a month with a child of the late partner in care who
is entitled to a child's benefit, 42 U.S.C. 402(q)(5)(D). One such child is
enough. The law doesn't ask whether the widow(er) was paid anything before, so
``care_child_person_id`` is kept apart from the amounts. It names a child for
each carer and for each adult with a linked spouse, if a child under 16 is at
home.

The survey names no parents. ``care_record`` says what the table of 2024 shows
of the children at home:

* "partner": the carer is paid as a dependent, which takes a child of the
  partner in care, 402(b)(1). Or the child is paid as a dependent, the partner
  has a benefit of their own, and nobody else at home has one, apart from the
  carer. The child is then taken for the partner's.
* "unknown": anything else, such as an amount that the carer is paid for a
  child: it doesn't say on whose record. No amount rests on such a child, and
  the run counts the widows and widowers concerned.

If several children are at home, one who shows the partner's record is named.
:func:`the_next_child` says who follows a child who has left.

The words of 402(q) are in ``tests/data/track_b``, in
``arf_recompute_sources/lii_usc_402q_415f_excerpts.txt``. The agency's manual
has the same rule, with an example: ``gross_benefit_sources`` there holds
RS 00615.340. Its ``lii_usc_402_415_excerpts.txt`` has the words of 402(s), on
children of 16 and over. Those of 402(b)(1) and (g)(2) aren't there.
"""

from __future__ import annotations

import pandas as pd

__all__ = [
    "IN_CARE_UNTIL",
    "care_records",
    "children_at_home",
    "is_disabled",
    "paid_as_a_dependent",
    "the_next_child",
    "with_care",
]

#: A child counts as in care until this age, or while disabled, 402(s)(1).
IN_CARE_UNTIL = 16
_ADULT_FROM = 18


def is_disabled(table: pd.DataFrame) -> pd.Series:
    """Who reports a disability and hasn't recovered from it."""
    return table["reports_disability"] & table["di_recovery_year"].isna()


def paid_as_a_dependent(table: pd.DataFrame) -> pd.Series:
    """Each row's own amount as a dependent, by the right in ``family_role``.

    It's 0 where the file has the amount paid to an adult for a child.
    """
    amounts = table["monthly_dependents"]
    return amounts.mask(table["dependents_for_child"], 0.0)


def _paid_as_a_carer(table: pd.DataFrame) -> pd.Series:
    """Who has a dependent's amount for a child of a partner's in care."""
    if "family_role" not in table:
        return pd.Series(False, index=table.index)
    carer = table["family_role"].eq("carer")
    return carer & paid_as_a_dependent(table).gt(0)


def children_at_home(table: pd.DataFrame) -> pd.Series:
    """The child under 16 whom each row has in care, or a missing number.

    Of all the children under 16 at home, one who is paid as a dependent comes
    first, because only such a child can show the partner's record. Then comes
    one who is paid as a survivor, and then the others. For somebody who is
    paid as a carer on the partner's record it's the other way round: a child
    who is paid after somebody's death is the least likely to be the
    partner's. Of children alike in this the youngest comes first, and of two
    of the same age the one with the lower number.
    """
    young = table[table["age"].lt(IN_CARE_UNTIL)]
    young = young.assign(
        other=young["monthly_dependents"].eq(0),
        survivor=young["monthly_survivors"].gt(0),
    )

    def first(survivors_first: bool) -> pd.Series:
        ordered = young.sort_values(
            ["other", "survivor", "age", "person_id"],
            ascending=[True, not survivors_first, True, True],
        )
        named = ordered.drop_duplicates("household_id")
        named = named.set_index("household_id")["person_id"].astype("Int64")
        return table["household_id"].map(named).astype("Int64")

    return first(True).mask(_paid_as_a_carer(table), first(False))


def the_next_child(table: pd.DataFrame) -> pd.DataFrame:
    """Who follows a child who has left care, and what is known of the record.

    The next child is known as the partner's if the last one was and the next
    one is paid as a dependent, too: what showed the record in 2024 didn't
    tell the two apart. So it doesn't matter who else at home has died or
    stopped being paid since then, or in which order. A carer whose own amount
    goes on shows nothing about a child without one, because it's the run that
    lets it go on.
    """
    child = children_at_home(table)
    amounts = table.set_index("person_id")["monthly_dependents"]
    known = table["care_record"].eq("partner").fillna(False).astype(bool)
    known &= child.map(amounts).astype("float64").gt(0)
    records = pd.Series("unknown", index=table.index, dtype=object)
    records = records.mask(known, "partner").where(child.notna(), None)
    return pd.DataFrame(
        {"care_child_person_id": child, "care_record": records}
    )


def care_records(table: pd.DataFrame, child: pd.Series) -> pd.Series:
    """Whether the first table shows each row's ``child`` as the partner's.

    ``child`` is the one that :func:`children_at_home` names. The partner is
    the linked spouse or, for somebody who was widowed, the late one, whose
    last record is on the row.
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
    shown |= _paid_as_a_carer(table)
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
