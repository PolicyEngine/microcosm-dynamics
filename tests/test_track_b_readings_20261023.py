"""Track B readings pass of October 23, 2026: markers, notes and new quotes.

Verification class: statutory conformance and documentation integrity on
captured sources only. No population, behavioral or forecast claim.
Markers: the scan reads, as UTF-8, every file in the Track B package,
subpackages included, whose suffix in any case is in ``SOURCES``, except
the ``OWN_REGISTERS`` at the top of the package. With its markers
removed, a scanned file must hold nothing ``STRAYS`` matches. The
``MARKER`` ids are exactly ``READINGS`` plus ``OTHER_ROUNDS``, each in the
G, R2, R3 or grace module, and each is ``DOCUMENTED`` in a Track B design
note. Notes: G, R2 and R3 name their ``READINGS`` the same way, and none
has an opening, as ``_openings`` reads them, whose ``_letters`` start
with ``JUDGMENT``. Quotes: each new statutory excerpt appears in its
capture as ``source_text`` normalizes it, with each run of whitespace in
the capture read as one space. Reads: every test here runs with ``Path.open``
and ``Path``'s listings patched (``track_b_reads_only``) to fail on
anything but the Track B package, the notes named ``track_b_*.md`` and the
statute captures. The guard misses a direct ``open()``, an ``os`` listing,
a read at import and a read through a ``Path`` method saved before a test
starts.
"""

import fnmatch
import html
import os
import re
import unicodedata
from pathlib import Path

import pytest

from tests import track_b_gross_benefit_support as capture_helper
from tests.track_b_gross_benefit_support import source_text

ROOT = Path(__file__).parents[1]
MODULES = ROOT / "src" / "populace_dynamics" / "track_b"
NOTES = {
    "G": ROOT / "docs/design/track_b_g_gross_benefits.md",
    "R2": ROOT / "docs/design/track_b_r2_ret_ledger.md",
    "R3": ROOT / "docs/design/track_b_r3_arf_recompute.md",
}

#: Logged readings with a decision line in G, R2 or R3, by note.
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
#: Readings that other rounds log in the G, R2, R3 and grace modules
#: (microcosm-dynamics#563). A new marker there needs its id here or above.
OTHER_ROUNDS = {
    "us:oasdi-finality-protected-rates-before-coverage",
    "us:oasdi-sole-full-deduction-zero-dual-composition",
}
#: Exempt, by path inside the package: the insured-status modules that
#: #562 adds. They keep their own register of readings, with a test of its
#: own, and this scan does not read them.
OWN_REGISTERS = {"insured_status.py", "_insured_status_qc.py"}
#: Scanned suffixes, compared in lower case.
SOURCES = {".py", ".pyi", ".yaml", ".yml"}
#: "us:oasdi-" and then one or more words of the letters a to z and the
#: digits 0 to 9, joined by single hyphens.
ID = r"us:oasdi-[a-z0-9]+(?:-[a-z0-9]+)*"
#: The one marker form, with exactly this spelling, case and spacing. Its
#: id ends at a colon, whitespace or the end of the file.
MARKER = re.compile(rf"# Source conflict ({ID})(?=:|\s|$)")
#: What a scanned file may hold only inside a marker, in any case. The
#: words match case-insensitively under Python's Unicode rules, so "\u017f"
#: reads as "s" and "\u0131" as "i". A letter or digit beside them is one
#: of A to Z or 0 to 9.
STRAYS = (
    # "source" or "sources", with no letter just before it, then
    # "conflict", with nothing but whitespace, "#", "-" or "_" between.
    re.compile(r"(?<!(?-i:[A-Za-z]))sources?[\s#_-]*conflict", re.IGNORECASE),
    # "us", with no letter or digit just before it, then "oasdi", with at
    # most three colons, whitespace characters, hyphens or underscores
    # between.
    re.compile(r"(?<!(?-i:[A-Za-z0-9]))us[\s:_-]{0,3}oasdi", re.IGNORECASE),
    # "oasdi", with no letter or digit just before it, then at least two
    # words of letters and digits, each after a hyphen: an id without
    # its "us:".
    re.compile(
        r"(?<!(?-i:[A-Za-z0-9]))oasdi(?:-(?-i:[A-Za-z0-9])+){2}",
        re.IGNORECASE,
    ),
)
#: A whole id in a note: no letter A to Z, digit 0 to 9, underscore or
#: hyphen on either side.
DOCUMENTED = re.compile(rf"(?<![A-Za-z0-9_-]){ID}(?![A-Za-z0-9_-])")

