"""Registered PSID family-file items for annual hours of work, by wave.

PSID use follows the project's data-access record.

One entry per interview wave; 2023 is the only one.  Each item records
its variable name, exact setup label, inclusive one-indexed columns, the
page of the wave's family codebook that prints it, its numeric domain and
each code's documented meaning, quoted from that codebook.  The entry
holds no survey observation and no response count.

The 2023 items were found by label in ``FAM2023ER.sps`` and confirmed in
``FAM2023ER_codebook.pdf`` (``documentation/capture1/`` in the PSID
folder), each by its own entry.  No variable was inferred from its
position beside another.

* ``interview``: the family interview number that keys every row.
* ``spouse_present``: the interviewer checkpoint G49.  The codebook keys
  the spouse's "no Spouse/Partner in FU" inapplicable code on this item
  (``ER83493=5``), in the entries for the spouse's total hours
  (``ER85457``), the spouse's age (``ER82020``) and the spouse employment
  checkpoint (``ER82467``).  Other items say the same thing in other
  sections (``ER82467`` DE1 CKPT, ``ER84720`` H24, ``ER85784`` couple
  status); they are not registered.
* ``hours``: the generated annual totals for 2022.  The codebook says of
  both "All missing data were assigned", documents no missing code and
  no top code, and gives each as weeks times weekly hours plus overtime
  hours.  Their parts are listed under ``notes`` for a later check.
"""

from __future__ import annotations

from typing import Any

__all__ = ["REGISTRY"]

_SPOUSE_PRESENT_2023: dict[str, Any] = {
    "variable": "ER83493",
    "label": "G49 WTR SPOUSE IN FU NOW",
    "start": 2733,
    "end": 2733,
    "codebook_page": 514,
    "codes": {
        1: "Spouse/Partner in FU now",
        5: "All others",
    },
    "present_codes": (1,),
    "absent_codes": (5,),
}

# The interview and both hours formats reserve no codes at the top.
_INTERVIEW_RANGE_2023 = (1, 10**5 - 1)
_HOURS_RANGE_2023 = (1, 10**4 - 1)

_INTERVIEW_2023: dict[str, Any] = {
    "variable": "ER82002",
    "label": "2023 FAMILY INTERVIEW (ID) NUMBER",
    "start": 2,
    "end": 6,
    "codebook_page": 2,
    "notes": (
        "FAM2023ER_codebook.pdf p. 2, NUM(5.0), "
        "upper bound from the format: width 5, less special "
        "codes at the top (none)."
    ),
    "valid_range": _INTERVIEW_RANGE_2023,
    "codes": {_INTERVIEW_RANGE_2023: "Interview number"},
}

REGISTRY: dict[int, dict[str, Any]] = {
    2023: {
        "setup": {
            "file": "FAM2023ER.sps",
            "sha256": (
                "915755685965a41743e96e42abbbfdddd7eab1df33234e462b0813b2"
                "5d4df169"
            ),
        },
        "codebook": {
            "file": "FAM2023ER_codebook.pdf",
            "sha256": (
                "85a4078ebb79146d023df3d9d4e2d2ef6017eced849656ca39f4b740"
                "cb5a5688"
            ),
        },
        "hours_year": 2022,
        "interview": _INTERVIEW_2023,
        "spouse_present": _SPOUSE_PRESENT_2023,
        "hours": {
            "reference_person": {
                "variable": "ER85436",
                "label": "REF PERSON TOTAL HOURS OF WORK-2022",
                "start": 6195,
                "end": 6198,
                "codebook_page": 1245,
                "notes": (
                    "FAM2023ER_codebook.pdf p. 1245, NUM(4.0), "
                    "upper bound from the format: width 4, less special "
                    "codes at the top (none)."
                ),
                "reported_range": _HOURS_RANGE_2023,
                "not_working_codes": (0,),
                "missing_codes": (),
                "codes": {
                    _HOURS_RANGE_2023: "Actual number of hours",
                    0: "Inap.: none; did not work for money in 2022",
                },
            },
            "spouse": {
                "variable": "ER85457",
                "label": "SPOUSE TOTAL HOURS OF WORK-2022",
                "start": 6248,
                "end": 6251,
                "codebook_page": 1251,
                "notes": (
                    "FAM2023ER_codebook.pdf p. 1251, NUM(4.0), "
                    "upper bound from the format: width 4, less special "
                    "codes at the top (none)."
                ),
                "reported_range": _HOURS_RANGE_2023,
                "not_working_codes": (0,),
                "missing_codes": (),
                "codes": {
                    _HOURS_RANGE_2023: "Actual number of hours",
                    0: (
                        "Inap.: none; did not work for money in 2022; no "
                        "Spouse/Partner in FU (ER83493=5)"
                    ),
                },
            },
        },
        "notes": {
            "missing": (
                "The codebook entries of ER85436 and ER85457 say 'All "
                "missing data were assigned' and document no missing "
                "code and no top code."
            ),
            "parts": {
                "reference_person": {
                    "identity": "ER85436 = ER85430 * ER85432 + ER85434",
                    "weeks": ("ER85430", "REFERENCE PERSON WORK WEEKS-2022"),
                    "weekly_hours": (
                        "ER85432",
                        "REFERENCE PERSON WEEKLY WORK HOURS-2022",
                    ),
                    "overtime_hours": (
                        "ER85434",
                        "RP OVERTIME WORK HOURS-2022",
                    ),
                    "accuracy": ("ER85431", "ER85433", "ER85435"),
                    "raw_items": (
                        "ER82156",
                        "ER82157",
                        "ER82158",
                        "ER82159",
                        "ER82160",
                        "ER82161",
                        "ER82162",
                        "ER82163",
                    ),
                },
                "spouse": {
                    "identity": "ER85457 = ER85451 * ER85453 + ER85455",
                    "weeks": ("ER85451", "SPOUSE WORK WEEKS-2022"),
                    "weekly_hours": (
                        "ER85453",
                        "SPOUSE WEEKLY WORK HOURS-2022",
                    ),
                    "overtime_hours": (
                        "ER85455",
                        "SP OVERTIME WORK HOURS-2022",
                    ),
                    "accuracy": ("ER85452", "ER85454", "ER85456"),
                    "raw_items": (
                        "ER82475",
                        "ER82476",
                        "ER82477",
                        "ER82478",
                        "ER82479",
                        "ER82480",
                        "ER82481",
                        "ER82482",
                    ),
                },
                "checked": (
                    "Identities as printed in the 2023 codebook entries "
                    "of ER85436 and ER85457; the parts' own entries were "
                    "not read and no part is registered."
                ),
            },
        },
    },
}
