"""The fields the frame reader may read, and the columns it writes.

Every field ``read_frame`` reads is listed here, and no other. Each entry
gives the field's name in the file, the column it becomes in
:class:`~populace_dynamics.frame_start.reader.StartFrame`, the storage the
reader accepts for it, and the dtype the writer of invented frames uses.

For required fields that dtype is the one the start lane recorded for the
pinned release from HDF5 metadata alone, with no value read. The current
release has none of the optional fields, so their dtypes are this package's
choice.
"""

from __future__ import annotations

from dataclasses import dataclass
from types import MappingProxyType

# Storage classes. Each names the numpy dtype kinds the reader accepts.
ID = "id"
CODE = "code"
FLAG = "flag"
AMOUNT = "amount"
AGE = "age"
TEXT = "text"
TEXT_OR_ID = "text_or_id"

ACCEPTED_KINDS = MappingProxyType(
    {
        ID: frozenset("iu"),
        CODE: frozenset("iu"),
        FLAG: frozenset("biu"),
        AMOUNT: frozenset("fiu"),
        AGE: frozenset("fiu"),
        TEXT: frozenset("S"),
        TEXT_OR_ID: frozenset("Siu"),
    }
)


@dataclass(frozen=True)
class FieldSpec:
    """One field of an entity table and the column it becomes.

    ``column`` is ``None`` for a field the reader reads only to derive other
    columns (the CPS line numbers behind the spouse links).
    """

    field: str
    column: str | None
    storage: str
    dtype: str
    group: str


def _spec(field, column, storage, dtype, group):
    return FieldSpec(field, column, storage, dtype, group)


