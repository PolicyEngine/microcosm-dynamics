"""Track B readings pass of October 23, 2026: markers, notes and new quotes.

Verification class: statutory conformance and documentation integrity on
captured sources only. No population, behavioral or forecast claim.

A comment ``# Source conflict <id>`` marks the code that applies a logged
reading, and a design note gives the reading's basis. These tests open
only the six modules and three notes named below and, through
``source_text``, the statute capture and its manifest. The insured-status
modules keep their own register, which
``test_track_b_insured_status_readings.py`` checks.
"""

import re
from pathlib import Path

import pytest

from tests.track_b_gross_benefit_support import source_text

ROOT = Path(__file__).resolve().parents[1]
MODULES = (
    "gross_benefits.py",
    "ret_ledger.py",
    "ret_grace.py",
    "arf.py",
    # These two hold no marker yet. One added there needs its id below.
    "recompute.py",
    "ret_params.py",
)
NOTES = {
    "G": "track_b_g_gross_benefits.md",
    "R2": "track_b_r2_ret_ledger.md",
    "R3": "track_b_r3_arf_recompute.md",
}

#: Every logged reading with a marker in ``MODULES``, by the note that
#: gives its basis.
READINGS = {
    "G": {
        "us:oasdi-family-maximum-saving-clause",
        "us:oasdi-saving-clause-operational-rate-rounding",
        "us:oasdi-saving-clause-procedure-gaps",
        "us:oasdi-dual-entitlement-zero-after-age-reduction",
        "us:oasdi-parent-entitlement-count-interval",
        "us:oasdi-dwb-1984-pre-1978-history",
        "us:oasdi-dual-entitlement-pre-1978-history",
        "us:oasdi-reduction-exact-fractions",
        "us:oasdi-disability-family-maximum-rounding",
        "us:oasdi-ret-temporary-partial-deduction",
        "us:oasdi-nh-charge-age-reduction-interaction",
        # Logged by microcosm-dynamics#563.
        "us:oasdi-finality-protected-rates-before-coverage",
        "us:oasdi-sole-full-deduction-zero-dual-composition",
    },
    "R2": {
        "us:oasdi-ret-negative-nese-proration",
        "us:oasdi-ret-grace-simultaneous-rib-dib",
        "us:oasdi-ret-own-work-age-exemptions",
        "us:oasdi-ret-deemed-entitlement-basis",
        "us:oasdi-ret-other-deductee-scope",
    },
    "R3": {
        "us:oasdi-survivor-fra-1911-births",
        "us:oasdi-arf-widow-child-in-care-credits",
        "us:oasdi-arf-spouse-reentitlement-credits",
    },
}
ID = r"us:oasdi-[a-z0-9]+(?:-[a-z0-9]+)*"
MARKER = re.compile(rf"# Source conflict ({ID})(?![\w-])")
#: What a marker holds once each, in any case, spacing or line wrapping:
#: the words "source conflict", and a reading's id. The modules may hold
#: neither outside a marker, so a misspelled marker fails even where a
#: second marker names the same reading.
WORDS = re.compile(r"sources?[\s#_-]*conflict", re.IGNORECASE)
ANY_ID = re.compile(r"us[\s:_-]{0,3}oasdi|oasdi-", re.IGNORECASE)
WHOLE_ID = re.compile(rf"(?<![\w-]){ID}(?![\w-])")
#: "Needs Max's judgment" at the start of a paragraph, or of a line that
#: starts with markup or a number. A wrapped line of prose can start with
#: the phrase without opening an item.
OPEN_ITEM = re.compile(
    r"(?:\A|\n[ \t]*\n|\n(?=[ \t]*[^\sA-Za-z]))"
    r"[\W\d_]*needs max\Ws judge?ment",
    re.IGNORECASE,
)


def _note(name):
    path = ROOT / "docs" / "design" / NOTES[name]
    return path.read_text(encoding="utf-8")


def test_the_markers_are_the_logged_readings():
    marked = set()
    for name in MODULES:
        path = ROOT / "src" / "populace_dynamics" / "track_b" / name
        text = path.read_text(encoding="utf-8")
        found = MARKER.findall(text)
        assert len(WORDS.findall(text)) == len(found), name
        assert len(ANY_ID.findall(text)) == len(found), name
        marked.update(found)
    assert marked == set().union(*READINGS.values())


@pytest.mark.parametrize("name", sorted(NOTES))
def test_each_note_names_its_readings_and_leaves_none_open(name):
    text = _note(name)
    assert READINGS[name] <= set(WHOLE_ID.findall(text))
    assert not OPEN_ITEM.search(text)


def test_an_open_item_is_a_block_that_starts_with_the_phrase():
    for opening in ("## ", "- ", "3. ", "| ", "> ", "**", ""):
        text = f"Some text.\n\n{opening}Needs Max's judgment: a rate.\n"
        assert OPEN_ITEM.search(text), opening
    assert OPEN_ITEM.search("Some text.\n- Needs Max\u2019s judgement\n")
    assert not OPEN_ITEM.search("The earlier\nNeeds Max's judgment items.\n")


STATUTE_QUOTES = (
    # 402(h)(1)(D): the parent's own-RIB test depends on the entitled set.
    "if the amount of the parent 's insurance benefit for such month is "
    "determinable under paragraph (2)(A) (or 75 percent of such primary "
    "insurance amount in any other case)",
    "For any month for which more than one parent is entitled to parent 's "
    "insurance benefits",
    # 402(k)(4): an elected RIB month is entitlement to RIB alone.
    "if such individual so elects, he shall instead be entitled to only the "
    "smaller of such benefits for such month.",
    # 402(s)(2)-(3): marriage and the 203(f)(1)(C) exemption need disability.
    "shall not apply in the case of any child unless such child, at the "
    "time of the marriage referred to therein, was under a disability",
    "subsection (f)(1)(C) of section 403 of this title",
    "unless in such month or the third month prior thereto such child was "
    "under a disability",
    # 402(d)(1)(D), (d)(5): marriage ends a child's benefit, with exceptions.
    "(D) the month in which such child dies, or marries,",
    "but subject to subsection (s), not be terminated by reason of such "
    "marriage.",
    # 402(e)(1): a widow(er) entitled before 60 ends at the termination month.
    "if she became entitled to such benefits before she attained age 60",
    "the termination month for any individual shall be the third month "
    "following the month in which her disability ceases;",
)


@pytest.mark.parametrize("quote", STATUTE_QUOTES)
def test_new_statutory_excerpts_are_quoted_verbatim(quote):
    assert quote in source_text("lii_usc_402_415")
