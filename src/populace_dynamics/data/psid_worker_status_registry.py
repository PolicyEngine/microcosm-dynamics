"""Registered PSID family-file items for worker status, by wave.

PSID use follows the project's data-access record.

One entry per interview wave; 2023 is the only one.  Each item records
its variable name, exact setup label, inclusive one-indexed columns, the
page of the wave's family codebook that prints it, and each code's
documented meaning, quoted from that codebook.  The entry holds no
survey observation and no response count.

The 2023 items were found by label in ``FAM2023ER.sps`` and confirmed in
``FAM2023ER_codebook.pdf`` (``documentation/capture1/`` in the PSID
folder), each by its own entry.  No variable was inferred from its
position beside another.

* ``worker_status``: question BC22 (reference person) and DE22 (spouse)
  for job 1, which the codebook titles "CURRENT OR MOST RECENT MAIN
  JOB".  Only the main job is registered; jobs 2 to 4 are not.
* ``worked_since`` resolves status code 0. BC22 has three clauses
  (no work in the hours year, no work since the stated date, or an
  unknown answer). DE22 has a fourth clause for an absent spouse.
  Check absence first, then use BC3A or DE3A for a present person.
* ``interview`` and ``spouse_present``: as in
  :mod:`populace_dynamics.data.psid_work_hours_registry`; DE22's and
  DE3A's "no Spouse/Partner in FU" code is keyed on ``ER83493=5``.

Dates as the 2023 codebook prints them: BC22, DE22, BC3A and DE3A say
"since January 1, 2021"; the main-job indicators BC16-17 and DE16-17
(``ER82164``, ``ER82483``; not registered) say "since January 1, 2022";
the BC3A and DE3A labels say "SINCE JAN 1 OF PRIOR YEAR".  The meanings
below quote the codebook as written.

For a present person, pairs (status, worked since) (0, 1) and (0, 0)
give ``no_job_in_hours_year``. The first clause, "did not work for money
in 2022", names no item. Neither answer contradicts that clause.

* Reference person (ER82186 p. 63). ER82155 p. 51 gives 1 "Yes" and
  0 "working now or only temporarily laid off" or "doing any work for
  money now".
* Spouse (ER82505 pp. 182–183). ER82474 gives 1 "Yes" on p. 170 and
  0 "working now or only temporarily laid off" or "doing any work for
  money now" on p. 171.
* ER82164 p. 53 and ER82483 p. 173 distinguish "Current main job",
  "Most recent main job" and "Has not worked for money since January 1,
  2022".

The ruling rests on these six entries. The nine conditions were unread
when this note was written (ER82150, ER82151, ER82152, ER82154, ER82469,
ER82470, ER82471, ER82473 and ER83493).
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from populace_dynamics.data.psid_work_hours_registry import (
    REGISTRY as _HOURS_REGISTRY,
)

__all__ = ["REGISTRY"]

_WORKER_STATUS_CODES = {
    1: "Someone else only",
    2: "Both someone else and self",
    3: "Self-employed only",
    8: "DK",
    9: "NA; refused",
}
_WORKED_SINCE_CODES = {
    1: "Yes",
    5: "No",
    8: "DK",
    9: "NA; refused",
}

REGISTRY: dict[int, dict[str, Any]] = {
    2023: {
        "setup": deepcopy(_HOURS_REGISTRY[2023]["setup"]),
        "codebook": deepcopy(_HOURS_REGISTRY[2023]["codebook"]),
        "interview": deepcopy(_HOURS_REGISTRY[2023]["interview"]),
        "spouse_present": deepcopy(_HOURS_REGISTRY[2023]["spouse_present"]),
        "worker_status": {
            "reference_person": {
                "variable": "ER82186",
                "label": "BC22 WORK SELF/OTR?--JOB 1",
                "start": 363,
                "end": 363,
                "codebook_page": 63,
                "question": (
                    "([Are/Were] you/[Is/Was] Reference Person) "
                    "self-employed, ([are/were] you/[is/was] [he/she]) "
                    "employed by someone else, or what?--CURRENT OR MOST "
                    "RECENT MAIN JOB"
                ),
                "codes": {
                    **_WORKER_STATUS_CODES,
                    0: (
                        "Inap.: did not work for money in 2022; has not "
                        "worked for money since January 1, 2021 "
                        "(ER82155=5); DK, NA, or RF whether worked for "
                        "money since January 1, 2021 (ER82155=8 or 9)"
                    ),
                },
            },
            "spouse": {
                "variable": "ER82505",
                "label": "DE22 WORK SELF/OTR?--JOB 1",
                "start": 942,
                "end": 942,
                "codebook_page": 182,
                "question": (
                    "([Are/Were] you/[Is/Was] [Spouse/Partner]) "
                    "self-employed, ([are/were] you/[is/was] "
                    "[Spouse/Partner]) employed by someone else, or "
                    "what?--CURRENT OR MOST RECENT MAIN JOB"
                ),
                "codes": {
                    **_WORKER_STATUS_CODES,
                    0: (
                        "Inap.: did not work for money in 2022; has not "
                        "worked for money since January 1, 2021 "
                        "(ER82474=5); DK, NA, or RF if worked for money "
                        "since January 1, 2021 (ER82474=8 or 9); no "
                        "Spouse/Partner in FU (ER83493=5)"
                    ),
                },
            },
        },
        "worked_since": {
            "reference_person": {
                "variable": "ER82155",
                "label": "BC3A WTR WORKD SINCE JAN 1 OF PRIOR YEAR",
                "start": 310,
                "end": 310,
                "codebook_page": 51,
                "codes": {
                    **_WORKED_SINCE_CODES,
                    0: (
                        "Inap.: working now or only temporarily laid off "
                        "(ER82150=1 or 2 or ER82151=1 or 2 or ER82152=1 "
                        "or 2); doing any work for money now (ER82154=1)"
                    ),
                },
            },
            "spouse": {
                "variable": "ER82474",
                "label": "DE3A WTR WORKD SINCE JAN 1 OF PRIOR YEAR",
                "start": 889,
                "end": 889,
                "codebook_page": 170,
                "codes": {
                    **_WORKED_SINCE_CODES,
                    0: (
                        "Inap.: working now or only temporarily laid off "
                        "(ER82469=1 or 2 or ER82470=1 or 2 or ER82471=1 "
                        "or 2); doing any work for money now (ER82473=1); "
                        "no Spouse/Partner in FU (ER83493=5)"
                    ),
                },
            },
        },
    },
}