#: Leading whitespace and then a letter A to Z.
LETTER = re.compile(r"(\s*)[A-Za-z]")
#: The rest of an HTML tag: once up to its first ">", and once up to its
#: first ">" outside quotes.
TAG_ENDS = (r"[^>]*", r"""(?:[^>"']|"[^"]*"|'[^']*')*""")
#: The text after each h1 to h6 opening tag, up to its closing tag or the
#: end of the note, read once with each of the ``TAG_ENDS``. The tag name
#: ends at whitespace, "/" or ">". The lookahead lets an unclosed tag's
#: text overlap the next heading's.
HTML_HEADINGS = tuple(
    re.compile(
        rf"<h([1-6])(?=[\s/>]){tag}>(?=(.*?)(?:</h\1\s*>|\Z))",
        re.IGNORECASE | re.DOTALL,
    )
    for tag in TAG_ENDS
)
#: What the first two ``_letters`` readings remove: HTML tags, from a "<"
#: and then a letter A to Z, "/", "!" or "?" up to the ">" that
#: ``TAG_ENDS`` ends it at, and Markdown link targets, a "(...)" or "[...]"
#: right after a "]", each up to its first ")" or "]". The patterns look
#: behind for that "]" without consuming it, so one target can follow
#: another directly.
HIDDEN = tuple(
    re.compile(rf"<(?=[A-Za-z/!?]){tag}>|(?<=\])(?:\([^)]*\)|\[[^\]]*\])")
    for tag in TAG_ENDS
)
#: How the letters of an open judgment item start: "Needs Max's judgment",
#: or "judgement", as ``_letters`` reads it.
JUDGMENT = ("needsmaxsjudgment", "needsmaxsjudgement")


def _module_markers():
    """Marker ids by file, across the files the scan reads.

    With its markers removed, a scanned file must hold nothing ``STRAYS``
    matches. So a wrapped, reworded, recased or misspelled marker trips
    this check while some of its text still matches ``STRAYS``.
    """
    found = {}
    paths = sorted(MODULES.rglob("*"))
    # rglob skips a folder it can't list, without an error.
    for folder in (MODULES, *(path for path in paths if path.is_dir())):
        assert os.access(folder, os.R_OK | os.X_OK), folder
    for path in paths:
        name = path.relative_to(MODULES).as_posix()
        if (
            name in OWN_REGISTERS
            or path.suffix.lower() not in SOURCES
            or not path.is_file()
        ):
            continue
        text = path.read_text(encoding="utf-8")
        rest = MARKER.sub("", text)
        strays = [m.group() for p in STRAYS for m in p.finditer(rest)]
        assert not strays, (name, strays)
        for found_id in MARKER.findall(text):
            found.setdefault(found_id, set()).add(name)
    return found


def _continues(above, line):
    """Whether a line continues the one above it instead of opening.

    Both must start with a letter A to Z after the same leading
    whitespace (``LETTER``), and neither may hold ">" or "|".
    """
    first, second = LETTER.match(above), LETTER.match(line)
    return bool(
        first
        and second
        and first.group(1) == second.group(1)
        and not {">", "|"} & set(above + line)
    )


