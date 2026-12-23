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
these with Hypothesis, over invented frames. They leave out the file access,
file type and size errors in item 5.

1. **Round trip.** ``read_frame`` returns one row per person written, with
   unique ``person_id``, and each column equal to what the writer drew.
   Each code must fit in a signed 64-bit integer because the reader
   returns code columns in that format. The exact product of ``WKSWORK``
   and ``HRSWK``, returned as ``annual_hours``, must also fit.
2. **Weights.** Every ``person_weight`` equals the weight of the person's
   household, and the person weights sum to the sum over households of
   weight times size.
3. **Spouse links are symmetric.** For every kept link, the spouse's spouse
   is the person, nobody links to themselves, and both share a household.
   Each requested line has one holder in that household for a kept pair.
   The three disagreement counts vanish exactly when the two partner
   columns agree, treating two missing partners as equal.
4. **Named fields only.** The whole file enters memory. Every request for
   values from HDF5 names only fields listed in
   :mod:`~populace_dynamics.frame_start.columns`. ``provenance["fields_read"]``
   records those requests exactly. No result column or provenance entry
   carries an unlisted field's values.
5. **The refusal.** Each read hashes the same bytes it gives HDF5. Once
   ``read_frame`` has read and hashed a file, it raises
   :class:`RealFrameRefused` for bytes matching the pin unless the token
   matches a registered name, the process key and the current process ID.
   For any other bytes, it raises :class:`NotThePinnedFrame` if ``token``
   is anything but ``None``, valid or not. File access, file type and size
   errors come before the hash and raise :class:`FrameReadError`. So a read
   made with a token returns the pinned release or raises. Both tables must
   be self-contained in those bytes. ``frame_structure`` inspects metadata
   without a token.
6. **The prior-year wage gate.** :func:`observed_prior_year_wage` is finite
   on exactly the rows where the channel is ``asec`` and
   ``previous_year_income_available`` is true. Other rows are missing.
7. **Determinism.** Repeating a read of an unchanged file with the same
   arguments gives exactly equal tables and provenance.
8. **Errors carry no cell value.** This guarantee covers errors the package
   raises itself and ordinary errors from h5py, NumPy and pandas. A
   :class:`FrameError` raised by code outside the package passes through
   with its text. An exception raised for a value of the wrong dtype or an
   unknown code names the column without quoting the value. A row count
   can share digits with a value. Library failures leave
   neither cell text nor the original exception in the error chain.
   Reader errors discard internal tracebacks that could retain file bytes
   or table values.
9. **Age codes.** ``age_top_code`` is ``80_84`` exactly where age is 80, and
   ``85_plus`` exactly where it is 85.
10. **Kish.** For supported positive integer weights of at most 64 bits,
    :func:`kish_effective_n` agrees to floating-point precision with the
    squared size of the replicated sample divided by the sum of squared
    replication counts. Scaling supported finite weights by the same power
    of two without overflow or loss of precision preserves effective size.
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
    NotThePinnedFrame,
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
    "NotThePinnedFrame",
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
