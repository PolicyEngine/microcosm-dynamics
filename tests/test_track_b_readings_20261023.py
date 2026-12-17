"""Track B readings pass of October 23, 2026: markers, notes and new quotes.

Verification class: statutory conformance and documentation integrity on
captured sources only. No population, behavioral or forecast claim.
Markers: the scan reads, as UTF-8, every file in the Track B package,
subpackages included, whose name ends in any case with one of ``SOURCES``
(``_scanned``), except the ``OWN_REGISTERS`` at the top of the package. It
fails instead of skipping a folder it can't list or a path it can't stat,
and it fails at a symbolic link or any other special file
(``_package_files``), an editor's lock link among them; it reads a regular
file whatever its link count. It fails if a listed entry disappears
before a required check or read. With its markers removed, a scanned
file must hold nothing ``STRAYS`` matches. The
``MARKER`` ids are exactly ``READINGS`` plus ``OTHER_ROUNDS``, each in the
G, R2, R3 or grace module, and each is ``DOCUMENTED`` in a Track B design
note. Notes: G, R2 and R3 name their ``READINGS`` the same way, and none
has an opening, as ``_openings`` reads them, whose ``_letters`` start
with ``JUDGMENT``. The note checks read a note only if it is a regular
file with one link, so neither a symbolic nor a hard link, in the notes
folder (``_note_text``). Quotes: each new
statutory excerpt appears in its capture as ``source_text`` normalizes
it, with each run of whitespace in the capture read as one space. Reads:
every test here runs under ``track_b_reads_only``, a tripwire for this
module's and the capture helper's own reads. It resolves each path
strictly and refuses one it can't resolve. It expects a stable checkout
and checks the file identity at ``Path.open`` before returning the stream.
It lets ``Path.open``,
``read_text`` and ``read_bytes`` reach only the Track B package, the
statute captures and the notes, lets ``iterdir`` list only the package
and ``glob`` only the notes, lets the ``METADATA`` methods run, and
replaces every other public method that ``Path`` adds to ``PurePath`` with
one that raises. It is not a sandbox: code that calls ``open()`` or ``os``
itself, a ``Path`` method saved before a test starts, or a read when
Python imports this module, reads past it.
"""