def _openings(text):
    """What the lines of a note open, code blocks included.

    Every non-blank line opens unless it ``_continues`` the line above
    it, and what it opens runs to the end of its run of non-blank lines.
    The text after each ``HTML_HEADINGS`` opening tag counts too.
    """
    found = [m.group(2) for p in HTML_HEADINGS for m in p.finditer(text)]
    run = []
    for line in [*text.splitlines(), ""]:
        if line.strip():
            run.append(line)
            continue
        found += [
            " ".join(run[k:])
            for k in range(len(run))
            if not (k and _continues(run[k - 1], run[k]))
        ]
        run = []
    return found


def _letters(text):
    """The letters of a text, read three ways.

    It reads the text once with each of the two ``HIDDEN`` patterns
    removed and once as written. Each reading then decodes HTML entities,
    so escaped text stays, applies Unicode compatibility decomposition
    (NFKD) and keeps only the letters A to Z, in lower case.
    """
    readings = (*(hidden.sub("", text) for hidden in HIDDEN), text)
    return [
        "".join(
            re.findall(
                "[a-z]",
                unicodedata.normalize("NFKD", html.unescape(t)).lower(),
            )
        )
        for t in readings
    ]


def _open_judgment_items(text):
    return [
        opening
        for opening in _openings(text)
        if any(read.startswith(JUDGMENT) for read in _letters(opening))
    ]


def _clear_capture_caches():
    """Empty the capture helper's caches, so its next reads open files."""
    for reader in vars(capture_helper).values():
        if callable(getattr(reader, "cache_clear", None)):
            reader.cache_clear()


def _trusted(root):
    """The package, notes and captures folders under ``root``.

    Each must resolve to itself, with no link on its path below ``root``,
    so that the guard trusts no folder reached through a link.
    """
    folders = (
        root / "src/populace_dynamics/track_b",
        root / "docs/design",
        root / "tests/data/track_b/gross_benefit_sources",
    )
    for folder in folders:
        assert folder.resolve() == folder, folder
    return folders


def _path_guard(opened, **originals):
    """The checked ``Path`` methods that ``track_b_reads_only`` installs.

    Its paths come from this file's location, not from the constants
    above, so a change to those constants fails it, and ``_trusted``
    refuses a folder that a link moves. A listing must start
    from one of the pairs it allows, and each path it returns must be
    ``listed``. A file opened must be ``listed`` or a capture. The guard
    test passes stand-ins for ``Path``'s own methods as ``originals``.
    """
    root = Path(__file__).resolve().parents[1]
    package, design, captures = _trusted(root)
    path_open = originals.get("open", Path.open)
    glob = originals.get("glob", Path.glob)
    rglob = originals.get("rglob", Path.rglob)
    # Path.walk is new in Python 3.12.
    walk = originals.get("walk", getattr(Path, "walk", None))

    def listed(path):
        resolved = path.resolve()
        return resolved.is_relative_to(package) or (
            resolved.parent == design
            and fnmatch.fnmatchcase(resolved.name, "track_b_*.md")
        )

    def checked_open(path, *args, **kwargs):
        resolved = path.resolve()
        assert listed(path) or resolved.is_relative_to(captures), resolved
        opened.append(resolved)
        return path_open(path, *args, **kwargs)

    def returned(paths):
        for path in paths:
            assert listed(path), path
            yield path

    def checked(listing, allowed):
        def checked_listing(path, pattern, *args, **kwargs):
            assert (path.resolve(), str(pattern)) in allowed, (path, pattern)
            return returned(listing(path, pattern, *args, **kwargs))

        return checked_listing

    def walked(entries):
        for entry in entries:
            top, folders, files = entry
            for reached in (top, *(top / name for name in folders + files)):
                assert listed(reached), reached
            yield entry

    def checked_walk(path, *args, **kwargs):
        # On Python 3.12, rglob walks the folder it lists.
        assert path.resolve() == package, path
        return walked(walk(path, *args, **kwargs))

    def unchecked(path, *args, **kwargs):
        raise AssertionError(f"listing of {path}")

    # From Python 3.13, rglob calls glob with "**/" before its pattern.
    return {
        "open": checked_open,
        "glob": checked(glob, {(design, "track_b_*.md"), (package, "**/*")}),
        "rglob": checked(rglob, {(package, "*")}),
        "iterdir": unchecked,
        "walk": checked_walk,
    }


