"""Track B readings pass of October 23, 2026: markers, notes and new quotes.

Verification class: statutory conformance and documentation integrity on
captured sources only. No population, behavioral or forecast claim.

A comment ``# Source conflict <id>`` marks the code that applies a logged
reading, and a design note gives the reading's basis. A note may use the
words "Needs Max's judgment" only in the passages listed below, so any
other use of them, in prose too, fails until someone lists it. A judgment
item worded without them isn't checked.

These tests open only the six modules and three notes named below and,
through ``source_text``, the statute capture and its manifest. The
insured-status modules keep their own register, which
``test_track_b_insured_status_readings.py`` checks.
"""

import re
from pathlib import Path

import pytest

from tests.track_b_gross_benefit_support import source_text

ROOT = Path(__file__).resolve().parents[1]
MODULES = ("gross_benefits.py", "ret_ledger.py", "ret_grace.py", "arf.py")
#: Payment modules that hold no marker. Logging a reading in one of them
#: means moving it to ``MODULES``.
UNMARKED = ("recompute.py", "ret_params.py")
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
#: A marker's id ends at a colon, whitespace or the end of the file.
MARKER = re.compile(rf"# Source conflict ({ID})(?=:|\s|$)")
#: What no module may hold outside a marker, in any case: "source" or
#: "sources", then "conflict", with nothing but
#: whitespace, "#", "-" or "_" between; "us", then "oasdi", with at most
#: three colons, whitespace characters, hyphens or underscores between;
#: and "oasdi", then two words of ASCII letters and digits, each after a
#: hyphen, an id without its "us:". An ASCII letter just before "source",
#: or an ASCII letter or digit just before "us" or "oasdi", stops a match.
#: So a misspelled marker fails while some part of it still matches, even
#: where a second marker names the same reading, and so do the words
#: "source conflict" wrapped across comment lines. An id wrapped across
#: comment lines passes only if neither piece matches: "# oasdi-ret-" then
#: "# negative-nese-proration" passes, but a first piece "# us:oasdi-ret-"
#: or "# oasdi-ret-negative-" fails.
STRAY = re.compile(
    r"(?<!(?-i:[A-Za-z]))sources?[\s#_-]*conflict"
    r"|(?<!(?-i:[A-Za-z0-9]))us[\s:_-]{0,3}oasdi"
    r"|(?<!(?-i:[A-Za-z0-9]))oasdi(?:-(?-i:[A-Za-z0-9])+){2}",
    re.IGNORECASE,
)
WHOLE_ID = re.compile(rf"(?<![A-Za-z0-9_-]){ID}(?![A-Za-z0-9_-])")
#: "Needs Max's judgment", in any case, with "judgement" or the plural too,
#: with nothing but whitespace, "*" or "_" between its words. No character
#: that ``str.isalnum`` accepts may come just before or after it: a letter,
#: or a number such as 2 or ½. So "judgmental" doesn't count.
PHRASE = re.compile(
    r"(?<![^\W_])needs[\s*_]+max['\u2019]s[\s*_]+judge?ments?(?![^\W_])",
    re.IGNORECASE,
)
#: The passages of each note that may mention the ``PHRASE``, each with its
#: whitespace runs as single spaces. Each uses the phrase in prose and
#: opens no item.
MENTIONS = {
    "G": (
        "the prior Needs Max's judgment items remain.",
        "The existing Needs Max's judgment items and rulings d1418 and d1338 "
        "remain unchanged.",
        "The earlier Needs Max's judgment items and rulings d1418 and d1338 "
        "remain unchanged.",
        'already listed under "Needs Max\'s judgment" and changes no amount.',
        "Earlier Needs Max's judgment items and rulings d1418 and d1338 "
        "remain unchanged.",
        "No new statutory interpretation needs Max's judgment.",
        'It allows the words "Needs Max\'s judgment" only in the passages it '
        "lists,",
    ),
    "R2": (),
    "R3": (),
}


def _note(name):
    path = ROOT / "docs" / "design" / NOTES[name]
    return path.read_text(encoding="utf-8")


def _blocks(text):
    """The text between blank lines, each whitespace run a single space."""
    return [" ".join(block.split()) for block in re.split(r"\n\s*\n", text)]


def _unlisted(text, listed):
    """The mentions of the ``PHRASE`` in ``text`` outside ``listed``.

    A mention counts as listed only if it lies wholly inside a listed
    passage within one block. A blank line inside a listed passage breaks
    it, and a whole phrase left in either block still needs its own
    listing. The check finds mentions in the block as written, so the first
    letter of a listed passage still continues the word just before it, and
    a mention run into that word doesn't count.
    """
    found = []
    for block in _blocks(text):
        spans = [
            (start.start(), start.start() + len(passage))
            for passage in listed
            for start in re.finditer(f"(?={re.escape(passage)})", block)
        ]
        found += [
            mention.group()
            for mention in PHRASE.finditer(block)
            if not any(
                begin <= mention.start() and mention.end() <= end
                for begin, end in spans
            )
        ]
    return found


def test_the_markers_are_the_logged_readings():
    marked = set()
    for name in MODULES + UNMARKED:
        path = ROOT / "src" / "populace_dynamics" / "track_b" / name
        text = path.read_text(encoding="utf-8")
        assert not STRAY.search(MARKER.sub("", text)), name
        found = set(MARKER.findall(text))
        assert not (found and name in UNMARKED), name
        marked |= found
    assert marked == set().union(*READINGS.values())