REQUIRED_PERSON_FIELDS: tuple[FieldSpec, ...] = (
    # Ids.
    _spec("person_id", "person_id", ID, "<i8", "ids"),
    _spec("person_household_id", "household_id", ID, "<i8", "ids"),
    _spec("person_marital_unit_id", "marital_unit_id", ID, "<i8", "ids"),
    _spec("source_person_id", "source_person_id", TEXT_OR_ID, "|S22", "ids"),
    # Provenance.
    _spec("source_year", "source_year", CODE, "<i8", "provenance"),
    _spec(
        "person_support_channel",
        "support_channel",
        TEXT,
        "|S14",
        "provenance",
    ),
    _spec(
        "person_support_clone_index",
        "support_clone_index",
        CODE,
        "<i8",
        "provenance",
    ),
    # Age and sex.
    _spec("age", "age", AGE, "<f8", "age_and_sex"),
    _spec("is_female", "is_female", FLAG, "|u1", "age_and_sex"),
    _spec("A_SEX", "cps_sex_code", CODE, "<i8", "age_and_sex"),
    # Marital status and spouse.
    _spec("A_MARITL", "cps_marital_code", CODE, "<i8", "marital"),
    _spec("A_SPOUSE", None, CODE, "<i8", "marital"),
    _spec("A_LINENO", None, CODE, "<i8", "marital"),
    _spec("is_separated", "is_separated", FLAG, "|u1", "marital"),
    _spec(
        "is_surviving_spouse",
        "is_surviving_spouse",
        FLAG,
        "|u1",
        "marital",
    ),
    # Earnings.
    _spec(
        "employment_income_before_lsr",
        "employment_income",
        AMOUNT,
        "<f8",
        "earnings",
    ),
    _spec(
        "self_employment_income_before_lsr",
        "self_employment_income",
        AMOUNT,
        "<f8",
        "earnings",
    ),
    _spec(
        "self_employment_income_last_year",
        "self_employment_income_last_year",
        AMOUNT,
        "<f8",
        "earnings",
    ),
    _spec(
        "previous_year_income_available",
        "previous_year_income_available",
        FLAG,
        "|u1",
        "earnings",
    ),
    _spec("WSAL_VAL", "cps_wage_report", AMOUNT, "<i8", "earnings"),
    _spec(
        "SEMP_VAL",
        "cps_self_employment_report",
        AMOUNT,
        "<i8",
        "earnings",
    ),
    # Work.
    _spec("weeks_worked", "weeks_worked", AMOUNT, "<f8", "work"),
    _spec(
        "hours_worked_last_week",
        "hours_worked_last_week",
        AMOUNT,
        "<f8",
        "work",
    ),
    _spec("WKSWORK", "cps_weeks_worked", CODE, "<i8", "work"),
    _spec("HRSWK", "cps_usual_weekly_hours", CODE, "<i8", "work"),
    _spec("is_self_employed", "is_self_employed", FLAG, "|u1", "work"),
    _spec("PEIO1COW", "cps_class_of_worker", CODE, "<i8", "work"),
    _spec(
        "detailed_occupation_recode",
        "detailed_occupation_recode",
        CODE,
        "<i2",
        "work",
    ),
    # Social Security.
    _spec(
        "social_security_retirement",
        "social_security_retirement",
        AMOUNT,
        "<f8",
        "social_security",
    ),
    _spec(
        "social_security_disability",
        "social_security_disability",
        AMOUNT,
        "<f8",
        "social_security",
    ),
    _spec(
        "social_security_survivors",
        "social_security_survivors",
        AMOUNT,
        "<f8",
        "social_security",
    ),
    _spec(
        "social_security_dependents",
        "social_security_dependents",
        AMOUNT,
        "<f8",
        "social_security",
    ),
    _spec(
        "SS_VAL",
        "cps_social_security_report",
        AMOUNT,
        "<i8",
        "social_security",
    ),
    _spec("RESNSS1", "cps_ss_reason_1", CODE, "<i8", "social_security"),
    _spec("RESNSS2", "cps_ss_reason_2", CODE, "<i8", "social_security"),
    # Disability.
    _spec("is_disabled", "is_disabled", FLAG, "|u1", "disability"),
    _spec("PEDISDRS", "PEDISDRS", CODE, "<i8", "disability"),
    _spec("PEDISEAR", "PEDISEAR", CODE, "<i8", "disability"),
    _spec("PEDISEYE", "PEDISEYE", CODE, "<i8", "disability"),
    _spec("PEDISOUT", "PEDISOUT", CODE, "<i8", "disability"),
    _spec("PEDISPHY", "PEDISPHY", CODE, "<i8", "disability"),
    _spec("PEDISREM", "PEDISREM", CODE, "<i8", "disability"),
    # Entry to the US.
    _spec("PEINUSYR", "cps_year_of_entry_code", CODE, "<i8", "entry"),
    _spec("PENATVTY", "cps_nativity_code", CODE, "<i8", "entry"),
    _spec("PRCITSHP", "cps_citizenship_code", CODE, "<i8", "entry"),
)

PRIOR_YEAR_WAGE = "cps_employment_income_last_year"
EDUCATIONAL_ATTAINMENT = "cps_educational_attainment"
EDUCATION_CODE = "A_HGA"

# The eight values of the attainment column, in order of attainment, with
# ``not_in_universe`` (people under 15) last.
EDUCATION_VALUES: tuple[str, ...] = (
    "less_than_9th_grade",
    "9th_to_12th_grade_no_diploma",
    "high_school_graduate_includes_equivalency",
    "some_college_no_degree",
    "associates_degree",
    "bachelors_degree",
    "graduate_or_professional_degree",
    "not_in_universe",
)

_EDUCATION_WIDTH = max(len(value) for value in EDUCATION_VALUES)

OPTIONAL_PERSON_FIELDS: tuple[FieldSpec, ...] = (
    _spec(PRIOR_YEAR_WAGE, PRIOR_YEAR_WAGE, AMOUNT, "<f8", "optional"),
    _spec(
        EDUCATIONAL_ATTAINMENT,
        EDUCATIONAL_ATTAINMENT,
        TEXT,
        f"|S{_EDUCATION_WIDTH}",
        "optional",
    ),
    _spec(EDUCATION_CODE, EDUCATION_CODE, CODE, "<i8", "optional"),
)