@pytest.fixture(autouse=True)
def track_b_reads_only(monkeypatch):
    """Let each test here list and open only Track B paths.

    So that a blind role can run this module without reaching a restricted
    file, every test runs with the ``_path_guard`` methods in place of
    ``Path``'s. The capture helper's caches start empty, so its reads run
    under them too. The fixture returns the files opened. It sees only
    reads that a test makes through ``Path`` methods looked up while it
    runs: not a read at import, nor one through a method saved before the
    fixture starts. Neither this module nor the capture helper makes one.
    """
    opened = []
    _clear_capture_caches()
    for name, method in _path_guard(opened).items():
        monkeypatch.setattr(Path, name, method, raising=False)
    return opened


def test_markers_and_logged_readings_match_in_both_directions():
    markers = _module_markers()
    logged = set().union(*READINGS.values()) | OTHER_ROUNDS
    assert set(markers) == logged
    for name in logged:
        assert markers[name] <= {
            "gross_benefits.py",
            "ret_ledger.py",
            "ret_grace.py",
            "arf.py",
        }, name


def test_every_marker_names_a_reading_documented_in_a_design_note():
    # Whole ids, so a truncated or misspelled marker cannot match a prefix.
    documented = set()
    for path in (ROOT / "docs" / "design").glob("track_b_*.md"):
        documented.update(DOCUMENTED.findall(path.read_text(encoding="utf-8")))
    for name in _module_markers():
        assert name in documented, name


@pytest.mark.parametrize("note", sorted(NOTES))
def test_each_note_names_its_readings_and_opens_no_judgment_item(note):
    text = NOTES[note].read_text(encoding="utf-8")
    assert not _open_judgment_items(text), note
    named = set(DOCUMENTED.findall(text))
    for name in READINGS[note]:
        assert name in named, (note, name)


@pytest.mark.parametrize(
    ("line", "opens"),
    [
        ("## Needs Max's judgment", True),
        ('<b title=">x">Needs Max\'s judgment</b>', True),
        ("<span title='a>b'>Needs Max's judgment</span>", True),
        # Only the reading that ends a tag at its first ">" removes this one.
        ("<b title='broken>Needs Max\u2019s judgment</b>", True),
        ("[Needs](a) Max's judgment", True),
        ("[Needs][ref](url) Max's judgment", True),
        ("[Needs][a][b] Max's judgment", True),
        ("## <b>Needs &lt;Max\u2019s&gt; judgment</b>", True),
        ('An explanation <h2 class="a>b">Needs Max\'s judgment</h2>', True),
        ("An explanation <h1-widget>Needs Max's judgment</h1-widget>", False),
        ("An explanation <h2:widget>Needs Max's judgment</h2:widget>", False),
        # The test keeps a "<" as text unless a letter, "/", "!" or "?"
        # follows it. It reads an autolink as a tag, so it flags the phrase
        # after one.
        ("## 2 < x > 1 Needs Max's judgment", False),
        ("## <?x?> Needs Max's judgment", True),
        ("## <https://example.org> Needs Max's judgment", True),
        # What the stated rules let through: a target with a nested or
        # escaped ")", a comment holding a ">", a letter A to Z that a
        # reading keeps, and a letter that the readings drop.
        ("[Needs](a(b)c) Max's judgment", False),
        ("[Needs](a\\)b) Max's judgment", False),
        ("<!-- a > b -->Needs Max's judgment", False),
        ("## \u2122 Needs Max's judgment", False),
        ("## N\u0435eds Max's judgment", False),
        ("## Nee\u0111s Max's judgment", False),
        # The test ends a heading at its first closing tag, even one inside
        # quotes or a comment.
        (
            'Intro <h2><span title="</h2>">Needs Max\'s judgment</span></h2>',
            False,
        ),
        ("Intro <h3>Needs Max<!-- </h3> -->'s judgment</h3>", False),
    ],
)
def test_openings_follow_the_stated_rules(line, opens):
    assert bool(_open_judgment_items(f"Some text.\n\n{line}\n")) is opens