@pytest.mark.parametrize("name", sorted(NOTES))
def test_each_note_names_its_readings_and_lists_its_judgment_mentions(name):
    """A listing allows its passage but doesn't require it.

    So the note also passes with its first mention of the ``PHRASE``, or
    every one, reworded within the blocks the check reads. A passage may
    hold two mentions, so the first of these checks also allows each
    passage with its own first mention reworded.
    """
    text = _note(name)
    blocks = _blocks(text)
    mentions = sum(len(PHRASE.findall(block)) for block in blocks)
    first = list(blocks)
    for index, block in enumerate(blocks):
        if PHRASE.search(block):
            first[index] = PHRASE.sub("requires a decision", block, count=1)
            break
    every = [PHRASE.sub("requires a decision", block) for block in blocks]
    listed = MENTIONS[name]
    reworded = tuple(
        PHRASE.sub("requires a decision", passage, count=1)
        for passage in listed
    )
    for changed, left, allowed in (
        (text, mentions, listed),
        ("\n\n".join(first), max(mentions - 1, 0), listed + reworded),
        ("\n\n".join(every), 0, listed),
    ):
        found = sum(len(PHRASE.findall(b)) for b in _blocks(changed))
        assert found == left
        assert READINGS[name] <= set(WHOLE_ID.findall(changed))
        assert not _unlisted(changed, allowed)


def test_only_a_listed_passage_may_mention_the_phrase():
    phrase = "Needs Max's judgment"
    listed = ("The earlier Needs Max's judgment items stay.",)
    for markup in ("", "## ", "- ", "3. ", "| ", "> ", "**"):
        for above in ("", "Some text.\n\n", "Some text.\n"):
            text = f"{above}{markup}{phrase}: a rate."
            assert _unlisted(text, listed), text
    for text in (
        f"## Rate\n{phrase}: a rate.",
        f"Rate | Decision\n{phrase} | open",
        "- Needs Max's\n  judgment: a rate.",
        "Needs Max\u2019s judgement: a rate.",
        "## Needs _Max's_ judgment: a rate.",
        f"The rate is > 0.\n{phrase}: open.",
        f"The earlier\n{phrase} items go.",
        f"The earlier\n\n{phrase} items stay.",
        "That issue needs Max's judgment.",
        "The rate nEeDs MAX\u2019S JUDGEMENT.",
        "The team needs Max\u2019s judgments on both cases.",
        "## Needs Max's judgements: two rates.",
        "_Needs Max's judgment_: a rate.",
        "__Needs Max's judgments__: two rates.",
    ):
        assert _unlisted(text, listed), text
    for text in (
        f"The earlier\n  {phrase} items stay.",
        f"- The earlier {phrase}\n  items stay.",
        "## Needs\n\nMax's judgment settled the rate.",
        "| Needs | Max's judgment |\n| --- | --- |\n| Age cutoff | Settled |",
        "This estimate needs Max's judgmental adjustment.",
        "## Needs Max's judgmentally chosen rate",
        "The rate overneeds Max's judgment.",
        "The rate 2needs Max's judgment.",
        "## Needs Max's judgment2: a rate.",
        "## Needs Max's judgments2: two rates.",
        "## Needs Max's judgment\u00bd: a rate.",
    ):
        assert not _unlisted(text, listed), text
    # A mention run into the first word of a listed passage isn't one. With
    # a space or a quotation mark between them, it is.
    quoted = '"Needs Max\'s judgment" was the old heading.'
    for form in ("judgment", "judgments"):
        before = f"This needs Max's {form}"
        assert not _unlisted(before + listed[0], listed), form
        assert _unlisted(f"{before} {listed[0]}", listed), form
        assert _unlisted(before + quoted, (quoted,)), form
    # A mention that runs past either edge of a listed passage isn't wholly
    # inside it.
    for passage in ("The rate needs", "Max's judgment."):
        assert _unlisted("The rate needs Max's judgment.", (passage,)), passage
    # A listing covers every occurrence of its passage, overlapping ones too,
    # and every mention in it.
    twice = ("A needs Max's judgment. B needs Max's judgment.",)
    assert not _unlisted(twice[0], twice)
    assert not _unlisted(f"{twice[0]} {twice[0]}", twice)
    overlapping = ("A needs Max's judgment A",)
    text = "A needs Max's judgment A needs Max's judgment A"
    assert not _unlisted(text, overlapping)
    assert len(_unlisted(f"{text} needs Max's judgment", overlapping)) == 1


def test_a_comment_can_use_a_marker_word_without_a_marker():
    for text in (
        "# No resource conflicts.",
        "# OASDI-covered earnings.",
        "# Insured status: OASDI",
    ):
        assert not STRAY.search(text), text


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
    # 402(s)(2)-(3): a child's marriage exception and own-work exemption
    # depend on disability.
    "shall not apply in the case of any child unless such child, at the "
    "time of the marriage referred to therein, was under a disability",
    "subsection (f)(1)(C) of section 403 of this title",
    "unless in such month or the third month prior thereto such child was "
    "under a disability",
    # 402(d)(1)(D), (d)(5): marriage ends a child's benefit, with exceptions.
    "(D) the month in which such child dies, or marries,",
    "but subject to subsection (s), not be terminated by reason of such "
    "marriage.",
    # 402(e)(1): the termination month of a widow(er) entitled before 60.
    "if she became entitled to such benefits before she attained age 60",
    "the termination month for any individual shall be the third month "
    "following the month in which her disability ceases;",
)


@pytest.mark.parametrize("quote", STATUTE_QUOTES)
def test_new_statutory_excerpts_are_quoted_verbatim(quote):
    assert quote in source_text("lii_usc_402_415")