REQUIRED_HOUSEHOLD_FIELDS: tuple[FieldSpec, ...] = (
    _spec("household_id", "household_id", ID, "<i8", "household"),
    _spec("household_weight", "household_weight", AMOUNT, "<f8", "household"),
)

REQUIRED_PERSON_FIELD_NAMES = tuple(s.field for s in REQUIRED_PERSON_FIELDS)
OPTIONAL_PERSON_FIELD_NAMES = tuple(s.field for s in OPTIONAL_PERSON_FIELDS)
REQUIRED_HOUSEHOLD_FIELD_NAMES = tuple(
    s.field for s in REQUIRED_HOUSEHOLD_FIELDS
)

# Every field the reader may read, by entity. Nothing outside these sets is
# ever requested from the file.
READABLE_FIELDS = MappingProxyType(
    {
        "person": frozenset(
            REQUIRED_PERSON_FIELD_NAMES + OPTIONAL_PERSON_FIELD_NAMES
        ),
        "household": frozenset(REQUIRED_HOUSEHOLD_FIELD_NAMES),
    }
)

SUPPORT_CHANNELS: tuple[str, ...] = ("asec", "puf_tax_detail")

# CPS A_MARITL codes, as ``data/deployment_frame.py``'s MARITAL_MAP reads
# them: 1 to 3 married (spouse present, Armed Forces spouse present, spouse
# absent), 4 widowed, 5 divorced, 6 separated, 7 never married.
MARITAL_GROUPS = MappingProxyType(
    {
        1: "married",
        2: "married",
        3: "married",
        4: "widowed",
        5: "divorced_or_separated",
        6: "divorced_or_separated",
        7: "never_married",
    }
)

# Ages: single years to 79, then two top codes.
TOP_CODE_80_84 = 80
TOP_CODE_85_PLUS = 85
MAX_SINGLE_YEAR_AGE = 79
AGE_TOP_CODES: tuple[str, ...] = ("none", "80_84", "85_plus")

# The columns of ``StartFrame.persons``, in order, before optional columns.
PERSON_COLUMNS: tuple[str, ...] = (
    "person_id",
    "household_id",
    "marital_unit_id",
    "source_person_id",
    "source_year",
    "support_channel",
    "support_clone_index",
    "age",
    "age_top_code",
    "is_female",
    "cps_sex_code",
    "cps_marital_code",
    "marital_group",
    "is_separated",
    "is_surviving_spouse",
    "spouse_person_id",
    "marital_unit_partner_id",
    "employment_income",
    "self_employment_income",
    "self_employment_income_last_year",
    "previous_year_income_available",
    "cps_wage_report",
    "cps_self_employment_report",
    "weeks_worked",
    "hours_worked_last_week",
    "cps_weeks_worked",
    "cps_usual_weekly_hours",
    "annual_hours",
    "is_self_employed",
    "cps_class_of_worker",
    "detailed_occupation_recode",
    "social_security_retirement",
    "social_security_disability",
    "social_security_survivors",
    "social_security_dependents",
    "cps_social_security_report",
    "cps_ss_reason_1",
    "cps_ss_reason_2",
    "is_disabled",
    "PEDISDRS",
    "PEDISEAR",
    "PEDISEYE",
    "PEDISOUT",
    "PEDISPHY",
    "PEDISREM",
    "cps_year_of_entry_code",
    "cps_nativity_code",
    "cps_citizenship_code",
    "person_weight",
)

HOUSEHOLD_COLUMNS: tuple[str, ...] = ("household_id", "household_weight")

SPOUSE_LINK_COUNTS: tuple[str, ...] = (
    "line_number_spouse",
    "kept",
    "dropped_no_unique_match",
    "dropped_not_reciprocal",
    "kept_split_marital_units",
    "marital_partner_without_line_link",
    "kept_without_marital_partner",
)