import fnmatch
import html
import os
import re
import stat
import sys
import unicodedata
from pathlib import Path, PurePath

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
#: Scanned name endings, compared in lower case.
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
#: ends at whitespace, "/" or ">". The lookahead checks each start,
#: even one inside an earlier match.
HTML_HEADINGS = tuple(
    re.compile(
        rf"(?=<h([1-6])(?=[\s/>]){tag}>(.*?)(?:</h\1\s*>|\Z))",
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


def _scanned(name):
    """Whether the scan reads a file of this name.

    It reads a name that ends with one of ``SOURCES`` in any case. The
    rule reads the name's last characters, not ``Path.suffix``, which
    Python 3.14 reads differently for a name such as ``..py``.
    """
    return name.lower().endswith(tuple(SOURCES))


def _package_files():
    """Every file in the Track B package, subpackages included.

    ``Path.iterdir`` raises when it can't list a folder, and ``Path.lstat``
    when it can't read a path's metadata, so the walk fails instead of
    skipping files. It also fails at a symbolic link or any other special
    file, an editor's lock link among them. It reads a regular file
    whatever its link count: only a note must have one link
    (``_is_note``). A listed entry that disappears before
    the walk can inspect it fails the walk. The walk need not notice a
    cache file that disappears after its last check.
    """
    files, folders = [], [MODULES]
    while folders:
        for path in folders.pop().iterdir():
            kind = stat.S_IFMT(path.lstat().st_mode)
            if kind == stat.S_IFDIR:
                folders.append(path)
            else:
                assert kind == stat.S_IFREG, path
                files.append(path)
    return sorted(files)


def _module_markers():
    """Marker ids by file, across the files the scan reads.

    With its markers removed, a scanned file must hold nothing ``STRAYS``
    matches. So a wrapped, reworded, recased or misspelled marker trips
    this check while some of its text still matches ``STRAYS``.
    """
    found = {}
    for path in _package_files():
        name = path.relative_to(MODULES).as_posix()
        if name in OWN_REGISTERS or not _scanned(path.name):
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

    The first two readings find the spans one of the ``HIDDEN`` patterns
    matches in the text as written, remove them, and decode HTML entities
    in each run of text between them on its own, so a removal can't join
    two runs into one entity. The third decodes the text as written. Each
    reading then applies Unicode compatibility decomposition (NFKD) and
    keeps only the letters A to Z, in lower case.
    """
    readings = (
        *("".join(map(html.unescape, h.split(text))) for h in HIDDEN),
        html.unescape(text),
    )
    return [
        "".join(re.findall("[a-z]", unicodedata.normalize("NFKD", t).lower()))
        for t in readings
    ]


def _open_judgment_items(text):
    return [
        opening
        for opening in _openings(text)
        if any(read.startswith(JUDGMENT) for read in _letters(opening))
    ]


def _is_note(path, design):
    """Whether a path is a Track B note in the notes folder ``design``.

    A note is a regular file with one directory entry, named
    ``track_b_*.md`` in that exact case and directly in ``design``.
    The guard lists notes with this
    test, and ``_note_text`` reads only a note that passes it.
    """
    if not fnmatch.fnmatchcase(path.name, "track_b_*.md"):
        return False
    info = path.lstat()
    return (
        stat.S_ISREG(info.st_mode)
        and info.st_nlink == 1
        and path.resolve(strict=True) == design / path.name
    )


def _note_text(path):
    """A note's text, so that a link in a note's place fails the checks."""
    design = _trusted(Path(__file__).resolve().parents[1])[1]
    assert _is_note(path, design), path
    return path.read_text(encoding="utf-8")


def _clear_capture_caches():
    """Empty the capture helper's caches, so its next reads open files."""
    for reader in vars(capture_helper).values():
        if callable(getattr(reader, "cache_clear", None)):
            reader.cache_clear()


#: The package, notes and captures folders, under the repository root:
#: the folder policy of ``_path_guard``.
TRUSTED = (
    "src/populace_dynamics/track_b",
    "docs/design",
    "tests/data/track_b/gross_benefit_sources",
)
#: The capture that holds the statutory excerpts this module quotes.
STATUTE_CAPTURE = "lii_usc_402_415_excerpts.txt"


def _trusted(root):
    """The package, notes and captures folders under ``root``.

    Each must exist, be a folder and resolve to itself, so that no link
    sits on its path below ``root`` and the guard trusts no folder reached
    through one.
    """
    folders = tuple(root / folder for folder in TRUSTED)
    for folder in folders:
        assert folder.resolve(strict=True) == folder, folder
        assert stat.S_ISDIR(folder.lstat().st_mode), folder
    return folders


#: The ``Path`` methods that read only metadata, which the guard lets run.
METADATA = frozenset(
    {
        "absolute",
        "cwd",
        "exists",
        "expanduser",
        "from_uri",
        "group",
        "home",
        "info",
        "is_block_device",
        "is_char_device",
        "is_dir",
        "is_fifo",
        "is_file",
        "is_junction",
        "is_mount",
        "is_socket",
        "is_symlink",
        "lstat",
        "owner",
        "readlink",
        "resolve",
        "samefile",
        "stat",
    }
)
#: The ``Path`` methods that this module and the capture helper read with,
#: which the guard checks.
GUARDED = frozenset({"open", "read_text", "read_bytes", "glob", "iterdir"})


def _path_methods():
    """The public methods that ``Path`` adds to ``PurePath`` here."""
    return sorted(
        name
        for name in set(dir(Path)) - set(dir(PurePath))
        if not name.startswith("_")
    )


def _path_guard(opened, **originals):
    """The ``Path`` methods that ``track_b_reads_only`` installs.

    It takes the repository root from this file's location and its
    folders from ``TRUSTED``, and ``_trusted`` refuses a folder reached
    through a link. It refuses a read outside those folders but doesn't
    check which note a check reads: ``_replay`` checks each check's note
    names, independently of ``NOTES``. It resolves each path
    strictly, so a link stays a link even when a metadata error stops the
    resolution, and it refuses a path it can't resolve. ``open``,
    ``read_text`` and ``read_bytes`` may reach only a path that resolves
    into the package or the captures, or a note (``_is_note``). ``iterdir`` may list
    only the package and its folders, and each path it returns must
    resolve into the package. ``glob`` may list only the notes, and each
    path it returns must be a note. Every other public method that
    ``Path`` adds to ``PurePath``, apart from the ``METADATA`` ones,
    raises. The guard test passes stand-ins for ``Path``'s own methods as
    ``originals``.
    """
    root = Path(__file__).resolve().parents[1]
    package, design, captures = _trusted(root)
    real = {name: originals.get(name, getattr(Path, name)) for name in GUARDED}

    def resolved(path):
        try:
            return path.resolve(strict=True)
        except OSError as error:
            raise AssertionError(f"unresolved {path}") from error

    def in_package(path):
        return resolved(path).is_relative_to(package)

    def note(path):
        try:
            return _is_note(path, design)
        except OSError as error:
            raise AssertionError(f"no note {path}") from error

    def reading(name):
        def checked_read(path, *args, **kwargs):
            target = resolved(path)
            if name == "open":
                before = target.lstat()
            assert (
                target.is_relative_to(package)
                or target.is_relative_to(captures)
                or note(path)
            ), target
            if name == "open":
                stream = real[name](path, *args, **kwargs)
                try:
                    actual = os.fstat(stream.fileno())
                    assert os.path.samestat(before, actual), f"changed {path}"
                except BaseException:
                    stream.close()
                    raise
                opened.append((name, target))
                return stream
            result = real[name](path, *args, **kwargs)
            opened.append((name, target))
            return result

        return checked_read

    def returned(paths, allowed):
        for path in paths:
            assert allowed(path), path
            yield path

    def checked_glob(path, pattern, *args, **kwargs):
        start = (resolved(path), str(pattern))
        assert start == (design, "track_b_*.md"), (path, pattern)
        return returned(real["glob"](path, pattern, *args, **kwargs), note)

    def checked_iterdir(path):
        assert in_package(path), path
        return returned(real["iterdir"](path), in_package)

    def refusing(name):
        def refused(*args, **kwargs):
            raise AssertionError(f"Path.{name}")

        return refused

    checked = {
        **{
            name: reading(name) for name in ("open", "read_text", "read_bytes")
        },
        "glob": checked_glob,
        "iterdir": checked_iterdir,
    }
    return {
        name: checked.get(name) or refusing(name)
        for name in _path_methods()
        if name not in METADATA
    }


def _install_guard(monkeypatch):
    """Install the ``_path_guard`` methods, and return completed reads."""
    opened = []
    _clear_capture_caches()
    for name, method in _path_guard(opened).items():
        monkeypatch.setattr(Path, name, method)
    return opened


@pytest.fixture(autouse=True)
def track_b_reads_only(monkeypatch):
    """Let each test here read only Track B paths.

    So that a blind role can run this module without reaching a restricted
    file, every test runs with the ``_path_guard`` methods in place of
    ``Path``'s. The capture helper's caches start empty, so its reads run
    under them too. The fixture records completed calls to ``read_text``
    and ``read_bytes`` with their paths. It is a tripwire
    for this module's and the capture helper's own reads, not a sandbox:
    code that calls ``open()`` or ``os`` itself, a ``Path`` method saved
    before the fixture starts, or a read when Python imports this module,
    reads past it.
    """
    return _install_guard(monkeypatch)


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
        documented.update(DOCUMENTED.findall(_note_text(path)))
    for name in _module_markers():
        assert name in documented, name


@pytest.mark.parametrize("note", sorted(NOTES))
def test_each_note_names_its_readings_and_opens_no_judgment_item(note):
    text = _note_text(NOTES[note])
    assert not _open_judgment_items(text), note
    named = set(DOCUMENTED.findall(text))
    for name in READINGS[note]:
        assert name in named, (note, name)


@pytest.mark.parametrize(
    ("line", "opens"),
    [
        ("## Needs Max's judgment", True),
        ("## \u00dfNeeds Max's judgment", True),
        ("## Needs Max\u2019s judgement", True),
        ("## <B>Needs Max's judgment</B>", True),
        # The reading as written flags a phrase that a removal cuts.
        ("[Needs](Max's judgment)", True),
        ('<b title=">x">Needs Max\'s judgment</b>', True),
        ("<span title='a>b'>Needs Max's judgment</span>", True),
        # Only the reading that ends a tag at its first ">" removes this one.
        ("<b title='broken>Needs Max\u2019s judgment</b>", True),
        ("[Needs](a) Max's judgment", True),
        ("[Needs][ref](url) Max's judgment", True),
        ("[Needs][a][b] Max's judgment", True),
        ("## <b>Needs &lt;Max\u2019s&gt; judgment</b>", True),
        # The test decodes each run of text between removed spans on its
        # own, so a removal can't join two runs into a new entity, and it
        # keeps escaped markup as text.
        ("## <b>Needs &#</b>65;Max\u2019s judgment", True),
        ("## <b>Needs &#</b>77;ax\u2019s judgment", False),
        ("## &lt;b&gt;Needs Max's judgment", False),
        ('An explanation <h2 class="a>b">Needs Max\'s judgment</h2>', True),
        (
            '<!-- <h1 " -->\n\nIntro <h2 title=">x">Needs Max\'s judgment</h2>',
            True,
        ),
        ("An explanation <h1-widget>Needs Max's judgment</h1-widget>", False),
        ("An explanation <h2:widget>Needs Max's judgment</h2:widget>", False),
        # The test keeps a "<" as text unless a letter, "/", "!" or "?"
        # follows it. It reads an autolink as a tag, so it flags the phrase
        # after one.
        ("## 2 < x > 1 Needs Max's judgment", False),
        ("## </b>Needs Max's judgment", True),
        ("## <!-- x -->Needs Max's judgment", True),
        ("## <?x?> Needs Max's judgment", True),
        ("## <https://example.org> Needs Max's judgment", True),
        # What the stated rules let through: a target with a nested or
        # escaped ")", a comment holding a ">", a letter A to Z that a
        # reading keeps, from an entity or a character, and a letter that
        # the readings drop.
        ("[Needs](a(b)c) Max's judgment", False),
        ("[Needs](a\\)b) Max's judgment", False),
        ("<!-- a > b -->Needs Max's judgment", False),
        ("## Needs&#65; Max's judgment", False),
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
        ("Intro <h1>Needs Max</h1/>'s judgment", True),
        ("Intro <h1>Needs Max</h1 >'s judgment", False),
        # Tag names match in any case, and only a closing tag at the
        # heading's own level ends it.
        ("Intro <H2>Needs Max's judgment</H2>", True),
        ("Intro <h2>Needs Max</h3>'s judgment</h2>", True),
        ("Intro <h2>Needs Max</H2>'s judgment", False),
        # A reading drops an angle-bracketed name as a tag. A straight
        # apostrophe inside it opens a quoted value, and with no later
        # apostrophe and ">" in the opening to close it, the reading that
        # ends tags outside quotes keeps the name.
        ("## <b>Needs <Max\u2019s> judgment</b>", False),
        ("## <b>Needs <Max's> judgment</b>", True),
        # A ">" in a quoted attribute ends the tag early in one reading,
        # which keeps "x". In the other, the apostrophes in "don't" and
        # "Max's" pair as quotes, so a tag runs on to the ">" of "</b>".
        (
            "Intro <h2><b title='>x'>Needs <!-- don't -->Max's judgment"
            "</b></h2>",
            False,
        ),
    ],
)
def test_openings_follow_the_stated_rules(line, opens):
    assert bool(_open_judgment_items(f"Some text.\n\n{line}\n")) is opens


def _zeros():
    """As many zeros as Python's digit limit, or 4,300 without one.

    html.unescape converts a decimal reference with int(), which refuses
    more digits than sys.get_int_max_str_digits() allows. Python's default
    limit is 4,300 digits.
    """
    return "0" * (getattr(sys, "get_int_max_str_digits", lambda: 0)() or 4300)


def test_a_long_decimal_reference_follows_the_digit_limit():
    if not getattr(sys, "get_int_max_str_digits", lambda: 0)():
        pytest.skip("this Python sets no digit limit")
    with pytest.raises(ValueError):
        _open_judgment_items(f"## &#{_zeros()}78;eeds Max's judgment\n")


def test_the_decimal_test_runs_under_a_set_digit_limit():
    # Under a limit other than the default, _zeros follows it and the
    # decimal test runs rather than skipping. The limit is restored after.
    if not hasattr(sys, "set_int_max_str_digits"):
        pytest.skip("this Python sets no digit limit")
    before = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(5000)
    try:
        assert _zeros() == "0" * 5000
        try:
            test_a_long_decimal_reference_follows_the_digit_limit()
        except pytest.skip.Exception:
            pytest.fail("the decimal test skipped under a set limit")
    finally:
        sys.set_int_max_str_digits(before)


def test_a_long_hexadecimal_reference_opens_a_judgment_item():
    # A hexadecimal reference has no digit limit, so the test decodes it.
    line = f"## &#x{_zeros()}4e;eeds Max's judgment"
    assert _open_judgment_items(f"Some text.\n\n{line}\n") == [line]


def test_character_references_without_the_limit_api(monkeypatch):
    # Without the limit getter, the decimal test skips and the hexadecimal
    # test runs with 4,300 zeros.
    monkeypatch.delattr(sys, "get_int_max_str_digits", raising=False)
    assert not hasattr(sys, "get_int_max_str_digits")
    assert _zeros() == "0" * 4300
    with pytest.raises(pytest.skip.Exception):
        test_a_long_decimal_reference_follows_the_digit_limit()
    seen, real = [], _open_judgment_items

    def recording(text):
        seen.append(text)
        return real(text)

    monkeypatch.setitem(globals(), "_open_judgment_items", recording)
    test_a_long_hexadecimal_reference_opens_a_judgment_item()
    assert seen == [
        f"Some text.\n\n## &#x{'0' * 4300}4e;eeds Max's judgment\n"
    ]


def _failing_at(method, reached):
    """A stand-in for a ``Path`` method that fails as the system would."""

    def failing(path, *args, **kwargs):
        if path == reached:
            raise PermissionError(13, "Permission denied", str(path))
        return method(path, *args, **kwargs)

    return failing


@pytest.mark.parametrize(
    ("method", "reached"),
    [
        ("iterdir", MODULES / "parameters"),
        ("lstat", MODULES / "parameters"),
        ("lstat", MODULES / "gross_benefits.py"),
    ],
)
def test_the_scan_fails_where_it_cannot_list_or_stat(
    monkeypatch, method, reached
):
    # The faults sit in the two Path calls the scan makes.
    assert reached.exists()
    monkeypatch.setattr(
        Path, method, _failing_at(getattr(Path, method), reached)
    )
    with pytest.raises(PermissionError):
        _module_markers()


def test_the_scan_fails_at_a_link(monkeypatch):
    linked = MODULES / "gross_benefits.py"
    lstat = Path.lstat

    def as_link(path, *args, **kwargs):
        result = lstat(path, *args, **kwargs)
        if path == linked:
            return os.stat_result((stat.S_IFLNK | 0o777, *tuple(result)[1:10]))
        return result

    monkeypatch.setattr(Path, "lstat", as_link)
    with pytest.raises(AssertionError, match="gross_benefits"):
        _module_markers()


@pytest.mark.parametrize(
    ("name", "scanned"),
    [
        ("arf.py", True),
        ("stub.PYI", True),
        ("rates.Yaml", True),
        ("file.YML", True),
        ("..py", True),
        (".py", True),
        ("arf.py~", False),
        ("arf.pyc", False),
        ("README.md", False),
    ],
)
def test_the_scan_reads_a_name_by_its_ending(name, scanned):
    assert _scanned(name) is scanned


def test_the_scan_skips_no_file_whose_stat_fails(monkeypatch):
    # The scan calls lstat, not stat, so a failing stat skips no file.
    # Path.is_file calls Path.stat before Python 3.14 and os.stat from it,
    # so both fail here, but only when they follow links: before 3.14,
    # Path.lstat calls Path.stat with follow_symlinks=False.
    module = MODULES / "gross_benefits.py"
    path_stat, real_stat, target = Path.stat, os.stat, str(module)

    def failing_path_stat(path, *, follow_symlinks=True):
        if follow_symlinks and path == module:
            raise PermissionError(13, "Permission denied", target)
        return path_stat(path, follow_symlinks=follow_symlinks)

    def failing_stat(path, *args, follow_symlinks=True, **kwargs):
        if (
            follow_symlinks
            and isinstance(path, (str, os.PathLike))
            and os.fspath(path) == target
        ):
            raise PermissionError(13, "Permission denied", target)
        return real_stat(
            path, *args, follow_symlinks=follow_symlinks, **kwargs
        )

    monkeypatch.setattr(Path, "stat", failing_path_stat)
    monkeypatch.setattr(os, "stat", failing_stat)
    assert "gross_benefits.py" in set().union(*_module_markers().values())


def test_the_notes_check_fails_on_an_empty_listing(monkeypatch):
    # Path.glob returns nothing for a folder it can't list.
    monkeypatch.setattr(Path, "glob", lambda path, *args, **kwargs: iter(()))
    with pytest.raises(AssertionError):
        test_every_marker_names_a_reading_documented_in_a_design_note()


def _as_kind(method, reached, kind):
    """A stand-in for ``Path.lstat`` that reports ``reached`` as ``kind``."""

    def reporting(path, *args, **kwargs):
        result = method(path, *args, **kwargs)
        if path == reached:
            return os.stat_result((kind | 0o755, *tuple(result)[1:10]))
        return result

    return reporting


@pytest.mark.parametrize("fault", ["a link", "hard link", "elsewhere"])
@pytest.mark.parametrize("check", ["documented", "named"])
def test_the_note_checks_read_no_note_in_place_of_a_note(
    monkeypatch, check, fault
):
    # A link in place of the R3 note could lend its name to a module. The
    # stand-ins report the note as a link, or resolve it to a module.
    note = NOTES["R3"]
    if fault == "a link":
        monkeypatch.setattr(
            Path, "lstat", _as_kind(Path.lstat, note, stat.S_IFLNK)
        )
    elif fault == "hard link":
        lstat = Path.lstat

        def shared(path):
            info = lstat(path)
            if path == note:
                return os.stat_result((*info[:3], 2, *info[4:]))
            return info

        monkeypatch.setattr(Path, "lstat", shared)
    else:
        resolve = Path.resolve

        def elsewhere(path, *args, **kwargs):
            if path == note:
                return resolve(MODULES / "arf.py", *args, **kwargs)
            return resolve(path, *args, **kwargs)

        monkeypatch.setattr(Path, "resolve", elsewhere)
    with pytest.raises(AssertionError, match="track_b_r3"):
        if check == "documented":
            test_every_marker_names_a_reading_documented_in_a_design_note()
        else:
            test_each_note_names_its_readings_and_opens_no_judgment_item("R3")


def test_a_note_must_resolve_to_its_place_in_the_notes_folder(monkeypatch):
    # _is_note refuses a note that resolves elsewhere before anything opens
    # it. With that check removed, the identity check at open still stops
    # the read, so the checks that read notes can't tell the two apart;
    # this test pins _is_note's own check.
    note = NOTES["R3"]
    design = _trusted(Path(__file__).resolve().parents[1])[1]
    assert _is_note(note, design)
    resolve = Path.resolve

    def elsewhere(path, *args, **kwargs):
        if path == note:
            return resolve(MODULES / "arf.py", *args, **kwargs)
        return resolve(path, *args, **kwargs)

    monkeypatch.setattr(Path, "resolve", elsewhere)
    assert not _is_note(note, design)


def test_note_text_reads_only_a_note():
    module = MODULES / "arf.py"
    with pytest.raises(AssertionError, match="arf.py"):
        _note_text(module)


def test_the_guard_logs_no_read_that_fails(track_b_reads_only):
    track_b_reads_only.clear()
    with pytest.raises(OSError):
        MODULES.read_text(encoding="utf-8")
    assert track_b_reads_only == []


def test_the_guard_closes_a_different_file_before_reading(monkeypatch):
    note = NOTES["R3"]
    original = os.fstat

    def different(fd):
        info = original(fd)
        return os.stat_result((info.st_mode, info.st_ino + 1, *info[2:]))

    monkeypatch.setattr(os, "fstat", different)
    with pytest.raises(AssertionError, match="changed"):
        _note_text(note)


@pytest.mark.parametrize("field", [1, 2], ids=["inode", "device"])
def test_the_guard_compares_inode_and_device_and_closes_the_stream(
    monkeypatch, field
):
    note = NOTES["R3"]
    original = os.fstat
    streams = []

    def recording(path, *args, **kwargs):
        streams.append(open(path, *args, **kwargs))
        return streams[-1]

    def different(fd):
        info = list(original(fd)[:10])
        info[field] += 1
        return os.stat_result(info)

    guard = _path_guard([], open=recording)
    monkeypatch.setattr(os, "fstat", different)
    with pytest.raises(AssertionError, match="changed"):
        guard["open"](note, encoding="utf-8")
    assert len(streams) == 1
    assert streams[0].closed


def test_an_id_in_an_html_comment_counts_as_documented():
    # The documentation check reads ids as text, so an id inside an HTML
    # comment, which a rendered note hides, still counts.
    assert DOCUMENTED.findall("<!-- us:oasdi-a-b -->") == ["us:oasdi-a-b"]


def _ids_in_a_comment(monkeypatch, comment):
    """Serve an invented note in each note's place, its ids in a comment.

    A stand-in for ``read_text`` under ``_path_guard`` takes the ids from a
    note and serves a heading and one neutral sentence in its place, with
    those ids inside one HTML comment if ``comment``. It reads every other
    file as written. It returns the invented notes it serves, by file name.
    """
    guarded = Path.read_text
    served = {}

    def invented(path, *args, **kwargs):
        text = guarded(path, *args, **kwargs)
        if not path.name.endswith(".md"):
            return text
        ids = " ".join(sorted(set(DOCUMENTED.findall(text))))
        note = "# An invented note\n\nThis note documents readings.\n"
        if comment:
            note += f"\n<!-- {ids} -->\n"
        served[path.name] = note
        return note

    for name, method in _path_guard([], read_text=invented).items():
        monkeypatch.setattr(Path, name, method)
    return served


def test_both_note_checks_read_ids_inside_html_comments(monkeypatch):
    # Each note check reads ids that only a comment holds, so a note reader
    # that drops comments fails here.
    served = _ids_in_a_comment(monkeypatch, comment=True)
    test_every_marker_names_a_reading_documented_in_a_design_note()
    for note in sorted(NOTES):
        test_each_note_names_its_readings_and_opens_no_judgment_item(note)
    for name, text in served.items():
        bare = re.sub(r"<!--.*?-->", "", text, flags=re.DOTALL)
        assert not DOCUMENTED.findall(bare), name
    for path in NOTES.values():
        assert DOCUMENTED.findall(served[path.name]), path.name


@pytest.mark.parametrize("note", [None, *sorted(NOTES)])
def test_the_note_checks_fail_without_the_ids(monkeypatch, note):
    # The control: with the ids dropped, the check that the previous test
    # passed fails, so that test read them from the comment.
    _ids_in_a_comment(monkeypatch, comment=False)
    with pytest.raises(AssertionError):
        if note is None:
            test_every_marker_names_a_reading_documented_in_a_design_note()
        else:
            test_each_note_names_its_readings_and_opens_no_judgment_item(note)


def test_the_guard_reads_nothing_it_cannot_resolve(monkeypatch):
    # A metadata error while resolving leaves a lenient resolution with the
    # path as written, link or not, so the guard resolves strictly.
    module = MODULES / "arf.py"
    real_lstat = os.lstat

    def failing(path, *args, **kwargs):
        if os.fsdecode(path).endswith(os.sep + "arf.py"):
            raise PermissionError(13, "Permission denied", os.fsdecode(path))
        return real_lstat(path, *args, **kwargs)

    monkeypatch.setattr(os, "lstat", failing)
    with pytest.raises(AssertionError, match="unresolved"):
        module.read_text(encoding="utf-8")


def test_the_guard_resolves_the_parent_strictly(monkeypatch):
    parent = Path(__file__).resolve().parents[1] / "docs"
    lstat = os.lstat

    def failing(path, *args, **kwargs):
        if os.fsdecode(path) == str(parent):
            raise PermissionError(str(parent))
        return lstat(path, *args, **kwargs)

    monkeypatch.setattr(os, "lstat", failing)
    with pytest.raises(PermissionError):
        _install_guard(monkeypatch)


@pytest.mark.parametrize("folder", TRUSTED)
@pytest.mark.parametrize("fault", ["missing", "moved", "not a folder"])
def test_the_guard_trusts_no_folder_it_cannot_check(
    monkeypatch, folder, fault
):
    # Each fault sits in a metadata method, and the fixture's installer
    # meets it.
    root = Path(__file__).resolve().parents[1]
    reached = root / folder
    resolve = Path.resolve

    def resolving(path, *args, **kwargs):
        if path != reached:
            return resolve(path, *args, **kwargs)
        if fault == "missing":
            raise FileNotFoundError(2, "No such file or directory", str(path))
        return root / "scratch" / "moved"

    if fault == "not a folder":
        monkeypatch.setattr(
            Path, "lstat", _as_kind(Path.lstat, reached, stat.S_IFREG)
        )
    else:
        monkeypatch.setattr(Path, "resolve", resolving)
    with pytest.raises(OSError if fault == "missing" else AssertionError):
        _install_guard(monkeypatch)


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


#: The logged events that complete a read.
COMPLETED = frozenset({"read_text", "read_bytes"})


def _replayed(log, check, *arguments, methods=False):
    """The completed reads of one check, with its methods if asked.

    Only ``COMPLETED`` events count as reads, and an event other than
    those and ``open`` fails here. Every path the check opens must have a
    completed read, so an open alone fails here too.
    """
    _clear_capture_caches()
    log.clear()
    check(*arguments)
    unknown = {op for op, _ in log} - COMPLETED - {"open"}
    assert not unknown, f"unknown events: {sorted(unknown)}"
    completed = {(op, p) for op, p in log if op in COMPLETED}
    paths = {p for _, p in completed}
    unread = {p for _, p in log} - paths
    assert not unread, f"open without a read: {sorted(unread)}"
    return completed if methods else paths


def _replay(log, markers=None, documented=None, note=None, quote=None):
    """Run each check again and require the files it reads.

    The expected reads come from the trusted folders and fixed names, not
    from ``NOTES``, ``STATUTE_CAPTURE`` or from resolving the notes, so a
    note that a link or a changed constant replaces fails here. Each argument that isn't None
    replaces one check, so a test can give the replay wrong reads.
    """
    package, design, captures = _trusted(Path(__file__).resolve().parents[1])
    if markers is None:
        markers = test_markers_and_logged_readings_match_in_both_directions
    if documented is None:
        documented = (
            test_every_marker_names_a_reading_documented_in_a_design_note
        )
    if note is None:
        note = test_each_note_names_its_readings_and_opens_no_judgment_item
    if quote is None:
        quote = test_new_statutory_excerpts_are_quoted_verbatim
    notes = {
        "G": design / "track_b_g_gross_benefits.md",
        "R2": design / "track_b_r2_ret_ledger.md",
        "R3": design / "track_b_r3_arf_recompute.md",
    }
    read = _replayed(log, markers)
    assert package / "gross_benefits.py" in read, "markers"
    read = _replayed(log, documented)
    assert set(notes.values()) <= read, "documented"
    for name, expected in notes.items():
        read = _replayed(log, note, name)
        assert read == {expected}, f"note {name}: {sorted(read)}"
    for text in STATUTE_QUOTES:
        read = _replayed(log, quote, text, methods=True)
        assert read == {
            ("read_text", captures / "manifest.json"),
            ("read_bytes", captures / "lii_usc_402_415_excerpts.txt"),
        }, f"quote reads {sorted(read)}"


def test_the_checks_list_and_open_only_track_b_paths(track_b_reads_only):
    # The guard refuses each reach below, and it sees every read the checks
    # above make, each of their parameters included.
    root = Path(__file__).resolve().parents[1]
    package, design, captures = _trusted(root)
    outside = root / "pyproject.toml"
    for reach in (
        lambda: outside.open(),
        lambda: outside.read_text(),
        lambda: outside.read_bytes(),
        lambda: (design / "other.md").open(),
        lambda: (design / "TRACK_B_G_GROSS_BENEFITS.MD").open(),
        lambda: (package / ".." / "__init__.py").open(),
        lambda: design.glob("*.md"),
        lambda: package.glob("*"),
        lambda: package.parent.iterdir(),
        lambda: design.iterdir(),
    ):
        with pytest.raises(AssertionError):
            reach()

    # Every other public method that Path adds to PurePath raises, whatever
    # it's given: the copying, moving, linking and writing methods and the
    # other listings among them. The test names those it knows of, so a
    # method wrongly added to METADATA fails here.
    refused = set(_path_methods()) - METADATA - GUARDED
    known = {
        "chmod",
        "copy",
        "copy_into",
        "hardlink_to",
        "lchmod",
        "link_to",
        "mkdir",
        "move",
        "move_into",
        "rename",
        "replace",
        "rglob",
        "rmdir",
        "symlink_to",
        "touch",
        "unlink",
        "walk",
        "write_bytes",
        "write_text",
    }
    assert {name for name in known if hasattr(Path, name)} <= refused
    for name in sorted(refused):
        with pytest.raises(AssertionError, match=rf"Path\.{name}$"):
            getattr(package / "gross_benefits.py", name)(outside)

    # Each reader checks its path itself, even one that doesn't call open.
    for method in ("open", "read_text", "read_bytes"):
        guard = _path_guard([], **{method: lambda path, *args, **kwargs: ""})
        with pytest.raises(AssertionError):
            guard[method](outside)

    # A listing fails at the first path it returns that it may not: glob at
    # one that isn't a note, a package module among them, and iterdir at
    # one outside the package. Stand-in listings return such paths.
    def returning(*paths):
        return lambda path, *args, **kwargs: iter(paths)

    for method, start, pattern, reached in (
        ("glob", design, ("track_b_*.md",), design / "TRACK_B_PROBE.MD"),
        ("glob", design, ("track_b_*.md",), design / "track_b_probe.txt"),
        ("glob", design, ("track_b_*.md",), package / "arf.py"),
        ("iterdir", package, (), package / "a" / ".." / ".." / "x.py"),
        ("iterdir", package, (), root / "scratch" / "sentinel.txt"),
        ("iterdir", package, (), design / "track_b_g_gross_benefits.md"),
    ):
        guard = _path_guard([], **{method: returning(reached)})
        with pytest.raises(AssertionError):
            list(guard[method](start, *pattern))

    _replay(track_b_reads_only)


@pytest.mark.parametrize(
    ("fault", "refusal"),
    [
        ("swapped notes", "^note G"),
        ("an extra open", "^open without a read"),
        ("a note moved in NOTES", "^note R3"),
        ("a capture read missing", "^quote reads"),
        ("a capture read as text", "^quote reads"),
        ("no marker read", "^markers"),
        ("another file read for the markers", "^markers"),
        ("G left out of the documentation check", "^documented"),
        ("R2 left out of the documentation check", "^documented"),
        ("R3 left out of the documentation check", "^documented"),
        ("no note read", "^note G"),
        ("a second note read", "^note G"),
        ("no manifest read", "^quote reads"),
        ("a manifest read as bytes", "^quote reads"),
        ("the last quote's capture unread", "^quote reads"),
        ("a further read in a quote check", "^quote reads"),
    ],
)
def test_the_replay_refuses_wrong_reads(
    track_b_reads_only, monkeypatch, fault, refusal
):
    package, design, captures = _trusted(Path(__file__).resolve().parents[1])
    checks = {}
    if fault == "swapped notes":
        swap = {"G": "R2", "R2": "R3", "R3": "G"}
        checks["note"] = lambda note: _note_text(NOTES[swap[note]])
    elif fault == "an extra open":

        def extra(note):
            _note_text(NOTES[note])
            (package / "arf.py").open(encoding="utf-8").close()

        checks["note"] = extra
    elif fault == "a note moved in NOTES":
        monkeypatch.setitem(NOTES, "R3", NOTES["G"])
        checks["note"] = lambda note: _note_text(NOTES[note])
    elif fault == "a capture read missing":

        def first_only(quote):
            if quote == STATUTE_QUOTES[0]:
                test_new_statutory_excerpts_are_quoted_verbatim(quote)
            else:
                (captures / "manifest.json").read_text(encoding="utf-8")

        checks["quote"] = first_only
    elif fault == "a capture read as text":

        def as_text(quote):
            (captures / "manifest.json").read_text(encoding="utf-8")
            (captures / STATUTE_CAPTURE).read_text(encoding="utf-8")

        checks["quote"] = as_text
    elif fault == "no marker read":
        checks["markers"] = lambda: None
    elif fault == "another file read for the markers":
        checks["markers"] = lambda: (package / "arf.py").read_text(
            encoding="utf-8"
        )
    elif fault.endswith("left out of the documentation check"):
        left_out = fault.split()[0]
        checks["documented"] = lambda: [
            _note_text(NOTES[name]) for name in NOTES if name != left_out
        ]
    elif fault == "no note read":
        checks["note"] = lambda note: None
    elif fault == "a second note read":

        def two(note):
            _note_text(NOTES[note])
            _note_text(NOTES["R2" if note == "G" else "G"])

        checks["note"] = two
    elif fault == "no manifest read":
        checks["quote"] = lambda quote: (
            captures / STATUTE_CAPTURE
        ).read_bytes()
    elif fault == "a manifest read as bytes":

        def as_bytes(quote):
            (captures / "manifest.json").read_bytes()
            (captures / STATUTE_CAPTURE).read_bytes()

        checks["quote"] = as_bytes
    elif fault == "a further read in a quote check":

        def further(quote):
            test_new_statutory_excerpts_are_quoted_verbatim(quote)
            (captures / "manifest.json").read_bytes()

        checks["quote"] = further
    else:

        def all_but_last(quote):
            if quote == STATUTE_QUOTES[-1]:
                (captures / "manifest.json").read_text(encoding="utf-8")
            else:
                test_new_statutory_excerpts_are_quoted_verbatim(quote)

        checks["quote"] = all_but_last
    with pytest.raises(AssertionError, match=refusal):
        _replay(track_b_reads_only, **checks)


class _FalseCheck:
    """A check whose truth value is false, which the replay must still run."""

    def __init__(self, check):
        self.check, self.arguments = check, []

    def __len__(self):
        return 0

    def __call__(self, *arguments):
        self.arguments.append(arguments)
        return self.check(*arguments)


def test_the_replay_runs_a_check_whose_truth_value_is_false(
    track_b_reads_only,
):
    checks = {
        "markers": test_markers_and_logged_readings_match_in_both_directions,
        "documented": (
            test_every_marker_names_a_reading_documented_in_a_design_note
        ),
        "note": test_each_note_names_its_readings_and_opens_no_judgment_item,
        "quote": test_new_statutory_excerpts_are_quoted_verbatim,
    }
    checks = {name: _FalseCheck(check) for name, check in checks.items()}
    assert not any(checks.values())
    _replay(track_b_reads_only, **checks)
    assert {name: check.arguments for name, check in checks.items()} == {
        "markers": [()],
        "documented": [()],
        "note": [("G",), ("R2",), ("R3",)],
        "quote": [(text,) for text in STATUTE_QUOTES],
    }


def test_the_replay_counts_only_reads_as_completed(track_b_reads_only):
    # An event the guard doesn't log fails, so it can't stand for a read.
    package = _trusted(Path(__file__).resolve().parents[1])[0]
    module = package / "gross_benefits.py"

    def opened_then_stat():
        module.open(encoding="utf-8").close()
        track_b_reads_only.append(("stat", module))

    with pytest.raises(AssertionError, match="^unknown events"):
        _replayed(track_b_reads_only, opened_then_stat)
