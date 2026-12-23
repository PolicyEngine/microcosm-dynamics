"""The pin of Microcosm's US frame, and the year the projections start.

Once ``read_frame`` has read and hashed a file, it compares the SHA-256 with
``FRAME_PIN["sha256"]``, so a test that patches this mapping changes what
the reader treats as the real frame.
"""

from __future__ import annotations

from types import MappingProxyType

START_YEAR = 2024

FRAME_PIN = MappingProxyType(
    {
        "hf_repo": "policyengine/populace-us",
        "hf_repo_type": "dataset",
        "tag": "populace-us-2024-spm-20260915",
        "file": "populace_us_2024.h5",
        "size_bytes": 826_917_837,
        "sha256": (
            "6496cc4393d4d3c6574f76eca231de5898c803b9067645591fd5c4d3e65aee84"
        ),
        "start_year": START_YEAR,
    }
)