def test_the_scan_fails_at_a_folder_it_cannot_list(monkeypatch):
    # rglob skips the files of a folder it can't list, without an error.
    folder = MODULES / "parameters"
    assert folder.is_dir()
    access = os.access
    monkeypatch.setattr(
        os, "access", lambda path, mode: path != folder and access(path, mode)
    )
    with pytest.raises(AssertionError, match="parameters"):
        _module_markers()


def test_the_guard_trusts_no_folder_a_link_moves(monkeypatch):
    root = Path(__file__).resolve().parents[1]
    assert _trusted(root)
    moved = root / "tests/data/track_b/gross_benefit_sources"
    resolve = Path.resolve

    def linked(path, *args, **kwargs):
        if path == moved:
            return root / "scratch" / "captures"
        return resolve(path, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", linked)
    with pytest.raises(AssertionError):
        _trusted(root)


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
    assert quote in " ".join(source_text("lii_usc_402_415").split())


def test_the_checks_list_and_open_only_track_b_paths(track_b_reads_only):
    # The guard refuses each reach below, and it sees every read the checks
    # above make, each of their parameters included.
    root = Path(__file__).resolve().parents[1]
    package, design, captures = _trusted(root)
    for reach in (
        lambda: (root / "pyproject.toml").open(),
        lambda: (design / "other.md").open(),
        lambda: (design / "TRACK_B_G_GROSS_BENEFITS.MD").open(),
        lambda: (package / ".." / "__init__.py").open(),
        lambda: design.glob("*.md"),
        lambda: design.rglob("track_b_*.md"),
        lambda: package.parent.rglob("*"),
        lambda: package.iterdir(),
        lambda: design.walk(),
        lambda: package.parent.walk(),
    ):
        with pytest.raises(AssertionError):
            reach()

    # Whatever its options, a listing fails at the first path it returns
    # outside the package and the notes. Stand-in listings return such paths.
    def returning(*paths):
        return lambda path, *args, **kwargs: iter(paths)

    for method, start, pattern, outside in (
        ("glob", design, "track_b_*.md", design / "TRACK_B_PROBE.MD"),
        ("glob", design, "track_b_*.md", design / "track_b_probe.txt"),
        ("glob", package, "**/*", package / "link" / ".." / ".." / "x.py"),
        ("rglob", package, "*", root / "scratch" / "sentinel.txt"),
    ):
        guard = _path_guard([], **{method: returning(outside)})
        with pytest.raises(AssertionError):
            list(guard[method](start, pattern))
    for entry in (
        (root, [], []),
        (package, ["../.."], []),
        (package, [], ["../x"]),
    ):
        guard = _path_guard([], walk=returning(entry))
        with pytest.raises(AssertionError):
            list(guard["walk"](package))

    def reads(check, *arguments):
        _clear_capture_caches()
        track_b_reads_only.clear()
        check(*arguments)
        return set(track_b_reads_only)

    notes = {path.resolve() for path in NOTES.values()}
    assert package / "gross_benefits.py" in reads(
        test_markers_and_logged_readings_match_in_both_directions
    )
    assert notes <= reads(
        test_every_marker_names_a_reading_documented_in_a_design_note
    )
    assert notes == set().union(
        *(
            reads(
                test_each_note_names_its_readings_and_opens_no_judgment_item,
                note,
            )
            for note in NOTES
        )
    )
    for quote in STATUTE_QUOTES:
        assert {captures} == {
            path.parent
            for path in reads(
                test_new_statutory_excerpts_are_quoted_verbatim, quote
            )
        }
