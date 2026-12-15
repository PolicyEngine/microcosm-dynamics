"""The reader for Microcosm's US frame: the tables the projections start from.

:func:`read_frame` turns the frame's HDF5 file into a :class:`StartFrame`:
one row per person, one per household, and a provenance record.
:func:`frame_structure` reports the file's tables from metadata alone.
:mod:`~populace_dynamics.frame_start.invented` writes invented frames in the
same layout, for tests. :data:`FRAME_PIN` names the release the
projections start from, in :data:`START_YEAR`.

Importing this package does not import h5py. Only the functions that open a
file do.

Invariants
----------
The tests in ``tests/frame_start/test_reader_properties.py`` check each of
these with Hypothesis, over invented frames.

1. **Round trip.** ``read_frame`` returns one row per person written, with
   unique ``person_id``, and each column equal to what the writer drew.
2. **Weights.** Every ``person_weight`` equals the weight of the person's
   household, and the person weights sum to the sum over households of
   weight times size.
3. **Spouse links are symmetric.** For every kept link, the spouse's spouse
   is the person, nobody links to themselves, and both share a household.
   Each requested line has one holder in that household for a kept pair.
   The three disagreement counts vanish exactly when the two partner
   columns agree, treating two missing partners as equal.
4. **Named fields only.** ``provenance["fields_read"]`` holds only the
   fields :mod:`~populace_dynamics.frame_start.columns` lists and records
   exactly the projections requested via ``table.fields([...])[:]``. No
   result column or provenance entry carries an unlisted field's values.
5. **The refusal.** For a file whose hash equals the pin's, ``read_frame``
   raises :class:`RealFrameRefused` with no token, a wrong token, or the
   token of an unregistered name, and reads with a registered name's token.
   The token must come from the calling process. Both tables must be
   self-contained in the hashed file. ``frame_structure`` inspects that
   file without a token.
6. **The prior-year wage gate.** :func:`observed_prior_year_wage` is finite
   on exactly the rows where the channel is ``asec`` and
   ``previous_year_income_available`` is true. Other rows are missing.
7. **Determinism.** Repeating a read of an unchanged file with the same
   arguments gives exactly equal tables and provenance.
8. **Errors carry no cell value.** An exception raised for a value of the
   wrong dtype or an unknown code names the column without quoting the
   value. A row count can share digits with a value. Library failures leave
   neither cell text nor the original exception in the error chain.
9. **Age codes.** ``age_top_code`` is ``80_84`` exactly where age is 80, and
   ``85_plus`` exactly where it is 85.
10. **Kish.** For positive integer weights, :func:`kish_effective_n` equals
    the value from the replicated sample, in which each person appears
    weight times: the squared row count over the sum, across persons, of
    each person's squared row count. Scaling all finite weights by the
    same power of two without overflow or loss of precision preserves the
    effective size.
"""

from __future__ import annotations

from .columns import (
    OPTIONAL_PERSON_FIELD_NAMES,
    REQUIRED_HOUSEHOLD_FIELD_NAMES,
    REQUIRED_PERSON_FIELD_NAMES,
)
from .pin import FRAME_PIN, START_YEAR
from .reader import (
    REGISTERED_ENTRY_POINTS,
    FrameError,
    FrameLinkError,
    FrameReadError,
    FrameStructure,
    FrameValueError,
    MissingFrameColumn,
    RealFrameRefused,
    StartFrame,
    TableStructure,
    UnregisteredEntryPoint,
    entry_point_token,
    frame_sha256,
    frame_structure,
    kish_effective_n,
    observed_prior_year_wage,
    read_frame,
)

__all__ = [
    "FRAME_PIN",
    "OPTIONAL_PERSON_FIELD_NAMES",
    "REGISTERED_ENTRY_POINTS",
    "REQUIRED_HOUSEHOLD_FIELD_NAMES",
    "REQUIRED_PERSON_FIELD_NAMES",
    "START_YEAR",
    "FrameError",
    "FrameLinkError",
    "FrameReadError",
    "FrameStructure",
    "FrameValueError",
    "MissingFrameColumn",
    "RealFrameRefused",
    "StartFrame",
    "TableStructure",
    "UnregisteredEntryPoint",
    "entry_point_token",
    "frame_sha256",
    "frame_structure",
    "kish_effective_n",
    "observed_prior_year_wage",
    "read_frame",
]
