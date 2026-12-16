"""Reviewed PSID family item definitions and setup verification.

PSID use follows the project's data-access record. A Wave names the two
sources for every Item. Page numbers start at one and locate the start of
the answer table, which can continue onto later pages. Question includes
the item wording or the codebook definition of an edited field. Code.text
retains the answer, including the universe for inapplicable responses.
Only spacing across PDF lines is folded. No frequency belongs here.

Invariants
----------

* Each wave, respondent, slot and concept names at most one variable.
  Slot zero denotes an unslotted item. Interview identifies the family.
* Every inclusive column pair and exact label must match the pinned
  SPSS statements. Only a regular setup beneath the root qualifies. The
  parser accepts the five commands PSID's setups use, once each and in
  their order, and only in a layout both SPSS modes read alike.
* An answer belongs to one disjoint, representable interval and has one
  disposition. Missing states stay distinct. Adjudicating an unverified
  answer raises. Every named meaning checks the answer's own text, and an
  answer in words never passes as a number in a numeric field. The digest
  in _REVIEW binds each answer to its question, so any edit to either
  refuses until someone recomputes it.
* Metadata contains no frequency or share. A wave's printed range of
  interview numbers can end at its count of families, so the interview
  item lists whatever its field can hold. Absences concern only these
  sources.
  Unknown waves and concepts, including missing annual amounts, have no
  fallback. Each reported amount names its own period field. Reporting
  units never imply an annual conversion.
"""

from __future__ import annotations

import hashlib
import os
import re
import stat
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from populace_dynamics.data.psid_codebook_extraction import decode_source


class ItemError(ValueError):
    """The requested source, field or interpretation failed verification."""


_QUOTED = r""""(?:[^"]|"")*"|'(?:[^']|'')*'"""

_STRING = re.compile(_QUOTED)

_COMMENT = re.compile(r"\s*(?:\*|COMMENT\b)", re.IGNORECASE)

# Every staged setup holds these five commands, once each, in this order.
_COMMANDS = (
    "FILE HANDLE",
    "DATA LIST",
    "EXECUTE",
    "FORMATS",
    "VARIABLE LABELS",
)

_COMMAND = re.compile(
    "(?:"
    + "|".join(name.replace(" ", r"\s+") for name in _COMMANDS)
    + r")(?=\s|$)",
    re.IGNORECASE,
)

_LAYOUT_HEADER = re.compile(
    rf"(?:\s+FILE\s*=\s*(?:{_QUOTED}|[\w.]+))?(?:\s+FIXED)?\s*/\s*",
    re.IGNORECASE,
)

_LAYOUT = re.compile(
    r"\s*([A-Za-z][A-Za-z0-9_]*)\s+([0-9]+)\s*-\s*([0-9]+)"
    r"(?:\s*\(A\))?(?=\s|$)"
)

_LABEL = re.compile(rf"\s*([A-Za-z][A-Za-z0-9_]*)\s+({_QUOTED})(?=\s|$)")


def _read_setup(path: Path, relative_parts: tuple[str, ...]) -> bytes:
    """Anchor the registered path and read only a regular, non-link leaf."""
    root = path.parents[len(relative_parts) - 1]
    descriptor = None
    try:
        flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_CLOEXEC
        directory = flags | os.O_DIRECTORY
        descriptor = os.open(root, directory)
        for part in relative_parts[:-1]:
            child = os.open(part, directory, dir_fd=descriptor)
            os.close(descriptor)
            descriptor = child
        leaf = os.open(
            relative_parts[-1], flags | os.O_NONBLOCK, dir_fd=descriptor
        )
        os.close(descriptor)
        descriptor = leaf
        if not stat.S_ISREG(os.fstat(descriptor).st_mode):
            raise ItemError("Expected a regular file for the setup")
        return b"".join(iter(lambda: os.read(descriptor, 1024 * 1024), b""))
    except (OSError, AttributeError) as error:
        raise ItemError("Cannot securely open SPSS setup") from error
    finally:
        if descriptor is not None:
            os.close(descriptor)


def _setup_statements(text: str) -> Iterator[str]:
    """Yield complete statements, comments included, ended as SPSS ends them.

    Only a period that closes a line ends a statement. Text after a period
    inside a line stays in that statement, so a comment's later words never
    become a declaration. Quotes mean nothing inside a comment.

    SPSS's batch mode starts a command at any line whose first column holds
    text. Its interactive mode waits for the closing period. The two agree
    only if every later line of a statement is indented, so any other line
    refuses. The one exception is a comment line that opens with an
    asterisk, which both modes read as a comment.
    """
    pending: list[str] = []
    comment = False
    lines = text.split("\n")
    if not lines[-1]:
        # The file's last newline ends a line, so no blank line follows it.
        lines.pop()
    for line in lines:
        line = line.removesuffix("\r")
        if len(line.splitlines()) > 1:
            raise ItemError("Stray line break inside a setup line")
        if not line.strip():
            if pending:
                raise ItemError("Blank line inside a setup statement")
            continue
        if not pending:
            comment = bool(_COMMENT.match(line))
        elif not line[0].isspace() and not (comment and line[0] == "*"):
            raise ItemError("Unterminated setup statement")
        pending.append(line)
        if not comment:
            # SPSS joins strings across lines only with +, so none crosses.
            code = _STRING.sub("", line)
            if re.search("[\"']", code):
                raise ItemError("Unterminated setup string")
            if "/*" in code:
                raise ItemError("Comment inside a setup statement")
        if line.rstrip().endswith("."):
            yield "\n".join(pending).strip()[:-1].strip()
            pending = []
    if pending:
        raise ItemError("Unterminated setup statement")


def _setup_fields(text: str) -> tuple[dict, dict]:
    """Parse fixed-column declarations and literal labels without gaps.

    Other commands can end a program, hold inline data or run text only
    under a condition. An abbreviated name can relabel a field. So every
    command outside _COMMANDS refuses, as does one out of order.
    """
    layout = {}
    labels = {}
    remaining = list(_COMMANDS)
    for statement in _setup_statements(text):
        if _COMMENT.match(statement):
            continue
        command = _COMMAND.match(statement)
        if command is None:
            raise ItemError("Unsupported setup command")
        name = " ".join(command[0].upper().split())
        if name not in remaining:
            raise ItemError("Repeated or misplaced setup command")
        del remaining[: remaining.index(name) + 1]
        data = name == "DATA LIST"
        if data:
            header = _LAYOUT_HEADER.match(statement, command.end())
            if not header or header.end() == len(statement):
                raise ItemError("Ambiguous setup layout header")
            pos = header.end()
            pattern, fields = _LAYOUT, layout
        elif name == "VARIABLE LABELS":
            if not layout:
                raise ItemError("Setup labels precede DATA LIST")
            pos = command.end()
            pattern, fields = _LABEL, labels
        else:
            if name == "EXECUTE" and command.end() != len(statement):
                raise ItemError("Ambiguous setup declaration")
            continue
        while pos < len(statement):
            declaration = pattern.match(statement, pos)
            if declaration is None:
                raise ItemError("Ambiguous setup declaration")
            variable = declaration[1].upper()
            if variable in fields:
                raise ItemError("Duplicate setup variable declaration")
            if data:
                layout[variable] = (int(declaration[2]), int(declaration[3]))
            else:
                literal = declaration[2]
                labels[variable] = literal[1:-1].replace(
                    literal[0] * 2, literal[0]
                )
            pos = declaration.end()
    return layout, labels


@dataclass(frozen=True, slots=True)
class Code:
    """One literal (equal bounds) or inclusive source range."""

    low: int | Decimal
    high: int | Decimal
    text: str
    meaning: str
    alternatives: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Item:
    """One physical field with its own source domain and reporting unit."""

    respondent: str
    slot: int
    concept: str
    variable: str
    label: str
    start: int
    end: int
    page: int
    question: str
    unit: str
    codes: tuple[Code, ...]

    @property
    def key(self) -> str:
        if self.respondent == "family" and self.concept == "interview":
            return "interview"
        slot = f"{self.slot}_" if self.slot else ""
        return f"{self.respondent}_{slot}{self.concept}"

    @property
    def width(self) -> int:
        return self.end - self.start + 1


@dataclass(frozen=True, slots=True)
class Wave:
    """Pinned file names relative to the PSID root and their definitions."""

    wave: int
    setup: str
    setup_sha256: str
    codebook: str
    codebook_sha256: str
    items: tuple[Item, ...]
    absent: tuple[str, ...]
    notes: tuple[str, ...]


# "reported" takes its meaning from the exact question, unit and answer
# (including multi-category answers). Never infer an answer from a code
# number alone or classify text by searching for a word anywhere in it.
MISSING = frozenset(
    {
        "dont_know",
        "missing",
        "not_applicable",
        "not_calculated",
        "not_ascertained",
        "dk_or_refused",
        "na_or_refused",
        "loss_of_unknown_size",
    }
)
# Answers in words that the source stores as a number in a numeric field,
# such as 97 for "Already receiving all benefits" where an age belongs.
SPECIAL = frozenset(
    {
        "already_receiving",
        "no_age_requirement",
        "never_receives",
        "winter",
        "spring",
        "summer",
        "fall",
    }
)
MEANINGS = (
    MISSING
    | SPECIAL
    | {
        "reported",
        "top_code",
        "bottom_code",
        "yes",
        "no",
        "formula",
        "account",
        "both",
        "receiving_now",
        "future_benefits",
        "cash_settlement",
        "lost_benefits",
        "withdrawn",
        "rollover",
        "left_to_accumulate",
        "annuitized",
        "transferred",
        "other",
        "unverified",
    }
)


def _exact(value, expected: type) -> None:
    if type(value) is not expected:
        raise ItemError(f"Expected exact {expected.__name__}")


def _number(value: int | Decimal) -> None:
    if type(value) is not int and type(value) is not Decimal:
        raise ItemError("Expected exact number")
    if type(value) is Decimal and not value.is_finite():
        raise ItemError("Expected finite number")


def _text(value: str) -> None:
    _exact(value, str)
    if not value.strip():
        raise ItemError("Empty metadata")


def _strings(values: tuple[str, ...]) -> None:
    _exact(values, tuple)
    for value in values:
        _text(value)


# Literal answers provide an independent check on the interpretation.
# The reviewed signature below also binds each answer to its exact
# question, including the Type A and Type B definitions in P46 and P116.
_ANSWERS_BY_MEANING = {
    "yes": {"Yes"},
    "no": {"No"},
    "formula": {
        "Formula",
        "Definite benefit formula",
        "Defined benefit formula",
        "Defined benefit plan",
        "Plan based on formula/Defined benefit plan",
        "Type A",
    },
    "both": {"Both", "Both types"},
    "account": {
        "Account",
        "Type B",
        "Money accumulated in account",
        "Defined contribution plan / Money accumulated in account",
        "Defined contribution plan/Money accumulated in account",
        "Money accumulated in account Defined contribution plan",
        "Money accumulated in accountDefined contribution plan",
        "Money accumulated in account/Defined contribution plan",
    },
    "receiving_now": {"Receiving benefits now"},
    "future_benefits": {"Expect future benefits"},
    "cash_settlement": {"Received cash settlement"},
    "lost_benefits": {"Lost benefits"},
    "withdrawn": {"Withdrew the money"},
    "rollover": {
        "Rolled over into IRA",
        "Rolled over into I.R.A.",
        "Rolled into IRA",
        "Rolled over into I.R.A",
    },
    "left_to_accumulate": {"Left to accumulate"},
    "annuitized": {"Converted to annuity"},
    "transferred": {"Transferred to new employer"},
    "other": {"Other"},
    "already_receiving": {"Already receiving all benefits"},
    "no_age_requirement": {
        "No age requirement",
        "IF VOL.: Any time; any age; no age requirement",
    },
    "never_receives": {
        "Never, won't stay long enough",
        "Never, won't stay long enough to receive benefits",
        "Never; won't stay long enough to receive benefits",
    },
    "winter": {"Winter"},
    "spring": {"Spring"},
    "summer": {"Summer"},
    "fall": {"Fall", "Fall; Autumn"},
    "missing": {"NA; DK"},
    "na_or_refused": {"NA; refused"},
    "not_calculated": {"Latino sample family"},
    "loss_of_unknown_size": {
        "Loss, NA/DK how much",
        "Loss, NA/DK/RF how much",
    },
}
# These answers name an amount, a source field or a universe, so match
# the whole text against its form.
_FORMS_BY_MEANING = {
    "not_applicable": re.compile(r"Inap\b.+", re.DOTALL),
    "dont_know": re.compile(
        r"DK(?: (?:amount or percent of pay \(V\d+=98\)|whether .+))?"
    ),
    "not_ascertained": re.compile(
        r"NA(?: (?:amount or percent of pay \(V\d+=99\)|whether .+"
        r"|value .+))?"
    ),
    "dk_or_refused": re.compile(r"Refused or DK value .+"),
    "top_code": re.compile(
        r"(?!Loss|Negative).+ or (?:more|older)(?: of asset income)?"
    ),
    "bottom_code": re.compile(
        r"(?:Loss|Negative asset income) of .+ or more|One year or less"
    ),
}
_COUNTS = "One Two Three Four Five Six Seven Eight Nine Ten Eleven Twelve"
_MONTHS = (
    "January February March April May June July August September October "
    "November December"
)
# A single code in a numeric field stands for its own number only if its
# answer says so. Anything else is an answer in words.
_OWN_NUMBER = re.compile(
    r'None(?:; "No" to \w+)?|No portion of income'
    rf"|(?:{_COUNTS.replace(' ', '|')}) months?"
    rf"|{_MONTHS.replace(' ', '|')}"
)


def _validate_item(item: Item) -> None:
    _exact(item, Item)
    for number in (item.slot, item.start, item.end, item.page):
        _exact(number, int)
    if item.slot < 0 or min(item.start, item.width, item.page) < 1:
        raise ItemError("Invalid item coordinates")
    for value in (
        item.respondent,
        item.concept,
        item.variable,
        item.label,
        item.question,
        item.unit,
    ):
        _text(value)
    if item.concept.endswith("_state"):
        raise ItemError("Reserved concept suffix")
    _exact(item.codes, tuple)
    if not item.codes:
        raise ItemError("Empty code domain")
    for code in item.codes:
        _exact(code, Code)
        for bound in (code.low, code.high):
            _number(bound)
            if type(bound) is Decimal:
                # Include sign, leading zero, point and fractional digits.
                width = (
                    int(bound.is_signed())
                    + max(1, bound.adjusted() + 1)
                    + max(0, -bound.as_tuple().exponent)
                    + int(bound.as_tuple().exponent < 0)
                )
            else:
                width = len(str(bound))
            if width > item.width:
                raise ItemError(f"Code too wide for {item.variable}")
        if code.low > code.high:
            raise ItemError("Reversed code range")
        _text(code.text)
        _text(code.meaning)
        _strings(code.alternatives)
        if code.meaning not in MEANINGS:
            raise ItemError("Unknown meaning")
        if code.alternatives and (
            code.meaning != "unverified" or len(set(code.alternatives)) < 2
        ):
            raise ItemError("Unresolved alternatives need unverified status")
        literal = _ANSWERS_BY_MEANING.get(code.meaning)
        form = _FORMS_BY_MEANING.get(code.meaning)
        if (literal is not None and code.text not in literal) or (
            form is not None and not form.fullmatch(code.text)
        ):
            raise ItemError("Reviewed text or meaning contradicts answer")
        if (
            code.meaning == "reported"
            and code.low == code.high
            and item.unit not in ("code", "identifier")
            and not _OWN_NUMBER.fullmatch(code.text)
        ):
            raise ItemError("Answer in words filed as a number")
    ordered = sorted(item.codes, key=lambda c: c.low)
    for first, second in zip(ordered, ordered[1:], strict=False):
        if first.high >= second.low:
            raise ItemError("Overlapping code ranges")


def _signature(source: Wave) -> str:
    """Pin reviewed pairs, including polarity, unit, universe and question.

    Keep these digests independent of the table at load time. A swap
    between two yes/no questions or a change to just the interpretation
    must require a new review. Sort only after validating unique keys.
    """
    pins = (
        source.wave,
        source.setup,
        source.setup_sha256,
        source.codebook,
        source.codebook_sha256,
        source.absent,
        source.notes,
    )
    digest = hashlib.sha256(repr(pins).encode("utf-8"))
    for item in sorted(source.items, key=lambda row: row.key):
        digest.update(repr(item).encode("utf-8"))
    return digest.hexdigest()


def validate(source: Wave) -> None:
    """Validate every coordinate and interpretation before indexing."""

    _exact(source, Wave)
    _exact(source.wave, int)
    for path, digest, suffix in (
        (source.setup, source.setup_sha256, ".sps"),
        (source.codebook, source.codebook_sha256, ".pdf"),
    ):
        _text(path)
        _text(digest)
        if not re.fullmatch(
            rf"family/{source.wave}/[\w.-]+{re.escape(suffix)}", path
        ) or not re.fullmatch("[0-9a-f]{64}", digest):
            raise ItemError("Invalid source pin")
    _strings(source.absent)
    _strings(source.notes)
    _exact(source.items, tuple)
    keys = set()
    variables = set()
    for item in source.items:
        _validate_item(item)
        if item.key in keys:
            raise ItemError("Duplicate slot and concept")
        keys.add(item.key)
        if item.variable in variables:
            raise ItemError("Duplicate variable")
        variables.add(item.variable)
    if "interview" not in keys:
        raise ItemError("Missing family interview")
    if keys.intersection(source.absent):
        raise ItemError("Contradictory absence")
    for item in source.items:
        if item.unit.endswith("_period") and item.unit not in keys:
            raise ItemError("Missing reporting period")
        if item.concept.endswith("_reported"):
            if item.unit != item.key.removesuffix("_reported") + "_period":
                raise ItemError("Wrong reporting period")
    if _REVIEW.get(source.wave) != _signature(source):
        raise ItemError("Reviewed text or meaning changed")


def wave_registry(wave: int) -> Wave:
    """Return a verified, immutable record or refuse the wave."""

    _exact(wave, int)
    source = REGISTRY.get(wave)
    if source is None:
        raise ItemError("Unregistered wave")
    validate(source)
    if source.wave != wave:
        raise ItemError("Wrong registry wave")
    return source


def item_variables(wave: int) -> dict[str, tuple[str, str]]:
    """Map qualified concept keys to setup IDs and literal labels."""

    return {
        item.key: (item.variable, item.label)
        for item in wave_registry(wave).items
    }


def verify_setup(wave: int, setup_path: str | Path) -> None:
    """Verify the bytes once and parse only those bytes."""

    source = wave_registry(wave)
    path = Path(setup_path)
    parts = Path(source.setup).parts
    if path.parts[-len(parts) :] != parts:
        raise ItemError("Unexpected setup path")
    raw = _read_setup(path, parts)
    if hashlib.sha256(raw).hexdigest() != source.setup_sha256:
        raise ItemError("Unpinned setup")
    layout, labels = _setup_fields(decode_source(raw).text)
    for item in source.items:
        if labels.get(item.variable) != item.label:
            raise ItemError(f"Setup label mismatch for {item.variable}")
        if layout.get(item.variable) != (item.start, item.end):
            raise ItemError(f"Setup columns mismatch for {item.variable}")


def _lookup(item: Item, value: int | Decimal) -> Code:
    """Find a value's one documented code, unverified ones included."""

    _number(value)
    for code in item.codes:
        if code.low <= value <= code.high:
            if type(value) is Decimal:
                places = min(
                    (x.as_tuple().exponent if type(x) is Decimal else 0)
                    for x in (code.low, code.high)
                )
                if value.as_tuple().exponent < places:
                    raise ItemError("Undocumented code precision")
            return code
    raise ItemError(f"Undocumented code for {item.variable}")


def _answer(item: Item, value: int | Decimal) -> Code:
    """Interpret a value, refusing a code whose meaning stays open."""

    code = _lookup(item, value)
    if code.meaning == "unverified":
        raise ItemError(f"Unverified code for {item.variable}")
    return code


def adjudicate(item: Item, value: int | Decimal) -> Code:
    """Return the documented answer, including any named missing state."""

    _validate_item(item)
    for source in REGISTRY.values():
        _exact(source, Wave)
        if any(item is candidate for candidate in source.items):
            validate(source)
            return _answer(item, value)
    raise ItemError("Unregistered item")


# Reviewed metadata
def _fields(rows: str) -> tuple[Item, ...]:
    """Expand the shared text of the pinned table below.

    Each line has variable, inclusive columns, page, definition, question,
    answers, universe and ordered reference list. The definition includes
    the exact label.
    The answer table marks the place for a universe with None. Clauses
    share text only. Even apparent reference errors keep their source IDs.
    """
    items = []
    for row in rows.strip("\n").splitlines():
        (
            variable,
            start,
            end,
            page,
            definition,
            question,
            domain,
            universe,
            refs,
        ) = row.split()
        person, slot, concept, unit, label = _DEFINITIONS[int(definition)]
        codes = []
        for code in _ANSWERS[int(domain)]:
            if code is None:
                low, high, clauses = _UNIVERSES[int(universe)]
                text = "; ".join(_CLAUSES[ix] for ix in clauses)
                code = Code(
                    low,
                    high,
                    text.format(*_REFERENCES[int(refs)].split()),
                    "not_applicable",
                )
            codes.append(code)
        items.append(
            Item(
                person,
                slot,
                concept,
                variable,
                label,
                int(start),
                int(end),
                int(page),
                _QUESTIONS[int(question)],
                unit,
                tuple(codes),
            )
        )
    return tuple(items)


# fmt: off
_REFERENCES = {
    0: '',
    1: 'V4068',
    2: 'V4070',
    3: 'V4072',
    4: 'V4614',
    5: 'V10421',
    6: 'V10453 V10453 V10454 V10455 V10456',
    7: 'V10453 V10453 V10454 V10455 V10456 V10480',
    8: 'V10453 V10453 V10454 V10455 V10456 V10480 V10482',
    9: 'V10453 V10453 V10454 V10455 V10456 V10480 V10484',
    10: 'V10419 V10453 V10453 V10454 V10455 V10456 V10480',
    11: 'V10419 V10453 V10453 V10454 V10455 V10456 V10480 V10486',
    12: 'V10419 V10453 V10453 V10454 V10455 V10456 V10480 V10486 V10487',
    13: 'V10419 V10453 V10453 V10454 V10455 V10456 V10480 V10486 V10487 V10490',
    14: 'V10419 V10453 V10453 V10454 V10455 V10456 V10480 V10493',
    15: 'V10419 V10453 V10453 V10454 V10455 V10456 V10480 V10493 V10494',
    16: 'V10419 V10453 V10453 V10454 V10455 V10456 V10480 V10493 V10500',
    17: 'V10419 V10453 V10453 V10454 V10455 V10456 V10480 V10493 V10504',
    18: 'V10419 V10453 V10453 V10454 V10455 V10456 V10480 V10493 V10504 V10505',
    19: 'V10419 V10453 V10453 V10454 V10455 V10456 V10480 V10510',
    20: 'V10453 V10453 V10454 V10455 V10456 V10515',
    21: 'V10453 V10453 V10454 V10455 V10456 V10515 V10516',
    22: 'V10453 V10453 V10454 V10455 V10591',
    23: 'V10453 V10649',
    24: 'V10670 V10671 V10671 V10672 V10673 V10674',
    25: 'V10670 V10671 V10671 V10672 V10673 V10674 V10694',
    26: 'V10670 V10671 V10671 V10672 V10673 V10674 V10694 V10696',
    27: 'V10670 V10671 V10671 V10672 V10673 V10674 V10694 V10698',
    28: 'V10421 V10670 V10671 V10671 V10672 V10673 V10674 V10694',
    29: 'V10421 V10670 V10671 V10671 V10672 V10673 V10674 V10694 V10700',
    30: 'V10421 V10670 V10671 V10671 V10672 V10673 V10674 V10694 V10700 V10701',
    31: 'V10421 V10670 V10671 V10671 V10672 V10673 V10674 V10694 V10700 V10701 V10704',
    32: 'V10421 V10670 V10671 V10671 V10672 V10673 V10674 V10694 V10707',
    33: 'V10421 V10670 V10671 V10671 V10672 V10673 V10674 V10694 V10707 V10708',
    34: 'V10421 V10670 V10671 V10671 V10672 V10673 V10674 V10694 V10707 V10714',
    35: 'V10421 V10670 V10671 V10671 V10672 V10673 V10674 V10694 V10707 V10718',
    36: 'V10421 V10670 V10671 V10671 V10672 V10673 V10674 V10694 V10707 V10718 V10719',
    37: 'V10421 V10670 V10671 V10671 V10672 V10673 V10674 V10694 V10724',
    38: 'V10670 V10671 V10671 V10672 V10673 V10674 V10729',
    39: 'V10670 V10671 V10671 V10672 V10673 V10674 V10729 V10730',
    40: 'V10670 V10671 V10671 V10672 V10673 V10794',
    41: 'V10670 V10671 V10847',
    42: 'V10927',
    43: 'V11564',
    44: 'V12828',
    45: 'V12650 V13013',
    46: 'V12971',
    47: 'V13930',
    48: 'V13802 V14116',
    49: 'V14073',
    50: 'V14945',
    51: 'V14858 V15132',
    52: 'V15088',
    53: 'V16358 V16633 V16422 V16425',
    54: 'V16427',
    55: 'V16429',
    56: 'V16358 V16633',
    57: 'V16445',
    58: 'V16448',
    59: 'V16451',
    60: 'V16453',
    61: 'V16469 V16358 V16633',
    62: 'V16358 V16633 V16472',
    63: 'V16358 V16633 V16474',
    64: 'V16558',
    65: 'V16588',
    66: 'V16655 V16657 V16657',
    67: 'V16655 V16657 V16657 V16809',
    68: 'V16655 V16657 V16657 V16809 V16810',
    69: 'V16655 V16657 V16657 V16813',
    70: 'V16655 V16657',
    71: 'V16655 V16657 V16816',
    72: 'V16655 V16657 V16816 V16817',
    73: 'V16655 V16657 V16820',
    74: 'V16655 V16657 V16835',
    75: 'V16655 V16657 V16835 V16970',
    76: 'V16973 V16974 V16976 V16976',
    77: 'V16973 V16974 V16976 V16976 V17128',
    78: 'V16973 V16974 V16976 V16976 V17128 V17129',
    79: 'V16973 V16974 V16976 V16976 V17132',
    80: 'V16973 V16974 V16976',
    81: 'V16973 V16974 V16976 V17135',
    82: 'V16973 V16974 V16976 V17135 V17136',
    83: 'V16973 V16974 V16976 V17139',
    84: 'V16973 V16974 V16976 V17154',
    85: 'V16973 V16974 V16976 V17154 V17289',
    86: 'V17337',
    87: 'V17339',
    88: 'V17340 V17339',
    89: 'V17342',
    90: 'V17343 V17342',
    91: 'V17861',
    92: 'V17767 V18051',
    93: 'V18004',
    94: 'V19161',
    95: 'V19067 V19351',
    96: 'V19304',
    97: 'V20461',
    98: 'V20367 V20653',
    99: 'V20604',
    100: 'ER27744',
    101: 'ER27759',
    102: 'ER40719',
    103: 'ER40734',
    104: 'ER42992',
    105: 'ER43009',
    106: 'ER43026',
    107: 'ER43043',
    108: 'ER43109',
    109: 'ER43125',
    110: 'ER43141',
    111: 'ER43157',
    112: 'ER42019 ER43286 ER43287',
    113: 'ER42019 ER43286 ER43287 ER43325',
    114: 'ER42019 ER43286 ER43287 ER43342',
    115: 'ER42019 ER43286 ER43287 ER43359',
    116: 'ER42019 ER43286 ER43287 ER43376',
    117: 'ER42019 ER43286 ER43287 ER43457',
    118: 'ER43557 ER43563 ER43563',
    119: 'ER43557 ER43563 ER43563 ER43564',
    120: 'ER43585 ER43590',
    121: 'ER43585 ER43590 ER43590 ER43591',
    122: 'ER43616',
    123: 'ER43616 ER43618 ER43618',
    124: 'ER43621',
    125: 'ER43621 ER43623 ER43623',
    126: 'ER43621 ER43623 ER43623 ER43624 ER43624',
    127: 'ER42019',
    128: 'ER48314 ER48314',
    129: 'ER48314 ER48314 ER48315',
    130: 'ER48331 ER48331',
    131: 'ER48331 ER48331 ER48332',
    132: 'ER48348 ER48348',
    133: 'ER48348 ER48348 ER48349',
    134: 'ER48365 ER48365',
    135: 'ER48365 ER48365 ER48366',
    136: 'ER48450 ER48450',
    137: 'ER48466 ER48466',
    138: 'ER48482 ER48482',
    139: 'ER47319 ER48611 ER48612 ER48612',
    140: 'ER47319 ER48611 ER48612 ER48612 ER48650 ER48650',
    141: 'ER47319 ER48611 ER48612 ER48612 ER48667 ER48667',
    142: 'ER47319 ER48611 ER48612 ER48612 ER48684 ER48684',
    143: 'ER47319 ER48611 ER48612 ER48612 ER48701 ER48701',
    144: 'ER47319 ER48611 ER48612 ER48612 ER48782 ER48782',
    145: 'ER48882 ER48882 ER48888 ER48888',
    146: 'ER48882 ER48882 ER48888 ER48888 ER48889',
    147: 'ER48910 ER48910 ER48915',
    148: 'ER48910 ER48910 ER48915 ER48916',
    149: 'ER48961 ER48961',
    150: 'ER48961 ER48961 ER48963 ER48963',
    151: 'ER48966 ER48966',
    152: 'ER48966 ER48966 ER48968 ER48968',
    153: 'ER48966 ER48966 ER48968 ER48968 ER48969 ER48969',
    154: 'ER47448 ER47449 ER47450 ER47452 ER47448 ER47452',
    155: 'ER47448 ER47449 ER47450 ER47452 ER47448 ER47452 ER49056 ER49057 ER49057',
    156: 'ER47448 ER47449 ER47450 ER47452 ER47448 ER47452 ER49056 ER49057 ER49057 ER49063 ER49063',
    157: 'ER47448 ER47449 ER47450 ER47452 ER47448 ER47452 ER49056 ER49057 ER49057 ER49065 ER49065',
    158: 'ER47448 ER47449 ER47450 ER47452 ER47448 ER47452 ER49056 ER49057 ER49057 ER49065 ER49065 ER49066 ER49066',
    159: 'ER47448 ER47449 ER47450 ER47452 ER47448 ER47452 ER49056 ER49057 ER49057 ER49065 ER49065 ER49070 ER49070',
    160: 'ER47448 ER47449 ER47450 ER47452 ER47448 ER47452 ER49056 ER49057 ER49057 ER49074 ER49074',
    161: 'ER47448 ER47449 ER47450 ER47452 ER47448 ER47452 ER49056 ER49057 ER49057 ER49074 ER49074 ER49075 ER49075',
    162: 'ER47448 ER47449 ER47450 ER47452 ER47448 ER47452 ER49057 ER49057 ER49074 ER49074',
    163: 'ER47448 ER47449 ER47450 ER47452 ER47448 ER47452 ER49057 ER49057 ER49074 ER49074 ER49087 ER49087 ER49087',
    164: 'ER47448 ER47449 ER47450 ER47452 ER47448 ER47452 ER49057 ER49057 ER49074 ER49074 ER49089 ER49089 ER49089',
    165: 'ER47448 ER47449 ER47450 ER47452 ER47448 ER47452 ER49057 ER49057 ER49074',
    166: 'ER47448 ER47449 ER47450 ER47452 ER47448 ER47452 ER49056',
    167: 'ER47448 ER47449 ER47450 ER47452 ER47448 ER47452 ER49056 ER49109 ER49109',
    168: 'ER47448 ER47449 ER47450 ER47452 ER47448 ER47452 ER49056 ER49109 ER49109 ER49110 ER49110',
    169: 'ER49056',
    170: 'ER49056 ER49114 ER49114',
    171: 'ER49056 ER49114 ER49114 ER49115 ER49115',
    172: 'ER49056 ER49114 ER49114 ER49115 ER49115 ER49121 ER49121 ER49121',
    173: 'ER49056 ER49114 ER49114 ER49115 ER49115 ER49134',
    174: 'ER49056 ER49114 ER49114 ER49115 ER49115 ER48134 ER48139 ER49134',
    175: 'ER49056 ER49114 ER49114 ER49115 ER49115 ER48134 ER48139 ER49134 ER49155',
    176: 'ER49056 ER49114 ER49114 ER49115 ER49115 ER48134 ER48139 ER49134 ER49168',
    177: 'ER49056 ER49114 ER49114 ER49115 ER49115 ER49180 ER49180 ER49180 ER49180',
    178: 'ER49056 ER49114 ER49114 ER49115 ER49115 ER49180 ER49180 ER49180',
    179: 'ER49056 ER49114 ER49114 ER49115',
    180: 'ER49056 ER49114 ER49114 ER49194',
    181: 'ER49056 ER49114 ER49114 ER49194 ER49195 ER49195',
    182: 'ER49056 ER49114 ER49114 ER49194 ER49195 ER49195 ER49201 ER49201 ER49201',
    183: 'ER49056 ER49114 ER49114 ER49194 ER49195 ER49195 ER49201 ER49201 ER49201 ER49201',
    184: 'ER49056 ER49114 ER49114 ER49194 ER49195 ER49195 ER49214',
    185: 'ER49056 ER49114 ER49114 ER49194 ER49195 ER49195 ER48214 ER48219 ER49214',
    186: 'ER49056 ER49114 ER49114 ER49194 ER49195 ER49195 ER48214 ER48219 ER49214 ER49235',
    187: 'ER49056 ER49114 ER49194 ER49195 ER49195 ER48214 ER48219 ER49214',
    188: 'ER49056 ER49114 ER49114 ER49194 ER49195 ER49195 ER49260 ER49260 ER49260 ER49260',
    189: 'ER49056 ER49114 ER49114 ER49194 ER49195',
    190: 'ER47319 ER47705 ER47706 ER47707 ER47709 ER47705 ER47709 ER47946 ER47946',
    191: 'ER47319 ER47705 ER47706 ER47707 ER47709 ER47705 ER47709 ER47946 ER47946 ER49276 ER49276',
    192: 'ER47319 ER47705 ER47706 ER47707 ER47709 ER47705 ER47709 ER47946 ER47946 ER49276 ER49276 ER49280 ER49280',
    193: 'ER47319 ER47705 ER47706 ER47707 ER47709 ER47705 ER47709 ER47946 ER47946 ER49276 ER49276 ER49283 ER49283',
    194: 'ER47319 ER47705 ER47706 ER47707 ER47709 ER47705 ER47709 ER47946 ER47946 ER49276 ER49276 ER49284 ER49284',
    195: 'ER47319 ER47705 ER47706 ER47707 ER47709 ER47705 ER47709 ER47946 ER47946 ER49276 ER49276 ER49284 ER49284 ER49285 ER49285',
    196: 'ER47319 ER47705 ER47706 ER47707 ER47709 ER47705 ER47709 ER47946 ER47946 ER49276 ER49276 ER49284 ER49284 ER49285 ER49285 ER49289 ER49289',
    197: 'ER47319 ER47705 ER47706 ER47707 ER47709 ER47705 ER47709 ER47946 ER47946 ER49276 ER49276 ER49293 ER49293',
    198: 'ER47319 ER47705 ER47706 ER47707 ER47709 ER47705 ER47709 ER47946 ER47946 ER49276 ER49276 ER49293 ER49293 ER49294 ER49294',
    199: 'ER47319 ER47705 ER47706 ER47707 ER47709 ER47705 ER47709 ER49276 ER49276 ER49293 ER49293',
    200: 'ER47319 ER47705 ER47706 ER47707 ER47709 ER47705 ER47709 ER49276 ER49276 ER49293 ER49293 ER49306 ER49306 ER49306',
    201: 'ER47319 ER47705 ER47706 ER47707 ER47709 ER47705 ER47709 ER49276 ER49276 ER49293 ER49293 ER49308 ER49308 ER49308',
    202: 'ER47319 ER47705 ER47706 ER47707 ER47709 ER47705 ER47709 ER49276 ER49276',
    203: 'ER47319 ER47705 ER47706 ER47707 ER47709 ER47705 ER47709 ER47946 ER47946 ER49328 ER49328',
    204: 'ER47319 ER47705 ER47706 ER47707 ER47709 ER47705 ER47709 ER47946 ER47946 ER49328 ER49328 ER49329 ER49329',
    205: 'ER47319 ER47946',
    206: 'ER47319 ER47946 ER49333 ER49333',
    207: 'ER47319 ER47946 ER49333 ER49333 ER49334 ER49334',
    208: 'ER47319 ER47946 ER49333 ER49333 ER49334 ER49334 ER49340 ER49340 ER49340',
    209: 'ER47319 ER47946 ER49333 ER49333 ER49334 ER49334 ER49353',
    210: 'ER47319 ER47946 ER49333 ER49333 ER49334 ER49334 ER49353 ER49358 ER49353',
    211: 'ER47319 ER47946 ER49333 ER49333 ER49334 ER49334 ER49353 ER49358 ER49353 ER49374',
    212: 'ER47319 ER47946 ER49333 ER49333 ER49334 ER49334 ER49399 ER49399',
    213: 'ER47319 ER47946 ER49333 ER49333 ER49334',
    214: 'ER47319 ER47946 ER49333 ER49333 ER49413',
    215: 'ER47319 ER47946 ER49333 ER49333 ER49413 ER49414 ER49414',
    216: 'ER47319 ER47946 ER49333 ER49333 ER49413 ER49414 ER49414 ER49420 ER49420',
    217: 'ER47319 ER47946 ER49333 ER49333 ER49413 ER49414 ER49414 ER49433',
    218: 'ER47319 ER47946 ER49333 ER49333 ER49413 ER49414 ER49414 ER49433 ER49438 ER49433',
    219: 'ER47319 ER47946 ER49333 ER49333 ER49413 ER49414 ER49414 ER49433 ER49438 ER49433 ER49454',
    220: 'ER47319 ER47946 ER49333 ER49333 ER49413 ER49414 ER49414 ER49479 ER49479',
    221: 'ER47319',
    222: 'ER53991 ER53991',
    223: 'ER53991 ER53991 ER53992',
    224: 'ER54008 ER54008',
    225: 'ER54008 ER54008 ER54009',
    226: 'ER54025 ER54025',
    227: 'ER54025 ER54025 ER54026',
    228: 'ER54042 ER54042',
    229: 'ER54042 ER54042 ER54043',
    230: 'ER54128 ER54128',
    231: 'ER54144 ER54144',
    232: 'ER54160 ER54160',
    233: 'ER54176 ER54176',
    234: 'ER54305 ER54306 ER54306',
    235: 'ER54305 ER54306 ER54306 ER54344 ER54344',
    236: 'ER54305 ER54306 ER54306 ER54361 ER54361',
    237: 'ER54305 ER54306 ER54306 ER54378 ER54378',
    238: 'ER54305 ER54306 ER54306 ER54395 ER54395',
    239: 'ER54305 ER54306 ER54306 ER54477 ER54477',
    240: 'ER54305 ER54306 ER54306 ER54493 ER54493',
    241: 'ER54305 ER54306 ER54306 ER54509 ER54509',
    242: 'ER54305 ER54306 ER54306 ER54525 ER54525',
    243: 'ER54638 ER54638',
    244: 'ER54665 ER54665',
    245: 'ER54723 ER54723',
    246: 'ER54723 ER54723 ER54725 ER54725',
    247: 'ER54728 ER54728',
    248: 'ER54728 ER54728 ER54730 ER54730',
    249: 'ER54728 ER54728 ER54730 ER54730 ER54731 ER54731',
    250: 'ER53148 ER53149 ER53150 ER53152 ER53148 ER53152',
    251: 'ER53148 ER53149 ER53150 ER53152 ER53148 ER53152 ER54812 ER54813 ER54813',
    252: 'ER53148 ER53149 ER53150 ER53152 ER53148 ER53152 ER54812 ER54813 ER54813 ER54819 ER54819',
    253: 'ER53148 ER53149 ER53150 ER53152 ER53148 ER53152 ER54812 ER54813 ER54813 ER54819 ER54819 ER54820 ER54820',
    254: 'ER53148 ER53149 ER53150 ER53152 ER53148 ER53152 ER54812 ER54813 ER54813 ER54819 ER54819 ER54824 ER54824',
    255: 'ER53148 ER53149 ER53150 ER53152 ER53148 ER53152 ER54812 ER54813 ER54813 ER54828 ER54828',
    256: 'ER53148 ER53149 ER53150 ER53152 ER53148 ER53152 ER54812 ER54813 ER54813 ER54828 ER54828 ER54829 ER54829',
    257: 'ER53148 ER53149 ER53150 ER53152 ER53148 ER53152 ER54813 ER54813 ER54828 ER54828',
    258: 'ER53148 ER53149 ER53150 ER53152 ER53148 ER53152 ER54813 ER54813 ER54828 ER54828 ER54843 ER54843 ER54843',
    259: 'ER53148 ER53149 ER53150 ER53152 ER53148 ER53152 ER54813 ER54813 ER54828 ER54828 ER54845 ER54845 ER54845',
    260: 'ER53148 ER53149 ER53150 ER53152 ER53148 ER53152 ER54813 ER54813 ER54828',
    261: 'ER53148 ER53149 ER53150 ER53152 ER53148 ER53152 ER54812',
    262: 'ER53148 ER53149 ER53150 ER53152 ER53148 ER53152 ER54812 ER54861 ER54861',
    263: 'ER53148 ER53149 ER53150 ER53152 ER53148 ER53152 ER54812 ER54861 ER54861 ER54862 ER54862',
    264: 'ER54812',
    265: 'ER54812 ER54867 ER54867',
    266: 'ER54812 ER54867 ER54867 ER54869 ER54869',
    267: 'ER54812 ER54867 ER54867 ER54869 ER54869 ER54875 ER54875 ER54875',
    268: 'ER54812 ER54867 ER54867 ER54869 ER54869 ER54888',
    269: 'ER54812 ER54867 ER54867 ER54869 ER54869 ER53828 ER53833 ER54888',
    270: 'ER54812 ER54867 ER54867 ER54869 ER54869 ER53828 ER53833 ER54888 ER54908',
    271: 'ER54812 ER54867 ER54867 ER54869 ER54869 ER53828 ER53833 ER54888 ER54921',
    272: 'ER54812 ER54867 ER54867 ER54869 ER54869 ER54935 ER54935 ER54935 ER54935',
    273: 'ER54812 ER54867 ER54867 ER54869 ER54869 ER54935 ER54935 ER54935',
    274: 'ER54812 ER54867 ER54867 ER54869',
    275: 'ER54812 ER54867 ER54867 ER54948',
    276: 'ER54812 ER54867 ER54867 ER54948 ER54949 ER54949',
    277: 'ER54812 ER54867 ER54867 ER54948 ER54949 ER54949 ER54955 ER54955 ER54955',
    278: 'ER54812 ER54867 ER54867 ER54948 ER54949 ER54949 ER54955 ER54955 ER54955 ER54955',
    279: 'ER54812 ER54867 ER54867 ER54948 ER54949 ER54949 ER54968',
    280: 'ER54812 ER54867 ER54867 ER54948 ER54949 ER54949 ER53908 ER53913 ER54968',
    281: 'ER54812 ER54867 ER54867 ER54948 ER54949 ER54949 ER53908 ER53913 ER54968 ER54988',
    282: 'ER54812 ER54867 ER54948 ER54949 ER54949 ER53908 ER53913 ER54968',
    283: 'ER54812 ER54867 ER54867 ER54948 ER54949 ER54949 ER55015 ER55015 ER55015 ER55015',
    284: 'ER54305 ER53411 ER53412 ER53413 ER53415 ER53411 ER53415 ER53652 ER53652',
    285: 'ER54305 ER53411 ER53412 ER53413 ER53415 ER53411 ER53415 ER53652 ER53652 ER55029 ER55029',
    286: 'ER54305 ER53411 ER53412 ER53413 ER53415 ER53411 ER53415 ER53652 ER53652 ER55029 ER55029 ER55035 ER55035',
    287: 'ER54305 ER53411 ER53412 ER53413 ER53415 ER53411 ER53415 ER53652 ER53652 ER55029 ER55029 ER55035 ER55035 ER55036 ER55036',
    288: 'ER54305 ER53411 ER53412 ER53413 ER53415 ER53411 ER53415 ER53652 ER53652 ER55029 ER55029 ER55035 ER55035 ER55036 ER55036 ER55040 ER55040',
    289: 'ER54305 ER53411 ER53412 ER53413 ER53415 ER53411 ER53415 ER53652 ER53652 ER55029 ER55029 ER55044 ER55044',
    290: 'ER54305 ER53411 ER53412 ER53413 ER53415 ER53411 ER53415 ER53652 ER53652 ER55029 ER55029 ER55044 ER55044 ER55045 ER55045',
    291: 'ER54305 ER53411 ER53412 ER53413 ER53415 ER53411 ER53415 ER55029 ER55029 ER55044 ER55044',
    292: 'ER54305 ER53411 ER53412 ER53413 ER53415 ER53411 ER53415 ER55029 ER55029 ER55044 ER55044 ER55059 ER55059 ER55059',
    293: 'ER54305 ER53411 ER53412 ER53413 ER53415 ER53411 ER53415 ER55029 ER55029 ER55044 ER55044 ER55061 ER55061 ER55061',
    294: 'ER54305 ER53411 ER53412 ER53413 ER53415 ER53411 ER53415 ER55029 ER55029',
    295: 'ER54305 ER53411 ER53412 ER53413 ER53415 ER53411 ER53415 ER53652 ER53652 ER55077 ER55077',
    296: 'ER54305 ER53411 ER53412 ER53413 ER53415 ER53411 ER53415 ER53652 ER53652 ER55077 ER55077 ER55078 ER55078',
    297: 'ER54305 ER53652',
    298: 'ER54305 ER55028 ER55083 ER55083',
    299: 'ER54305 ER53652 ER55083 ER55083',
    300: 'ER54305 ER53652 ER55083 ER55083 ER55085 ER55085',
    301: 'ER54305 ER53652 ER55083 ER55083 ER55085 ER55085 ER55091 ER55091 ER55091',
    302: 'ER54305 ER53652 ER55083 ER55083 ER55085 ER55085 ER55104',
    303: 'ER54305 ER53652 ER55083 ER55083 ER55085 ER55085 ER55104 ER55109 ER55104',
    304: 'ER54305 ER53652 ER55083 ER55083 ER55085 ER55085 ER55104 ER55109 ER55104 ER55124',
    305: 'ER54305 ER53652 ER55083 ER55083 ER55085 ER55085 ER55151 ER55151',
    306: 'ER54305 ER53652 ER55083 ER55083 ER55085',
    307: 'ER54305 ER53652 ER55083 ER55083 ER55164',
    308: 'ER54305 ER53652 ER55083 ER55083 ER55164 ER55165 ER55165',
    309: 'ER54305 ER53652 ER55083 ER55083 ER55164 ER55165 ER55165 ER55171 ER55171',
    310: 'ER54305 ER53652 ER55083 ER55083 ER55164 ER55165 ER55165 ER55184',
    311: 'ER54305 ER53652 ER55083 ER55083 ER55164 ER55165 ER55165 ER55184 ER55189 ER55184',
    312: 'ER54305 ER53652 ER55083 ER55083 ER55164 ER55165 ER55165 ER55184 ER55189 ER55184 ER55204',
    313: 'ER54305 ER53652 ER55083 ER55083 ER55164 ER55165 ER55165 ER55231 ER55231',
    314: 'ER54305',
    315: 'ER61033 ER61033',
    316: 'ER61033 ER61033 ER61034',
    317: 'ER61050 ER61050',
    318: 'ER61067 ER61067',
    319: 'ER61084 ER61084',
    320: 'ER61151 ER61152 ER61153 ER61154',
    321: 'ER61170 ER61170',
    322: 'ER61186 ER61186',
    323: 'ER61202 ER61202',
    324: 'ER61218 ER61218',
    325: 'ER61347',
    326: 'ER61347 ER61420 ER61420',
    327: 'ER61347 ER61420 ER61420 ER61421',
    328: 'ER61347 ER61437 ER61437',
    329: 'ER61347 ER61454 ER61454',
    330: 'ER61347 ER61471 ER61471',
    331: 'ER61347 ER61569 ER61570 ER61571 ER61572',
    332: 'ER61347 ER61588 ER61588',
    333: 'ER61347 ER61604 ER61604',
    334: 'ER61347 ER61620 ER61620',
    335: 'ER61347 ER61636 ER61636',
    336: 'ER61749 ER61749',
    337: 'ER61771 ER61771 ER61777 ER61777',
    338: 'ER61834 ER61834',
    339: 'ER61834 ER61834 ER61836 ER61836',
    340: 'ER61839 ER61839',
    341: 'ER61839 ER61839 ER61841 ER61841',
    342: 'ER61839 ER61839 ER61841 ER61841 ER61842 ER61842',
    343: 'ER60163 ER60164 ER60165 ER60167 ER60163 ER60167',
    344: 'ER60163 ER60164 ER60165 ER60167 ER60163 ER60167 ER61932 ER61933 ER61933',
    345: 'ER60163 ER60164 ER60165 ER60167 ER60163 ER60167 ER61932 ER61933 ER61933 ER61939 ER61939',
    346: 'ER60163 ER60164 ER60165 ER60167 ER60163 ER60167 ER61932 ER61933 ER61933 ER61939 ER61939 ER61940 ER61940',
    347: 'ER60163 ER60164 ER60165 ER60167 ER60163 ER60167 ER61932 ER61933 ER61933 ER61939 ER61939 ER61944 ER61944',
    348: 'ER60163 ER60164 ER60165 ER60167 ER60163 ER60167 ER61932 ER61933 ER61933 ER61948 ER61948',
    349: 'ER60163 ER60164 ER60165 ER60167 ER60163 ER60167 ER61932 ER61933 ER61933 ER61948 ER61948 ER61949 ER61949',
    350: 'ER60163 ER60164 ER60165 ER60167 ER60163 ER60167 ER61933 ER61933 ER61948 ER61948',
    351: 'ER60163 ER60164 ER60165 ER60167 ER60163 ER60167 ER61933 ER61933 ER61948 ER61948 ER61963 ER61963 ER61963',
    352: 'ER60163 ER60164 ER60165 ER60167 ER60163 ER60167 ER61933 ER61933 ER61948 ER61948 ER61965 ER61965 ER61965',
    353: 'ER60163 ER60164 ER60165 ER60167 ER60163 ER60167 ER61933 ER61933 ER61948',
    354: 'ER60163 ER60164 ER60165 ER60167 ER60163 ER60167 ER61932',
    355: 'ER60163 ER60164 ER60165 ER60167 ER60163 ER60167 ER61932 ER61982 ER61982',
    356: 'ER60163 ER60164 ER60165 ER60167 ER60163 ER60167 ER61932 ER61982 ER61982 ER61983 ER61983',
    357: 'ER61932',
    358: 'ER61932 ER61988 ER61988',
    359: 'ER61932 ER61988 ER61988 ER61990 ER61990',
    360: 'ER61932 ER61988 ER61988 ER61990 ER61990 ER61996 ER61996 ER61996',
    361: 'ER61932 ER61988 ER61988 ER61990 ER61990 ER62009',
    362: 'ER61932 ER61988 ER61988 ER61990 ER61990 ER60887 ER60892 ER62009',
    363: 'ER61932 ER61988 ER61988 ER61990 ER61990 ER60887 ER60892 ER62009 ER62029',
    364: 'ER61932 ER61988 ER61988 ER61990 ER61990 ER60887 ER60892 ER62009 ER62042',
    365: 'ER61932 ER61988 ER61988 ER61990 ER61990 ER62056 ER62056 ER62056 ER62056',
    366: 'ER61932 ER61988 ER61988 ER61990 ER61990 ER62056 ER62056 ER62056',
    367: 'ER61932 ER61988 ER61988 ER61990',
    368: 'ER61932 ER61988 ER61988 ER62069',
    369: 'ER61932 ER61988 ER61988 ER62069 ER62070 ER62070',
    370: 'ER61932 ER61988 ER61988 ER62069 ER62070 ER62070 ER62076 ER62076 ER62076',
    371: 'ER61932 ER61988 ER61988 ER62069 ER62070 ER62070 ER62076 ER62076 ER62076 ER62076',
    372: 'ER61932 ER61988 ER61988 ER62069 ER62070 ER62070 ER62089',
    373: 'ER61932 ER61988 ER61988 ER62069 ER62070 ER62070 ER60967 ER60972 ER62089',
    374: 'ER61932 ER61988 ER61988 ER62069 ER62070 ER62070 ER60967 ER60972 ER62089 ER62109',
    375: 'ER61932 ER61988 ER62069 ER62070 ER62070 ER60967 ER60972 ER62089',
    376: 'ER61932 ER61988 ER61988 ER62069 ER62070 ER62070 ER62136 ER62136 ER62136 ER62136',
    377: 'ER61347 ER60426 ER60427 ER60428 ER60430 ER60426 ER60430 ER60667 ER60667',
    378: 'ER61347 ER60426 ER60427 ER60428 ER60430 ER60426 ER60430 ER60667 ER60667 ER62150 ER62150',
    379: 'ER61347 ER60426 ER60427 ER60428 ER60430 ER60426 ER60430 ER60667 ER60667 ER62150 ER62150 ER62156 ER62156',
    380: 'ER61347 ER60426 ER60427 ER60428 ER60430 ER60426 ER60430 ER60667 ER60667 ER62150 ER62150 ER62156 ER62156 ER62157 ER62157',
    381: 'ER61347 ER60426 ER60427 ER60428 ER60430 ER60426 ER60430 ER60667 ER60667 ER62150 ER62150 ER62156 ER62156 ER62157 ER62157 ER62161 ER62161',
    382: 'ER61347 ER60426 ER60427 ER60428 ER60430 ER60426 ER60430 ER60667 ER60667 ER62150 ER62150 ER62165 ER62165',
    383: 'ER61347 ER60426 ER60427 ER60428 ER60430 ER60426 ER60430 ER60667 ER60667 ER62150 ER62150 ER62165 ER62165 ER62166 ER62166',
    384: 'ER61347 ER60426 ER60427 ER60428 ER60430 ER60426 ER60430 ER62150 ER62150 ER62165 ER62165',
    385: 'ER61347 ER60426 ER60427 ER60428 ER60430 ER60426 ER60430 ER62150 ER62150 ER62165 ER62165 ER62180 ER62180 ER62180',
    386: 'ER61347 ER60426 ER60427 ER60428 ER60430 ER60426 ER60430 ER62150 ER62150 ER62165 ER62165 ER62182 ER62182 ER62182',
    387: 'ER61347 ER60426 ER60427 ER60428 ER60430 ER60426 ER60430 ER62150 ER62150',
    388: 'ER61347 ER60426 ER60427 ER60428 ER60430 ER60426 ER60430 ER60667 ER60667 ER62199 ER62199',
    389: 'ER61347 ER60426 ER60427 ER60428 ER60430 ER60426 ER60430 ER60667 ER60667 ER62199 ER62199 ER62200 ER62200',
    390: 'ER61347 ER60667',
    391: 'ER61347 ER62149 ER62205 ER62205',
    392: 'ER61347 ER60667 ER62205 ER62205',
    393: 'ER61347 ER60667 ER62205 ER62205 ER62207 ER62207',
    394: 'ER61347 ER60667 ER62205 ER62205 ER62207 ER62207 ER62213 ER62213 ER62213',
    395: 'ER61347 ER60667 ER62205 ER62205 ER62207 ER62207 ER62226',
    396: 'ER61347 ER60667 ER62205 ER62205 ER62207 ER62207 ER62226 ER62231 ER62226',
    397: 'ER61347 ER60667 ER62205 ER62205 ER62207 ER62207 ER62226 ER62231 ER62226 ER62246',
    398: 'ER61347 ER60667 ER62205 ER62205 ER62207 ER62207 ER62273 ER62273',
    399: 'ER61347 ER60667 ER62205 ER62205 ER62207',
    400: 'ER61347 ER60667 ER62205 ER62205 ER62286',
    401: 'ER61347 ER60667 ER62205 ER62205 ER62286 ER62287 ER62287',
    402: 'ER61347 ER60667 ER62205 ER62205 ER62286 ER62287 ER62287 ER62293 ER62293',
    403: 'ER61347 ER60667 ER62205 ER62205 ER62286 ER62287 ER62287 ER62306',
    404: 'ER61347 ER60667 ER62205 ER62205 ER62286 ER62287 ER62287 ER62306 ER62311 ER62306',
    405: 'ER61347 ER60667 ER62205 ER62205 ER62286 ER62287 ER62287 ER62306 ER62311 ER62306 ER62326',
    406: 'ER61347 ER60667 ER62205 ER62205 ER62286 ER62287 ER62287 ER62353 ER62353',
    407: 'ER67085 ER67085',
    408: 'ER67085 ER67085 ER67086',
    409: 'ER67102 ER67102',
    410: 'ER67119 ER67119',
    411: 'ER67136 ER67136',
    412: 'ER67203 ER67204 ER67205 ER67206',
    413: 'ER67222 ER67222',
    414: 'ER67238 ER67238',
    415: 'ER67254 ER67254',
    416: 'ER67270 ER67270',
    417: 'ER67399',
    418: 'ER67399 ER67440 ER67440',
    419: 'ER67399 ER67440 ER67440 ER67441',
    420: 'ER67399 ER67457 ER67457',
    421: 'ER67399 ER67474 ER67474',
    422: 'ER67399 ER67491 ER67491',
    423: 'ER67399 ER67557 ER67558 ER67559 ER67560',
    424: 'ER67399 ER67576 ER67576',
    425: 'ER67399 ER67592 ER67592',
    426: 'ER67399 ER67608 ER67608',
    427: 'ER67399 ER67624 ER67624',
    428: 'ER67802 ER67802',
    429: 'ER67824 ER67824 ER67831 ER67831',
    430: 'ER67888 ER67888',
    431: 'ER67888 ER67888 ER67890 ER67890',
    432: 'ER67893 ER67893',
    433: 'ER67893 ER67893 ER67895 ER67895',
    434: 'ER67893 ER67893 ER67895 ER67895 ER67896 ER67896',
    435: 'ER66164 ER66165 ER66164 ER66168',
    436: 'ER66164 ER66165 ER66164 ER66168 ER67986 ER67987 ER67987',
    437: 'ER66164 ER66165 ER66164 ER66168 ER67986 ER67987 ER67987 ER67993 ER67993',
    438: 'ER66164 ER66165 ER66164 ER66168 ER67986 ER67987 ER67987 ER67993 ER67993 ER67994 ER67994',
    439: 'ER66164 ER66165 ER66164 ER66168 ER67986 ER67987 ER67987 ER67993 ER67993 ER67998 ER67998',
    440: 'ER66164 ER66165 ER66164 ER66168 ER67986 ER67987 ER67987 ER68002 ER68002',
    441: 'ER66164 ER66165 ER66164 ER66168 ER67986 ER67987 ER67987 ER68002 ER68002 ER68003 ER68003',
    442: 'ER66164 ER66165 ER66166 ER66168 ER66164 ER66168 ER67987 ER67987 ER68002 ER68002',
    443: 'ER66164 ER66165 ER66166 ER66168 ER66164 ER66168 ER67987 ER67987 ER68002 ER68002 ER68017 ER68017 ER68017',
    444: 'ER66164 ER66165 ER66166 ER66168 ER66164 ER66168 ER67987 ER67987 ER68002 ER68002 ER68019 ER68019 ER68019',
    445: 'ER66164 ER66165 ER66166 ER66164 ER66168 ER67987 ER67987 ER68002',
    446: 'ER66164 ER66165 ER66164 ER66168 ER67986',
    447: 'ER66164 ER66165 ER66164 ER66168 ER67986 ER68036 ER68036',
    448: 'ER66164 ER66165 ER66164 ER66168 ER67986 ER68036 ER68036 ER68037 ER68037',
    449: 'ER67986',
    450: 'ER67986 ER68042 ER68042',
    451: 'ER67986 ER68042 ER68042 ER68044 ER68044',
    452: 'ER67986 ER68042 ER68042 ER68044 ER68044 ER68050 ER68050 ER68050',
    453: 'ER67986 ER68042 ER68042 ER68044 ER68044 ER68063',
    454: 'ER67986 ER68042 ER68042 ER68044 ER68044 ER66935 ER66944 ER68063',
    455: 'ER67986 ER68042 ER68042 ER68044 ER68044 ER66935 ER66944 ER68063 ER68083',
    456: 'ER67986 ER68042 ER68042 ER68044 ER68044 ER66935 ER66944 ER68063 ER68096',
    457: 'ER67986 ER68042 ER68042 ER68044 ER68044 ER68110 ER68110 ER68110 ER68110',
    458: 'ER67986 ER68042 ER68042 ER68044 ER68044 ER68110 ER68110 ER68110',
    459: 'ER67986 ER68042 ER68042 ER68044',
    460: 'ER67986 ER68042 ER68042 ER68123',
    461: 'ER67986 ER68042 ER68042 ER68123 ER68124 ER68124',
    462: 'ER67986 ER68042 ER68042 ER68123 ER68124 ER68124 ER68130 ER68130 ER68130',
    463: 'ER67986 ER68042 ER68042 ER68123 ER68124 ER68124 ER68130 ER68130 ER68130 ER68130',
    464: 'ER67986 ER68042 ER68042 ER68123 ER68124 ER68124 ER68143',
    465: 'ER67986 ER68042 ER68042 ER68123 ER68124 ER68124 ER67019 ER67024 ER68143',
    466: 'ER67986 ER68042 ER68042 ER68123 ER68124 ER68124 ER67019 ER67024 ER68143 ER68163',
    467: 'ER67986 ER68042 ER68123 ER68124 ER68124 ER67019 ER67024 ER68143',
    468: 'ER67986 ER68042 ER68042 ER68123 ER68124 ER68124 ER68190 ER68190 ER68190 ER68190',
    469: 'ER67399 ER66439 ER66440 ER66439 ER66443 ER66688 ER66688',
    470: 'ER67399 ER66439 ER66440 ER66439 ER66443 ER66688 ER66688 ER68204 ER68204',
    471: 'ER67399 ER66439 ER66440 ER66439 ER66443 ER66688 ER66688 ER68204 ER68204 ER68210 ER68210',
    472: 'ER67399 ER66439 ER66440 ER66439 ER66443 ER66688 ER66688 ER68204 ER68204 ER68210 ER68210 ER68211 ER68211',
    473: 'ER67399 ER66439 ER66440 ER66439 ER66443 ER66688 ER66688 ER68204 ER68204 ER68210 ER68210 ER68211 ER68211 ER68215 ER68215',
    474: 'ER67399 ER66439 ER66440 ER66439 ER66443 ER66688 ER66688 ER68204 ER68204 ER68219 ER68219',
    475: 'ER67399 ER66439 ER66440 ER66439 ER66443 ER66688 ER66688 ER68204 ER68204 ER68219 ER68219 ER68220 ER68220',
    476: 'ER67399 ER66439 ER66440 ER66441 ER66443 ER66439 ER66443 ER68204 ER68204 ER68219 ER68219',
    477: 'ER67399 ER66439 ER66440 ER66441 ER66439 ER66443 ER68204 ER68204 ER68219 ER68219 ER68234 ER68234 ER68234',
    478: 'ER67399 ER66439 ER66440 ER66441 ER66439 ER66443 ER68204 ER68204 ER68219 ER68219',
    479: 'ER67399 ER66439 ER66440 ER66441 ER66443 ER66439 ER66443 ER68204 ER68204 ER68219 ER68219 ER68236 ER68236 ER68236',
    480: 'ER67399 ER66439 ER66440 ER66441 ER66439 ER66443 ER68204 ER68204',
    481: 'ER67399 ER66439 ER66440 ER66439 ER66443 ER66688 ER66688 ER68253 ER68253',
    482: 'ER67399 ER66439 ER66440 ER66439 ER66443 ER66688 ER66688 ER68253 ER68253 ER68254 ER68254',
    483: 'ER67399 ER66688',
    484: 'ER67399 ER68203 ER68259 ER68259',
    485: 'ER67399 ER66688 ER68259 ER68259',
    486: 'ER67399 ER66688 ER68259 ER68259 ER68261 ER68261',
    487: 'ER67399 ER66688 ER68259 ER68259 ER68261 ER68261 ER68267 ER68267 ER68267',
    488: 'ER67399 ER66688 ER68259 ER68259 ER68261 ER68261 ER68280',
    489: 'ER67399 ER66688 ER68259 ER68259 ER68261 ER68261 ER68280 ER68285 ER68280',
    490: 'ER67399 ER66688 ER68259 ER68259 ER68261 ER68261 ER68280 ER68285 ER68280 ER68300',
    491: 'ER67399 ER66688 ER68259 ER68259 ER68261 ER68261 ER68327 ER68327',
    492: 'ER67399 ER66688 ER68259 ER68259 ER68261',
    493: 'ER67399 ER66688 ER68259 ER68259 ER68340',
    494: 'ER67399 ER66688 ER68259 ER68259 ER68340 ER68341 ER68341',
    495: 'ER67399 ER66688 ER68259 ER68259 ER68340 ER68341 ER68341 ER68347 ER68347',
    496: 'ER67399 ER66688 ER68259 ER68259 ER68340 ER68341 ER68341 ER68360',
    497: 'ER67399 ER66688 ER68259 ER68259 ER68340 ER68341 ER68341 ER68360 ER68365 ER68360',
    498: 'ER67399 ER66688 ER68259 ER68259 ER68340 ER68341 ER68341 ER68360 ER68365 ER68360 ER68380',
    499: 'ER67399 ER66688 ER68259 ER68259 ER68340 ER68341 ER68341 ER68407 ER68407',
    500: 'ER73108 ER73108',
    501: 'ER73108 ER73108 ER73109',
    502: 'ER73125 ER73125',
    503: 'ER73142 ER73142',
    504: 'ER73159 ER73159',
    505: 'ER73226 ER73227 ER73228 ER73229',
    506: 'ER73245 ER73245',
    507: 'ER73261 ER73261',
    508: 'ER73277 ER73277',
    509: 'ER73293 ER73293',
    510: 'ER73422',
    511: 'ER73422 ER73463 ER73463',
    512: 'ER73422 ER73463 ER73463 ER73464',
    513: 'ER73422 ER73480 ER73480',
    514: 'ER73422 ER73497 ER73497',
    515: 'ER73422 ER73514 ER73514',
    516: 'ER73422 ER73580 ER73581 ER73582 ER73583',
    517: 'ER73422 ER73599 ER73599',
    518: 'ER73422 ER73615 ER73615',
    519: 'ER73422 ER73631 ER73631',
    520: 'ER73422 ER73647 ER73647',
    521: 'ER73825 ER73825',
    522: 'ER73847 ER73853 ER73847 ER73853 ER73859 ER73859',
    523: 'ER73916 ER73916',
    524: 'ER73916 ER73916 ER73918 ER73918',
    525: 'ER73921 ER73921',
    526: 'ER73921 ER73921 ER73923 ER73923',
    527: 'ER73921 ER73921 ER73923 ER73923 ER73924 ER73924',
    528: 'ER74014',
    529: 'ER74014 ER74015 ER74015',
    530: 'ER74014 ER74015 ER74015 ER74016 ER74016',
    531: 'ER74014 ER74015 ER74015 ER74021 ER74021',
    532: 'ER74014 ER74015 ER74015 ER74021 ER74021 ER74022 ER74022',
    533: 'ER74014 ER74015 ER74015 ER74021 ER74021 ER74026 ER74026',
    534: 'ER74014 ER74015 ER74015 ER74030 ER74030',
    535: 'ER74014 ER74015 ER74015 ER74030 ER74030 ER74031 ER74031',
    536: 'ER74014 ER74015 ER74015 ER74042 ER74042 ER74042',
    537: 'ER74014 ER74015 ER74015 ER74042 ER74042 ER74042 ER74043 ER74043',
    538: 'ER74014 ER74014',
    539: 'ER74014 ER74014 ER74058 ER74058',
    540: 'ER74062 ER74014 ER74014 ER74058 ER74058 ER74059 ER74059',
    541: 'ER74060 ER74060 ER74014 ER74014 ER74058 ER74058 ER74059 ER74059',
    542: 'ER74060 ER74062 ER74060 ER74062 ER74014 ER74014 ER74058 ER74058 ER74059 ER74059',
    543: 'ER74014 ER74064 ER74064',
    544: 'ER74014 ER74064 ER74064 ER74066 ER74066',
    545: 'ER74014 ER74064 ER74064 ER74066 ER74066 ER74072 ER74072 ER74072',
    546: 'ER74014 ER74064 ER74064 ER74066 ER74066 ER74085',
    547: 'ER74014 ER74064 ER74064 ER74066 ER74066 ER72939 ER72948 ER74085',
    548: 'ER74014 ER74064 ER74064 ER74066 ER74066 ER72939 ER72948 ER74085 ER74103',
    549: 'ER74014 ER74064 ER74064 ER74066 ER74066 ER72939 ER72948 ER74085 ER74116',
    550: 'ER74014 ER74064 ER74064 ER74066 ER74066 ER74130 ER74130 ER74130 ER74130',
    551: 'ER74014 ER74064 ER74064 ER74066 ER74066 ER74130 ER74130 ER74130',
    552: 'ER74014 ER74064 ER74064 ER74066',
    553: 'ER74014 ER74064 ER74064 ER74143',
    554: 'ER74014 ER74064 ER74064 ER74143 ER74144 ER74144',
    555: 'ER74014 ER74064 ER74064 ER74143 ER74144 ER74144 ER74150 ER74150 ER74150',
    556: 'ER74014 ER74064 ER74064 ER74143 ER74144 ER74144 ER74150 ER74150 ER74150 ER74150',
    557: 'ER74014 ER74064 ER74064 ER74143 ER74144 ER74144 ER74163',
    558: 'ER74014 ER74064 ER74064 ER74143 ER74144 ER74144 ER73042 ER73047 ER74163',
    559: 'ER74014 ER74064 ER74064 ER74143 ER74144 ER74144 ER73042 ER73047 ER74163 ER74181',
    560: 'ER74014 ER74064 ER74143 ER74144 ER74144 ER73042 ER73047 ER74163',
    561: 'ER74014 ER74064 ER74064 ER74143 ER74144 ER74144 ER74208 ER74208 ER74208 ER74208',
    562: 'ER73422 ER74221',
    563: 'ER73422 ER74221 ER74222 ER74222',
    564: 'ER73422 ER74221 ER74222 ER74222 ER74223 ER74223',
    565: 'ER73422 ER74221 ER74222 ER74222 ER74228 ER74228',
    566: 'ER73422 ER74221 ER74222 ER74222 ER74228 ER74228 ER74229 ER74229',
    567: 'ER73422 ER74221 ER74222 ER74222 ER74228 ER74228 ER74233 ER74233',
    568: 'ER73422 ER74221 ER74222 ER74222 ER74237 ER74237',
    569: 'ER73422 ER74221 ER74222 ER74222 ER74237 ER74237 ER74238 ER74238',
    570: 'ER73422 ER74221 ER74222 ER74222 ER74249 ER74249 ER74249',
    571: 'ER73422 ER74221 ER74222 ER74222 ER74249 ER74249 ER74249 ER74250 ER74250',
    572: 'ER73422 ER74221 ER74221',
    573: 'ER73422 ER74221 ER74221 ER74265 ER74265',
    574: 'ER74269 ER73422 ER74221 ER74221 ER74265 ER74265 ER74266 ER74266',
    575: 'ER74267 ER74267 ER73422 ER74221 ER74221 ER74265 ER74265 ER74266 ER74266',
    576: 'ER74267 ER74269 ER74267 ER74269 ER73422 ER74221 ER74221 ER74265 ER74265 ER74266 ER74266',
    577: 'ER73422 ER74221 ER74271 ER74271',
    578: 'ER73422 ER74221 ER74271 ER74271 ER74273 ER74273',
    579: 'ER73422 ER74221 ER74271 ER74271 ER74273 ER74273 ER74279 ER74279 ER74279',
    580: 'ER73422 ER74221 ER74271 ER74271 ER74273 ER74273 ER74292',
    581: 'ER73422 ER74221 ER74271 ER74271 ER74273 ER74273 ER74292 ER74297 ER74292',
    582: 'ER73422 ER74221 ER74271 ER74271 ER74273 ER74273 ER74292 ER74297 ER74292 ER74310',
    583: 'ER73422 ER74221 ER74271 ER74271 ER74273 ER74273 ER74337 ER74337',
    584: 'ER73422 ER74221 ER74271 ER74271 ER74273',
    585: 'ER73422 ER74221 ER74271 ER74271 ER74350',
    586: 'ER73422 ER74221 ER74271 ER74271 ER74350 ER74351 ER74351',
    587: 'ER73422 ER74221 ER74271 ER74271 ER74350 ER74351 ER74351 ER74357 ER74357',
    588: 'ER73422 ER74221 ER74271 ER74271 ER74350 ER74351 ER74351 ER74370',
    589: 'ER73422 ER74221 ER74271 ER74271 ER74350 ER74351 ER74351 ER74370 ER74375 ER74370',
    590: 'ER73422 ER74221 ER74271 ER74271 ER74350 ER74351 ER74351 ER74370 ER74375 ER74370 ER74388',
    591: 'ER73422 ER74221 ER74271 ER74271 ER74350 ER74351 ER74351 ER74415 ER74415',
    592: 'ER79205 ER79205',
    593: 'ER79205 ER79205 ER79206',
    594: 'ER79222 ER79222',
    595: 'ER79239 ER79239',
    596: 'ER79256 ER79256',
    597: 'ER79322 ER79323 ER79324 ER79325',
    598: 'ER79341 ER79341',
    599: 'ER79357 ER79357',
    600: 'ER79373 ER79373',
    601: 'ER79389 ER79389',
    602: 'ER79524',
    603: 'ER79524 ER79585 ER79585',
    604: 'ER79524 ER79585 ER79585 ER79586',
    605: 'ER79524 ER79602 ER79602',
    606: 'ER79524 ER79619 ER79619',
    607: 'ER79524 ER79636 ER79636',
    608: 'ER79524 ER79701 ER79702 ER79703 ER79704',
    609: 'ER79524 ER79720 ER79720',
    610: 'ER79524 ER79736 ER79736',
    611: 'ER79524 ER79752 ER79752',
    612: 'ER79524 ER79768 ER79768',
    613: 'ER79947 ER79947',
    614: 'ER79969 ER79975 ER79969 ER79975 ER79981 ER79981',
    615: 'ER80038 ER80038',
    616: 'ER80038 ER80038 ER80040 ER80040',
    617: 'ER80043 ER80043',
    618: 'ER80043 ER80043 ER80045 ER80045',
    619: 'ER80043 ER80043 ER80045 ER80045 ER80046 ER80046',
    620: 'ER80137',
    621: 'ER80137 ER80138 ER80138',
    622: 'ER80137 ER80138 ER80138 ER80139 ER80139',
    623: 'ER80137 ER80138 ER80138 ER80144 ER80144',
    624: 'ER80137 ER80138 ER80138 ER80144 ER80144 ER80145 ER80145',
    625: 'ER80137 ER80138 ER80138 ER80144 ER80144 ER80149 ER80149',
    626: 'ER80137 ER80138 ER80138 ER80153 ER80153',
    627: 'ER80137 ER80138 ER80138 ER80153 ER80153 ER80154 ER80154',
    628: 'ER80137 ER80138 ER80138 ER80165 ER80165 ER80165',
    629: 'ER80137 ER80138 ER80138 ER80165 ER80165 ER80165 ER80166 ER80166',
    630: 'ER80137 ER80137',
    631: 'ER80137 ER80137 ER80180 ER80180',
    632: 'ER80184 ER80137 ER80137 ER80180 ER80180 ER80181 ER80181',
    633: 'ER80182 ER80182 ER80137 ER80137 ER80180 ER80180 ER80181 ER80181',
    634: 'ER80182 ER80184 ER80182 ER80184 ER80137 ER80137 ER80180 ER80180 ER80181 ER80181',
    635: 'ER80137 ER80186 ER80186',
    636: 'ER80137 ER80186 ER80186 ER80188 ER80188',
    637: 'ER80137 ER80186 ER80186 ER80188 ER80188 ER80194 ER80194 ER80194',
    638: 'ER80137 ER80186 ER80186 ER80188 ER80188 ER80207',
    639: 'ER80137 ER80186 ER80186 ER80188 ER80188 ER79016 ER79025 ER80207',
    640: 'ER80137 ER80186 ER80186 ER80188 ER80188 ER79016 ER79025 ER80207 ER80225',
    641: 'ER80137 ER80186 ER80186 ER80188 ER80188 ER79016 ER79025 ER80207 ER80238',
    642: 'ER80137 ER80186 ER80186 ER80188 ER80188 ER80252 ER80252 ER80252 ER80252',
    643: 'ER80137 ER80186 ER80186 ER80188 ER80188 ER80252 ER80252 ER80252',
    644: 'ER80137 ER80186 ER80186 ER80188',
    645: 'ER80137 ER80186 ER80186 ER80265',
    646: 'ER80137 ER80186 ER80186 ER80265 ER80266 ER80266',
    647: 'ER80137 ER80186 ER80186 ER80265 ER80266 ER80266 ER80272 ER80272 ER80272',
    648: 'ER80137 ER80186 ER80186 ER80265 ER80266 ER80266 ER80272 ER80272 ER80272 ER80272',
    649: 'ER80137 ER80186 ER80186 ER80265 ER80266 ER80266 ER80285',
    650: 'ER80137 ER80186 ER80186 ER80265 ER80266 ER80266 ER79119 ER79124 ER80285',
    651: 'ER80137 ER80186 ER80186 ER80265 ER80266 ER80266 ER79119 ER79124 ER80285 ER80303',
    652: 'ER80137 ER80186 ER80265 ER80266 ER80266 ER79119 ER79124 ER80285',
    653: 'ER80137 ER80186 ER80186 ER80265 ER80266 ER80266 ER80330 ER80330 ER80330 ER80330',
    654: 'ER79524 ER80343',
    655: 'ER79524 ER80343 ER80344 ER80344',
    656: 'ER79524 ER80343 ER80344 ER80344 ER80345 ER80345',
    657: 'ER79524 ER80343 ER80344 ER80344 ER80350 ER80350',
    658: 'ER79524 ER80343 ER80344 ER80344 ER80350 ER80350 ER80351 ER80351',
    659: 'ER79524 ER80343 ER80344 ER80344 ER80350 ER80350 ER80355 ER80355',
    660: 'ER79524 ER80343 ER80344 ER80344 ER80359 ER80359',
    661: 'ER79524 ER80343 ER80344 ER80344 ER80359 ER80359 ER80360 ER80360',
    662: 'ER79524 ER80343 ER80344 ER80344 ER80371 ER80371 ER80371',
    663: 'ER79524 ER80343 ER80344 ER80344 ER80371 ER80371 ER80371 ER80372 ER80372',
    664: 'ER79524 ER80343 ER80343',
    665: 'ER79524 ER80343 ER80343 ER80386 ER80386',
    666: 'ER80390 ER79524 ER80343 ER80343 ER80386 ER80386 ER80387 ER80387',
    667: 'ER80388 ER80388 ER79524 ER80343 ER80343 ER80386 ER80386 ER80387 ER80387',
    668: 'ER80388 ER80390 ER80388 ER80390 ER79524 ER80343 ER80343 ER80386 ER80386 ER80387 ER80387',
    669: 'ER79524 ER80343 ER80392 ER80392',
    670: 'ER79524 ER80343 ER80392 ER80392 ER80394 ER80394',
    671: 'ER79524 ER80343 ER80392 ER80392 ER80394 ER80394 ER80400 ER80400 ER80400',
    672: 'ER79524 ER80343 ER80392 ER80392 ER80394 ER80394 ER80413',
    673: 'ER79524 ER80343 ER80392 ER80392 ER80394 ER80394 ER80413 ER80418 ER80413',
    674: 'ER79524 ER80343 ER80392 ER80392 ER80394 ER80394 ER80413 ER80418 ER80413 ER80431',
    675: 'ER79524 ER80343 ER80392 ER80392 ER80394 ER80394 ER80458 ER80458',
    676: 'ER79524 ER80343 ER80392 ER80392 ER80394',
    677: 'ER79524 ER80343 ER80392 ER80392 ER80471',
    678: 'ER79524 ER80343 ER80392 ER80392 ER80471 ER80472 ER80472',
    679: 'ER79524 ER80343 ER80392 ER80392 ER80471 ER80472 ER80472 ER80478 ER80478',
    680: 'ER79524 ER80343 ER80392 ER80392 ER80471 ER80472 ER80472 ER80491',
    681: 'ER79524 ER80343 ER80392 ER80392 ER80471 ER80472 ER80472 ER80491 ER80496 ER80491',
    682: 'ER79524 ER80343 ER80392 ER80392 ER80471 ER80472 ER80472 ER80491 ER80496 ER80491 ER80509',
    683: 'ER79524 ER80343 ER80392 ER80392 ER80471 ER80472 ER80472 ER80536 ER80536',
    684: 'ER83180 ER83180',
    685: 'ER83180 ER83180 ER83181',
    686: 'ER83197 ER83197',
    687: 'ER83214 ER83214',
    688: 'ER83231 ER83231',
    689: 'ER83297 ER83298 ER83299 ER83300',
    690: 'ER83316 ER83316',
    691: 'ER83332 ER83332',
    692: 'ER83348 ER83348',
    693: 'ER83364 ER83364',
    694: 'ER83493',
    695: 'ER83493 ER83554 ER83554',
    696: 'ER83493 ER83554 ER83554 ER83555',
    697: 'ER83493 ER83571 ER83571',
    698: 'ER83493 ER83588 ER83588',
    699: 'ER83493 ER83605 ER83605',
    700: 'ER83493 ER83670 ER83671 ER83672 ER83673',
    701: 'ER83493 ER83689 ER83689',
    702: 'ER83493 ER83705 ER83705',
    703: 'ER83493 ER83721 ER83721',
    704: 'ER83493 ER83737 ER83737',
    705: 'ER83916 ER83916',
    706: 'ER83939 ER83945 ER83939 ER83945 ER83951 ER83951',
    707: 'ER84008 ER84008',
    708: 'ER84008 ER84008 ER84010 ER84010',
    709: 'ER84013 ER84013',
    710: 'ER84013 ER84013 ER84015 ER84015',
    711: 'ER84013 ER84013 ER84015 ER84015 ER84016 ER84016',
    712: 'ER84107',
    713: 'ER84107 ER84108 ER84108',
    714: 'ER84107 ER84108 ER84108 ER84109 ER84109',
    715: 'ER84107 ER84108 ER84108 ER84114 ER84114',
    716: 'ER84107 ER84108 ER84108 ER84114 ER84114 ER84115 ER84115',
    717: 'ER84107 ER84108 ER84108 ER84114 ER84114 ER84119 ER84119',
    718: 'ER84107 ER84108 ER84108 ER84123 ER84123',
    719: 'ER84107 ER84108 ER84108 ER84123 ER84123 ER84124 ER84124',
    720: 'ER84107 ER84108 ER84108 ER84135 ER84135 ER84135',
    721: 'ER84107 ER84108 ER84108 ER84135 ER84135 ER84135 ER84136 ER84136',
    722: 'ER84107 ER84107',
    723: 'ER84107 ER84107 ER84150 ER84150',
    724: 'ER84154 ER84107 ER84107 ER84150 ER84150 ER84151 ER84151',
    725: 'ER84152 ER84152 ER84107 ER84107 ER84150 ER84150 ER84151 ER84151',
    726: 'ER84152 ER84154 ER84152 ER84154 ER84107 ER84107 ER84150 ER84150 ER84151 ER84151',
    727: 'ER84107 ER84156 ER84156',
    728: 'ER84107 ER84156 ER84156 ER84158 ER84158',
    729: 'ER84107 ER84156 ER84156 ER84158 ER84158 ER84164 ER84164 ER84164',
    730: 'ER84107 ER84156 ER84156 ER84158 ER84158 ER84177',
    731: 'ER84107 ER84156 ER84156 ER84158 ER84158 ER83009 ER83018 ER84177',
    732: 'ER84107 ER84156 ER84156 ER84158 ER84158 ER83009 ER83018 ER84177 ER84195',
    733: 'ER84107 ER84156 ER84156 ER84158 ER84158 ER83009 ER83018 ER84177 ER84208',
    734: 'ER84107 ER84156 ER84156 ER84158 ER84158 ER84222 ER84222 ER84222 ER84222',
    735: 'ER84107 ER84156 ER84156 ER84158 ER84158 ER84222 ER84222 ER84222',
    736: 'ER84107 ER84156 ER84156 ER84158',
    737: 'ER84107 ER84156 ER84156 ER84235',
    738: 'ER84107 ER84156 ER84156 ER84235 ER84236 ER84236',
    739: 'ER84107 ER84156 ER84156 ER84235 ER84236 ER84236 ER84242 ER84242 ER84242',
    740: 'ER84107 ER84156 ER84156 ER84235 ER84236 ER84236 ER84242 ER84242 ER84242 ER84242',
    741: 'ER84107 ER84156 ER84156 ER84235 ER84236 ER84236 ER84255',
    742: 'ER84107 ER84156 ER84156 ER84235 ER84236 ER84236 ER83094 ER83099 ER84255',
    743: 'ER84107 ER84156 ER84156 ER84235 ER84236 ER84236 ER83094 ER83099 ER84255 ER84273',
    744: 'ER84107 ER84156 ER84235 ER84236 ER84236 ER83094 ER83099 ER84255',
    745: 'ER84107 ER84156 ER84156 ER84235 ER84236 ER84236 ER84300 ER84300 ER84300 ER84300',
    746: 'ER83493 ER84313',
    747: 'ER83493 ER84313 ER84314 ER84314',
    748: 'ER83493 ER84313 ER84314 ER84314 ER84315 ER84315',
    749: 'ER83493 ER84313 ER84314 ER84314 ER84320 ER84320',
    750: 'ER83493 ER84313 ER84314 ER84314 ER84320 ER84320 ER84321 ER84321',
    751: 'ER83493 ER84313 ER84314 ER84314 ER84320 ER84320 ER84325 ER84325',
    752: 'ER83493 ER84313 ER84314 ER84314 ER84329 ER84329',
    753: 'ER83493 ER84313 ER84314 ER84314 ER84329 ER84329 ER84330 ER84330',
    754: 'ER83493 ER84313 ER84314 ER84314 ER84341 ER84341 ER84341',
    755: 'ER83493 ER84313 ER84314 ER84314 ER84341 ER84341 ER84341 ER84342 ER84342',
    756: 'ER83493 ER84313 ER84313',
    757: 'ER83493 ER84313 ER84313 ER84356 ER84356',
    758: 'ER84360 ER83493 ER84313 ER84313 ER84356 ER84356 ER84357 ER84357',
    759: 'ER84358 ER84358 ER83493 ER84313 ER84313 ER84356 ER84356 ER84357 ER84357',
    760: 'ER84358 ER84360 ER84358 ER84360 ER83493 ER84313 ER84313 ER84356 ER84356 ER84357 ER84357',
    761: 'ER83493 ER84313 ER84362 ER84362',
    762: 'ER83493 ER84313 ER84362 ER84362 ER84364 ER84364',
    763: 'ER83493 ER84313 ER84362 ER84362 ER84364 ER84364 ER84370 ER84370 ER84370',
    764: 'ER83493 ER84313 ER84362 ER84362 ER84364 ER84364 ER84383',
    765: 'ER83493 ER84313 ER84362 ER84362 ER84364 ER84364 ER84383 ER84388 ER84383',
    766: 'ER83493 ER84313 ER84362 ER84362 ER84364 ER84364 ER84383 ER84388 ER84383 ER84401',
    767: 'ER83493 ER84313 ER84362 ER84362 ER84364 ER84364 ER84428 ER84428',
    768: 'ER83493 ER84313 ER84362 ER84362 ER84364',
    769: 'ER83493 ER84313 ER84362 ER84362 ER84441',
    770: 'ER83493 ER84313 ER84362 ER84362 ER84441 ER84442 ER84442',
    771: 'ER83493 ER84313 ER84362 ER84362 ER84441 ER84442 ER84442 ER84448 ER84448',
    772: 'ER83493 ER84313 ER84362 ER84362 ER84441 ER84442 ER84442 ER84461',
    773: 'ER83493 ER84313 ER84362 ER84362 ER84441 ER84442 ER84442 ER84461 ER84466 ER84461',
    774: 'ER83493 ER84313 ER84362 ER84362 ER84441 ER84442 ER84442 ER84461 ER84466 ER84461 ER84479',
    775: 'ER83493 ER84313 ER84362 ER84362 ER84441 ER84442 ER84442 ER84506 ER84506',
}

_DEFINITIONS = {
    0: ('family', 0, 'interview', 'identifier', '1975 INT #'),
    1: ('hw', 0, 'ssi', 'annual dollars', 'H+W SSI'),
    2: ('ofum', 0, 'ssi', 'annual dollars', 'SSI OF OTHERS'),
    3: ('head', 0, 'ssi_included_in_welfare', 'code', 'WTR ADC WAS SSI'),
    4: ('head', 0, 'ssi_included_in_ss', 'code', 'WTR SOC SEC WAS SSI'),
    5: ('ofum', 0, 'ssi_receipt', 'code', 'WTR OTRS HAD SSI'),
    6: ('hw', 0, 'ssi_bracket', 'code', 'HD SUPP SECUR BKT'),
    7: ('family', 0, 'interview', 'identifier', '1976 ID NUMBER'),
    8: ('hw', 0, 'ssi', 'annual dollars', 'HD  SUPPLE SECURIT  H11K'),
    9: ('ofum', 0, 'ssi', 'annual dollars', 'SSI Y OTHERS      H28H38'),
    10: ('head', 0, 'ssi_included_in_ss', 'code', 'SOC SEC INCL SSI     H18'),
    11: ('family', 0, 'interview', 'identifier', '1977 ID'),
    12: ('hw', 0, 'ssi', 'annual dollars', 'H+W 1976 SSI'),
    13: ('ofum', 0, 'ssi', 'annual dollars', 'OTH 76 SSI $'),
    14: ('family', 0, 'interview', 'identifier', '1978 ID'),
    15: ('hw', 0, 'ssi', 'annual dollars', 'H+W 1977 SSI'),
    16: ('ofum', 0, 'ssi', 'annual dollars', 'OTH 1977 SSI'),
    17: ('family', 0, 'interview', 'identifier', '1979 ID'),
    18: ('hw', 0, 'ssi', 'annual dollars', 'H+W 1978 SSI'),
    19: ('ofum', 0, 'ssi', 'annual dollars', 'OTH 1978 SSI'),
    20: ('family', 0, 'interview', 'identifier', '1980 INTERVIEW NUMBER'),
    21: ('hw', 0, 'ssi', 'annual dollars', 'H+W 1979 SSI'),
    22: ('ofum', 0, 'ssi', 'annual dollars', 'OTH 1979 SSI'),
    23: ('head', 0, 'ssi_receipt_checkpoint', 'code', 'K14 HEAD 65 OR OLDER'),
    24: ('family', 0, 'interview', 'identifier', '1981 INTERVIEW NUMBER'),
    25: ('hw', 0, 'ssi', 'annual dollars', 'H+W 1980 SSI'),
    26: ('ofum', 0, 'ssi', 'annual dollars', 'OTR 1980 SSI'),
    27: ('family', 0, 'interview', 'identifier', '1982 INTERVIEW NUMBER'),
    28: ('hw', 0, 'ssi', 'annual dollars', 'H+W 1981 SSI'),
    29: ('ofum', 0, 'ssi', 'annual dollars', 'OTR 1981 SSI'),
    30: ('family', 0, 'interview', 'identifier', '1983 INTERVIEW NUMBER'),
    31: ('hw', 0, 'ssi', 'annual dollars', 'H+W 1982 SSI'),
    32: ('ofum', 0, 'ssi', 'annual dollars', 'OTR 1982 SSI'),
    33: ('family', 0, 'interview', 'identifier', '1984 INTERVIEW NUMBER'),
    34: ('hw', 0, 'business_asset', 'annual dollars', 'ASSET PART BUS Y 1983'),
    35: ('head', 0, 'rent_months', 'months', 'HD #MO RECD RENT 1983'),
    36: ('head', 0, 'rent', 'annual dollars', 'HD RENT 1983'),
    37: ('head', 0, 'dividends_interest_trusts_months', 'months', 'HD #MO RECD INT/DIV 83'),
    38: ('head', 0, 'dividends_interest_trusts', 'annual dollars', 'HD INT/DIVIDENDS 1983'),
    39: ('wife', 0, 'other_assets', 'annual dollars', 'WF 1983 OTHER ASSET Y'),
    40: ('hw', 0, 'ssi_months', 'months', 'H+W #MO RECEIVE SSI 83'),
    41: ('hw', 0, 'ssi', 'annual dollars', 'H+W 1983 SSI'),
    42: ('hw', 0, 'ss_months', 'months', 'H+W #MO RECD SOC SEC 83'),
    43: ('hw', 0, 'ss', 'annual dollars', 'H+W 1983 SOCIAL SECURITY'),
    44: ('hw', 0, 'ss_type', 'code', 'H+W TYPE SOC SEC 1983'),
    45: ('head', 0, 'va_pension_months', 'months', 'HD #MO REC VA PENSION 83'),
    46: ('head', 0, 'va_pension', 'annual dollars', 'HD 1983 VA PENSION'),
    47: ('head', 0, 'retirement_annuities_months', 'months', 'HD #MO RECD OTR RET 83'),
    48: ('head', 0, 'retirement_annuities', 'annual dollars', 'HD OTHER RETIREMENT 1983'),
    49: ('head', 0, 'pensions_received', 'code', 'HD # OTR PENS RECD 1983'),
    50: ('ofum', 0, 'asset', 'annual dollars', 'OFUM 1983 ASSET Y'),
    51: ('ofum', 0, 'ssi', 'annual dollars', 'OFUM 1983 SSI'),
    52: ('ofum', 0, 'ss', 'annual dollars', 'OFUM 1983 SOC SECURITY'),
    53: ('ofum', 0, 'va_pension', 'annual dollars', 'OFUM 1983 VA PAYMENTS'),
    54: ('ofum', 0, 'retirement_annuities', 'annual dollars', 'OFUM 1983 OTR RETIREMENT'),
    55: ('head', 0, 'coverage', 'code', 'C29 HV PEN/RET NOW?(H-E)'),
    56: ('head', 0, 'participation_years', 'years', 'C30 #YR INC IN PEN(HD-E)'),
    57: ('head', 0, 'future_eligibility', 'code', 'C31 HAV PEN/RET LTR(H-E)'),
    58: ('head', 0, 'years_to_eligibility', 'years', 'C32 #YR TILL HAVE(HD-E)'),
    59: ('head', 0, 'vesting', 'code', 'C33 PEN/RET VESTED?(H-E)'),
    60: ('head', 0, 'years_to_vesting', 'years', 'C34 #YR TILL VEST(HD-E)'),
    61: ('head', 0, 'employee_contributes', 'code', 'C36 CONTRIB TO PEN?(H-E)'),
    62: ('head', 0, 'required', 'code', 'C37 REQ TO CONTRIB?(H-E)'),
    63: ('head', 0, 'required_percent', 'percent', 'C38 PPAY REQ CONTRB(H-E)'),
    64: ('head', 0, 'required_response', 'code', 'C38 TYPE CONTRB REQ(H-E)'),
    65: ('head', 0, 'voluntary', 'code', 'C39 MAK VOL CONTRB?(H-E)'),
    66: ('head', 0, 'voluntary_percent', 'percent', 'C40 P CONTRB VOLUN(H-E)'),
    67: ('head', 0, 'voluntary_response', 'code', 'C40 TYPE VOL CONTRB(H-E)'),
    68: ('head', 0, 'current_type', 'code', 'C41 BEN FORML/ACUM?(H-E)'),
    69: ('head', 0, 'employer_contributes', 'code', 'C42 EMPLYR CONTRIB?(H-E)'),
    70: ('head', 0, 'employer_percent', 'percent', 'C43 P EMPLYR CONTRB(H-E)'),
    71: ('head', 0, 'employer_response', 'code', 'C43 WTR $ $  OR P (HD-E)'),
    72: ('head', 0, 'employer_benefit_age', 'years', 'C44 AGE REC RET BEN(H-E)'),
    73: ('head', 0, 'current_amount', 'dollars', 'C45 TOT $ $  IN ACCT(HD-E)'),
    74: ('head', 0, 'exit_access_amount', 'dollars', 'C46 TOT $ $  AVAIL NOW H-E'),
    75: ('head', 0, 'full_benefit_formula', 'code', 'C48 FORML REC FL BEN H-E'),
    76: ('head', 0, 'full_age', 'years', 'C49 AGE REC FUL BEN(H-E)'),
    77: ('head', 0, 'full_service_years', 'years', 'C50 #YR REC FUL BEN(H-E)'),
    78: ('head', 0, 'full_other', 'code', 'C51A OT ANS-FUL BEN(H-E)'),
    79: ('head', 0, 'partial_early', 'code', 'C52 REC PART BEN?(HD-E)'),
    80: ('head', 0, 'partial_benefit_formula', 'code', 'C53 WHN REC PT BEN(H-E)'),
    81: ('head', 0, 'partial_age', 'years', 'C54 AGE REC PT BEN(H-E)'),
    82: ('head', 0, 'partial_service_years', 'years', 'C55 #YR REC PT BEN(H-E)'),
    83: ('head', 0, 'partial_other', 'code', 'C56A OT ANS-PT BEN(H-E)'),
    84: ('head', 0, 'expected_age', 'years', 'C57 AGE REC BEN(HD-E)'),
    85: ('head', 0, 'can_estimate', 'code', 'C58 EST AMT OF PEN?(H-E)'),
    86: ('head', 0, 'expected_annual', 'annual dollars', 'C59 ANN $ $  AMT PEN(HD-E)'),
    87: ('head', 0, 'expected_percent', 'percent', 'C59 PEN AS P PAY(HD-E)'),
    88: ('head', 0, 'expected_lump_sum', 'dollars', 'C59 PEN AS LUMP SUM(H-E)'),
    89: ('head', 0, 'tax_deferred', 'code', 'C62 HAV TAX-DEF PLN(H-E)'),
    90: ('head', 0, 'second_employer_contributes', 'code', 'C63 EMPLYR CONTRIB?(H-E)'),
    91: ('head', 0, 'second_employer_percent', 'percent', 'C64 P EMPLYR CONTRB(H-E)'),
    92: ('head', 0, 'second_employer_response', 'code', 'C64 WTR AMT OR P (HD-E)'),
    93: ('head', 0, 'other_job_pension_at_65', 'code', 'C145 ELIG OTHER PENSION?'),
    94: ('head', 0, 'unemployed_other_pension_at_65', 'code', 'D61 ELIG OTHER PENSION?'),
    95: ('wife', 0, 'coverage', 'code', 'F26 PEN/RET NOW?   (W-E)'),
    96: ('wife', 0, 'participation_years', 'years', 'F27 #YR INC IN PEN(WF-E)'),
    97: ('wife', 0, 'future_eligibility', 'code', 'F28 PEN/RET LTR    (W-E)'),
    98: ('wife', 0, 'years_to_eligibility', 'years', 'F29 #YRS TIL HAVE(WF-E)'),
    99: ('wife', 0, 'vesting', 'code', 'F30 PEN/RET VESTED?(W-E)'),
    100: ('wife', 0, 'years_to_vesting', 'years', 'F31 #YR TILL VEST(WF-E)'),
    101: ('wife', 0, 'employee_contributes', 'code', 'F33 CONTRIB TO PEN?(W-E)'),
    102: ('wife', 0, 'required', 'code', 'F34 REQ TO CONTRIB?(W-E)'),
    103: ('wife', 0, 'required_percent', 'percent', 'F35 PPAY REQ CONTRB(W-E)'),
    104: ('wife', 0, 'required_response', 'code', 'F35 TYPE CONTRB REQ(W-E)'),
    105: ('wife', 0, 'voluntary', 'code', 'F36 MAKE VOL CONTR?(W-E)'),
    106: ('wife', 0, 'voluntary_percent', 'percent', 'F37 P CONTRB VOLUN (W-E)'),
    107: ('wife', 0, 'voluntary_response', 'code', 'F37 TYPE VOL CONTRB(W-E)'),
    108: ('wife', 0, 'current_type', 'code', 'F38 BEN FORML/ACUM?(W-E)'),
    109: ('wife', 0, 'employer_contributes', 'code', 'F39 EMPLYR CONTRIB?(W-E)'),
    110: ('wife', 0, 'employer_percent', 'percent', 'F40 P EMPLYR CONTRB(W-E)'),
    111: ('wife', 0, 'employer_response', 'code', 'F40 WTR AMT OR P (W-E)'),
    112: ('wife', 0, 'employer_benefit_age', 'years', 'F41 AGE REC EMP BEN(W-E)'),
    113: ('wife', 0, 'current_amount', 'dollars', 'F42 TOT AMT IN ACCT(W-E)'),
    114: ('wife', 0, 'exit_access_amount', 'dollars', 'F43 TOT AMT AVAIL NOW-WE'),
    115: ('wife', 0, 'full_benefit_formula', 'code', 'F45 WHEN REC FULL BEN?-W'),
    116: ('wife', 0, 'full_age', 'years', 'F46 AGE REC FUL BEN(W-E)'),
    117: ('wife', 0, 'full_service_years', 'years', 'F47 #YR REC FUL BEN(W-E)'),
    118: ('wife', 0, 'full_other', 'code', 'F48A WF OTR ANS-FUL BEN'),
    119: ('wife', 0, 'partial_early', 'code', 'F49 REC PART BEN?(WF-E)'),
    120: ('wife', 0, 'partial_benefit_formula', 'code', 'F50 WHEN REC PT BEN(W-E)'),
    121: ('wife', 0, 'partial_age', 'years', 'F51 AGE REC PT BEN(W-E)'),
    122: ('wife', 0, 'partial_service_years', 'years', 'F52 #YR REC PT BEN(W-E)'),
    123: ('wife', 0, 'partial_other', 'code', 'F53A OTR ANS-PT BEN(W-E)'),
    124: ('wife', 0, 'expected_age', 'years', 'F54 AGE REC BEN(WF-E)'),
    125: ('wife', 0, 'can_estimate', 'code', 'F55 EST AMT OF PEN?(W-E)'),
    126: ('wife', 0, 'expected_annual', 'annual dollars', 'F56 ANN $ $  AMT PEN(WF-E)'),
    127: ('wife', 0, 'expected_percent', 'percent', 'F56 PEN AS P PAY(WF-E)'),
    128: ('wife', 0, 'expected_lump_sum', 'dollars', 'F56 PEN AS LUMP SUM(W-E)'),
    129: ('wife', 0, 'tax_deferred', 'code', 'F59 HAV TAX-DEF PLN(W-E)'),
    130: ('wife', 0, 'second_employer_contributes', 'code', 'F60 EMPLYR CONTRIB?(W-E)'),
    131: ('wife', 0, 'second_employer_percent', 'percent', 'F61 P EMPLYR CONTRB(W-E)'),
    132: ('wife', 0, 'second_employer_response', 'code', 'F61 WTR $ $  OR P (WF-E)'),
    133: ('wife', 0, 'other_job_pension_at_65', 'code', 'F132 ELIG OTHER PENSION?'),
    134: ('wife', 0, 'unemployed_other_pension_at_65', 'code', 'G58 ELIG OTHER PENSION?'),
    135: ('head', 0, 'previous_coverage', 'code', 'K142 WTR PENS PREV JOBS'),
    136: ('head', 0, 'previous_expected_annual', 'annual dollars', 'K143 ANNUAL $ $  BENEFITS'),
    137: ('head', 0, 'previous_expected_percent', 'percent', 'K143 P OF PAY BENEFITS'),
    138: ('head', 0, 'previous_lump_sum', 'dollars', 'K143 LUMP SUM BENEFITS'),
    139: ('head', 0, 'previous_service_years', 'years', 'K144 #YR EMPLYMT 4 PENS'),
    140: ('family', 0, 'interview', 'identifier', '1985 INTERVIEW NUMBER'),
    141: ('hw', 0, 'ssi_months', 'months', 'H+W # MO RECEIVE SSI 84'),
    142: ('hw', 0, 'ssi', 'annual dollars', 'H+W 84 SSI'),
    143: ('ofum', 0, 'ssi', 'annual dollars', 'OFUM 84 SSI'),
    144: ('family', 0, 'interview', 'identifier', '1986 INTERVIEW NUMBER'),
    145: ('head', 0, 'ssi_months', 'months', 'HD # MO RECEIVE SSI 85'),
    146: ('head', 0, 'ssi', 'annual dollars', 'HD 85 SSI'),
    147: ('wife', 0, 'ssi_months', 'months', 'WF # MO RECEIVE SSI 86'),
    148: ('wife', 0, 'ssi', 'annual dollars', 'WF 85 SSI'),
    149: ('ofum', 0, 'ssi', 'annual dollars', 'OFUM 85 SSI'),
    150: ('family', 0, 'interview', 'identifier', '1987 INTERVIEW NUMBER'),
    151: ('head', 0, 'ssi_months', 'months', 'HD # MO RECEIVE SSI 86'),
    152: ('head', 0, 'ssi', 'annual dollars', 'HD 86 SSI'),
    153: ('wife', 0, 'ssi', 'annual dollars', 'WF 86 SSI'),
    154: ('ofum', 0, 'ssi', 'annual dollars', 'OFUM 86 SSI'),
    155: ('family', 0, 'interview', 'identifier', '1988 INTERVIEW NUMBER'),
    156: ('head', 0, 'ssi_months', 'months', 'HD # MO RECEIVE SSI 87'),
    157: ('head', 0, 'ssi', 'annual dollars', 'HD 87 SSI'),
    158: ('wife', 0, 'ssi_months', 'months', 'WF # MO RECEIVE SSI 87'),
    159: ('wife', 0, 'ssi', 'annual dollars', 'WF 87 SSI'),
    160: ('ofum', 0, 'ssi', 'annual dollars', 'OFUM 87 SSI'),
    161: ('family', 0, 'interview', 'identifier', '1989 INTERVIEW NUMBER'),
    162: ('hw', 0, 'business_asset', 'annual dollars', 'ASSET PART BUS Y 88'),
    163: ('wife', 0, 'asset_share', 'annual dollars', 'WF PT ASSET INCOME 88'),
    164: ('head', 0, 'rent_months', 'months', 'HD # MO RECD RENT 88'),
    165: ('head', 0, 'rent', 'annual dollars', 'HD RENT 88'),
    166: ('head', 0, 'dividends_interest_trusts_months', 'months', 'HD # MO RECD INT/DIV 88'),
    167: ('head', 0, 'dividends_interest_trusts', 'annual dollars', 'HD INT/DIVIDENDS 88'),
    168: ('wife', 0, 'other_assets', 'annual dollars', 'WF 88 OTHER ASSET Y'),
    169: ('head', 0, 'ssi_months', 'months', 'HD # MO RECEIVE SSI 88'),
    170: ('head', 0, 'ssi', 'annual dollars', 'HD 88 SSI'),
    171: ('head', 0, 'ss_months', 'months', 'HD #MO RECD SOC SEC 88'),
    172: ('head', 0, 'ss', 'annual dollars', 'HD 88 SOCIAL SECURITY'),
    173: ('head', 0, 'ss_type', 'code', 'HD TYPE SOC SEC 88'),
    174: ('head', 0, 'va_pension_months', 'months', 'HD #MO REC VA PENSION 88'),
    175: ('head', 0, 'va_pension', 'annual dollars', 'HD 88 VA PENSION'),
    176: ('head', 0, 'retirement_annuities_months', 'months', 'HD #MO RECD OTR RET 88'),
    177: ('head', 0, 'retirement_annuities', 'annual dollars', 'HD OTHER RETIREMENT 88'),
    178: ('head', 0, 'pensions_received', 'code', 'HD # OTH PENS RCD 88'),
    179: ('wife', 0, 'ssi_months', 'months', 'WF # MO RECEIVE SSI 88'),
    180: ('wife', 0, 'ssi', 'annual dollars', 'WF 88 SSI'),
    181: ('wife', 0, 'ss_months', 'months', 'WF #MO RECD SOC SEC 88'),
    182: ('wife', 0, 'ss', 'annual dollars', 'WF 88 SOCIAL SECURITY'),
    183: ('wife', 0, 'ss_type', 'code', 'WF TYPE SOC SEC 88'),
    184: ('wife', 0, 'va_pension_months', 'months', 'WF #MO REC VA PENSION 88'),
    185: ('wife', 0, 'va_pension', 'annual dollars', 'WF 88 VA PENSION'),
    186: ('wife', 0, 'retirement_annuities_months', 'months', 'WF #MO RECD OTR RET 88'),
    187: ('wife', 0, 'retirement_annuities', 'annual dollars', 'WF OTHER RETIREMENT 88'),
    188: ('ofum', 0, 'asset', 'annual dollars', 'OFUM 88 ASSET Y'),
    189: ('ofum', 0, 'ssi', 'annual dollars', 'OFUM 88 SSI'),
    190: ('ofum', 0, 'ss', 'annual dollars', 'OFUM 88 SOC SECURITY'),
    191: ('ofum', 0, 'va_pension', 'annual dollars', 'OFUM 88 VA PAYMENTS'),
    192: ('ofum', 0, 'retirement_annuities', 'annual dollars', 'OFUM 88 OTR RETIREMENT'),
    193: ('head', 0, 'coverage', 'code', 'B108 IF PENS PLAN  (H-E)'),
    194: ('head', 0, 'employee_contributes', 'code', 'B109 IF H CTRB PENS(H-E)'),
    195: ('head', 0, 'five_year_employee_percent', 'percent', 'B110 P PAY CTRB 5YR(H-E)'),
    196: ('head', 0, 'employee_response', 'code', 'B110 TYPE CNTRB 5YR(H-E)'),
    197: ('head', 0, 'tax_deferred', 'code', 'B111 OTR PENS      (H-E)'),
    198: ('head', 0, 'five_year_deferred_percent', 'percent', 'B112 P PAY CTRB 5YR(H-E)'),
    199: ('head', 0, 'deferred_response', 'code', 'B112 TYPE CNTRB 5YR(H-E)'),
    200: ('head', 0, 'past_coverage', 'code', 'B113 IF PENS 5YR   (H-E)'),
    201: ('head', 0, 'past_contributes', 'code', 'B114 IF H CTRB 5YR (H-E)'),
    202: ('head', 0, 'past_percent', 'percent', 'B115 P PAY CTRB 5YR(H-E)'),
    203: ('head', 0, 'past_response', 'code', 'B115 TYPE CNTRB 5YR(H-E)'),
    204: ('head', 0, 'past_tax_deferred', 'code', 'B116 OTR PENS 5YR  (H-E)'),
    205: ('head', 0, 'past_deferred_percent', 'percent', 'B117 P PAY CTRB 5YR(H-E)'),
    206: ('head', 0, 'past_deferred_response', 'code', 'B117 TYPE CNTRB 5YR(H-E)'),
    207: ('head', 0, 'unemployed_past_contributes', 'code', 'C100 IF HD CTB PEN 5YR-H'),
    208: ('head', 0, 'unemployed_past_percent', 'percent', 'C101 P PAY CNBR 5YR(H-U)'),
    209: ('head', 0, 'unemployed_past_response', 'code', 'C101 TYPE CNTBR 5YR(H-U)'),
    210: ('wife', 0, 'coverage', 'code', 'D108 IF PENS PLAN  (W-E)'),
    211: ('wife', 0, 'employee_contributes', 'code', 'D109 IF W CTRB PENS(W-E)'),
    212: ('wife', 0, 'five_year_employee_percent', 'percent', 'D110 P PAY CTRB 5YR(W-E)'),
    213: ('wife', 0, 'employee_response', 'code', 'D110 TYPE CNTRB 5YR(W-E)'),
    214: ('wife', 0, 'tax_deferred', 'code', 'D111 OTR PENS      (W-E)'),
    215: ('wife', 0, 'five_year_deferred_percent', 'percent', 'D112 P PAY CTRB 5YR(W-E)'),
    216: ('wife', 0, 'deferred_response', 'code', 'D112 TYPE CNTRB 5YR(W-E)'),
    217: ('wife', 0, 'past_coverage', 'code', 'D113 IF PENS 5YR   (W-E)'),
    218: ('wife', 0, 'past_contributes', 'code', 'D114 IF W CNTRB 5YR(W-E)'),
    219: ('wife', 0, 'past_percent', 'percent', 'D115 P PAY CTRB 5YR(W-E)'),
    220: ('wife', 0, 'past_response', 'code', 'D115 TYPE CNTRB 5YR(W-E)'),
    221: ('wife', 0, 'past_tax_deferred', 'code', 'D116 OTR PENS 5YR  (W-E)'),
    222: ('wife', 0, 'past_deferred_percent', 'percent', 'D117 P PAY CTRB 5YR(W-E)'),
    223: ('wife', 0, 'past_deferred_response', 'code', 'D117 TYPE CNTRB 5YR(W-E)'),
    224: ('wife', 0, 'unemployed_past_contributes', 'code', 'E100 IF WF CTB PEN 5YR-W'),
    225: ('wife', 0, 'unemployed_past_percent', 'percent', 'E101 P PAY CNBR 5YR(W-U)'),
    226: ('wife', 0, 'unemployed_past_response', 'code', 'E101 TYPE CNTBR 5YR(W-U)'),
    227: ('hw', 0, 'expected_replacement_percent', 'percent', 'G152 RETIRE BENFT P PAY'),
    228: ('family', 0, 'annuity_addition', 'code', 'G153 WTR PRIVATE ANNUITY'),
    229: ('family', 0, 'annuity_addition_amount', 'dollars since January 1984', 'G154 VALUE PRIV ANNUITY'),
    230: ('family', 0, 'annuity_addition_bracket', 'code', 'G155-157 PRIVATE ANNUITY'),
    231: ('family', 0, 'pension_annuity_cashout', 'code', 'G158 WTR CASHED PENS/ANN'),
    232: ('family', 0, 'pension_annuity_cashout_amount', 'dollars since January 1984', 'G159 VALUE PENS OR ANN'),
    233: ('family', 0, 'pension_annuity_cashout_bracket', 'code', 'G160-163 PENSION/ANNUITY'),
    234: ('family', 0, 'interview', 'identifier', '1990 INTERVEW NUMBER'),
    235: ('head', 0, 'ssi_months', 'months', 'HD # MO RECEIVE SSI 89'),
    236: ('head', 0, 'ssi', 'annual dollars', 'HD 89 SSI'),
    237: ('wife', 0, 'ssi_months', 'months', 'WF # MO RECEIVE SSI 89'),
    238: ('wife', 0, 'ssi', 'annual dollars', 'WF 89 SSI'),
    239: ('ofum', 0, 'ssi', 'annual dollars', 'OFUM 89 SSI'),
    240: ('family', 0, 'interview', 'identifier', '1991 INTERVIEW NUMBER'),
    241: ('head', 0, 'ssi_months', 'months', 'HD # MO RECEIVE SSI 90'),
    242: ('head', 0, 'ssi', 'annual dollars', 'HD 90 SSI'),
    243: ('wife', 0, 'ssi_months', 'months', 'WF # MO RECEIVE SSI 90'),
    244: ('wife', 0, 'ssi', 'annual dollars', 'WF 90 SSI'),
    245: ('ofum', 0, 'ssi', 'annual dollars', 'OFUM 90 SSI'),
    246: ('family', 0, 'interview', 'identifier', '1992 INTERVIEW NUMBER'),
    247: ('head', 0, 'ssi_months', 'months', 'HD # MO RECEIVE SSI 91'),
    248: ('head', 0, 'ssi', 'annual dollars', 'HD 91 SSI'),
    249: ('wife', 0, 'ssi_months', 'months', 'WF # MO RECEIVE SSI 91'),
    250: ('wife', 0, 'ssi', 'annual dollars', 'WF 91 SSI'),
    251: ('ofum', 0, 'ssi', 'annual dollars', 'OFUM 91 SSI'),
    252: ('family', 0, 'interview', 'identifier', '1993 INTERVIEW NUMBER'),
    253: ('head', 0, 'ssi_reported', 'head_ssi_period', 'G26F HD REPORTED SSI INCOME'),
    254: ('head', 0, 'ssi_period', 'code', 'G26F TIME UNIT-HD RPRTD SSI INCOME'),
    255: ('head', 0, 'ssi_receipt_jan', 'code', 'G27F WTR HD RECEIVED SSI JAN 1992'),
    256: ('head', 0, 'ssi_receipt_feb', 'code', 'G27F WTR HD RECEIVED SSI FEB 1992'),
    257: ('head', 0, 'ssi_receipt_mar', 'code', 'G27F WTR HD RECEIVED SSI MAR 1992'),
    258: ('head', 0, 'ssi_receipt_apr', 'code', 'G27F WTR HD RECEIVED SSI APR 1992'),
    259: ('head', 0, 'ssi_receipt_may', 'code', 'G27F WTR HD RECEIVED SSI MAY 1992'),
    260: ('head', 0, 'ssi_receipt_jun', 'code', 'G27F WTR HD RECEIVED SSI JUN 1992'),
    261: ('head', 0, 'ssi_receipt_jul', 'code', 'G27F WTR HD RECEIVED SSI JUL 1992'),
    262: ('head', 0, 'ssi_receipt_aug', 'code', 'G27F WTR HD RECEIVED SSI AUG 1992'),
    263: ('head', 0, 'ssi_receipt_sep', 'code', 'G27F WTR HD RECEIVED SSI SEP 1992'),
    264: ('head', 0, 'ssi_receipt_oct', 'code', 'G27F WTR HD RECEIVED SSI OCT 1992'),
    265: ('head', 0, 'ssi_receipt_nov', 'code', 'G27F WTR HD RECEIVED SSI NOV 1992'),
    266: ('head', 0, 'ssi_receipt_dec', 'code', 'G27F WTR HD RECEIVED SSI DEC 1992'),
    267: ('head', 0, 'ssi', 'annual dollars', 'HD 1992 SSI INCOME (G26F)'),
    268: ('head', 0, 'ssi_acc', 'code', 'ACC HD 1992 SSI INCOME'),
    269: ('wife', 0, 'ssi_reported', 'wife_ssi_period', 'G60A WF REPORTED SSI INCOME'),
    270: ('wife', 0, 'ssi_period', 'code', 'G60A TIME UNIT-WF 1992 SSI INCOME'),
    271: ('wife', 0, 'ssi_receipt_jan', 'code', 'G60AA WTR WF RECD SSI JAN 1992'),
    272: ('wife', 0, 'ssi_receipt_feb', 'code', 'G60AA WTR WF RECD SSI FEB 1992'),
    273: ('wife', 0, 'ssi_receipt_mar', 'code', 'G60AA WTR WF RECD SSI MAR 1992'),
    274: ('wife', 0, 'ssi_receipt_apr', 'code', 'G60AA WTR WF RECD SSI APR 1992'),
    275: ('wife', 0, 'ssi_receipt_may', 'code', 'G60AA WTR WF RECD SSI MAY 1992'),
    276: ('wife', 0, 'ssi_receipt_jun', 'code', 'G60AA WTR WF RECD SSI JUN 1992'),
    277: ('wife', 0, 'ssi_receipt_jul', 'code', 'G60AA WTR WF RECD SSI JUL 1992'),
    278: ('wife', 0, 'ssi_receipt_aug', 'code', 'G60AA WTR WF RECD SSI AUG 1992'),
    279: ('wife', 0, 'ssi_receipt_sep', 'code', 'G60AA WTR WF RECD SSI SEP 1992'),
    280: ('wife', 0, 'ssi_receipt_oct', 'code', 'G60AA WTR WF RECD SSI OCT 1992'),
    281: ('wife', 0, 'ssi_receipt_nov', 'code', 'G60AA WTR WF RECD SSI NOV 1992'),
    282: ('wife', 0, 'ssi_receipt_dec', 'code', 'G60AA WTR WF RECD SSI DEC 1992'),
    283: ('wife', 0, 'ssi', 'annual dollars', 'WF 1992 SSI INCOME (G60A)'),
    284: ('wife', 0, 'ssi_acc', 'code', 'ACC WF 1992 SSI INCOME'),
    285: ('ofum', 0, 'ssi', 'annual dollars', 'OFUM 1992 SSI INCOME'),
    286: ('ofum', 0, 'ssi_acc', 'code', 'ACC OFUM 1992 SSI INCOME'),
    287: ('family', 0, 'interview', 'identifier', '1994 INTERVIEW #'),
    288: ('head', 0, 'rent_receipt', 'code', 'WHETHER RENT HEAD'),
    289: ('head', 0, 'rent_reported', 'head_rent_period', 'RENT OF HEAD'),
    290: ('head', 0, 'rent_period', 'code', 'RENT OF HEAD PER'),
    291: ('head', 0, 'dividends_receipt', 'code', 'WHETHER DIVIDENDS HEAD'),
    292: ('head', 0, 'dividends_reported', 'head_dividends_period', 'DIVIDENDS OF HEAD'),
    293: ('head', 0, 'dividends_period', 'code', 'DIVIDENDS OF HEAD PER'),
    294: ('head', 0, 'interest_receipt', 'code', 'WHETHER INTEREST HEAD'),
    295: ('head', 0, 'interest_reported', 'head_interest_period', 'INTEREST OF HEAD'),
    296: ('head', 0, 'interest_period', 'code', 'INTEREST OF HEAD PER'),
    297: ('head', 0, 'trusts_receipt', 'code', 'WHETHER TRUST FUND HEAD'),
    298: ('head', 0, 'trusts_reported', 'head_trusts_period', 'TRUST FUND OF HEAD'),
    299: ('head', 0, 'trusts_period', 'code', 'TRUST FUND OF HEAD PER'),
    300: ('head', 0, 'ssi_receipt', 'code', 'WHETHER SSI HEAD'),
    301: ('head', 0, 'ssi_reported', 'head_ssi_period', 'SSI OF HEAD'),
    302: ('head', 0, 'ssi_period', 'code', 'SSI OF HEAD PER'),
    303: ('head', 0, 'ssi_receipt_jan', 'code', 'SSI INCOME HEAD JAN'),
    304: ('head', 0, 'ssi_receipt_feb', 'code', 'SSI INCOME HEAD FEB'),
    305: ('head', 0, 'ssi_receipt_mar', 'code', 'SSI INCOME HEAD MAR'),
    306: ('head', 0, 'ssi_receipt_apr', 'code', 'SSI INCOME HEAD APR'),
    307: ('head', 0, 'ssi_receipt_may', 'code', 'SSI INCOME HEAD MAY'),
    308: ('head', 0, 'ssi_receipt_jun', 'code', 'SSI INCOME HEAD JUN'),
    309: ('head', 0, 'ssi_receipt_jul', 'code', 'SSI INCOME HEAD JUL'),
    310: ('head', 0, 'ssi_receipt_aug', 'code', 'SSI INCOME HEAD AUG'),
    311: ('head', 0, 'ssi_receipt_sep', 'code', 'SSI INCOME HEAD SEP'),
    312: ('head', 0, 'ssi_receipt_oct', 'code', 'SSI INCOME HEAD OCT'),
    313: ('head', 0, 'ssi_receipt_nov', 'code', 'SSI INCOME HEAD NOV'),
    314: ('head', 0, 'ssi_receipt_dec', 'code', 'SSI INCOME HEAD DEC'),
    315: ('family', 0, 'ss_receipt', 'code', 'ANY FU MEMB GET SOCSEC'),
    316: ('head', 0, 'va_pension_receipt', 'code', 'WHETHER HEAD VA PENSION'),
    317: ('head', 0, 'va_pension_second_receipt', 'code', 'G37 WTR HEAD VA PENSION2'),
    318: ('head', 0, 'va_pension_reported', 'head_va_pension_period', 'VA PENSION OF HEAD AMT'),
    319: ('head', 0, 'va_pension_period', 'code', 'VA PENSION OF HEAD PER'),
    320: ('head', 0, 'retirement_pensions_receipt', 'code', 'WHETHER HEAD OTR RETIRE'),
    321: ('head', 0, 'retirement_pensions_reported', 'head_retirement_pensions_period', 'OTR RETIREMENT OF HEAD'),
    322: ('head', 0, 'retirement_pensions_period', 'code', 'OTR RETIREMENT OF HD PER'),
    323: ('head', 0, 'retirement_pensions_receipt_jan', 'code', 'RETIREMENT INCOME H JAN'),
    324: ('head', 0, 'retirement_pensions_receipt_feb', 'code', 'RETIREMENT INCOME H FEB'),
    325: ('head', 0, 'retirement_pensions_receipt_mar', 'code', 'RETIREMENT INCOME H MAR'),
    326: ('head', 0, 'retirement_pensions_receipt_apr', 'code', 'RETIREMENT INCOME H APR'),
    327: ('head', 0, 'retirement_pensions_receipt_may', 'code', 'RETIREMENT INCOME H MAY'),
    328: ('head', 0, 'retirement_pensions_receipt_jun', 'code', 'RETIREMENT INCOME H JUN'),
    329: ('head', 0, 'retirement_pensions_receipt_jul', 'code', 'RETIREMENT INCOME H JUL'),
    330: ('head', 0, 'retirement_pensions_receipt_aug', 'code', 'RETIREMENT INCOME H AUG'),
    331: ('head', 0, 'retirement_pensions_receipt_sep', 'code', 'RETIREMENT INCOME H SEP'),
    332: ('head', 0, 'retirement_pensions_receipt_oct', 'code', 'RETIREMENT INCOME H OCT'),
    333: ('head', 0, 'retirement_pensions_receipt_nov', 'code', 'RETIREMENT INCOME H NOV'),
    334: ('head', 0, 'retirement_pensions_receipt_dec', 'code', 'RETIREMENT INCOME H DEC'),
    335: ('head', 0, 'annuities_receipt', 'code', 'WHETHER HEAD ANNUITIES'),
    336: ('head', 0, 'annuities_reported', 'head_annuities_period', 'ANNUITIES OF HEAD'),
    337: ('head', 0, 'annuities_period', 'code', 'ANNUITIES OF HEAD PER'),
    338: ('head', 0, 'annuities_receipt_jan', 'code', 'ANNUITIES INCOME JAN'),
    339: ('head', 0, 'annuities_receipt_feb', 'code', 'ANNUITIES INCOME FEB'),
    340: ('head', 0, 'annuities_receipt_mar', 'code', 'ANNUITIES INCOME MAR'),
    341: ('head', 0, 'annuities_receipt_apr', 'code', 'ANNUITIES INCOME APR'),
    342: ('head', 0, 'annuities_receipt_may', 'code', 'ANNUITIES INCOME MAY'),
    343: ('head', 0, 'annuities_receipt_jun', 'code', 'ANNUITIES INCOME JUN'),
    344: ('head', 0, 'annuities_receipt_jul', 'code', 'ANNUITIES INCOME JUL'),
    345: ('head', 0, 'annuities_receipt_aug', 'code', 'ANNUITIES INCOME AUG'),
    346: ('head', 0, 'annuities_receipt_sep', 'code', 'ANNUITIES INCOME SEP'),
    347: ('head', 0, 'annuities_receipt_oct', 'code', 'ANNUITIES INCOME OCT'),
    348: ('head', 0, 'annuities_receipt_nov', 'code', 'ANNUITIES INCOME NOV'),
    349: ('head', 0, 'annuities_receipt_dec', 'code', 'ANNUITIES INCOME DEC'),
    350: ('head', 0, 'other_retirement_receipt', 'code', 'WHETHER HEAD OTR PENSION'),
    351: ('head', 0, 'other_retirement_reported', 'head_other_retirement_period', 'OTHER PENSION OF HEAD'),
    352: ('head', 0, 'other_retirement_period', 'code', 'OTHER PENSION OF HD PER'),
    353: ('head', 0, 'other_retirement_receipt_jan', 'code', 'OTHER INCOME HEAD JAN'),
    354: ('head', 0, 'other_retirement_receipt_feb', 'code', 'OTHER INCOME HEAD FEB'),
    355: ('head', 0, 'other_retirement_receipt_mar', 'code', 'OTHER INCOME HEAD MAR'),
    356: ('head', 0, 'other_retirement_receipt_apr', 'code', 'OTHER INCOME HEAD APR'),
    357: ('head', 0, 'other_retirement_receipt_may', 'code', 'OTHER INCOME HEAD MAY'),
    358: ('head', 0, 'other_retirement_receipt_jun', 'code', 'OTHER INCOME HEAD JUN'),
    359: ('head', 0, 'other_retirement_receipt_jul', 'code', 'OTHER INCOME HEAD JUL'),
    360: ('head', 0, 'other_retirement_receipt_aug', 'code', 'OTHER INCOME HEAD AUG'),
    361: ('head', 0, 'other_retirement_receipt_sep', 'code', 'OTHER INCOME HEAD SEP'),
    362: ('head', 0, 'other_retirement_receipt_oct', 'code', 'OTHER INCOME HEAD OCT'),
    363: ('head', 0, 'other_retirement_receipt_nov', 'code', 'OTHER INCOME HEAD NOV'),
    364: ('head', 0, 'other_retirement_receipt_dec', 'code', 'OTHER INCOME HEAD DEC'),
    365: ('head', 0, 'pensions_received', 'code', 'NUM OF HEAD NON VA PENSN'),
    366: ('wife', 0, 'dividends_receipt', 'code', 'WHETHER WIFE DIVIDENDS'),
    367: ('wife', 0, 'dividends_reported', 'wife_dividends_period', 'DIVIDENDS OF WIFE AMT'),
    368: ('wife', 0, 'dividends_period', 'code', 'DIVIDENDS OF WIFE PER'),
    369: ('wife', 0, 'interest_receipt', 'code', 'WHETHER WIFE INTEREST'),
    370: ('wife', 0, 'interest_reported', 'wife_interest_period', 'INTEREST OF WIFE AMT'),
    371: ('wife', 0, 'interest_period', 'code', 'INTEREST OF WIFE AMT PER'),
    372: ('wife', 0, 'trusts_receipt', 'code', 'WHEHTER WIFE TRUST FUND'),
    373: ('wife', 0, 'trusts_reported', 'wife_trusts_period', 'TRUST FUND OF WIFE AMT'),
    374: ('wife', 0, 'trusts_period', 'code', 'TRUST FUND OF WIFE PER'),
    375: ('wife', 0, 'other_assets_receipt', 'code', 'WHETHER WIFE OTHER ASSET'),
    376: ('wife', 0, 'other_assets_reported', 'wife_other_assets_period', 'OTHER ASSETS OF WIFE'),
    377: ('wife', 0, 'other_assets_period', 'code', 'OTHER ASSETS OF WIFE PER'),
    378: ('wife', 0, 'ssi_receipt', 'code', 'WHETHER WIFE RECD SSI'),
    379: ('wife', 0, 'ssi_reported', 'wife_ssi_period', 'SSI OF WIFE AMT'),
    380: ('wife', 0, 'ssi_period', 'code', 'SSI OF WIFE AMT PER'),
    381: ('wife', 0, 'ssi_receipt_jan', 'code', 'SSI INCOME WIFE JAN'),
    382: ('wife', 0, 'ssi_receipt_feb', 'code', 'SSI INCOME WIFE FEB'),
    383: ('wife', 0, 'ssi_receipt_mar', 'code', 'SSI INCOME WIFE MAR'),
    384: ('wife', 0, 'ssi_receipt_apr', 'code', 'SSI INCOME WIFE APR'),
    385: ('wife', 0, 'ssi_receipt_may', 'code', 'SSI INCOME WIFE MAY'),
    386: ('wife', 0, 'ssi_receipt_jun', 'code', 'SSI INCOME WIFE JUN'),
    387: ('wife', 0, 'ssi_receipt_jul', 'code', 'SSI INCOME WIFE JUL'),
    388: ('wife', 0, 'ssi_receipt_aug', 'code', 'SSI INCOME WIFE AUG'),
    389: ('wife', 0, 'ssi_receipt_sep', 'code', 'SSI INCOME WIFE SEP'),
    390: ('wife', 0, 'ssi_receipt_oct', 'code', 'SSI INCOME WIFE OCT'),
    391: ('wife', 0, 'ssi_receipt_nov', 'code', 'SSI INCOME WIFE NOV'),
    392: ('wife', 0, 'ssi_receipt_dec', 'code', 'SSI INCOME WIFE DEC'),
    393: ('wife', 0, 'retirement_annuities_receipt', 'code', 'WTHR WFE RECD PENS/ANUTY'),
    394: ('wife', 0, 'retirement_annuities_reported', 'wife_retirement_annuities_period', 'PENSION/ANNUITY WFE AMT'),
    395: ('wife', 0, 'retirement_annuities_period', 'code', 'PENSION/ANNUITY WFE PER'),
    396: ('wife', 0, 'retirement_annuities_receipt_jan', 'code', 'PENSION/ANNUITIY W JAN'),
    397: ('wife', 0, 'retirement_annuities_receipt_feb', 'code', 'PENSION/ANNUITIY W FEB'),
    398: ('wife', 0, 'retirement_annuities_receipt_mar', 'code', 'PENSION/ANNUITIY W MAR'),
    399: ('wife', 0, 'retirement_annuities_receipt_apr', 'code', 'PENSION/ANNUITIY W APR'),
    400: ('wife', 0, 'retirement_annuities_receipt_may', 'code', 'PENSION/ANNUITIY W MAY'),
    401: ('wife', 0, 'retirement_annuities_receipt_jun', 'code', 'PENSION/ANNUITIY W JUN'),
    402: ('wife', 0, 'retirement_annuities_receipt_jul', 'code', 'PENSION/ANNUITIY W JUL'),
    403: ('wife', 0, 'retirement_annuities_receipt_aug', 'code', 'PENSION/ANNUITIY W AUG'),
    404: ('wife', 0, 'retirement_annuities_receipt_sep', 'code', 'PENSION/ANNUITIY W SEP'),
    405: ('wife', 0, 'retirement_annuities_receipt_oct', 'code', 'PENSION/ANNUITIY W OCT'),
    406: ('wife', 0, 'retirement_annuities_receipt_nov', 'code', 'PENSION/ANNUITIY W NOV'),
    407: ('wife', 0, 'retirement_annuities_receipt_dec', 'code', 'PENSION/ANNUITIY W DEC'),
    408: ('family', 0, 'annuity_addition_amount', 'dollars since January 1989', 'G154 VALUE PRIV ANNUITY'),
    409: ('family', 0, 'annuity_addition_ge_10000', 'code', 'G155 PRIVATE ANNUITY'),
    410: ('family', 0, 'annuity_addition_ge_50000', 'code', 'G156 PRIVATE ANNUITY'),
    411: ('family', 0, 'annuity_addition_ge_5000', 'code', 'G157 PRIVATE ANNUITY'),
    412: ('family', 0, 'pension_annuity_cashout_amount', 'dollars since January 1989', 'G159 VALUE PENS OR ANN'),
    413: ('family', 0, 'pension_annuity_cashout_ge_10000', 'code', 'G160 PENSION/ANNUITY'),
    414: ('family', 0, 'pension_annuity_cashout_ge_50000', 'code', 'G161 PENSION/ANNUITY'),
    415: ('family', 0, 'pension_annuity_cashout_ge_100000', 'code', 'G162 PENSION/ANNUITY'),
    416: ('family', 0, 'pension_annuity_cashout_ge_5000', 'code', 'G163 PENSION/ANNUITY'),
    417: ('hw', 0, 'expected_replacement_percent', 'percent', 'G239 PCT OF PRERETIREMT'),
    418: ('head', 0, 'business_asset', 'annual dollars', 'HD ASSET INCOME FROM BUSINESS-1993'),
    419: ('wife', 0, 'business_asset', 'annual dollars', 'WF ASSET INCOME FROM BUSINESS-1993'),
    420: ('family', 0, 'ss', 'annual dollars', 'TOTAL FAMILY SOCIAL SECURITY INCOME-1993'),
    421: ('family', 0, 'interview', 'identifier', '1995 INTERVIEW #'),
    422: ('head', 0, 'ssi_recipient', 'code', 'HEAD SSI SELF/ELSE/BOTH'),
    423: ('wife', 0, 'ssi_recipient', 'code', 'WIFE SSI SELF/ELSE/BOTH'),
    424: ('family', 0, 'interview', 'identifier', '1996 INTERVIEW #'),
    425: ('family', 0, 'interview', 'identifier', '1997 INTERVIEW #'),
    426: ('family', 0, 'interview', 'identifier', '1999 FAMILY INTERVIEW (ID) NUMBER'),
    427: ('head', 0, 'va_pension_third_receipt', 'code', 'G37 WTR HEAD VA PENSION3'),
    428: ('head', 0, 'retirement_pensions_receipt', 'code', 'WTR NONVA RETIREMT-HEAD'),
    429: ('head', 0, 'retirement_pensions_reported', 'head_retirement_pensions_period', 'NONVA RETIREMENT-HEAD'),
    430: ('head', 0, 'retirement_pensions_period', 'code', 'NONVA RETIREMENT PER-HD'),
    431: ('wife', 0, 'trusts_receipt', 'code', 'WHETHER WIFE TRUST FUND'),
    432: ('wife', 0, 'retirement_annuities_receipt', 'code', 'WTR WF RECD PENS/ANNUITY'),
    433: ('wife', 0, 'retirement_annuities_reported', 'wife_retirement_annuities_period', 'PENSION/ANNUITY WF AMT'),
    434: ('wife', 0, 'retirement_annuities_period', 'code', 'PENSION/ANNUITY WF PER'),
    435: ('family', 0, 'ira_annuity_addition', 'code', 'W43 WTR IRA/PRIVATE ANNUITY SINCE 1/94'),
    436: ('family', 0, 'ira_annuity_addition_amount', 'dollars since January 1994', 'W44 AMT INVESTED IN IRA/ANNUITY'),
    437: ('family', 0, 'ira_annuity_addition_ge_10000', 'code', 'W45 WTR INVEST GE 10,000'),
    438: ('family', 0, 'ira_annuity_addition_ge_50000', 'code', 'W46 WTR INVEST GE 50,000'),
    439: ('family', 0, 'ira_annuity_addition_ge_5000', 'code', 'W47 WTR INVEST GE 5,000'),
    440: ('family', 0, 'pension_annuity_ira_cashout', 'code', 'W48 WTR CASHED PNSN/ANNTY/IRA SINCE 1/94'),
    441: ('family', 0, 'pension_annuity_ira_cashout_amount', 'dollars since January 1994', 'W49 VALUE PENSION/ANNUITY/IRA'),
    442: ('family', 0, 'pension_annuity_ira_cashout_ge_10000', 'code', 'W50 WTR VALUE GE 10,000'),
    443: ('family', 0, 'pension_annuity_ira_cashout_ge_50000', 'code', 'W51 WTR VALUE GE 50,000'),
    444: ('family', 0, 'pension_annuity_ira_cashout_ge_100000', 'code', 'W52 WTR VALUE GE 100,000'),
    445: ('family', 0, 'pension_annuity_ira_cashout_ge_5000', 'code', 'W53 WTR VALUE GE 5,000'),
    446: ('head', 0, 'coverage', 'code', 'P1 WTR PNSN AT CURR JOB'),
    447: ('head', 0, 'future_eligibility', 'code', 'P7 WTR EVER ELIG FOR PLAN'),
    448: ('head', 0, 'years_to_eligibility', 'years', 'P8 # YRS TILL ELIGIBLE'),
    449: ('head', 0, 'vesting', 'code', 'P9 WTR VESTED'),
    450: ('head', 0, 'years_to_vesting', 'years', 'P10 # YRS TILL VESTED'),
    451: ('head', 0, 'employee_contributes', 'code', 'P11 WTR CONTRIB TO PENSION'),
    452: ('head', 0, 'required', 'code', 'P12 WTR CONTRIB REQUIRED'),
    453: ('head', 0, 'required_reported', 'head_required_period', 'P13 REQUIRED AMT'),
    454: ('head', 0, 'required_period', 'code', 'P13 REQUIRED AMT PER'),
    455: ('head', 0, 'required_percent', 'percent', 'P13 REQUIRED PCT'),
    456: ('head', 0, 'voluntary', 'code', 'P14 WTR VOLUNTARY CONTRIB'),
    457: ('head', 0, 'voluntary_reported', 'head_voluntary_period', 'P15 VOLUNTARY AMT'),
    458: ('head', 0, 'voluntary_period', 'code', 'P15 VOLUNTARY AMT PER'),
    459: ('head', 0, 'voluntary_percent', 'percent', 'P15 VOLUNTARY PCT'),
    460: ('head', 0, 'current_type', 'code', 'P16 HOW BENEFIT FIGURED'),
    461: ('head', 0, 'employer_contributes', 'code', 'P17 WTR EMPLYR CONTRIB'),
    462: ('head', 0, 'employer_reported', 'head_employer_period', 'P18 AMT EMPLYR CONTRIB'),
    463: ('head', 0, 'employer_period', 'code', 'P18 EMPLYR AMT PER'),
    464: ('head', 0, 'employer_percent', 'percent', 'P18 PCT EMPLYR CONTRIB'),
    465: ('head', 0, 'employer_benefit_age', 'years', 'P19 AGE PENSION INCL EMPLYR CONTRIB'),
    466: ('head', 0, 'current_amount', 'dollars', 'P20 AMT IN PENSION ACCT NOW'),
    467: ('head', 0, 'exit_access_reported', 'head_exit_access_period', 'P21 AMT COULD TAKE IF LEAVE EMPLYR'),
    468: ('head', 0, 'exit_access_period', 'code', 'P21 AMT PER IF LEAVE EMPLYR'),
    469: ('head', 0, 'exit_access_percent', 'percent', 'P21 PCT COULD TAKE IF LEAVE EMPLYR'),
    470: ('head', 0, 'full_benefit_formula', 'code', 'P23 BENEFIT FORMULA'),
    471: ('head', 0, 'full_age', 'years', 'P24 AGE FULL BENEFITS'),
    472: ('head', 0, 'full_service_years', 'years', 'P25 # YRS NEC FOR FULL BENEFITS'),
    473: ('head', 0, 'full_joint_age', 'years', 'P26 AGE IF AGE+YRS'),
    474: ('head', 0, 'full_joint_service_years', 'years', 'P26 # YRS IF AGE+YRS'),
    475: ('head', 0, 'partial_early', 'code', 'P27 WTR REC PART PNSN IF RETIRE EARLY'),
    476: ('head', 0, 'partial_benefit_formula', 'code', 'P28 EARLY RETRMT FORMULA'),
    477: ('head', 0, 'partial_age', 'years', 'P29 AGE ELIG PART BENEFITS'),
    478: ('head', 0, 'partial_service_years', 'years', 'P30 # YRS ELIG PART BENEFITS'),
    479: ('head', 0, 'partial_joint_age', 'years', 'P31 AGE IF AGE+YRS'),
    480: ('head', 0, 'partial_joint_service_years', 'years', 'P31 # YRS IF AGE+YRS'),
    481: ('head', 0, 'expected_age', 'years', 'P32 AGE EXPECT RECEIVE BENEFITS'),
    482: ('head', 0, 'can_estimate', 'code', 'P33 WTR CAN ESTIMATE BENEFIT'),
    483: ('head', 0, 'expected_reported', 'head_expected_period', 'P34 ESTIMATED BENEFIT AMT'),
    484: ('head', 0, 'expected_period', 'code', 'P34 ESTIMATED BENEFIT PER'),
    485: ('head', 0, 'expected_percent', 'percent', 'P34 ESTIMATED BENEFIT PCT'),
    486: ('head', 0, 'expected_lump_sum', 'dollars', 'P34 ESTIMATED LUMP SUM BENEFIT'),
    487: ('head', 0, 'tax_deferred', 'code', 'P42 WTR TAX-DEFER PLAN'),
    488: ('head', 0, 'second_employer_contributes', 'code', 'P43 WTR EMPLYR CONTRIB'),
    489: ('head', 0, 'second_employer_reported', 'head_second_employer_period', 'P44 AMT EMPLYR CONTRIB'),
    490: ('head', 0, 'second_employer_period', 'code', 'P44 EMPLYR CONTRIB PER'),
    491: ('head', 0, 'second_employer_percent', 'percent', 'P44 PCT EMPLYR CONTRIB'),
    492: ('head', 0, 'previous_coverage', 'code', 'P45 WTR PNSN W/PREV EMPLYR'),
    493: ('head', 1, 'type', 'code', 'P46 TYPE PREV PENSION-#1'),
    494: ('head', 1, 'combo_at_exit', 'dollars', 'P47 ACCT AMT WHEN LEFT PREV EMPLYR-#1'),
    495: ('head', 1, 'combo_disposition', 'code', 'P48 WHAT DID W/PREV PNSN-#1'),
    496: ('head', 1, 'combo_amount', 'dollars', 'P49 AMT NOW PREV PNSN ACCT-#1'),
    497: ('head', 1, 'combo_annuity_age', 'years', 'P50 AGE REC IF ANNUITY-#1'),
    498: ('head', 1, 'combo_annuity_reported', 'head_1_combo_annuity_period', 'P51 AMT PREV ANNUITY-#1'),
    499: ('head', 1, 'combo_annuity_period', 'code', 'P51 PREV ANNUITY PER-#1'),
    500: ('head', 1, 'status_1', 'code', 'P52 STATUS PREV PNSN MEN1-#1'),
    501: ('head', 1, 'status_2', 'code', 'P52 STATUS PREV PNSN MEN2-#1'),
    502: ('head', 1, 'status_3', 'code', 'P52 STATUS PREV PNSN MEN3-#1'),
    503: ('head', 1, 'status_4', 'code', 'P52 STATUS PREV PNSN MEN4-#1'),
    504: ('head', 1, 'status_5', 'code', 'P52 STATUS PREV PNSN MEN5-#1'),
    505: ('head', 1, 'status_6', 'code', 'P52 STATUS PREV PNSN MEN6-#1'),
    506: ('head', 1, 'first_payment_month', 'month', 'P53 MO REC PREV PNSN-#1'),
    507: ('head', 1, 'first_payment_year', 'year', 'P53 YR REC PREV PNSN-#1'),
    508: ('head', 1, 'benefit_reported', 'head_1_benefit_period', 'P54 PREV PNSN BENEFIT AMT-#1'),
    509: ('head', 1, 'benefit_period', 'code', 'P54 BENEFIT PER-#1'),
    510: ('head', 1, 'cash_settlement', 'dollars', 'P57 PREV PNSN CASH SETTLEMNT AMT-#1'),
    511: ('head', 1, 'settlement_use_1', 'code', 'P58 WHAT DID W/CASH MEN1-#1'),
    512: ('head', 1, 'settlement_use_2', 'code', 'P58 WHAT DID W/CASH MEN2-#1'),
    513: ('head', 1, 'settlement_use_3', 'code', 'P58 WHAT DID W/CASH MEN3-#1'),
    514: ('head', 1, 'settlement_use_4', 'code', 'P58 WHAT DID W/CASH MEN4-#1'),
    515: ('head', 1, 'settlement_use_5', 'code', 'P58 WHAT DID W/CASH MEN5-#1'),
    516: ('head', 1, 'settlement_use_6', 'code', 'P58 WHAT DID W/CASH MEN6-#1'),
    517: ('head', 1, 'ira_amount', 'dollars', 'P59 PREV PNSN IRA AMT-#1'),
    518: ('head', 1, 'expected_age', 'years', 'P61 AGE EXPECT REC PREV PNSN-#1'),
    519: ('head', 1, 'expected_reported', 'head_1_expected_period', 'P62 AMT EXPECT REC PREV PNSN-#1'),
    520: ('head', 1, 'expected_period', 'code', 'P62 PREV PNSN PER-#1'),
    521: ('head', 1, 'expected_percent', 'percent', 'P62 PCT EXPECT REC PREV PNSN-#1'),
    522: ('head', 1, 'expected_lump_sum', 'dollars', 'P62 LUMP SUM EXPECT PREV PNSN-#1'),
    523: ('head', 1, 'dc_at_exit', 'dollars', 'P63 ACCT AMT WHEN LEFT PREV EMPLYR-#1'),
    524: ('head', 1, 'dc_disposition', 'code', 'P64 WHAT DID W/PREV PNSN-#1'),
    525: ('head', 1, 'dc_amount', 'dollars', 'P65 ACCT AMT PREV PNSN NOW-#1'),
    526: ('head', 1, 'dc_annuity_age', 'years', 'P66 AGE BEGAN REC ANNUITY-#1'),
    527: ('head', 1, 'dc_annuity_reported', 'head_1_dc_annuity_period', 'P67 AMT PREV ANNUITY-#1'),
    528: ('head', 1, 'dc_annuity_period', 'code', 'P67 PREV ANNUITY PER-#1'),
    529: ('head', 1, 'eligibility_age', 'years', 'P68 AGE ELIG PREV PNSN-#1'),
    530: ('head', 0, 'another_plan', 'code', 'P69 WTR SECOND PREV PENSION'),
    531: ('head', 2, 'type', 'code', 'P46 TYPE PREV PENSION-#2'),
    532: ('head', 2, 'combo_at_exit', 'dollars', 'P47 ACCT AMT WHEN LEFT PREV EMPLYR-#2'),
    533: ('head', 2, 'combo_disposition', 'code', 'P48 WHAT DID W/PREV PNSN-#2'),
    534: ('head', 2, 'combo_amount', 'dollars', 'P49 AMT NOW PREV PNSN ACCT-#2'),
    535: ('head', 2, 'combo_annuity_age', 'years', 'P50 AGE REC IF ANNUITY-#2'),
    536: ('head', 2, 'combo_annuity_reported', 'head_2_combo_annuity_period', 'P51 AMT PREV ANNUITY-#2'),
    537: ('head', 2, 'combo_annuity_period', 'code', 'P51 PREV ANNUITY PER-#2'),
    538: ('head', 2, 'status_1', 'code', 'P52 STATUS PREV PNSN MEN1-#2'),
    539: ('head', 2, 'status_2', 'code', 'P52 STATUS PREV PNSN MEN2-#2'),
    540: ('head', 2, 'status_3', 'code', 'P52 STATUS PREV PNSN MEN3-#2'),
    541: ('head', 2, 'status_4', 'code', 'P52 STATUS PREV PNSN MEN4-#2'),
    542: ('head', 2, 'status_5', 'code', 'P52 STATUS PREV PNSN MEN5-#2'),
    543: ('head', 2, 'status_6', 'code', 'P52 STATUS PREV PNSN MEN6-#2'),
    544: ('head', 2, 'first_payment_month', 'month', 'P53 MO REC PREV PNSN-#2'),
    545: ('head', 2, 'first_payment_year', 'year', 'P53 YR REC PREV PNSN-#2'),
    546: ('head', 2, 'benefit_reported', 'head_2_benefit_period', 'P54 PREV PNSN BENEFIT AMT-#2'),
    547: ('head', 2, 'benefit_period', 'code', 'P54 BENEFIT PER-#2'),
    548: ('head', 2, 'cash_settlement', 'dollars', 'P57 PREV PNSN CASH SETTLEMNT AMT-#2'),
    549: ('head', 2, 'settlement_use_1', 'code', 'P58 WHAT DID W/CASH MEN1-#2'),
    550: ('head', 2, 'settlement_use_2', 'code', 'P58 WHAT DID W/CASH MEN2-#2'),
    551: ('head', 2, 'settlement_use_3', 'code', 'P58 WHAT DID W/CASH MEN3-#2'),
    552: ('head', 2, 'settlement_use_4', 'code', 'P58 WHAT DID W/CASH MEN4-#2'),
    553: ('head', 2, 'settlement_use_5', 'code', 'P58 WHAT DID W/CASH MEN5-#2'),
    554: ('head', 2, 'settlement_use_6', 'code', 'P58 WHAT DID W/CASH MEN6-#2'),
    555: ('head', 2, 'ira_amount', 'dollars', 'P59 PREV PNSN IRA AMT-#2'),
    556: ('head', 2, 'expected_age', 'years', 'P61 AGE EXPECT REC PREV PNSN-#2'),
    557: ('head', 2, 'expected_reported', 'head_2_expected_period', 'P62 AMT EXPECT REC PREV PNSN-#2'),
    558: ('head', 2, 'expected_period', 'code', 'P62 PREV PNSN PER-#2'),
    559: ('head', 2, 'expected_percent', 'percent', 'P62 PCT EXPECT REC PREV PNSN-#2'),
    560: ('head', 2, 'expected_lump_sum', 'dollars', 'P62 LUMP SUM EXPECT PREV PNSN-#2'),
    561: ('head', 2, 'dc_at_exit', 'dollars', 'P63 ACCT AMT WHEN LEFT PREV EMPLYR-#2'),
    562: ('head', 2, 'dc_disposition', 'code', 'P64 WHAT DID W/PREV PNSN-#2'),
    563: ('head', 2, 'dc_amount', 'dollars', 'P65 ACCT AMT PREV PNSN NOW-#2'),
    564: ('head', 2, 'dc_annuity_age', 'years', 'P66 AGE BEGAN REC ANNUITY-#2'),
    565: ('head', 2, 'dc_annuity_reported', 'head_2_dc_annuity_period', 'P67 AMT PREV ANNUITY-#2'),
    566: ('head', 2, 'dc_annuity_period', 'code', 'P67 PREV ANNUITY PER-#2'),
    567: ('head', 2, 'eligibility_age', 'years', 'P68 AGE ELIG PREV PNSN-#2'),
    568: ('wife', 0, 'coverage', 'code', 'P71 WTR PNSN AT CURR JOB'),
    569: ('wife', 0, 'future_eligibility', 'code', 'P77 WTR EVER ELIG FOR PLAN'),
    570: ('wife', 0, 'years_to_eligibility', 'years', 'P78 # YRS TILL ELIGIBLE'),
    571: ('wife', 0, 'vesting', 'code', 'P79 WTR VESTED'),
    572: ('wife', 0, 'years_to_vesting', 'years', 'P80 # YRS TILL VESTED'),
    573: ('wife', 0, 'employee_contributes', 'code', 'P81 WTR CONTRIB TO PENSION'),
    574: ('wife', 0, 'required', 'code', 'P82 WTR CONTRIB REQUIRED'),
    575: ('wife', 0, 'required_reported', 'wife_required_period', 'P83 REQUIRED AMT'),
    576: ('wife', 0, 'required_period', 'code', 'P83 REQUIRED AMT PER'),
    577: ('wife', 0, 'required_percent', 'percent', 'P83 REQUIRED PCT'),
    578: ('wife', 0, 'voluntary', 'code', 'P84 WTR VOLUNTARY CONTRIB'),
    579: ('wife', 0, 'voluntary_reported', 'wife_voluntary_period', 'P85 VOLUNTARY AMT'),
    580: ('wife', 0, 'voluntary_period', 'code', 'P85 VOLUNTARY AMT PER'),
    581: ('wife', 0, 'voluntary_percent', 'percent', 'P85 VOLUNTARY PCT'),
    582: ('wife', 0, 'current_type', 'code', 'P86 HOW BENEFIT FIGURED'),
    583: ('wife', 0, 'employer_contributes', 'code', 'P87 WTR EMPLYR CONTRIB'),
    584: ('wife', 0, 'employer_reported', 'wife_employer_period', 'P88 AMT EMPLYR CONTRIB'),
    585: ('wife', 0, 'employer_period', 'code', 'P88 EMPLYR AMT PER'),
    586: ('wife', 0, 'employer_percent', 'percent', 'P88 PCT EMPLYR CONTRIB'),
    587: ('wife', 0, 'employer_benefit_age', 'years', 'P89 AGE PENSION INCL EMPLYR CONTRIB'),
    588: ('wife', 0, 'current_amount', 'dollars', 'P90 AMT IN PENSION ACCT NOW'),
    589: ('wife', 0, 'exit_access_reported', 'wife_exit_access_period', 'P91 AMT COULD TAKE IF LEAVE EMPLYR'),
    590: ('wife', 0, 'exit_access_period', 'code', 'P91 AMT PER IF LEAVE EMPLYR'),
    591: ('wife', 0, 'exit_access_percent', 'percent', 'P91 PCT COULD TAKE IF LEAVE EMPLYR'),
    592: ('wife', 0, 'full_benefit_formula', 'code', 'P93 BENEFIT FORMULA'),
    593: ('wife', 0, 'full_age', 'years', 'P94 AGE FULL BENEFITS'),
    594: ('wife', 0, 'full_service_years', 'years', 'P95 # YRS NEC FOR FULL BENEFITS'),
    595: ('wife', 0, 'full_joint_age', 'years', 'P96 AGE IF AGE+YRS'),
    596: ('wife', 0, 'full_joint_service_years', 'years', 'P96 # YRS IF AGE+YRS'),
    597: ('wife', 0, 'partial_early', 'code', 'P97 WTR REC PART PNSN IF RETIRE EARLY'),
    598: ('wife', 0, 'partial_benefit_formula', 'code', 'P98 EARLY RETRMT FORMULA'),
    599: ('wife', 0, 'partial_age', 'years', 'P99 AGE ELIG PART BENEFITS'),
    600: ('wife', 0, 'partial_service_years', 'years', 'P100 # YRS ELIG PART BENEFITS'),
    601: ('wife', 0, 'partial_joint_age', 'years', 'P101 AGE IF AGE+YRS'),
    602: ('wife', 0, 'partial_joint_service_years', 'years', 'P101 # YRS IF AGE+YRS'),
    603: ('wife', 0, 'expected_age', 'years', 'P102 AGE EXPECT RECEIVE BENEFITS'),
    604: ('wife', 0, 'can_estimate', 'code', 'P103 WTR CAN ESTIMATE BENEFIT'),
    605: ('wife', 0, 'expected_reported', 'wife_expected_period', 'P104 ESTIMATED BENEFIT AMT'),
    606: ('wife', 0, 'expected_period', 'code', 'P104 ESTIMATED BENEFIT PER'),
    607: ('wife', 0, 'expected_percent', 'percent', 'P104 ESTIMATED BENEFIT PCT'),
    608: ('wife', 0, 'expected_lump_sum', 'dollars', 'P104 ESTIMATED LUMP SUM BENEFIT'),
    609: ('wife', 0, 'tax_deferred', 'code', 'P112 WTR TAX-DEFER PLAN'),
    610: ('wife', 0, 'second_employer_contributes', 'code', 'P113 WTR EMPLYR CONTRIB'),
    611: ('wife', 0, 'second_employer_reported', 'wife_second_employer_period', 'P114 AMT EMPLYR CONTRIB'),
    612: ('wife', 0, 'second_employer_period', 'code', 'P114 EMPLYR CONTRIB PER'),
    613: ('wife', 0, 'second_employer_percent', 'percent', 'P114 PCT EMPLYR CONTRIB'),
    614: ('wife', 0, 'previous_coverage', 'code', 'P115 WTR PNSN W/PREV EMPLYR'),
    615: ('wife', 1, 'type', 'code', 'P116 TYPE PREV PENSION-#1'),
    616: ('wife', 1, 'combo_at_exit', 'dollars', 'P117 ACCT AMT WHEN LEFT PREV EMPLYR-#1'),
    617: ('wife', 1, 'combo_disposition', 'code', 'P118 WHAT DID W/PREV PNSN-#1'),
    618: ('wife', 1, 'combo_amount', 'dollars', 'P119 AMT NOW PREV PNSN ACCT-#1'),
    619: ('wife', 1, 'combo_annuity_age', 'years', 'P120 AGE REC IF ANNUITY-#1'),
    620: ('wife', 1, 'combo_annuity_reported', 'wife_1_combo_annuity_period', 'P121 AMT PREV ANNUITY-#1'),
    621: ('wife', 1, 'combo_annuity_period', 'code', 'P121 PREV ANNUITY PER-#1'),
    622: ('wife', 1, 'status_1', 'code', 'P122 STATUS PREV PNSN MEN1-#1'),
    623: ('wife', 1, 'status_2', 'code', 'P122 STATUS PREV PNSN MEN2-#1'),
    624: ('wife', 1, 'status_3', 'code', 'P122 STATUS PREV PNSN MEN3-#1'),
    625: ('wife', 1, 'status_4', 'code', 'P122 STATUS PREV PNSN MEN4-#1'),
    626: ('wife', 1, 'status_5', 'code', 'P122 STATUS PREV PNSN MEN5-#1'),
    627: ('wife', 1, 'status_6', 'code', 'P122 STATUS PREV PNSN MEN6-#1'),
    628: ('wife', 1, 'first_payment_month', 'month', 'P123 MO REC PREV PNSN-#1'),
    629: ('wife', 1, 'first_payment_year', 'year', 'P123 YR REC PREV PNSN-#1'),
    630: ('wife', 1, 'benefit_reported', 'wife_1_benefit_period', 'P124 PREV PNSN BENEFIT AMT-#1'),
    631: ('wife', 1, 'benefit_period', 'code', 'P124 BENEFIT PER-#1'),
    632: ('wife', 1, 'cash_settlement', 'dollars', 'P127 PREV PNSN CASH SETTLEMNT AMT-#1'),
    633: ('wife', 1, 'settlement_use_1', 'code', 'P128 WHAT DID W/CASH MEN1-#1'),
    634: ('wife', 1, 'settlement_use_2', 'code', 'P128 WHAT DID W/CASH MEN2-#1'),
    635: ('wife', 1, 'settlement_use_3', 'code', 'P128 WHAT DID W/CASH MEN3-#1'),
    636: ('wife', 1, 'settlement_use_4', 'code', 'P128 WHAT DID W/CASH MEN4-#1'),
    637: ('wife', 1, 'settlement_use_5', 'code', 'P128 WHAT DID W/CASH MEN5-#1'),
    638: ('wife', 1, 'settlement_use_6', 'code', 'P128 WHAT DID W/CASH MEN6-#1'),
    639: ('wife', 1, 'ira_amount', 'dollars', 'P129 PREV PNSN IRA AMT-#1'),
    640: ('wife', 1, 'expected_age', 'years', 'P131 AGE EXPECT REC PREV PNSN-#1'),
    641: ('wife', 1, 'expected_reported', 'wife_1_expected_period', 'P132 AMT EXPECT REC PREV PNSN-#1'),
    642: ('wife', 1, 'expected_period', 'code', 'P132 PREV PNSN PER-#1'),
    643: ('wife', 1, 'expected_percent', 'percent', 'P132 PCT EXPECT REC PREV PNSN-#1'),
    644: ('wife', 1, 'expected_lump_sum', 'dollars', 'P132 LUMP SUM EXPECT PREV PNSN-#1'),
    645: ('wife', 1, 'dc_at_exit', 'dollars', 'P133 ACCT AMT WHEN LEFT PREV EMPLYR-#1'),
    646: ('wife', 1, 'dc_disposition', 'code', 'P134 WHAT DID W/PREV PNSN-#1'),
    647: ('wife', 1, 'dc_amount', 'dollars', 'P135 ACCT AMT PREV PNSN NOW-#1'),
    648: ('wife', 1, 'dc_annuity_age', 'years', 'P136 AGE BEGAN REC ANNUITY-#1'),
    649: ('wife', 1, 'dc_annuity_reported', 'wife_1_dc_annuity_period', 'P137 AMT PREV ANNUITY-#1'),
    650: ('wife', 1, 'dc_annuity_period', 'code', 'P137 PREV ANNUITY PER-#1'),
    651: ('wife', 1, 'eligibility_age', 'years', 'P138 AGE ELIG PREV PNSN-#1'),
    652: ('wife', 0, 'another_plan', 'code', 'P139 WTR SECOND PREV PENSION'),
    653: ('wife', 2, 'type', 'code', 'P116 TYPE PREV PENSION-#2'),
    654: ('wife', 2, 'combo_at_exit', 'dollars', 'P117 ACCT AMT WHEN LEFT PREV EMPLYR-#2'),
    655: ('wife', 2, 'combo_disposition', 'code', 'P118 WHAT DID W/PREV PNSN-#2'),
    656: ('wife', 2, 'combo_amount', 'dollars', 'P119 AMT NOW PREV PNSN ACCT-#2'),
    657: ('wife', 2, 'combo_annuity_age', 'years', 'P120 AGE REC IF ANNUITY-#2'),
    658: ('wife', 2, 'combo_annuity_reported', 'wife_2_combo_annuity_period', 'P121 AMT PREV ANNUITY-#2'),
    659: ('wife', 2, 'combo_annuity_period', 'code', 'P121 PREV ANNUITY PER-#2'),
    660: ('wife', 2, 'status_1', 'code', 'P122 STATUS PREV PNSN MEN1-#2'),
    661: ('wife', 2, 'status_2', 'code', 'P122 STATUS PREV PNSN MEN2-#2'),
    662: ('wife', 2, 'status_3', 'code', 'P122 STATUS PREV PNSN MEN3-#2'),
    663: ('wife', 2, 'status_4', 'code', 'P122 STATUS PREV PNSN MEN4-#2'),
    664: ('wife', 2, 'status_5', 'code', 'P122 STATUS PREV PNSN MEN5-#2'),
    665: ('wife', 2, 'status_6', 'code', 'P122 STATUS PREV PNSN MEN6-#2'),
    666: ('wife', 2, 'first_payment_month', 'month', 'P123 MO REC PREV PNSN-#2'),
    667: ('wife', 2, 'first_payment_year', 'year', 'P123 YR REC PREV PNSN-#2'),
    668: ('wife', 2, 'benefit_reported', 'wife_2_benefit_period', 'P124 PREV PNSN BENEFIT AMT-#2'),
    669: ('wife', 2, 'benefit_period', 'code', 'P124 BENEFIT PER-#2'),
    670: ('wife', 2, 'cash_settlement', 'dollars', 'P127 PREV PNSN CASH SETTLEMNT AMT-#2'),
    671: ('wife', 2, 'settlement_use_1', 'code', 'P128 WHAT DID W/CASH MEN1-#2'),
    672: ('wife', 2, 'settlement_use_2', 'code', 'P128 WHAT DID W/CASH MEN2-#2'),
    673: ('wife', 2, 'settlement_use_3', 'code', 'P128 WHAT DID W/CASH MEN3-#2'),
    674: ('wife', 2, 'settlement_use_4', 'code', 'P128 WHAT DID W/CASH MEN4-#2'),
    675: ('wife', 2, 'settlement_use_5', 'code', 'P128 WHAT DID W/CASH MEN5-#2'),
    676: ('wife', 2, 'settlement_use_6', 'code', 'P128 WHAT DID W/CASH MEN6-#2'),
    677: ('wife', 2, 'ira_amount', 'dollars', 'P129 PREV PNSN IRA AMT-#2'),
    678: ('wife', 2, 'expected_age', 'years', 'P131 AGE EXPECT REC PREV PNSN-#2'),
    679: ('wife', 2, 'expected_reported', 'wife_2_expected_period', 'P132 AMT EXPECT REC PREV PNSN-#2'),
    680: ('wife', 2, 'expected_period', 'code', 'P132 PREV PNSN PER-#2'),
    681: ('wife', 2, 'expected_percent', 'percent', 'P132 PCT EXPECT REC PREV PNSN-#2'),
    682: ('wife', 2, 'expected_lump_sum', 'dollars', 'P132 LUMP SUM EXPECT PREV PNSN-#2'),
    683: ('wife', 2, 'dc_at_exit', 'dollars', 'P133 ACCT AMT WHEN LEFT PREV EMPLYR-#2'),
    684: ('wife', 2, 'dc_disposition', 'code', 'P134 WHAT DID W/PREV PNSN-#2'),
    685: ('wife', 2, 'dc_amount', 'dollars', 'P135 ACCT AMT PREV PNSN NOW-#2'),
    686: ('wife', 2, 'dc_annuity_age', 'years', 'P136 AGE BEGAN REC ANNUITY-#2'),
    687: ('wife', 2, 'dc_annuity_reported', 'wife_2_dc_annuity_period', 'P137 AMT PREV ANNUITY-#2'),
    688: ('wife', 2, 'dc_annuity_period', 'code', 'P137 PREV ANNUITY PER-#2'),
    689: ('wife', 2, 'eligibility_age', 'years', 'P138 AGE ELIG PREV PNSN-#2'),
    690: ('head', 0, 'business_asset', 'annual dollars', 'HD ASSET INCOME FROM BUSINESS-1998'),
    691: ('wife', 0, 'business_asset', 'annual dollars', 'WF ASSET INCOME FROM BUSINESS-1998'),
    692: ('family', 0, 'interview', 'identifier', '2001 FAMILY INTERVIEW (ID) NUMBER'),
    693: ('family', 0, 'ira_annuity_addition', 'code', 'W43 WTR CHANGED IRA/PRIVATE ANNUITY'),
    694: ('family', 0, 'ira_annuity_addition_amount', 'dollars, W43 interval unresolved', 'W44 AMT INVESTED IN IRA/ANNUITY'),
    695: ('family', 0, 'pension_annuity_ira_cashout', 'code', 'W48 WTR CASHED PNSN/ANNTY/IRA'),
    696: ('family', 0, 'pension_annuity_ira_cashout_amount', 'dollars since January 1999', 'W49 VALUE PENSION/ANNUITY/IRA'),
    697: ('head', 0, 'business_asset', 'annual dollars', 'HD ASSET INCOME FROM BUSINESS-2000'),
    698: ('wife', 0, 'business_asset', 'annual dollars', 'WF ASSET INCOME FROM BUSINESS-2000'),
    699: ('family', 0, 'interview', 'identifier', '2003 FAMILY INTERVIEW (ID) NUMBER'),
    700: ('head', 0, 'rent_receipt', 'code', 'G25A WHETHER RENT HEAD'),
    701: ('head', 0, 'dividends_receipt', 'code', 'G25B WHETHER DIVIDENDS HEAD'),
    702: ('head', 0, 'interest_receipt', 'code', 'G25C WHETHER INTEREST HEAD'),
    703: ('head', 0, 'trusts_reported', 'head_trusts_period', 'G25D TRUST FUND OF HEAD'),
    704: ('head', 0, 'va_pension_receipt', 'code', 'G37 WHETHER HEAD VA PENSION'),
    705: ('head', 0, 'retirement_pensions_receipt', 'code', 'G40A WTR NONVA RETIREMT-HEAD'),
    706: ('head', 0, 'annuities_receipt', 'code', 'G40B WHETHER HEAD ANNUITIES'),
    707: ('head', 0, 'other_retirement_receipt', 'code', 'G40C WHETHER HEAD OTR PENSION'),
    708: ('wife', 0, 'rent_receipt', 'code', 'G59 WHETHER WIFE RENT'),
    709: ('wife', 0, 'rent_reported', 'wife_rent_period', 'RENT OF WIFE AMT'),
    710: ('wife', 0, 'rent_period', 'code', 'RENT OF WIFE PER'),
    711: ('wife', 0, 'dividends_receipt', 'code', 'G59 WHETHER WIFE DIVIDENDS'),
    712: ('wife', 0, 'interest_receipt', 'code', 'G59 WHETHER WIFE INTEREST'),
    713: ('wife', 0, 'trusts_receipt', 'code', 'G59 WHETHER WIFE TRUST FUND'),
    714: ('wife', 0, 'retirement_annuities_receipt', 'code', 'G61 WTR WF RECD PENS/ANNUITY'),
    715: ('family', 0, 'revised_dividends_reported', 'family_revised_dividends_period', 'W20E REVISED DIVIDENDS'),
    716: ('family', 0, 'revised_dividends_period', 'code', 'W20E REVISED DIVIDENDS PER'),
    717: ('family', 0, 'revised_interest_reported', 'family_revised_interest_period', 'W31E REVISED INTEREST'),
    718: ('family', 0, 'revised_interest_period', 'code', 'W31E REVISED INTEREST PER'),
    719: ('family', 0, 'ira_annuity_addition_amount', 'dollars since January 2001', 'W44 AMT INVESTED IN IRA/ANNUITY'),
    720: ('family', 0, 'pension_annuity_ira_cashout_amount', 'dollars since January 2001', 'W49 VALUE PENSION/ANNUITY/IRA'),
    721: ('head', 0, 'third_plan', 'code', 'P69 WTR 3RD PREV PENSION'),
    722: ('wife', 0, 'third_plan', 'code', 'P139 WTR 3RD PREV PENSION'),
    723: ('head', 0, 'business_asset', 'annual dollars', 'HD ASSET INCOME FROM BUSINESS LAST YEAR'),
    724: ('wife', 0, 'business_asset', 'annual dollars', 'WF ASSET INCOME FROM BUSINESS LAST YEAR'),
    725: ('family', 0, 'interview', 'identifier', '2005 FAMILY INTERVIEW (ID) NUMBER'),
    726: ('wife', 0, 'rent_receipt', 'code', 'G59A WHETHER WIFE RENT'),
    727: ('wife', 0, 'dividends_receipt', 'code', 'G59B WHETHER WIFE DIVIDENDS'),
    728: ('wife', 0, 'interest_receipt', 'code', 'G59C WHETHER WIFE INTEREST'),
    729: ('wife', 0, 'trusts_receipt', 'code', 'G59D WHETHER WIFE TRUST FUND'),
    730: ('family', 0, 'ira_annuity_addition_amount', 'dollars since January 2003', 'W44 AMT INVESTED IN IRA/ANNUITY'),
    731: ('family', 0, 'pension_annuity_ira_cashout_amount', 'dollars since January 2003', 'W49 VALUE PENSION/ANNUITY/IRA'),
    732: ('family', 0, 'retirement_pensions_receipt_year_before_last', 'code', 'R25 WTR RECD RETIREMENT YR BEFORE LAST'),
    733: ('family', 0, 'retirement_pensions_year_before_last_reported', 'family_retirement_pensions_year_before_last_period', 'R26 RETIREMENT AMOUNT YEAR BEFORE LAST'),
    734: ('family', 0, 'retirement_pensions_year_before_last_period', 'code', 'R26 RETIREMENT PER YEAR BEFORE LAST'),
    735: ('family', 0, 'va_pension_receipt_year_before_last', 'code', 'R29 WTR RECD VA PENSION YR BEFORE LAST'),
    736: ('family', 0, 'va_pension_year_before_last_reported', 'family_va_pension_year_before_last_period', 'R31 VA PENSION AMOUNT YEAR BEFORE LAST'),
    737: ('family', 0, 'va_pension_year_before_last_period', 'code', 'R31 VA PENSION PER YEAR BEFORE LAST'),
    738: ('head', 0, 'business_asset', 'annual dollars', 'HD ASSET INCOME FROM BUSINESS-2004'),
    739: ('head', 0, 'rent', 'annual dollars', 'HEAD RENT INCOME-2004'),
    740: ('head', 0, 'dividends', 'annual dollars', 'HEAD DIVIDENDS-2004'),
    741: ('head', 0, 'interest', 'annual dollars', 'HEAD INTEREST INCOME-2004'),
    742: ('head', 0, 'trusts', 'annual dollars', 'HEAD INCOME FROM TRUSTS/ROYALTIES-2004'),
    743: ('wife', 0, 'business_asset', 'annual dollars', 'WF ASSET INCOME FROM BUSINESS-2004'),
    744: ('wife', 0, 'rent', 'annual dollars', 'WIFE RENT INCOME-2004'),
    745: ('wife', 0, 'dividends', 'annual dollars', 'WIFE DIVIDENDS-2004'),
    746: ('wife', 0, 'interest', 'annual dollars', 'WIFE INTEREST INCOME-2004'),
    747: ('wife', 0, 'trusts', 'annual dollars', 'WIFE INCOME FROM TRUSTS/ROYALTIES-2004'),
    748: ('head', 0, 'va_pension', 'annual dollars', 'HEAD VA PENSION-2004'),
    749: ('head', 0, 'retirement_pensions', 'annual dollars', 'HEAD RETIREMENT/PENSIONS-2004'),
    750: ('head', 0, 'annuities', 'annual dollars', 'HEAD ANNUITIES-2004'),
    751: ('head', 0, 'other_retirement', 'annual dollars', 'HEAD OTHER RETIREMENT-2004'),
    752: ('wife', 0, 'retirement_annuities', 'annual dollars', 'WIFE RETIREMENT/ANNUITIES-2004'),
    753: ('ofum', 0, 'asset', 'annual dollars', 'TOTAL ASSET INCOME OF OTR FU MEMBRS-2004'),
    754: ('ofum', 0, 'va_pension', 'annual dollars', 'OTHER FU MEMBERS VA PENSION-2004'),
    755: ('ofum', 0, 'retirement_annuities', 'annual dollars', 'OTHER FU MEMBR RETIREMENT/ANNUITIES-2004'),
    756: ('family', 0, 'interview', 'identifier', '2007 FAMILY INTERVIEW (ID) NUMBER'),
    757: ('family', 0, 'ira_annuity_addition_amount', 'dollars since January 2005', 'W44 AMT INVESTED IN IRA/ANNUITY'),
    758: ('family', 0, 'pension_annuity_ira_cashout_amount', 'dollars since January 2005', 'W49 VALUE PENSION/ANNUITY/IRA'),
    759: ('head', 0, 'business_asset', 'annual dollars', 'HD ASSET INCOME FROM BUSINESS-2006'),
    760: ('head', 0, 'rent', 'annual dollars', 'HEAD RENT INCOME-2006'),
    761: ('head', 0, 'dividends', 'annual dollars', 'HEAD DIVIDENDS-2006'),
    762: ('head', 0, 'interest', 'annual dollars', 'HEAD INTEREST INCOME-2006'),
    763: ('head', 0, 'trusts', 'annual dollars', 'HEAD INCOME FROM TRUSTS/ROYALTIES-2006'),
    764: ('wife', 0, 'business_asset', 'annual dollars', 'WF ASSET INCOME FROM BUSINESS-2006'),
    765: ('wife', 0, 'rent', 'annual dollars', 'WIFE RENT INCOME-2006'),
    766: ('wife', 0, 'dividends', 'annual dollars', 'WIFE DIVIDENDS-2006'),
    767: ('wife', 0, 'interest', 'annual dollars', 'WIFE INTEREST INCOME-2006'),
    768: ('wife', 0, 'trusts', 'annual dollars', 'WIFE INCOME FROM TRUSTS/ROYALTIES-2006'),
    769: ('head', 0, 'va_pension', 'annual dollars', 'HEAD VA PENSION-2006'),
    770: ('head', 0, 'retirement_pensions', 'annual dollars', 'HEAD RETIREMENT/PENSIONS-2006'),
    771: ('head', 0, 'annuities', 'annual dollars', 'HEAD ANNUITIES-2006'),
    772: ('head', 0, 'other_retirement', 'annual dollars', 'HEAD OTHER RETIREMENT-2006'),
    773: ('wife', 0, 'retirement_annuities', 'annual dollars', 'WIFE RETIREMENT/ANNUITIES-2006'),
    774: ('ofum', 0, 'asset', 'annual dollars', 'TOTAL ASSET INCOME OF OTR FU MEMBRS-2006'),
    775: ('ofum', 0, 'va_pension', 'annual dollars', 'OTHER FU MEMBERS VA PENSION-2006'),
    776: ('ofum', 0, 'retirement_annuities', 'annual dollars', 'OTHER FU MEMBR RETIREMENT/ANNUITIES-2006'),
    777: ('family', 0, 'interview', 'identifier', '2009 FAMILY INTERVIEW (ID) NUMBER'),
    778: ('family', 0, 'ira_annuity_addition', 'code', 'W43 WTR PUT MONEY IN PRIVATE ANNUITY/IRA'),
    779: ('family', 0, 'ira_annuity_addition_amount', 'dollars since January 2007', 'W44 AMT INVESTED IN IRA/ANNUITY'),
    780: ('family', 0, 'pension_annuity_ira_cashout_amount', 'dollars since January 2007', 'W49 VALUE PENSION/ANNUITY/IRA'),
    781: ('family', 0, 'retirement_annuities_receipt_year_before_last', 'code', 'R25 WTR RECD RETIREMENT YR BEFORE LAST'),
    782: ('head', 0, 'business_asset', 'annual dollars', 'HD ASSET INCOME FROM BUSINESS-2008'),
    783: ('head', 0, 'rent', 'annual dollars', 'HEAD RENT INCOME-2008'),
    784: ('head', 0, 'dividends', 'annual dollars', 'HEAD DIVIDENDS-2008'),
    785: ('head', 0, 'interest', 'annual dollars', 'HEAD INTEREST INCOME-2008'),
    786: ('head', 0, 'trusts', 'annual dollars', 'HEAD INCOME FROM TRUSTS/ROYALTIES-2008'),
    787: ('wife', 0, 'business_asset', 'annual dollars', 'WF ASSET INCOME FROM BUSINESS-2008'),
    788: ('wife', 0, 'rent', 'annual dollars', 'WIFE RENT INCOME-2008'),
    789: ('wife', 0, 'dividends', 'annual dollars', 'WIFE DIVIDENDS-2008'),
    790: ('wife', 0, 'interest', 'annual dollars', 'WIFE INTEREST INCOME-2008'),
    791: ('wife', 0, 'trusts', 'annual dollars', 'WIFE INCOME FROM TRUSTS/ROYALTIES-2008'),
    792: ('head', 0, 'va_pension', 'annual dollars', 'HEAD VA PENSION-2008'),
    793: ('head', 0, 'retirement_pensions', 'annual dollars', 'HEAD RETIREMENT/PENSIONS-2008'),
    794: ('head', 0, 'annuities', 'annual dollars', 'HEAD ANNUITIES-2008'),
    795: ('head', 0, 'other_retirement', 'annual dollars', 'HEAD OTHER RETIREMENT-2008'),
    796: ('wife', 0, 'retirement_annuities', 'annual dollars', 'WIFE RETIREMENT/ANNUITIES-2008'),
    797: ('ofum', 0, 'asset', 'annual dollars', 'TOTAL ASSET INCOME OF OTR FU MEMBRS-2008'),
    798: ('ofum', 0, 'va_pension', 'annual dollars', 'OTHER FU MEMBERS VA PENSION-2008'),
    799: ('ofum', 0, 'retirement_annuities', 'annual dollars', 'OTHER FU MEMBR RETIREMENT/ANNUITIES-2008'),
    800: ('family', 0, 'interview', 'identifier', '2011 FAMILY INTERVIEW (ID) NUMBER'),
    801: ('head', 0, 'va_pension_svcmen_receipt', 'code', 'G37A WTR VA PENSION SVCMEN TYPE HD'),
    802: ('head', 0, 'va_pension_disability_receipt', 'code', 'G37A WTR VA PENSION DISABILITY TYPE HD'),
    803: ('head', 0, 'va_pension_gi_bill_receipt', 'code', 'G37A WTR VA PENSION GI BILL TYPE HD'),
    804: ('head', 0, 'va_pension_other_receipt', 'code', 'G37A WTR VA PENSION OTHER TYPE HD'),
    805: ('family', 0, 'ira_annuity_addition_amount', 'dollars since January 2009', 'W44 AMT INVESTED IN IRA/ANNUITY'),
    806: ('family', 0, 'pension_annuity_ira_cashout_amount', 'dollars since January 2009', 'W49 VALUE PENSION/ANNUITY/IRA'),
    807: ('head', 0, 'coverage', 'code', 'P1 WTR PNSN AT CURR JOB - HD'),
    808: ('head', 0, 'eligible', 'code', 'P1A WTR ELIGIBLE FOR PLAN - HD'),
    809: ('head', 0, 'future_eligibility', 'code', 'P7 WTR EVER ELIG FOR PLAN - HD'),
    810: ('head', 0, 'years_to_eligibility', 'years', 'P8 # YRS TILL ELIGIBLE - HD'),
    811: ('head', 0, 'vesting', 'code', 'P9 WTR VESTED - HD'),
    812: ('head', 0, 'years_to_vesting', 'years', 'P10 # YRS TILL VESTED - HD'),
    813: ('head', 0, 'employee_contributes', 'code', 'P11 WTR CONTRIB TO PENSION - HD'),
    814: ('head', 0, 'required', 'code', 'P12 WTR CONTRIB REQUIRED - HD'),
    815: ('head', 0, 'required_reported', 'head_required_period', 'P13 REQUIRED AMT - HD'),
    816: ('head', 0, 'required_period', 'code', 'P13 REQUIRED AMT PER - HD'),
    817: ('head', 0, 'required_percent', 'percent', 'P13 REQUIRED PCT - HD'),
    818: ('head', 0, 'voluntary', 'code', 'P14 WTR VOLUNTARY CONTRIB - HD'),
    819: ('head', 0, 'voluntary_reported', 'head_voluntary_period', 'P15 VOLUNTARY AMT - HD'),
    820: ('head', 0, 'voluntary_period', 'code', 'P15 VOLUNTARY AMT PER - HD'),
    821: ('head', 0, 'voluntary_percent', 'percent', 'P15 VOLUNTARY PCT - HD'),
    822: ('head', 0, 'current_type', 'code', 'P16 HOW BENEFIT FIGURED - HD'),
    823: ('head', 0, 'employer_contributes', 'code', 'P17 WTR EMPLYR CONTRIB - HD'),
    824: ('head', 0, 'employer_reported', 'head_employer_period', 'P18 AMT EMPLYR CONTRIB - HD'),
    825: ('head', 0, 'employer_period', 'code', 'P18 EMPLYR AMT PER - HD'),
    826: ('head', 0, 'employer_percent', 'percent', 'P18 PCT EMPLYR CONTRIB - HD'),
    827: ('head', 0, 'employer_benefit_age', 'years', 'P19 AGE PENSION INCL EMPLYR CONTRIB - HD'),
    828: ('head', 0, 'current_amount', 'dollars', 'P20 AMT IN PENSION ACCT NOW - HD'),
    829: ('head', 0, 'full_age', 'years', 'P22A AGE ELIGIBLE FOR FULL PNSN (YRS)-HD'),
    830: ('head', 0, 'full_age_months', 'months', 'P22B AGE ELIGIBLE FOR FULL PNSN (MOS)-HD'),
    831: ('head', 0, 'any_age', 'years', 'P22C AGE ELIGIBLE FOR ANY PNSN (YRS)-HD'),
    832: ('head', 0, 'any_age_months', 'months', 'P22D AGE ELIGIBLE FOR ANY PNSN (MOS)-HD'),
    833: ('head', 0, 'expected_age', 'years', 'P32 AGE EXPECT RECEIVE BENEFITS-HD'),
    834: ('head', 0, 'tax_deferred', 'code', 'P42 WTR TAX-DEFER PLAN - HD'),
    835: ('head', 0, 'second_employer_contributes', 'code', 'P43 WTR EMPLYR CONTRIB - HD'),
    836: ('head', 0, 'second_employer_reported', 'head_second_employer_period', 'P44 AMT EMPLYR CONTRIB - HD'),
    837: ('head', 0, 'second_employer_period', 'code', 'P44 EMPLYR CONTRIB PER - HD'),
    838: ('head', 0, 'second_employer_percent', 'percent', 'P44 PCT EMPLYR CONTRIB - HD'),
    839: ('head', 0, 'previous_coverage', 'code', 'P45 WTR PNSN W/PREV EMPLYR - HD'),
    840: ('head', 1, 'type', 'code', 'P46 TYPE PREV PENSION-#1 - HD'),
    841: ('head', 1, 'combo_at_exit', 'dollars', 'P47 ACCT AMT WHEN LEFT PREV EMP-#1 - HD'),
    842: ('head', 1, 'combo_disposition', 'code', 'P48 WHAT DID W/PREV PNSN-#1 - HD'),
    843: ('head', 1, 'combo_amount', 'dollars', 'P49 AMT NOW PREV PNSN ACCT-#1 - HD'),
    844: ('head', 1, 'combo_annuity_age', 'years', 'P50 AGE REC IF ANNUITY-#1 - HD'),
    845: ('head', 1, 'combo_annuity_reported', 'head_1_combo_annuity_period', 'P51 AMT PREV ANNUITY-#1 - HD'),
    846: ('head', 1, 'combo_annuity_period', 'code', 'P51 PREV ANNUITY PER-#1 - HD'),
    847: ('head', 1, 'status_1', 'code', 'P52 STATUS PREV PNSN MEN1-#1 - HD'),
    848: ('head', 1, 'status_2', 'code', 'P52 STATUS PREV PNSN MEN2-#1 - HD'),
    849: ('head', 1, 'status_3', 'code', 'P52 STATUS PREV PNSN MEN3-#1 - HD'),
    850: ('head', 1, 'status_4', 'code', 'P52 STATUS PREV PNSN MEN4-#1 - HD'),
    851: ('head', 1, 'status_5', 'code', 'P52 STATUS PREV PNSN MEN5-#1 - HD'),
    852: ('head', 1, 'status_6', 'code', 'P52 STATUS PREV PNSN MEN6-#1 - HD'),
    853: ('head', 1, 'first_payment_month', 'month', 'P53 MO REC PREV PNSN-#1 - HD'),
    854: ('head', 1, 'first_payment_year', 'year', 'P53 YR REC PREV PNSN-#1 - HD'),
    855: ('head', 1, 'benefit_reported', 'head_1_benefit_period', 'P54 PREV PNSN BENEFIT AMT-#1 - HD'),
    856: ('head', 1, 'benefit_period', 'code', 'P54 BENEFIT PER-#1 - HD'),
    857: ('head', 1, 'cash_settlement', 'dollars', 'P57 PREV PNSN CASH SETTLEMNT AMT-#1 - HD'),
    858: ('head', 1, 'settlement_use_1', 'code', 'P58 WHAT DID W/CASH MEN1-#1 - HD'),
    859: ('head', 1, 'settlement_use_2', 'code', 'P58 WHAT DID W/CASH MEN2-#1 - HD'),
    860: ('head', 1, 'settlement_use_3', 'code', 'P58 WHAT DID W/CASH MEN3-#1 - HD'),
    861: ('head', 1, 'settlement_use_4', 'code', 'P58 WHAT DID W/CASH MEN4-#1 - HD'),
    862: ('head', 1, 'settlement_use_5', 'code', 'P58 WHAT DID W/CASH MEN5-#1 - HD'),
    863: ('head', 1, 'settlement_use_6', 'code', 'P58 WHAT DID W/CASH MEN6-#1 - HD'),
    864: ('head', 1, 'ira_amount', 'dollars', 'P59 PREV PNSN IRA AMT-#1 - HD'),
    865: ('head', 1, 'expected_age', 'years', 'P61 AGE EXPECT REC PREV PNSN-#1 - HD'),
    866: ('head', 1, 'expected_reported', 'head_1_expected_period', 'P62 AMT EXPECT REC PREV PNSN-#1 - HD'),
    867: ('head', 1, 'expected_period', 'code', 'P62 PREV PNSN PER-#1 - HD'),
    868: ('head', 1, 'expected_percent', 'percent', 'P62 PCT EXPECT REC PREV PNSN-#1 - HD'),
    869: ('head', 1, 'dc_at_exit', 'dollars', 'P63 ACCT AMT WHEN LEFT PREV EMP-#1 - HD'),
    870: ('head', 1, 'dc_disposition', 'code', 'P64 WHAT DID W/PREV PNSN-#1 - HD'),
    871: ('head', 1, 'dc_amount', 'dollars', 'P65 ACCT AMT PREV PNSN NOW-#1 - HD'),
    872: ('head', 1, 'dc_annuity_age', 'years', 'P66 AGE BEGAN REC ANNUITY-#1 - HD'),
    873: ('head', 1, 'dc_annuity_reported', 'head_1_dc_annuity_period', 'P67 AMT PREV ANNUITY-#1 - HD'),
    874: ('head', 1, 'dc_annuity_period', 'code', 'P67 PREV ANNUITY PER-#1 - HD'),
    875: ('head', 1, 'eligibility_age', 'years', 'P68 AGE ELIG PREV PNSN-#1 - HD'),
    876: ('head', 0, 'another_plan', 'code', 'P69 WTR SECOND PREV PENSION - HD'),
    877: ('head', 2, 'type', 'code', 'P46 TYPE PREV PENSION-#2 - HD'),
    878: ('head', 2, 'combo_at_exit', 'dollars', 'P47 ACCT AMT WHEN LEFT PREV EMP-#2 - HD'),
    879: ('head', 2, 'combo_disposition', 'code', 'P48 WHAT DID W/PREV PNSN-#2 - HD'),
    880: ('head', 2, 'combo_amount', 'dollars', 'P49 AMT NOW PREV PNSN ACCT-#2 - HD'),
    881: ('head', 2, 'combo_annuity_age', 'years', 'P50 AGE REC IF ANNUITY-#2 - HD'),
    882: ('head', 2, 'combo_annuity_reported', 'head_2_combo_annuity_period', 'P51 AMT PREV ANNUITY-#2 - HD'),
    883: ('head', 2, 'combo_annuity_period', 'code', 'P51 PREV ANNUITY PER-#2 - HD'),
    884: ('head', 2, 'status_1', 'code', 'P52 STATUS PREV PNSN MEN1-#2 - HD'),
    885: ('head', 2, 'status_2', 'code', 'P52 STATUS PREV PNSN MEN2-#2 - HD'),
    886: ('head', 2, 'status_3', 'code', 'P52 STATUS PREV PNSN MEN3-#2 - HD'),
    887: ('head', 2, 'status_4', 'code', 'P52 STATUS PREV PNSN MEN4-#2 - HD'),
    888: ('head', 2, 'status_5', 'code', 'P52 STATUS PREV PNSN MEN5-#2 - HD'),
    889: ('head', 2, 'status_6', 'code', 'P52 STATUS PREV PNSN MEN6-#2 - HD'),
    890: ('head', 2, 'first_payment_month', 'month', 'P53 MO REC PREV PNSN-#2 - HD'),
    891: ('head', 2, 'first_payment_year', 'year', 'P53 YR REC PREV PNSN-#2 - HD'),
    892: ('head', 2, 'benefit_reported', 'head_2_benefit_period', 'P54 PREV PNSN BENEFIT AMT-#2 - HD'),
    893: ('head', 2, 'benefit_period', 'code', 'P54 BENEFIT PER-#2 - HD'),
    894: ('head', 2, 'cash_settlement', 'dollars', 'P57 PREV PNSN CASH SETTLEMNT AMT-#2 - HD'),
    895: ('head', 2, 'settlement_use_1', 'code', 'P58 WHAT DID W/CASH MEN1-#2 - HD'),
    896: ('head', 2, 'settlement_use_2', 'code', 'P58 WHAT DID W/CASH MEN2-#2 - HD'),
    897: ('head', 2, 'settlement_use_3', 'code', 'P58 WHAT DID W/CASH MEN3-#2 - HD'),
    898: ('head', 2, 'settlement_use_4', 'code', 'P58 WHAT DID W/CASH MEN4-#2 - HD'),
    899: ('head', 2, 'settlement_use_5', 'code', 'P58 WHAT DID W/CASH MEN5-#2 - HD'),
    900: ('head', 2, 'settlement_use_6', 'code', 'P58 WHAT DID W/CASH MEN6-#2 - HD'),
    901: ('head', 2, 'ira_amount', 'dollars', 'P59 PREV PNSN IRA AMT-#2 - HD'),
    902: ('head', 2, 'expected_age', 'years', 'P61 AGE EXPECT REC PREV PNSN-#2 - HD'),
    903: ('head', 2, 'expected_reported', 'head_2_expected_period', 'P62 AMT EXPECT REC PREV PNSN-#2 - HD'),
    904: ('head', 2, 'expected_period', 'code', 'P62 PREV PNSN PER-#2 - HD'),
    905: ('head', 2, 'expected_percent', 'percent', 'P62 PCT EXPECT REC PREV PNSN-#2 - HD'),
    906: ('head', 2, 'dc_at_exit', 'dollars', 'P63 ACCT AMT WHEN LEFT PREV EMP-#2 - HD'),
    907: ('head', 2, 'dc_disposition', 'code', 'P64 WHAT DID W/PREV PNSN-#2 - HD'),
    908: ('head', 2, 'dc_amount', 'dollars', 'P65 ACCT AMT PREV PNSN NOW-#2 - HD'),
    909: ('head', 2, 'dc_annuity_age', 'years', 'P66 AGE BEGAN REC ANNUITY-#2 - HD'),
    910: ('head', 2, 'dc_annuity_reported', 'head_2_dc_annuity_period', 'P67 AMT PREV ANNUITY-#2 - HD'),
    911: ('head', 2, 'dc_annuity_period', 'code', 'P67 PREV ANNUITY PER-#2 - HD'),
    912: ('head', 2, 'eligibility_age', 'years', 'P68 AGE ELIG PREV PNSN-#2 - HD'),
    913: ('head', 0, 'third_plan', 'code', 'P69 WTR 3RD PREV PENSION - HD'),
    914: ('wife', 0, 'coverage', 'code', 'P1 WTR PNSN AT CURR JOB - WF'),
    915: ('wife', 0, 'eligible', 'code', 'P1A WTR ELIGIBLE FOR PLAN - WF'),
    916: ('wife', 0, 'future_eligibility', 'code', 'P7 WTR EVER ELIG FOR PLAN - WF'),
    917: ('wife', 0, 'years_to_eligibility', 'years', 'P8 # YRS TILL ELIGIBLE - WF'),
    918: ('wife', 0, 'vesting', 'code', 'P9 WTR VESTED - WF'),
    919: ('wife', 0, 'years_to_vesting', 'years', 'P10 # YRS TILL VESTED - WF'),
    920: ('wife', 0, 'employee_contributes', 'code', 'P11 WTR CONTRIB TO PENSION - WF'),
    921: ('wife', 0, 'required', 'code', 'P12 WTR CONTRIB REQUIRED - WF'),
    922: ('wife', 0, 'required_reported', 'wife_required_period', 'P13 REQUIRED AMT - WF'),
    923: ('wife', 0, 'required_period', 'code', 'P13 REQUIRED AMT PER - WF'),
    924: ('wife', 0, 'required_percent', 'percent', 'P13 REQUIRED PCT - WF'),
    925: ('wife', 0, 'voluntary', 'code', 'P14 WTR VOLUNTARY CONTRIB - WF'),
    926: ('wife', 0, 'voluntary_reported', 'wife_voluntary_period', 'P15 VOLUNTARY AMT - WF'),
    927: ('wife', 0, 'voluntary_period', 'code', 'P15 VOLUNTARY AMT PER - WF'),
    928: ('wife', 0, 'voluntary_percent', 'percent', 'P15 VOLUNTARY PCT - WF'),
    929: ('wife', 0, 'current_type', 'code', 'P16 HOW BENEFIT FIGURED - WF'),
    930: ('wife', 0, 'employer_contributes', 'code', 'P17 WTR EMPLYR CONTRIB - WF'),
    931: ('wife', 0, 'employer_reported', 'wife_employer_period', 'P18 AMT EMPLYR CONTRIB - WF'),
    932: ('wife', 0, 'employer_period', 'code', 'P18 EMPLYR AMT PER - WF'),
    933: ('wife', 0, 'employer_percent', 'percent', 'P18 PCT EMPLYR CONTRIB - WF'),
    934: ('wife', 0, 'employer_benefit_age', 'years', 'P19 AGE PENSION INCL EMPLYR CONTRIB - WF'),
    935: ('wife', 0, 'current_amount', 'dollars', 'P20 AMT IN PENSION ACCT NOW - WF'),
    936: ('wife', 0, 'full_age', 'years', 'P22A AGE ELIGIBLE FOR FULL PNSN (YRS)-WF'),
    937: ('wife', 0, 'full_age_months', 'months', 'P22B AGE ELIGIBLE FOR FULL PNSN (MOS)-WF'),
    938: ('wife', 0, 'any_age', 'years', 'P22C AGE ELIGIBLE FOR ANY PNSN (YRS)-WF'),
    939: ('wife', 0, 'any_age_months', 'months', 'P22D AGE ELIGIBLE FOR ANY PNSN (MOS)-WF'),
    940: ('wife', 0, 'expected_age', 'years', 'P32 AGE EXPECT RECEIVE BENEFITS-WF'),
    941: ('wife', 0, 'expected_reported', 'wife_expected_period', 'P34 ESTIMATED BENEFIT AMT - WF'),
    942: ('wife', 0, 'expected_period', 'code', 'P34 ESTIMATED BENEFIT PER - WF'),
    943: ('wife', 0, 'expected_percent', 'percent', 'P34 ESTIMATED BENEFIT PCT - WF'),
    944: ('wife', 0, 'tax_deferred', 'code', 'P42 WTR TAX-DEFER PLAN - WF'),
    945: ('wife', 0, 'second_employer_contributes', 'code', 'P43 WTR EMPLYR CONTRIB - WF'),
    946: ('wife', 0, 'second_employer_reported', 'wife_second_employer_period', 'P44 AMT EMPLYR CONTRIB - WF'),
    947: ('wife', 0, 'second_employer_period', 'code', 'P44 EMPLYR CONTRIB PER - WF'),
    948: ('wife', 0, 'second_employer_percent', 'percent', 'P44 PCT EMPLYR CONTRIB - WF'),
    949: ('wife', 0, 'previous_coverage', 'code', 'P45 WTR PNSN W/PREV EMPLYR - WF'),
    950: ('wife', 1, 'type', 'code', 'P46 TYPE PREV PENSION-#1 - WF'),
    951: ('wife', 1, 'combo_at_exit', 'dollars', 'P47 ACCT AMT WHEN LEFT PREV EMP-#1 - WF'),
    952: ('wife', 1, 'combo_disposition', 'code', 'P48 WHAT DID W/PREV PNSN-#1 - WF'),
    953: ('wife', 1, 'combo_amount', 'dollars', 'P49 AMT NOW PREV PNSN ACCT-#1 - WF'),
    954: ('wife', 1, 'combo_annuity_age', 'years', 'P50 AGE REC IF ANNUITY-#1 - WF'),
    955: ('wife', 1, 'combo_annuity_reported', 'wife_1_combo_annuity_period', 'P51 AMT PREV ANNUITY-#1 - WF'),
    956: ('wife', 1, 'combo_annuity_period', 'code', 'P51 PREV ANNUITY PER-#1 - WF'),
    957: ('wife', 1, 'status_1', 'code', 'P52 STATUS PREV PNSN MEN1-#1 - WF'),
    958: ('wife', 1, 'status_2', 'code', 'P52 STATUS PREV PNSN MEN2-#1 - WF'),
    959: ('wife', 1, 'status_3', 'code', 'P52 STATUS PREV PNSN MEN3-#1 - WF'),
    960: ('wife', 1, 'status_4', 'code', 'P52 STATUS PREV PNSN MEN4-#1 - WF'),
    961: ('wife', 1, 'status_5', 'code', 'P52 STATUS PREV PNSN MEN5-#1 - WF'),
    962: ('wife', 1, 'status_6', 'code', 'P52 STATUS PREV PNSN MEN6-#1 - WF'),
    963: ('wife', 1, 'first_payment_month', 'month', 'P53 MO REC PREV PNSN-#1 - WF'),
    964: ('wife', 1, 'first_payment_year', 'year', 'P53 YR REC PREV PNSN-#1 - WF'),
    965: ('wife', 1, 'benefit_reported', 'wife_1_benefit_period', 'P54 PREV PNSN BENEFIT AMT-#1 - WF'),
    966: ('wife', 1, 'benefit_period', 'code', 'P54 BENEFIT PER-#1 - WF'),
    967: ('wife', 1, 'cash_settlement', 'dollars', 'P57 PREV PNSN CASH SETTLEMNT AMT-#1 - WF'),
    968: ('wife', 1, 'settlement_use_1', 'code', 'P58 WHAT DID W/CASH MEN1-#1 - WF'),
    969: ('wife', 1, 'settlement_use_2', 'code', 'P58 WHAT DID W/CASH MEN2-#1 - WF'),
    970: ('wife', 1, 'settlement_use_3', 'code', 'P58 WHAT DID W/CASH MEN3-#1 - WF'),
    971: ('wife', 1, 'settlement_use_4', 'code', 'P58 WHAT DID W/CASH MEN4-#1 - WF'),
    972: ('wife', 1, 'settlement_use_5', 'code', 'P58 WHAT DID W/CASH MEN5-#1 - WF'),
    973: ('wife', 1, 'settlement_use_6', 'code', 'P58 WHAT DID W/CASH MEN6-#1 - WF'),
    974: ('wife', 1, 'ira_amount', 'dollars', 'P59 PREV PNSN IRA AMT-#1 - WF'),
    975: ('wife', 1, 'expected_age', 'years', 'P61 AGE EXPECT REC PREV PNSN-#1 - WF'),
    976: ('wife', 1, 'expected_reported', 'wife_1_expected_period', 'P62 AMT EXPECT REC PREV PNSN-#1 - WF'),
    977: ('wife', 1, 'expected_period', 'code', 'P62 PREV PNSN PER-#1 - WF'),
    978: ('wife', 1, 'expected_percent', 'percent', 'P62 PCT EXPECT REC PREV PNSN-#1 - WF'),
    979: ('wife', 1, 'dc_at_exit', 'dollars', 'P63 ACCT AMT WHEN LEFT PREV EMP-#1 - WF'),
    980: ('wife', 1, 'dc_disposition', 'code', 'P64 WHAT DID W/PREV PNSN-#1 - WF'),
    981: ('wife', 1, 'dc_amount', 'dollars', 'P65 ACCT AMT PREV PNSN NOW-#1 - WF'),
    982: ('wife', 1, 'dc_annuity_age', 'years', 'P66 AGE BEGAN REC ANNUITY-#1 - WF'),
    983: ('wife', 1, 'dc_annuity_reported', 'wife_1_dc_annuity_period', 'P67 AMT PREV ANNUITY-#1 - WF'),
    984: ('wife', 1, 'dc_annuity_period', 'code', 'P67 PREV ANNUITY PER-#1 - WF'),
    985: ('wife', 1, 'eligibility_age', 'years', 'P68 AGE ELIG PREV PNSN-#1 - WF'),
    986: ('wife', 0, 'another_plan', 'code', 'P69 WTR SECOND PREV PENSION - WF'),
    987: ('wife', 2, 'type', 'code', 'P46 TYPE PREV PENSION-#2 - WF'),
    988: ('wife', 2, 'combo_at_exit', 'dollars', 'P47 ACCT AMT WHEN LEFT PREV EMP-#2 - WF'),
    989: ('wife', 2, 'combo_disposition', 'code', 'P48 WHAT DID W/PREV PNSN-#2 - WF'),
    990: ('wife', 2, 'combo_amount', 'dollars', 'P49 AMT NOW PREV PNSN ACCT-#2 - WF'),
    991: ('wife', 2, 'combo_annuity_age', 'years', 'P50 AGE REC IF ANNUITY-#2 - WF'),
    992: ('wife', 2, 'combo_annuity_reported', 'wife_2_combo_annuity_period', 'P51 AMT PREV ANNUITY-#2 - WF'),
    993: ('wife', 2, 'combo_annuity_period', 'code', 'P51 PREV ANNUITY PER-#2 - WF'),
    994: ('wife', 2, 'status_1', 'code', 'P52 STATUS PREV PNSN MEN1-#2 - WF'),
    995: ('wife', 2, 'status_2', 'code', 'P52 STATUS PREV PNSN MEN2-#2 - WF'),
    996: ('wife', 2, 'status_3', 'code', 'P52 STATUS PREV PNSN MEN3-#2 - WF'),
    997: ('wife', 2, 'status_4', 'code', 'P52 STATUS PREV PNSN MEN4-#2 - WF'),
    998: ('wife', 2, 'status_5', 'code', 'P52 STATUS PREV PNSN MEN5-#2 - WF'),
    999: ('wife', 2, 'status_6', 'code', 'P52 STATUS PREV PNSN MEN6-#2 - WF'),
    1000: ('wife', 2, 'first_payment_month', 'month', 'P53 MO REC PREV PNSN-#2 - WF'),
    1001: ('wife', 2, 'first_payment_year', 'year', 'P53 YR REC PREV PNSN-#2 - WF'),
    1002: ('wife', 2, 'benefit_reported', 'wife_2_benefit_period', 'P54 PREV PNSN BENEFIT AMT-#2 - WF'),
    1003: ('wife', 2, 'benefit_period', 'code', 'P54 BENEFIT PER-#2 - WF'),
    1004: ('wife', 2, 'cash_settlement', 'dollars', 'P57 PREV PNSN CASH SETTLEMNT AMT-#2 - WF'),
    1005: ('wife', 2, 'settlement_use_1', 'code', 'P58 WHAT DID W/CASH MEN1-#2 - WF'),
    1006: ('wife', 2, 'settlement_use_2', 'code', 'P58 WHAT DID W/CASH MEN2-#2 - WF'),
    1007: ('wife', 2, 'settlement_use_3', 'code', 'P58 WHAT DID W/CASH MEN3-#2 - WF'),
    1008: ('wife', 2, 'settlement_use_4', 'code', 'P58 WHAT DID W/CASH MEN4-#2 - WF'),
    1009: ('wife', 2, 'settlement_use_5', 'code', 'P58 WHAT DID W/CASH MEN5-#2 - WF'),
    1010: ('wife', 2, 'settlement_use_6', 'code', 'P58 WHAT DID W/CASH MEN6-#2 - WF'),
    1011: ('wife', 2, 'ira_amount', 'dollars', 'P59 PREV PNSN IRA AMT-#2 - WF'),
    1012: ('wife', 2, 'expected_age', 'years', 'P61 AGE EXPECT REC PREV PNSN-#2 - WF'),
    1013: ('wife', 2, 'expected_reported', 'wife_2_expected_period', 'P62 AMT EXPECT REC PREV PNSN-#2 - WF'),
    1014: ('wife', 2, 'expected_period', 'code', 'P62 PREV PNSN PER-#2 - WF'),
    1015: ('wife', 2, 'expected_percent', 'percent', 'P62 PCT EXPECT REC PREV PNSN-#2 - WF'),
    1016: ('wife', 2, 'dc_at_exit', 'dollars', 'P63 ACCT AMT WHEN LEFT PREV EMP-#2 - WF'),
    1017: ('wife', 2, 'dc_disposition', 'code', 'P64 WHAT DID W/PREV PNSN-#2 - WF'),
    1018: ('wife', 2, 'dc_amount', 'dollars', 'P65 ACCT AMT PREV PNSN NOW-#2 - WF'),
    1019: ('wife', 2, 'dc_annuity_age', 'years', 'P66 AGE BEGAN REC ANNUITY-#2 - WF'),
    1020: ('wife', 2, 'dc_annuity_reported', 'wife_2_dc_annuity_period', 'P67 AMT PREV ANNUITY-#2 - WF'),
    1021: ('wife', 2, 'dc_annuity_period', 'code', 'P67 PREV ANNUITY PER-#2 - WF'),
    1022: ('wife', 2, 'eligibility_age', 'years', 'P68 AGE ELIG PREV PNSN-#2 - WF'),
    1023: ('wife', 0, 'third_plan', 'code', 'P69 WTR 3RD PREV PENSION - WF'),
    1024: ('head', 0, 'business_asset', 'annual dollars', 'HD ASSET INCOME FROM BUSINESS-2010'),
    1025: ('head', 0, 'rent', 'annual dollars', 'HEAD RENT INCOME-2010'),
    1026: ('head', 0, 'dividends', 'annual dollars', 'HEAD DIVIDENDS-2010'),
    1027: ('head', 0, 'interest', 'annual dollars', 'HEAD INTEREST INCOME-2010'),
    1028: ('head', 0, 'trusts', 'annual dollars', 'HEAD INCOME FROM TRUSTS/ROYALTIES-2010'),
    1029: ('wife', 0, 'business_asset', 'annual dollars', 'WF ASSET INCOME FROM BUSINESS-2010'),
    1030: ('wife', 0, 'rent', 'annual dollars', 'WIFE RENT INCOME-2010'),
    1031: ('wife', 0, 'dividends', 'annual dollars', 'WIFE DIVIDENDS-2010'),
    1032: ('wife', 0, 'interest', 'annual dollars', 'WIFE INTEREST INCOME-2010'),
    1033: ('wife', 0, 'trusts', 'annual dollars', 'WIFE INCOME FROM TRUSTS/ROYALTIES-2010'),
    1034: ('head', 0, 'va_pension', 'annual dollars', 'HEAD VA PENSION-2010'),
    1035: ('head', 0, 'retirement_pensions', 'annual dollars', 'HEAD RETIREMENT/PENSIONS-2010'),
    1036: ('head', 0, 'annuities', 'annual dollars', 'HEAD ANNUITIES-2010'),
    1037: ('head', 0, 'other_retirement', 'annual dollars', 'HEAD OTHER RETIREMENT-2010'),
    1038: ('wife', 0, 'retirement_annuities', 'annual dollars', 'WIFE RETIREMENT/ANNUITIES-2010'),
    1039: ('ofum', 0, 'asset', 'annual dollars', 'TOTAL ASSET INCOME OF OTR FU MEMBRS-2010'),
    1040: ('ofum', 0, 'va_pension', 'annual dollars', 'OTHER FU MEMBERS VA PENSION-2010'),
    1041: ('ofum', 0, 'retirement_annuities', 'annual dollars', 'OTHER FU MEMBR RETIREMENT/ANNUITIES-2010'),
    1042: ('family', 0, 'interview', 'identifier', '2013 FAMILY INTERVIEW (ID) NUMBER'),
    1043: ('head', 0, 'rent_receipt', 'code', 'G25A WHETHER RENT INCOME-HEAD'),
    1044: ('head', 0, 'rent_reported', 'head_rent_period', 'AMOUNT OF RENT INCOME-HEAD'),
    1045: ('head', 0, 'rent_period', 'code', 'AMOUNT OF RENT INCOME PER-HEAD'),
    1046: ('head', 0, 'dividends_receipt', 'code', 'G25B WHETHER DIVIDENDS INCOME-HEAD'),
    1047: ('head', 0, 'dividends_reported', 'head_dividends_period', 'DIVIDENDS INCOME-HEAD'),
    1048: ('head', 0, 'dividends_period', 'code', 'DIVIDENDS INCOME PER-HEAD'),
    1049: ('head', 0, 'interest_receipt', 'code', 'G25C WHETHER INTEREST INCOME-HEAD'),
    1050: ('head', 0, 'interest_reported', 'head_interest_period', 'AMOUNT OF INTEREST INCOME-HEAD'),
    1051: ('head', 0, 'interest_period', 'code', 'AMOUNT OF INTEREST INCOME PER-HEAD'),
    1052: ('head', 0, 'trusts_receipt', 'code', 'G25D WHETHER TRUST FUND INCOME-HEAD'),
    1053: ('head', 0, 'trusts_reported', 'head_trusts_period', 'AMOUNT TRUST FUND INCOME-HEAD'),
    1054: ('head', 0, 'trusts_period', 'code', 'AMOUNT TRUST FUND INCOME PER-HEAD'),
    1055: ('head', 0, 'va_pension_svcmen_receipt', 'code', 'G37A WTR VA PENSION SVCMEN TYPE-HD'),
    1056: ('head', 0, 'va_pension_disability_receipt', 'code', 'G37A WTR VA PENSION DISABILITY TYPE-HD'),
    1057: ('head', 0, 'va_pension_gi_bill_receipt', 'code', 'G37A WTR VA PENSION GI BILL TYPE-HD'),
    1058: ('head', 0, 'va_pension_other_receipt', 'code', 'G37A WTR VA PENSION OTHER TYPE-HD'),
    1059: ('head', 0, 'va_pension_reported', 'head_va_pension_period', 'AMOUNT VA PENSION INCOME-HEAD'),
    1060: ('head', 0, 'va_pension_period', 'code', 'AMOUNT VA PENSION INCOME PER-HEAD'),
    1061: ('head', 0, 'retirement_pensions_reported', 'head_retirement_pensions_period', 'AMOUNT NONVA RETIREMENT-HEAD'),
    1062: ('head', 0, 'retirement_pensions_period', 'code', 'AMOUNT NONVA RETIREMENT PER-HEAD'),
    1063: ('head', 0, 'annuities_receipt', 'code', 'G40B WTR ANNUITIES INCOME-HEAD'),
    1064: ('head', 0, 'annuities_reported', 'head_annuities_period', 'AMOUNT ANNUITIES INCOME-HEAD'),
    1065: ('head', 0, 'annuities_period', 'code', 'AMOUNT ANNUITIES INCOME PER-HEAD'),
    1066: ('head', 0, 'other_retirement_receipt', 'code', 'G40C WTR OTR PENSION INCOME-HEAD'),
    1067: ('head', 0, 'other_retirement_reported', 'head_other_retirement_period', 'AMOUNT OTR PENSION INCOME-HEAD'),
    1068: ('head', 0, 'other_retirement_period', 'code', 'AMOUNT OTR PENSION INCOME PER-HEAD'),
    1069: ('head', 0, 'iras_receipt', 'code', 'G40D WHETHER IRA INCOME-HEAD'),
    1070: ('head', 0, 'iras_reported', 'head_iras_period', 'AMOUNT IRA INCOME-HEAD'),
    1071: ('head', 0, 'iras_period', 'code', 'AMOUNT IRA INCOME PER-HEAD'),
    1072: ('wife', 0, 'rent_receipt', 'code', 'G59A WHETHER RENT INCOME-WIFE'),
    1073: ('wife', 0, 'rent_reported', 'wife_rent_period', 'AMOUNT RENT INCOME-WIFE'),
    1074: ('wife', 0, 'rent_period', 'code', 'AMOUNT RENT INCOME PER-WIFE'),
    1075: ('wife', 0, 'dividends_receipt', 'code', 'G59B WHETHER DIVIDEND INCOME-WIFE'),
    1076: ('wife', 0, 'dividends_reported', 'wife_dividends_period', 'AMOUNT DIVIDEND INCOME-WIFE'),
    1077: ('wife', 0, 'dividends_period', 'code', 'AMOUNT DIVIDEND INCOME PER-WIFE'),
    1078: ('wife', 0, 'interest_receipt', 'code', 'G59C WHETHER INTEREST INCOME-WIFE'),
    1079: ('wife', 0, 'interest_reported', 'wife_interest_period', 'AMOUNT INTEREST INCOME-WIFE'),
    1080: ('wife', 0, 'interest_period', 'code', 'AMOUNT INTEREST INCOME PER-WIFE'),
    1081: ('wife', 0, 'trusts_receipt', 'code', 'G59D WTR TRUST FUND INCOME-WIFE'),
    1082: ('wife', 0, 'trusts_reported', 'wife_trusts_period', 'AMOUNT TRUST INCOME-WIFE'),
    1083: ('wife', 0, 'trusts_period', 'code', 'AMOUNT TRUST FUND INCOME PER-WIFE'),
    1084: ('wife', 0, 'retirement_pensions_receipt', 'code', 'G61A WTR RETIREMENT INCOME-WIFE'),
    1085: ('wife', 0, 'retirement_pensions_reported', 'wife_retirement_pensions_period', 'AMOUNT RETIREMENT INCOME-WIFE'),
    1086: ('wife', 0, 'retirement_pensions_period', 'code', 'AMOUNT RETIREMENT INCOME PER-WIFE'),
    1087: ('wife', 0, 'annuities_receipt', 'code', 'G61C WTR ANNUITIES INCOME-WIFE'),
    1088: ('wife', 0, 'annuities_reported', 'wife_annuities_period', 'AMOUNT ANNUITIES INCOME-WIFE'),
    1089: ('wife', 0, 'annuities_period', 'code', 'AMOUNT ANNUITIES INCOME PER-WIFE'),
    1090: ('wife', 0, 'iras_receipt', 'code', 'G61E WHETHER IRA INCOME-WIFE'),
    1091: ('wife', 0, 'iras_reported', 'wife_iras_period', 'AMOUNT IRA INCOME-WIFE'),
    1092: ('wife', 0, 'iras_period', 'code', 'AMOUNT IRA INCOME PER-WIFE'),
    1093: ('wife', 0, 'other_retirement_receipt', 'code', 'G61G WHETHER OTHER PENSION INCOME-WIFE'),
    1094: ('wife', 0, 'other_retirement_reported', 'wife_other_retirement_period', 'AMOUNT OTHER PENSION INCOME-WIFE'),
    1095: ('wife', 0, 'other_retirement_period', 'code', 'AMOUNT OTHER PENSION INCOME WIFE-WIFE'),
    1096: ('family', 0, 'ira_annuity_addition_amount', 'dollars since January 2011', 'W44 AMT INVESTED IN IRA/ANNUITY'),
    1097: ('family', 0, 'pension_annuity_ira_cashout_amount', 'dollars since January 2011', 'W49 VALUE PENSION/ANNUITY/IRA'),
    1098: ('head', 0, 'employer_percent', 'percent', 'P18 PCT EMPLYR CONTRIB OF PAY - HD'),
    1099: ('head', 0, 'employer_match_percent', 'percent', 'P18B PCT  EMP % OF EMPLOYEE CONTRIB-HD'),
    1100: ('head', 0, 'second_employer_percent', 'percent', 'P44 PCT EMPLYR CONTRIB OF PAY - HD'),
    1101: ('head', 0, 'second_employer_match_percent', 'percent', 'P44B PCT  EMP % OF EMPLOYEE CONTRIB-HD'),
    1102: ('head', 0, 'previous_plans', 'code', 'P45A NUMBER OF PNSN W/PREV EMPLYR-HD'),
    1103: ('wife', 0, 'employer_match_percent', 'percent', 'P18B PCT  EMP % OF EMPLOYEE CONTRIB-WF'),
    1104: ('wife', 0, 'second_employer_percent', 'percent', 'P44 PCT EMPLYR CONTRIB OF PAY - WF'),
    1105: ('wife', 0, 'second_employer_match_percent', 'percent', 'P44B PCT  EMP % OF EMPLOYEE CONTRIB-WF'),
    1106: ('wife', 0, 'previous_plans', 'code', 'P45A NUMBER OF PNSN W/PREV EMPLYR-WF'),
    1107: ('head', 0, 'business_asset', 'annual dollars', 'HD ASSET INCOME FROM BUSINESS-2012'),
    1108: ('head', 0, 'rent', 'annual dollars', 'HEAD RENT INCOME-2012'),
    1109: ('head', 0, 'dividends', 'annual dollars', 'HEAD DIVIDENDS-2012'),
    1110: ('head', 0, 'interest', 'annual dollars', 'HEAD INTEREST INCOME-2012'),
    1111: ('head', 0, 'trusts', 'annual dollars', 'HEAD INCOME FROM TRUSTS/ROYALTIES-2012'),
    1112: ('wife', 0, 'business_asset', 'annual dollars', 'WF ASSET INCOME FROM BUSINESS-2012'),
    1113: ('wife', 0, 'rent', 'annual dollars', 'WIFE RENT INCOME-2012'),
    1114: ('wife', 0, 'dividends', 'annual dollars', 'WIFE DIVIDENDS-2012'),
    1115: ('wife', 0, 'interest', 'annual dollars', 'WIFE INTEREST INCOME-2012'),
    1116: ('wife', 0, 'trusts', 'annual dollars', 'WIFE INCOME FROM TRUSTS/ROYALTIES-2012'),
    1117: ('head', 0, 'va_pension', 'annual dollars', 'HEAD VA PENSION-2012'),
    1118: ('head', 0, 'retirement_pensions', 'annual dollars', 'HEAD RETIREMENT/PENSIONS-2012'),
    1119: ('head', 0, 'annuities', 'annual dollars', 'HEAD ANNUITIES-2012'),
    1120: ('head', 0, 'iras', 'annual dollars', 'HEAD IRAS-2012'),
    1121: ('head', 0, 'other_retirement', 'annual dollars', 'HEAD OTHER RETIREMENT-2012'),
    1122: ('wife', 0, 'retirement_pensions', 'annual dollars', 'WIFE RETIREMENT/PENSIONS-2012'),
    1123: ('wife', 0, 'annuities', 'annual dollars', 'WIFE ANNUITIES-2012'),
    1124: ('wife', 0, 'iras', 'annual dollars', 'WIFE IRAS-2012'),
    1125: ('wife', 0, 'other_retirement', 'annual dollars', 'WIFE OTHER RETIREMENT-2012'),
    1126: ('ofum', 0, 'asset', 'annual dollars', 'TOTAL ASSET INCOME OF OTR FU MEMBRS-2012'),
    1127: ('ofum', 0, 'va_pension', 'annual dollars', 'OTHER FU MEMBERS VA PENSION-2012'),
    1128: ('ofum', 0, 'retirement_annuities', 'annual dollars', 'OTHER FU MEMBR RETIREMENT/ANNUITIES-2012'),
    1129: ('family', 0, 'interview', 'identifier', '2015 FAMILY INTERVIEW (ID) NUMBER'),
    1130: ('wife', 0, 'rent_receipt', 'code', 'G59A WHETHER RENT INCOME-SPOUSE'),
    1131: ('wife', 0, 'rent_reported', 'wife_rent_period', 'AMOUNT RENT INCOME-SPOUSE'),
    1132: ('wife', 0, 'rent_period', 'code', 'AMOUNT RENT INCOME PER-SPOUSE'),
    1133: ('wife', 0, 'dividends_receipt', 'code', 'G59B WHETHER DIVIDEND INCOME-SPOUSE'),
    1134: ('wife', 0, 'dividends_reported', 'wife_dividends_period', 'AMOUNT DIVIDEND INCOME-SPOUSE'),
    1135: ('wife', 0, 'dividends_period', 'code', 'AMOUNT DIVIDEND INCOME PER-SPOUSE'),
    1136: ('wife', 0, 'interest_receipt', 'code', 'G59C WHETHER INTEREST INCOME-SPOUSE'),
    1137: ('wife', 0, 'interest_reported', 'wife_interest_period', 'AMOUNT INTEREST INCOME-SPOUSE'),
    1138: ('wife', 0, 'interest_period', 'code', 'AMOUNT INTEREST INCOME PER-SPOUSE'),
    1139: ('wife', 0, 'trusts_receipt', 'code', 'G59D WTR TRUST FUND INCOME-SPOUSE'),
    1140: ('wife', 0, 'trusts_reported', 'wife_trusts_period', 'AMOUNT TRUST INCOME-SPOUSE'),
    1141: ('wife', 0, 'trusts_period', 'code', 'AMOUNT TRUST FUND INCOME PER-SPOUSE'),
    1142: ('wife', 0, 'va_pension_svcmen_receipt', 'code', 'G60F WTR VA PENSION SVCMEN TYPE - SP'),
    1143: ('wife', 0, 'va_pension_disability_receipt', 'code', 'G60F WTR VA PENSION DISABILITY TYPE - SP'),
    1144: ('wife', 0, 'va_pension_gi_bill_receipt', 'code', 'G60F WTR VA PENSION GI BILL TYPE-SPOUSE'),
    1145: ('wife', 0, 'va_pension_other_receipt', 'code', 'G60F WTR VA PENSION OTHER TYPE-SPOUSE'),
    1146: ('wife', 0, 'va_pension_reported', 'wife_va_pension_period', 'AMOUNT VA PENSION INCOME-SPOUSE'),
    1147: ('wife', 0, 'va_pension_period', 'code', 'AMOUNT VA PENSION INCOME PER-SPOUSE'),
    1148: ('wife', 0, 'retirement_pensions_receipt', 'code', 'G61A WTR NONVA RETIREMENT-SPOUSE'),
    1149: ('wife', 0, 'retirement_pensions_reported', 'wife_retirement_pensions_period', 'AMOUNT NONVA RETIREMENT-SPOUSE'),
    1150: ('wife', 0, 'retirement_pensions_period', 'code', 'AMOUNT NONVA RETIREMENT PER-SPOUSE'),
    1151: ('wife', 0, 'annuities_receipt', 'code', 'G61C WTR ANNUITIES INCOME-SPOUSE'),
    1152: ('wife', 0, 'annuities_reported', 'wife_annuities_period', 'AMOUNT ANNUITIES INCOME-SPOUSE'),
    1153: ('wife', 0, 'annuities_period', 'code', 'AMOUNT ANNUITIES INCOME PER-SPOUSE'),
    1154: ('wife', 0, 'iras_receipt', 'code', 'G61E WHETHER IRA INCOME-SPOUSE'),
    1155: ('wife', 0, 'iras_reported', 'wife_iras_period', 'AMOUNT IRA INCOME-SPOUSE'),
    1156: ('wife', 0, 'iras_period', 'code', 'AMOUNT IRA INCOME PER-SPOUSE'),
    1157: ('wife', 0, 'other_retirement_receipt', 'code', 'G61G WHETHER OTHER PENSION INCOME-SPOUSE'),
    1158: ('wife', 0, 'other_retirement_reported', 'wife_other_retirement_period', 'AMOUNT OTHER PENSION INCOME-SPOUSE'),
    1159: ('wife', 0, 'other_retirement_period', 'code', 'AMOUNT OTHER PENSION INCOME PER-SPOUSE'),
    1160: ('family', 0, 'ira_annuity_addition_amount', 'dollars since January 2013', 'W44 AMT INVESTED IN IRA/ANNUITY'),
    1161: ('family', 0, 'pension_annuity_ira_cashout_amount', 'dollars since January 2013', 'W49 VALUE PENSION/ANNUITY/IRA'),
    1162: ('head', 0, 'employer_match_percent', 'percent', 'P18B PCT EMP % OF EMPLOYEE CONTRIB-HD'),
    1163: ('head', 0, 'second_employer_match_percent', 'percent', 'P44B PCT EMP % OF EMPLOYEE CONTRIB-HD'),
    1164: ('wife', 0, 'coverage', 'code', 'P1 WTR PNSN AT CURR JOB - SP'),
    1165: ('wife', 0, 'eligible', 'code', 'P1A WTR ELIGIBLE FOR PLAN - SP'),
    1166: ('wife', 0, 'future_eligibility', 'code', 'P7 WTR EVER ELIG FOR PLAN - SP'),
    1167: ('wife', 0, 'employee_contributes', 'code', 'P11 WTR CONTRIB TO PENSION - SP'),
    1168: ('wife', 0, 'required', 'code', 'P12 WTR CONTRIB REQUIRED - SP'),
    1169: ('wife', 0, 'required_reported', 'wife_required_period', 'P13 REQUIRED AMT - SP'),
    1170: ('wife', 0, 'required_period', 'code', 'P13 REQUIRED AMT PER - SP'),
    1171: ('wife', 0, 'required_percent', 'percent', 'P13 REQUIRED PCT - SP'),
    1172: ('wife', 0, 'voluntary', 'code', 'P14 WTR VOLUNTARY CONTRIB - SP'),
    1173: ('wife', 0, 'voluntary_reported', 'wife_voluntary_period', 'P15 VOLUNTARY AMT - SP'),
    1174: ('wife', 0, 'voluntary_period', 'code', 'P15 VOLUNTARY AMT PER - SP'),
    1175: ('wife', 0, 'voluntary_percent', 'percent', 'P15 VOLUNTARY PCT - SP'),
    1176: ('wife', 0, 'current_type', 'code', 'P16 HOW BENEFIT FIGURED - SP'),
    1177: ('wife', 0, 'employer_contributes', 'code', 'P17 WTR EMPLYR CONTRIB - SP'),
    1178: ('wife', 0, 'employer_reported', 'wife_employer_period', 'P18 AMT EMPLYR CONTRIB - SP'),
    1179: ('wife', 0, 'employer_period', 'code', 'P18 EMPLYR AMT PER - SP'),
    1180: ('wife', 0, 'employer_percent', 'percent', 'P18 PCT EMPLYR CONTRIB - SP'),
    1181: ('wife', 0, 'employer_match_percent', 'percent', 'P18B PCT EMP % OF EMPLOYEE CONTRIB-SP'),
    1182: ('wife', 0, 'employer_benefit_age', 'years', 'P19 AGE PENSION INCL EMPLYR CONTRIB - SP'),
    1183: ('wife', 0, 'current_amount', 'dollars', 'P20 AMT IN PENSION ACCT NOW - SP'),
    1184: ('wife', 0, 'full_age', 'years', 'P22A AGE ELIGIBLE FOR FULL PNSN (YRS)-SP'),
    1185: ('wife', 0, 'full_age_months', 'months', 'P22B AGE ELIGIBLE FOR FULL PNSN (MOS)-SP'),
    1186: ('wife', 0, 'any_age', 'years', 'P22C AGE ELIGIBLE FOR ANY PNSN (YRS)-SP'),
    1187: ('wife', 0, 'any_age_months', 'months', 'P22D AGE ELIGIBLE FOR ANY PNSN (MOS)-SP'),
    1188: ('wife', 0, 'expected_age', 'years', 'P32 AGE EXPECT RECEIVE BENEFITS-SP'),
    1189: ('wife', 0, 'expected_reported', 'wife_expected_period', 'P34 ESTIMATED BENEFIT AMT - SP'),
    1190: ('wife', 0, 'expected_period', 'code', 'P34 ESTIMATED BENEFIT PER - SP'),
    1191: ('wife', 0, 'expected_percent', 'percent', 'P34 ESTIMATED BENEFIT PCT - SP'),
    1192: ('wife', 0, 'tax_deferred', 'code', 'P42 WTR TAX-DEFER PLAN - SP'),
    1193: ('wife', 0, 'second_employer_contributes', 'code', 'P43 WTR EMPLYR CONTRIB - SP'),
    1194: ('wife', 0, 'second_employer_reported', 'wife_second_employer_period', 'P44 AMT EMPLYR CONTRIB - SP'),
    1195: ('wife', 0, 'second_employer_period', 'code', 'P44 EMPLYR CONTRIB PER - SP'),
    1196: ('wife', 0, 'second_employer_percent', 'percent', 'P44 PCT EMPLYR CONTRIB OF PAY - SP'),
    1197: ('wife', 0, 'second_employer_match_percent', 'percent', 'P44B PCT EMP % OF EMPLOYEE CONTRIB-SP'),
    1198: ('wife', 0, 'previous_coverage', 'code', 'P45 WTR PNSN W/PREV EMPLYR - SP'),
    1199: ('wife', 0, 'previous_plans', 'code', 'P45A NUMBER OF PNSN W/PREV EMPLYR-SP'),
    1200: ('wife', 1, 'type', 'code', 'P46 TYPE PREV PENSION-#1 - SP'),
    1201: ('wife', 1, 'combo_at_exit', 'dollars', 'P47 ACCT AMT WHEN LEFT PREV EMP-#1 - SP'),
    1202: ('wife', 1, 'combo_disposition', 'code', 'P48 WHAT DID W/PREV PNSN-#1 - SP'),
    1203: ('wife', 1, 'combo_amount', 'dollars', 'P49 AMT NOW PREV PNSN ACCT-#1 - SP'),
    1204: ('wife', 1, 'combo_annuity_age', 'years', 'P50 AGE REC IF ANNUITY-#1 - SP'),
    1205: ('wife', 1, 'combo_annuity_reported', 'wife_1_combo_annuity_period', 'P51 AMT PREV ANNUITY-#1 - SP'),
    1206: ('wife', 1, 'combo_annuity_period', 'code', 'P51 PREV ANNUITY PER-#1 - SP'),
    1207: ('wife', 1, 'status_1', 'code', 'P52 STATUS PREV PNSN MEN1-#1 - SP'),
    1208: ('wife', 1, 'status_2', 'code', 'P52 STATUS PREV PNSN MEN2-#1 - SP'),
    1209: ('wife', 1, 'status_3', 'code', 'P52 STATUS PREV PNSN MEN3-#1 - SP'),
    1210: ('wife', 1, 'status_4', 'code', 'P52 STATUS PREV PNSN MEN4-#1 - SP'),
    1211: ('wife', 1, 'status_5', 'code', 'P52 STATUS PREV PNSN MEN5-#1 - SP'),
    1212: ('wife', 1, 'status_6', 'code', 'P52 STATUS PREV PNSN MEN6-#1 - SP'),
    1213: ('wife', 1, 'first_payment_year', 'year', 'P53 YR REC PREV PNSN-#1 - SP'),
    1214: ('wife', 1, 'benefit_reported', 'wife_1_benefit_period', 'P54 PREV PNSN BENEFIT AMT-#1 - SP'),
    1215: ('wife', 1, 'benefit_period', 'code', 'P54 BENEFIT PER-#1 - SP'),
    1216: ('wife', 1, 'cash_settlement', 'dollars', 'P57 PREV PNSN CASH SETTLEMNT AMT-#1 - SP'),
    1217: ('wife', 1, 'settlement_use_1', 'code', 'P58 WHAT DID W/CASH MEN1-#1 - SP'),
    1218: ('wife', 1, 'settlement_use_2', 'code', 'P58 WHAT DID W/CASH MEN2-#1 - SP'),
    1219: ('wife', 1, 'settlement_use_3', 'code', 'P58 WHAT DID W/CASH MEN3-#1 - SP'),
    1220: ('wife', 1, 'settlement_use_4', 'code', 'P58 WHAT DID W/CASH MEN4-#1 - SP'),
    1221: ('wife', 1, 'settlement_use_5', 'code', 'P58 WHAT DID W/CASH MEN5-#1 - SP'),
    1222: ('wife', 1, 'settlement_use_6', 'code', 'P58 WHAT DID W/CASH MEN6-#1 - SP'),
    1223: ('wife', 1, 'ira_amount', 'dollars', 'P59 PREV PNSN IRA AMT-#1 - SP'),
    1224: ('wife', 1, 'expected_age', 'years', 'P61 AGE EXPECT REC PREV PNSN-#1 - SP'),
    1225: ('wife', 1, 'expected_reported', 'wife_1_expected_period', 'P62 AMT EXPECT REC PREV PNSN-#1 - SP'),
    1226: ('wife', 1, 'expected_period', 'code', 'P62 PREV PNSN PER-#1 - SP'),
    1227: ('wife', 1, 'expected_percent', 'percent', 'P62 PCT EXPECT REC PREV PNSN-#1 - SP'),
    1228: ('wife', 1, 'dc_at_exit', 'dollars', 'P63 ACCT AMT WHEN LEFT PREV EMP-#1 - SP'),
    1229: ('wife', 1, 'dc_disposition', 'code', 'P64 WHAT DID W/PREV PNSN-#1 - SP'),
    1230: ('wife', 1, 'dc_amount', 'dollars', 'P65 ACCT AMT PREV PNSN NOW-#1 - SP'),
    1231: ('wife', 1, 'dc_annuity_age', 'years', 'P66 AGE BEGAN REC ANNUITY-#1 - SP'),
    1232: ('wife', 1, 'dc_annuity_reported', 'wife_1_dc_annuity_period', 'P67 AMT PREV ANNUITY-#1 - SP'),
    1233: ('wife', 1, 'dc_annuity_period', 'code', 'P67 PREV ANNUITY PER-#1 - SP'),
    1234: ('wife', 0, 'another_plan', 'code', 'P69 WTR SECOND PREV PENSION - SP'),
    1235: ('wife', 2, 'type', 'code', 'P46 TYPE PREV PENSION-#2 - SP'),
    1236: ('wife', 2, 'combo_at_exit', 'dollars', 'P47 ACCT AMT WHEN LEFT PREV EMP-#2 - SP'),
    1237: ('wife', 2, 'combo_disposition', 'code', 'P48 WHAT DID W/PREV PNSN-#2 - SP'),
    1238: ('wife', 2, 'combo_amount', 'dollars', 'P49 AMT NOW PREV PNSN ACCT-#2 - SP'),
    1239: ('wife', 2, 'combo_annuity_age', 'years', 'P50 AGE REC IF ANNUITY-#2 - SP'),
    1240: ('wife', 2, 'combo_annuity_reported', 'wife_2_combo_annuity_period', 'P51 AMT PREV ANNUITY-#2 - SP'),
    1241: ('wife', 2, 'combo_annuity_period', 'code', 'P51 PREV ANNUITY PER-#2 - SP'),
    1242: ('wife', 2, 'status_1', 'code', 'P52 STATUS PREV PNSN MEN1-#2 - SP'),
    1243: ('wife', 2, 'status_2', 'code', 'P52 STATUS PREV PNSN MEN2-#2 - SP'),
    1244: ('wife', 2, 'status_3', 'code', 'P52 STATUS PREV PNSN MEN3-#2 - SP'),
    1245: ('wife', 2, 'status_4', 'code', 'P52 STATUS PREV PNSN MEN4-#2 - SP'),
    1246: ('wife', 2, 'status_5', 'code', 'P52 STATUS PREV PNSN MEN5-#2 - SP'),
    1247: ('wife', 2, 'status_6', 'code', 'P52 STATUS PREV PNSN MEN6-#2 - SP'),
    1248: ('wife', 2, 'first_payment_year', 'year', 'P53 YR REC PREV PNSN-#2 - SP'),
    1249: ('wife', 2, 'benefit_reported', 'wife_2_benefit_period', 'P54 PREV PNSN BENEFIT AMT-#2 - SP'),
    1250: ('wife', 2, 'benefit_period', 'code', 'P54 BENEFIT PER-#2 - SP'),
    1251: ('wife', 2, 'cash_settlement', 'dollars', 'P57 PREV PNSN CASH SETTLEMNT AMT-#2 - SP'),
    1252: ('wife', 2, 'settlement_use_1', 'code', 'P58 WHAT DID W/CASH MEN1-#2 - SP'),
    1253: ('wife', 2, 'settlement_use_2', 'code', 'P58 WHAT DID W/CASH MEN2-#2 - SP'),
    1254: ('wife', 2, 'settlement_use_3', 'code', 'P58 WHAT DID W/CASH MEN3-#2 - SP'),
    1255: ('wife', 2, 'settlement_use_4', 'code', 'P58 WHAT DID W/CASH MEN4-#2 - SP'),
    1256: ('wife', 2, 'settlement_use_5', 'code', 'P58 WHAT DID W/CASH MEN5-#2 - SP'),
    1257: ('wife', 2, 'settlement_use_6', 'code', 'P58 WHAT DID W/CASH MEN6-#2 - SP'),
    1258: ('wife', 2, 'ira_amount', 'dollars', 'P59 PREV PNSN IRA AMT-#2 - SP'),
    1259: ('wife', 2, 'expected_age', 'years', 'P61 AGE EXPECT REC PREV PNSN-#2 - SP'),
    1260: ('wife', 2, 'expected_reported', 'wife_2_expected_period', 'P62 AMT EXPECT REC PREV PNSN-#2 - SP'),
    1261: ('wife', 2, 'expected_period', 'code', 'P62 PREV PNSN PER-#2 - SP'),
    1262: ('wife', 2, 'expected_percent', 'percent', 'P62 PCT EXPECT REC PREV PNSN-#2 - SP'),
    1263: ('wife', 2, 'dc_at_exit', 'dollars', 'P63 ACCT AMT WHEN LEFT PREV EMP-#2 - SP'),
    1264: ('wife', 2, 'dc_disposition', 'code', 'P64 WHAT DID W/PREV PNSN-#2 - SP'),
    1265: ('wife', 2, 'dc_amount', 'dollars', 'P65 ACCT AMT PREV PNSN NOW-#2 - SP'),
    1266: ('wife', 2, 'dc_annuity_age', 'years', 'P66 AGE BEGAN REC ANNUITY-#2 - SP'),
    1267: ('wife', 2, 'dc_annuity_reported', 'wife_2_dc_annuity_period', 'P67 AMT PREV ANNUITY-#2 - SP'),
    1268: ('wife', 2, 'dc_annuity_period', 'code', 'P67 PREV ANNUITY PER-#2 - SP'),
    1269: ('head', 0, 'business_asset', 'annual dollars', 'HD ASSET INCOME FROM BUSINESS-2014'),
    1270: ('head', 0, 'rent', 'annual dollars', 'HEAD RENT INCOME-2014'),
    1271: ('head', 0, 'dividends', 'annual dollars', 'HEAD DIVIDENDS-2014'),
    1272: ('head', 0, 'interest', 'annual dollars', 'HEAD INTEREST INCOME-2014'),
    1273: ('head', 0, 'trusts', 'annual dollars', 'HEAD INCOME FROM TRUSTS/ROYALTIES-2014'),
    1274: ('wife', 0, 'business_asset', 'annual dollars', 'SP ASSET INCOME FROM BUSINESS-2014'),
    1275: ('wife', 0, 'rent', 'annual dollars', 'SPOUSE RENT INCOME-2014'),
    1276: ('wife', 0, 'dividends', 'annual dollars', 'SPOUSE DIVIDENDS-2014'),
    1277: ('wife', 0, 'interest', 'annual dollars', 'SPOUSE INTEREST INCOME-2014'),
    1278: ('wife', 0, 'trusts', 'annual dollars', 'SPOUSE INCOME FROM TRUSTS/ROYALTIES-2014'),
    1279: ('head', 0, 'va_pension', 'annual dollars', 'HEAD VA PENSION-2014'),
    1280: ('head', 0, 'retirement_pensions', 'annual dollars', 'HEAD RETIREMENT/PENSIONS-2014'),
    1281: ('head', 0, 'annuities', 'annual dollars', 'HEAD ANNUITIES-2014'),
    1282: ('head', 0, 'iras', 'annual dollars', 'HEAD IRAS-2014'),
    1283: ('head', 0, 'other_retirement', 'annual dollars', 'HEAD OTHER RETIREMENT-2014'),
    1284: ('wife', 0, 'va_pension', 'annual dollars', 'SPOUSE VA PENSION-2014'),
    1285: ('wife', 0, 'retirement_pensions', 'annual dollars', 'SPOUSE RETIREMENT/PENSIONS-2014'),
    1286: ('wife', 0, 'annuities', 'annual dollars', 'SPOUSE ANNUITIES-2014'),
    1287: ('wife', 0, 'iras', 'annual dollars', 'SPOUSE IRAS-2014'),
    1288: ('wife', 0, 'other_retirement', 'annual dollars', 'SPOUSE OTHER RETIREMENT-2014'),
    1289: ('ofum', 0, 'asset', 'annual dollars', 'TOTAL ASSET INCOME OF OTR FU MEMBRS-2014'),
    1290: ('ofum', 0, 'va_pension', 'annual dollars', 'OTHER FU MEMBERS VA PENSION-2014'),
    1291: ('ofum', 0, 'retirement_annuities', 'annual dollars', 'OTHER FU MEMBR RETIREMENT/ANNUITIES-2014'),
    1292: ('family', 0, 'interview', 'identifier', '2017 FAMILY INTERVIEW (ID) NUMBER'),
    1293: ('head', 0, 'rent_receipt', 'code', 'G25A WHETHER RENT INCOME-RP'),
    1294: ('head', 0, 'rent_reported', 'head_rent_period', 'AMOUNT OF RENT INCOME-RP'),
    1295: ('head', 0, 'rent_period', 'code', 'AMOUNT OF RENT INCOME PER-RP'),
    1296: ('head', 0, 'dividends_receipt', 'code', 'G25B WHETHER DIVIDENDS INCOME-RP'),
    1297: ('head', 0, 'dividends_reported', 'head_dividends_period', 'DIVIDENDS INCOME-RP'),
    1298: ('head', 0, 'dividends_period', 'code', 'DIVIDENDS INCOME PER-RP'),
    1299: ('head', 0, 'interest_receipt', 'code', 'G25C WHETHER INTEREST INCOME-RP'),
    1300: ('head', 0, 'interest_reported', 'head_interest_period', 'AMOUNT OF INTEREST INCOME-RP'),
    1301: ('head', 0, 'interest_period', 'code', 'AMOUNT OF INTEREST INCOME PER-RP'),
    1302: ('head', 0, 'trusts_receipt', 'code', 'G25D WHETHER TRUST FUND INCOME-RP'),
    1303: ('head', 0, 'trusts_reported', 'head_trusts_period', 'AMOUNT TRUST FUND INCOME-RP'),
    1304: ('head', 0, 'trusts_period', 'code', 'AMOUNT TRUST FUND INCOME PER-RP'),
    1305: ('head', 0, 'va_pension_svcmen_receipt', 'code', 'G37A WTR VA PENSION SVCMEN TYPE-RP'),
    1306: ('head', 0, 'va_pension_disability_receipt', 'code', 'G37A WTR VA PENSION DISABILITY TYPE-RP'),
    1307: ('head', 0, 'va_pension_gi_bill_receipt', 'code', 'G37A WTR VA PENSION GI BILL TYPE-RP'),
    1308: ('head', 0, 'va_pension_other_receipt', 'code', 'G37A WTR VA PENSION OTHER TYPE-RP'),
    1309: ('head', 0, 'va_pension_reported', 'head_va_pension_period', 'AMOUNT VA PENSION INCOME-RP'),
    1310: ('head', 0, 'va_pension_period', 'code', 'AMOUNT VA PENSION INCOME PER-RP'),
    1311: ('head', 0, 'retirement_pensions_receipt', 'code', 'G40A WTR NONVA RETIREMT-RP'),
    1312: ('head', 0, 'retirement_pensions_reported', 'head_retirement_pensions_period', 'AMOUNT NONVA RETIREMENT-RP'),
    1313: ('head', 0, 'retirement_pensions_period', 'code', 'AMOUNT NONVA RETIREMENT PER-RP'),
    1314: ('head', 0, 'annuities_receipt', 'code', 'G40B WTR ANNUITIES INCOME-RP'),
    1315: ('head', 0, 'annuities_reported', 'head_annuities_period', 'AMOUNT ANNUITIES INCOME-RP'),
    1316: ('head', 0, 'annuities_period', 'code', 'AMOUNT ANNUITIES INCOME PER-RP'),
    1317: ('head', 0, 'other_retirement_receipt', 'code', 'G40C WTR OTR PENSION INCOME-RP'),
    1318: ('head', 0, 'other_retirement_reported', 'head_other_retirement_period', 'AMOUNT OTR PENSION INCOME-RP'),
    1319: ('head', 0, 'other_retirement_period', 'code', 'AMOUNT OTR PENSION INCOME PER-RP'),
    1320: ('head', 0, 'iras_receipt', 'code', 'G40D WHETHER IRA INCOME-RP'),
    1321: ('head', 0, 'iras_reported', 'head_iras_period', 'AMOUNT IRA INCOME-RP'),
    1322: ('head', 0, 'iras_period', 'code', 'AMOUNT IRA INCOME PER-RP'),
    1323: ('wife', 0, 'rent_receipt', 'code', 'G25A WHETHER RENT INCOME-SPOUSE'),
    1324: ('wife', 0, 'dividends_receipt', 'code', 'G25B WHETHER DIVIDEND INCOME-SPOUSE'),
    1325: ('wife', 0, 'interest_receipt', 'code', 'G25C WHETHER INTEREST INCOME-SPOUSE'),
    1326: ('wife', 0, 'trusts_receipt', 'code', 'G25D WTR TRUST FUND INCOME-SPOUSE'),
    1327: ('wife', 0, 'va_pension_svcmen_receipt', 'code', 'G37A WTR VA PENSION SVCMEN TYPE - SP'),
    1328: ('wife', 0, 'va_pension_disability_receipt', 'code', 'G37A WTR VA PENSION DISABILITY TYPE - SP'),
    1329: ('wife', 0, 'va_pension_gi_bill_receipt', 'code', 'G37A WTR VA PENSION GI BILL TYPE-SPOUSE'),
    1330: ('wife', 0, 'va_pension_other_receipt', 'code', 'G37A WTR VA PENSION OTHER TYPE-SPOUSE'),
    1331: ('wife', 0, 'retirement_pensions_receipt', 'code', 'G40A WTR NONVA RETIREMENT-SPOUSE'),
    1332: ('wife', 0, 'annuities_receipt', 'code', 'G40B WTR ANNUITIES INCOME-SPOUSE'),
    1333: ('wife', 0, 'other_retirement_receipt', 'code', 'G40C WTR OTR PENSION INCOME-SPOUSE'),
    1334: ('wife', 0, 'other_retirement_reported', 'wife_other_retirement_period', 'AMOUNT OTR PENSION INCOME-SPOUSE'),
    1335: ('wife', 0, 'other_retirement_period', 'code', 'AMOUNT OTR PENSION INCOME PER-SPOUSE'),
    1336: ('wife', 0, 'iras_receipt', 'code', 'G40D WHETHER IRA INCOME-SPOUSE'),
    1337: ('family', 0, 'ira_annuity_addition_amount', 'dollars since January 2015', 'W44 AMT INVESTED IN IRA/ANNUITY'),
    1338: ('family', 0, 'pension_annuity_ira_cashout_amount', 'dollars since January 2015', 'W49 VALUE PENSION/ANNUITY/IRA'),
    1339: ('head', 0, 'coverage', 'code', 'P1 WTR PNSN AT CURR JOB - RP'),
    1340: ('head', 0, 'eligible', 'code', 'P1A WTR ELIGIBLE FOR PLAN - RP'),
    1341: ('head', 0, 'future_eligibility', 'code', 'P7 WTR EVER ELIG FOR PLAN - RP'),
    1342: ('head', 0, 'employee_contributes', 'code', 'P11 WTR CONTRIB TO PENSION - RP'),
    1343: ('head', 0, 'required', 'code', 'P12 WTR CONTRIB REQUIRED - RP'),
    1344: ('head', 0, 'required_reported', 'head_required_period', 'P13 REQUIRED AMT - RP'),
    1345: ('head', 0, 'required_period', 'code', 'P13 REQUIRED AMT PER - RP'),
    1346: ('head', 0, 'required_percent', 'percent', 'P13 REQUIRED PCT - RP'),
    1347: ('head', 0, 'voluntary', 'code', 'P14 WTR VOLUNTARY CONTRIB - RP'),
    1348: ('head', 0, 'voluntary_reported', 'head_voluntary_period', 'P15 VOLUNTARY AMT - RP'),
    1349: ('head', 0, 'voluntary_period', 'code', 'P15 VOLUNTARY AMT PER - RP'),
    1350: ('head', 0, 'voluntary_percent', 'percent', 'P15 VOLUNTARY PCT - RP'),
    1351: ('head', 0, 'current_type', 'code', 'P16 HOW BENEFIT FIGURED - RP'),
    1352: ('head', 0, 'employer_contributes', 'code', 'P17 WTR EMPLYR CONTRIB - RP'),
    1353: ('head', 0, 'employer_reported', 'head_employer_period', 'P18 AMT EMPLYR CONTRIB - RP'),
    1354: ('head', 0, 'employer_period', 'code', 'P18 EMPLYR AMT PER - RP'),
    1355: ('head', 0, 'employer_percent', 'percent', 'P18 PCT EMPLYR CONTRIB OF PAY - RP'),
    1356: ('head', 0, 'employer_match_percent', 'percent', 'P18B PCT EMP % OF EMPLOYEE CONTRIB-RP'),
    1357: ('head', 0, 'employer_benefit_age', 'years', 'P19 AGE PENSION INCL EMPLYR CONTRIB - RP'),
    1358: ('head', 0, 'current_amount', 'dollars', 'P20 AMT IN PENSION ACCT NOW - RP'),
    1359: ('head', 0, 'full_age', 'years', 'P22A AGE ELIGIBLE FOR FULL PNSN (YRS)-RP'),
    1360: ('head', 0, 'full_age_months', 'months', 'P22B AGE ELIGIBLE FOR FULL PNSN (MOS)-RP'),
    1361: ('head', 0, 'any_age', 'years', 'P22C AGE ELIGIBLE FOR ANY PNSN (YRS)-RP'),
    1362: ('head', 0, 'any_age_months', 'months', 'P22D AGE ELIGIBLE FOR ANY PNSN (MOS)-RP'),
    1363: ('head', 0, 'expected_age', 'years', 'P32 AGE EXPECT RECEIVE BENEFITS-RP'),
    1364: ('head', 0, 'tax_deferred', 'code', 'P42 WTR TAX-DEFER PLAN - RP'),
    1365: ('head', 0, 'second_employer_contributes', 'code', 'P43 WTR EMPLYR CONTRIB - RP'),
    1366: ('head', 0, 'second_employer_reported', 'head_second_employer_period', 'P44 AMT EMPLYR CONTRIB - RP'),
    1367: ('head', 0, 'second_employer_period', 'code', 'P44 EMPLYR CONTRIB PER - RP'),
    1368: ('head', 0, 'second_employer_percent', 'percent', 'P44 PCT EMPLYR CONTRIB OF PAY - RP'),
    1369: ('head', 0, 'second_employer_match_percent', 'percent', 'P44B PCT EMP % OF EMPLOYEE CONTRIB-RP'),
    1370: ('head', 0, 'previous_coverage', 'code', 'P45 WTR PNSN W/PREV EMPLYR - RP'),
    1371: ('head', 0, 'previous_plans', 'code', 'P45A NUMBER OF PNSN W/PREV EMPLYR-RP'),
    1372: ('head', 1, 'type', 'code', 'P46 TYPE PREV PENSION-#1 - RP'),
    1373: ('head', 1, 'combo_at_exit', 'dollars', 'P47 ACCT AMT WHEN LEFT PREV EMP-#1 - RP'),
    1374: ('head', 1, 'combo_disposition', 'code', 'P48 WHAT DID W/PREV PNSN-#1 - RP'),
    1375: ('head', 1, 'combo_amount', 'dollars', 'P49 AMT NOW PREV PNSN ACCT-#1 - RP'),
    1376: ('head', 1, 'combo_annuity_age', 'years', 'P50 AGE REC IF ANNUITY-#1 - RP'),
    1377: ('head', 1, 'combo_annuity_reported', 'head_1_combo_annuity_period', 'P51 AMT PREV ANNUITY-#1 - RP'),
    1378: ('head', 1, 'combo_annuity_period', 'code', 'P51 PREV ANNUITY PER-#1 - RP'),
    1379: ('head', 1, 'status_1', 'code', 'P52 STATUS PREV PNSN MEN1-#1 - RP'),
    1380: ('head', 1, 'status_2', 'code', 'P52 STATUS PREV PNSN MEN2-#1 - RP'),
    1381: ('head', 1, 'status_3', 'code', 'P52 STATUS PREV PNSN MEN3-#1 - RP'),
    1382: ('head', 1, 'status_4', 'code', 'P52 STATUS PREV PNSN MEN4-#1 - RP'),
    1383: ('head', 1, 'status_5', 'code', 'P52 STATUS PREV PNSN MEN5-#1 - RP'),
    1384: ('head', 1, 'status_6', 'code', 'P52 STATUS PREV PNSN MEN6-#1 - RP'),
    1385: ('head', 1, 'first_payment_year', 'year', 'P53 YR REC PREV PNSN-#1 - RP'),
    1386: ('head', 1, 'benefit_reported', 'head_1_benefit_period', 'P54 PREV PNSN BENEFIT AMT-#1 - RP'),
    1387: ('head', 1, 'benefit_period', 'code', 'P54 BENEFIT PER-#1 - RP'),
    1388: ('head', 1, 'cash_settlement', 'dollars', 'P57 PREV PNSN CASH SETTLEMNT AMT-#1 - RP'),
    1389: ('head', 1, 'settlement_use_1', 'code', 'P58 WHAT DID W/CASH MEN1-#1 - RP'),
    1390: ('head', 1, 'settlement_use_2', 'code', 'P58 WHAT DID W/CASH MEN2-#1 - RP'),
    1391: ('head', 1, 'settlement_use_3', 'code', 'P58 WHAT DID W/CASH MEN3-#1 - RP'),
    1392: ('head', 1, 'settlement_use_4', 'code', 'P58 WHAT DID W/CASH MEN4-#1 - RP'),
    1393: ('head', 1, 'settlement_use_5', 'code', 'P58 WHAT DID W/CASH MEN5-#1 - RP'),
    1394: ('head', 1, 'settlement_use_6', 'code', 'P58 WHAT DID W/CASH MEN6-#1 - RP'),
    1395: ('head', 1, 'ira_amount', 'dollars', 'P59 PREV PNSN IRA AMT-#1 - RP'),
    1396: ('head', 1, 'expected_age', 'years', 'P61 AGE EXPECT REC PREV PNSN-#1 - RP'),
    1397: ('head', 1, 'expected_reported', 'head_1_expected_period', 'P62 AMT EXPECT REC PREV PNSN-#1 - RP'),
    1398: ('head', 1, 'expected_period', 'code', 'P62 PREV PNSN PER-#1 - RP'),
    1399: ('head', 1, 'expected_percent', 'percent', 'P62 PCT EXPECT REC PREV PNSN-#1 - RP'),
    1400: ('head', 1, 'dc_at_exit', 'dollars', 'P63 ACCT AMT WHEN LEFT PREV EMP-#1 - RP'),
    1401: ('head', 1, 'dc_disposition', 'code', 'P64 WHAT DID W/PREV PNSN-#1 - RP'),
    1402: ('head', 1, 'dc_amount', 'dollars', 'P65 ACCT AMT PREV PNSN NOW-#1 - RP'),
    1403: ('head', 1, 'dc_annuity_age', 'years', 'P66 AGE BEGAN REC ANNUITY-#1 - RP'),
    1404: ('head', 1, 'dc_annuity_reported', 'head_1_dc_annuity_period', 'P67 AMT PREV ANNUITY-#1 - RP'),
    1405: ('head', 1, 'dc_annuity_period', 'code', 'P67 PREV ANNUITY PER-#1 - RP'),
    1406: ('head', 0, 'another_plan', 'code', 'P69 WTR SECOND PREV PENSION - RP'),
    1407: ('head', 2, 'type', 'code', 'P46 TYPE PREV PENSION-#2 - RP'),
    1408: ('head', 2, 'combo_at_exit', 'dollars', 'P47 ACCT AMT WHEN LEFT PREV EMP-#2 - RP'),
    1409: ('head', 2, 'combo_disposition', 'code', 'P48 WHAT DID W/PREV PNSN-#2 - RP'),
    1410: ('head', 2, 'combo_amount', 'dollars', 'P49 AMT NOW PREV PNSN ACCT-#2 - RP'),
    1411: ('head', 2, 'combo_annuity_age', 'years', 'P50 AGE REC IF ANNUITY-#2 - RP'),
    1412: ('head', 2, 'combo_annuity_reported', 'head_2_combo_annuity_period', 'P51 AMT PREV ANNUITY-#2 - RP'),
    1413: ('head', 2, 'combo_annuity_period', 'code', 'P51 PREV ANNUITY PER-#2 - RP'),
    1414: ('head', 2, 'status_1', 'code', 'P52 STATUS PREV PNSN MEN1-#2 - RP'),
    1415: ('head', 2, 'status_2', 'code', 'P52 STATUS PREV PNSN MEN2-#2 - RP'),
    1416: ('head', 2, 'status_3', 'code', 'P52 STATUS PREV PNSN MEN3-#2 - RP'),
    1417: ('head', 2, 'status_4', 'code', 'P52 STATUS PREV PNSN MEN4-#2 - RP'),
    1418: ('head', 2, 'status_5', 'code', 'P52 STATUS PREV PNSN MEN5-#2 - RP'),
    1419: ('head', 2, 'status_6', 'code', 'P52 STATUS PREV PNSN MEN6-#2 - RP'),
    1420: ('head', 2, 'first_payment_year', 'year', 'P53 YR REC PREV PNSN-#2 - RP'),
    1421: ('head', 2, 'benefit_reported', 'head_2_benefit_period', 'P54 PREV PNSN BENEFIT AMT-#2 - RP'),
    1422: ('head', 2, 'benefit_period', 'code', 'P54 BENEFIT PER-#2 - RP'),
    1423: ('head', 2, 'cash_settlement', 'dollars', 'P57 PREV PNSN CASH SETTLEMNT AMT-#2 - RP'),
    1424: ('head', 2, 'settlement_use_1', 'code', 'P58 WHAT DID W/CASH MEN1-#2 - RP'),
    1425: ('head', 2, 'settlement_use_2', 'code', 'P58 WHAT DID W/CASH MEN2-#2 - RP'),
    1426: ('head', 2, 'settlement_use_3', 'code', 'P58 WHAT DID W/CASH MEN3-#2 - RP'),
    1427: ('head', 2, 'settlement_use_4', 'code', 'P58 WHAT DID W/CASH MEN4-#2 - RP'),
    1428: ('head', 2, 'settlement_use_5', 'code', 'P58 WHAT DID W/CASH MEN5-#2 - RP'),
    1429: ('head', 2, 'settlement_use_6', 'code', 'P58 WHAT DID W/CASH MEN6-#2 - RP'),
    1430: ('head', 2, 'ira_amount', 'dollars', 'P59 PREV PNSN IRA AMT-#2 - RP'),
    1431: ('head', 2, 'expected_age', 'years', 'P61 AGE EXPECT REC PREV PNSN-#2 - RP'),
    1432: ('head', 2, 'expected_reported', 'head_2_expected_period', 'P62 AMT EXPECT REC PREV PNSN-#2 - RP'),
    1433: ('head', 2, 'expected_period', 'code', 'P62 PREV PNSN PER-#2 - RP'),
    1434: ('head', 2, 'expected_percent', 'percent', 'P62 PCT EXPECT REC PREV PNSN-#2 - RP'),
    1435: ('head', 2, 'dc_at_exit', 'dollars', 'P63 ACCT AMT WHEN LEFT PREV EMP-#2 - RP'),
    1436: ('head', 2, 'dc_disposition', 'code', 'P64 WHAT DID W/PREV PNSN-#2 - RP'),
    1437: ('head', 2, 'dc_amount', 'dollars', 'P65 ACCT AMT PREV PNSN NOW-#2 - RP'),
    1438: ('head', 2, 'dc_annuity_age', 'years', 'P66 AGE BEGAN REC ANNUITY-#2 - RP'),
    1439: ('head', 2, 'dc_annuity_reported', 'head_2_dc_annuity_period', 'P67 AMT PREV ANNUITY-#2 - RP'),
    1440: ('head', 2, 'dc_annuity_period', 'code', 'P67 PREV ANNUITY PER-#2 - RP'),
    1441: ('head', 0, 'business_asset', 'annual dollars', 'RP ASSET INCOME FROM BUSINESS-2016'),
    1442: ('head', 0, 'rent', 'annual dollars', 'REF PERSON RENT INCOME-2016'),
    1443: ('head', 0, 'dividends', 'annual dollars', 'REF PERSON DIVIDENDS-2016'),
    1444: ('head', 0, 'interest', 'annual dollars', 'REF PERSON INTEREST INCOME-2016'),
    1445: ('head', 0, 'trusts', 'annual dollars', 'RP INCOME FROM TRUSTS/ROYALTIES-2016'),
    1446: ('wife', 0, 'business_asset', 'annual dollars', 'SP ASSET INCOME FROM BUSINESS-2016'),
    1447: ('wife', 0, 'rent', 'annual dollars', 'SPOUSE RENT INCOME-2016'),
    1448: ('wife', 0, 'dividends', 'annual dollars', 'SPOUSE DIVIDENDS-2016'),
    1449: ('wife', 0, 'interest', 'annual dollars', 'SPOUSE INTEREST INCOME-2016'),
    1450: ('wife', 0, 'trusts', 'annual dollars', 'SPOUSE INCOME FROM TRUSTS/ROYALTIES-2016'),
    1451: ('head', 0, 'va_pension', 'annual dollars', 'REF PERSON VA PENSION-2016'),
    1452: ('head', 0, 'retirement_pensions', 'annual dollars', 'REF PERSON RETIREMENT/PENSIONS-2016'),
    1453: ('head', 0, 'annuities', 'annual dollars', 'REF PERSON ANNUITIES-2016'),
    1454: ('head', 0, 'iras', 'annual dollars', 'REF PERSON IRAS-2016'),
    1455: ('head', 0, 'other_retirement', 'annual dollars', 'REF PERSON OTHER RETIREMENT-2016'),
    1456: ('wife', 0, 'va_pension', 'annual dollars', 'SPOUSE VA PENSION-2016'),
    1457: ('wife', 0, 'retirement_pensions', 'annual dollars', 'SPOUSE RETIREMENT/PENSIONS-2016'),
    1458: ('wife', 0, 'annuities', 'annual dollars', 'SPOUSE ANNUITIES-2016'),
    1459: ('wife', 0, 'iras', 'annual dollars', 'SPOUSE IRAS-2016'),
    1460: ('wife', 0, 'other_retirement', 'annual dollars', 'SPOUSE OTHER RETIREMENT-2016'),
    1461: ('ofum', 0, 'asset', 'annual dollars', 'TOTAL ASSET INCOME OF OTR FU MEMBRS-2016'),
    1462: ('ofum', 0, 'va_pension', 'annual dollars', 'OTHER FU MEMBERS VA PENSION-2016'),
    1463: ('ofum', 0, 'retirement_annuities', 'annual dollars', 'OTHER FU MEMBR RETIREMENT/ANNUITIES-2016'),
    1464: ('family', 0, 'interview', 'identifier', '2019 FAMILY INTERVIEW (ID) NUMBER'),
    1465: ('wife', 0, 'interest_receipt', 'code', 'G26C WHETHER INTEREST INCOME-SPOUSE'),
    1466: ('family', 0, 'ira_annuity_addition_amount', 'dollars since January 2017', 'W44 AMT INVESTED IN IRA/ANNUITY'),
    1467: ('family', 0, 'pension_annuity_ira_cashout_amount', 'dollars since January 2017', 'W49 VALUE PENSION/ANNUITY/IRA'),
    1468: ('head', 0, 'business_asset', 'annual dollars', 'RP ASSET INCOME FROM BUSINESS-2018'),
    1469: ('head', 0, 'rent', 'annual dollars', 'REF PERSON RENT INCOME-2018'),
    1470: ('head', 0, 'dividends', 'annual dollars', 'REF PERSON DIVIDENDS-2018'),
    1471: ('head', 0, 'interest', 'annual dollars', 'REF PERSON INTEREST INCOME-2018'),
    1472: ('head', 0, 'trusts', 'annual dollars', 'RP INCOME FROM TRUSTS/ROYALTIES-2018'),
    1473: ('wife', 0, 'business_asset', 'annual dollars', 'SP ASSET INCOME FROM BUSINESS-2018'),
    1474: ('wife', 0, 'rent', 'annual dollars', 'SPOUSE RENT INCOME-2018'),
    1475: ('wife', 0, 'dividends', 'annual dollars', 'SPOUSE DIVIDENDS-2018'),
    1476: ('wife', 0, 'interest', 'annual dollars', 'SPOUSE INTEREST INCOME-2018'),
    1477: ('wife', 0, 'trusts', 'annual dollars', 'SPOUSE INCOME FROM TRUSTS/ROYALTIES-2018'),
    1478: ('head', 0, 'va_pension', 'annual dollars', 'REF PERSON VA PENSION-2018'),
    1479: ('head', 0, 'retirement_pensions', 'annual dollars', 'REF PERSON RETIREMENT/PENSIONS-2018'),
    1480: ('head', 0, 'annuities', 'annual dollars', 'REF PERSON ANNUITIES-2018'),
    1481: ('head', 0, 'iras', 'annual dollars', 'REF PERSON IRAS-2018'),
    1482: ('head', 0, 'other_retirement', 'annual dollars', 'REF PERSON OTHER RETIREMENT-2018'),
    1483: ('wife', 0, 'va_pension', 'annual dollars', 'SPOUSE VA PENSION-2018'),
    1484: ('wife', 0, 'retirement_pensions', 'annual dollars', 'SPOUSE RETIREMENT/PENSIONS-2018'),
    1485: ('wife', 0, 'annuities', 'annual dollars', 'SPOUSE ANNUITIES-2018'),
    1486: ('wife', 0, 'iras', 'annual dollars', 'SPOUSE IRAS-2018'),
    1487: ('wife', 0, 'other_retirement', 'annual dollars', 'SPOUSE OTHER RETIREMENT-2018'),
    1488: ('ofum', 0, 'asset', 'annual dollars', 'TOTAL ASSET INCOME OF OTR FU MEMBRS-2018'),
    1489: ('ofum', 0, 'va_pension', 'annual dollars', 'OTHER FU MEMBERS VA PENSION-2018'),
    1490: ('ofum', 0, 'retirement_annuities', 'annual dollars', 'OTHER FU MEMBR RETIREMENT/ANNUITIES-2018'),
    1491: ('family', 0, 'interview', 'identifier', '2021 FAMILY INTERVIEW (ID) NUMBER'),
    1492: ('family', 0, 'ira_annuity_addition_amount', 'dollars since January 2019', 'W44 AMT INVESTED IN IRA/ANNUITY'),
    1493: ('family', 0, 'pension_annuity_ira_cashout_amount', 'dollars since January 2019', 'W49 VALUE PENSION/ANNUITY/IRA'),
    1494: ('head', 0, 'business_asset', 'annual dollars', 'RP ASSET INCOME FROM BUSINESS-2020'),
    1495: ('head', 0, 'rent', 'annual dollars', 'REF PERSON RENT INCOME-2020'),
    1496: ('head', 0, 'dividends', 'annual dollars', 'REF PERSON DIVIDENDS-2020'),
    1497: ('head', 0, 'interest', 'annual dollars', 'REF PERSON INTEREST INCOME-2020'),
    1498: ('head', 0, 'trusts', 'annual dollars', 'RP INCOME FROM TRUSTS/ROYALTIES-2020'),
    1499: ('wife', 0, 'business_asset', 'annual dollars', 'SP ASSET INCOME FROM BUSINESS-2020'),
    1500: ('wife', 0, 'rent', 'annual dollars', 'SPOUSE RENT INCOME-2020'),
    1501: ('wife', 0, 'dividends', 'annual dollars', 'SPOUSE DIVIDENDS-2020'),
    1502: ('wife', 0, 'interest', 'annual dollars', 'SPOUSE INTEREST INCOME-2020'),
    1503: ('wife', 0, 'trusts', 'annual dollars', 'SPOUSE INCOME FROM TRUSTS/ROYALTIES-2020'),
    1504: ('head', 0, 'va_pension', 'annual dollars', 'REF PERSON VA PENSION-2020'),
    1505: ('head', 0, 'retirement_pensions', 'annual dollars', 'REF PERSON RETIREMENT/PENSIONS-2020'),
    1506: ('head', 0, 'annuities', 'annual dollars', 'REF PERSON ANNUITIES-2020'),
    1507: ('head', 0, 'iras', 'annual dollars', 'REF PERSON IRAS-2020'),
    1508: ('head', 0, 'other_retirement', 'annual dollars', 'REF PERSON OTHER RETIREMENT-2020'),
    1509: ('wife', 0, 'va_pension', 'annual dollars', 'SPOUSE VA PENSION-2020'),
    1510: ('wife', 0, 'retirement_pensions', 'annual dollars', 'SPOUSE RETIREMENT/PENSIONS-2020'),
    1511: ('wife', 0, 'annuities', 'annual dollars', 'SPOUSE ANNUITIES-2020'),
    1512: ('wife', 0, 'iras', 'annual dollars', 'SPOUSE IRAS-2020'),
    1513: ('wife', 0, 'other_retirement', 'annual dollars', 'SPOUSE OTHER RETIREMENT-2020'),
    1514: ('ofum', 0, 'asset', 'annual dollars', 'TOTAL ASSET INCOME OF OTR FU MEMBRS-2020'),
    1515: ('ofum', 0, 'va_pension', 'annual dollars', 'OTHER FU MEMBERS VA PENSION-2020'),
    1516: ('ofum', 0, 'retirement_annuities', 'annual dollars', 'OTHER FU MEMBR RETIREMENT/ANNUITIES-2020'),
    1517: ('family', 0, 'interview', 'identifier', '2023 FAMILY INTERVIEW (ID) NUMBER'),
    1518: ('family', 0, 'ira_annuity_addition_amount', 'dollars since January 2021', 'W44 AMT INVESTED IN IRA/ANNUITY'),
    1519: ('family', 0, 'pension_annuity_ira_cashout_amount', 'dollars since January 2021', 'W49 VALUE PENSION/ANNUITY/IRA'),
    1520: ('head', 0, 'business_asset', 'annual dollars', 'RP ASSET INCOME FROM BUSINESS-2022'),
    1521: ('head', 0, 'rent', 'annual dollars', 'REF PERSON RENT INCOME-2022'),
    1522: ('head', 0, 'dividends', 'annual dollars', 'REF PERSON DIVIDENDS-2022'),
    1523: ('head', 0, 'interest', 'annual dollars', 'REF PERSON INTEREST INCOME-2022'),
    1524: ('head', 0, 'trusts', 'annual dollars', 'RP INCOME FROM TRUSTS/ROYALTIES-2022'),
    1525: ('wife', 0, 'business_asset', 'annual dollars', 'SP ASSET INCOME FROM BUSINESS-2022'),
    1526: ('wife', 0, 'rent', 'annual dollars', 'SPOUSE RENT INCOME-2022'),
    1527: ('wife', 0, 'dividends', 'annual dollars', 'SPOUSE DIVIDENDS-2022'),
    1528: ('wife', 0, 'interest', 'annual dollars', 'SPOUSE INTEREST INCOME-2022'),
    1529: ('wife', 0, 'trusts', 'annual dollars', 'SPOUSE INCOME FROM TRUSTS/ROYALTIES-2022'),
    1530: ('head', 0, 'va_pension', 'annual dollars', 'REF PERSON VA PENSION-2022'),
    1531: ('head', 0, 'retirement_pensions', 'annual dollars', 'REF PERSON RETIREMENT/PENSIONS-2022'),
    1532: ('head', 0, 'annuities', 'annual dollars', 'REF PERSON ANNUITIES-2022'),
    1533: ('head', 0, 'iras', 'annual dollars', 'REF PERSON IRAS-2022'),
    1534: ('head', 0, 'other_retirement', 'annual dollars', 'REF PERSON OTHER RETIREMENT-2022'),
    1535: ('wife', 0, 'va_pension', 'annual dollars', 'SPOUSE VA PENSION-2022'),
    1536: ('wife', 0, 'retirement_pensions', 'annual dollars', 'SPOUSE RETIREMENT/PENSIONS-2022'),
    1537: ('wife', 0, 'annuities', 'annual dollars', 'SPOUSE ANNUITIES-2022'),
    1538: ('wife', 0, 'iras', 'annual dollars', 'SPOUSE IRAS-2022'),
    1539: ('wife', 0, 'other_retirement', 'annual dollars', 'SPOUSE OTHER RETIREMENT-2022'),
    1540: ('ofum', 0, 'asset', 'annual dollars', 'TOTAL ASSET INCOME OF OTR FU MEMBRS-2022'),
    1541: ('ofum', 0, 'va_pension', 'annual dollars', 'OTHER FU MEMBERS VA PENSION-2022'),
    1542: ('ofum', 0, 'retirement_annuities', 'annual dollars', 'OTHER FU MEMBR RETIREMENT/ANNUITIES-2022'),
}

_QUESTIONS = {
    0: '1975 INT #',
    1: 'Income from Supplemental Security Income for Head and Wife in 1974',
    2: 'Income of others in FU from Supplemental Security Income in 1974',
    3: 'H15. Was any of your ADC or welfare the new Supplemental Security Income, that is, the gold (tan, yellow) checks?',
    4: 'H20. Did your Social Security include any of the new gold (tan, yellow) checks called Supplemental Security Income?',
    5: 'H43. Did anyone else living here in 1974 get any of the new Supplemental Security Income, the gold (tan, yellow) checks?',
    6: '(Bkt. V3884) 1974 Transfers from Supplemental Security Income',
    7: '1976 ID NUMBER',
    8: 'Income of Head and Wife from Supplemental Security Income in 1975',
    9: 'Income of others in FU from Supplemental Security Income in 1975',
    10: 'H18. Did your Social Security include any of the new gold (tan, yellow) checks called Supplemental Security Income?',
    11: '(Bkt. V4400) Total 1975 Supplemental Security Income of Head and Wife',
    12: '1977 ID',
    13: 'Amount of supplemental security income of Head and Wife in 1976 All missing data were assigned',
    14: 'Amount of supplemental security income of all others in FU in 1976 All missing data were assigned',
    15: '1978 ID',
    16: 'Amount of Supplemental Security Income of Head and Wife in 1977 All missing data are assigned.',
    17: 'Amount of Supplemental Security Income of all Others in FU in 1977 All missing data are assigned.',
    18: '1979 ID',
    19: 'Amount of Supplemental Security Income of Head and Wife in 1978 All missing data were assigned.',
    20: 'Amount of Supplemental Security Income of all others in FU in 1978 All missing data were assigned.',
    21: '1980 INTERVIEW NUMBER',
    22: 'Amount of Supplemental Security Income of Head and Wife in 1979 All missing data were assigned',
    23: 'Amount of Supplemental Security Income of all others in FU in 1979 All missing data were assigned',
    24: 'K14. Interviewer checkpoint:',
    25: '1981 INTERVIEW NUMBER',
    26: 'Amount of Supplemental Security Income of Head and Wife in 1980 All missing data were assigned',
    27: 'Amount of Supplemental Security Income of All Others in FU in 1980 All missing data were assigned',
    28: '1982 INTERVIEW NUMBER',
    29: 'Amount of Supplemental Security Income of Head and Wife in 1981 The values for this variable in the range 00001-9998 represent the SSI income in whole dollars; all missing data were assigned.',
    30: 'Amount of Supplemental Security Income of All Others in FU in 1981 The values for this variable in the range 00001-99998 represent the SSI income in whole dollars; all missing data were assigned.',
    31: '1983 INTERVIEW NUMBER',
    32: 'Amount of Supplemental Security Income Received in 1982 by Head and Wife/"Wife" in 1982 (Questions K16-17:c) The values for this variable in the range 00001-99998 represent the SSI income in whole dollars; all missing data were assigned.',
    33: 'Total 1982 Supplemental Security Income of All Other FU Members in FU during 1982 The values for this variable in the range 00001-99998 represent the SSI income in whole dollars; all missing data were assigned.',
    34: '1984 INTERVIEW NUMBER',
    35: '1984 Head and Wife\'s/"Wife\'s" Asset Portion of Unincorporated Business Income in 1983 (Question K10) The data coded here represent both Head\'s and Wife\'s/"Wife\'s" asset portion of the income reported at K7 in whole dollars. The range of values for this variable is -99999 through 999999; 000000 represents zero income and negative values represent overall income losses. All missing data were assigned. The labor portion of business income is located at V10255 for Heads, at V10263 for Wives/"Wives." See the note at V10254 for labor-asset split rules.',
    36: 'Number of Months 1984 Head Received Income from Rent in 1983 (Question K25:a)',
    37: "1984 Head's Income from Rent in 1983 (Question K24:a) The range of values for this variable is -99999 through 999999; 000000 represents zero income and negative values represent overall income losses. All missing data were assigned.",
    38: 'Number of Months 1984 Head Received Income from Dividends, Interest, Trust Funds, and Royalties in 1983 (Question K25:b)',
    39: "1984 Head's Income From Dividends, Interest, Trust Funds, and Royalties in 1983 (Question K24:b) The values for this variable in the range 000001-999998 represent asset income from dividends, interest, trust funds, or royalties in whole dollars; all missing data were assigned.",
    40: '1984 Wife\'s/"Wife\'s" Other Income from Assets in 1983 (Including rent, interest, dividends, alimony, trust funds, and royalties.) The values for this variable in the range 000001-999998 represent the asset income in whole dollars; all missing data were assigned. The amount coded here excludes asset portions of income from any unincorporated business, farming, market gardening, or roomers and boarders that the Wife/"Wife" might have had. These assets are included in V10265, V10266, V10267, and V10268.',
    41: 'Number of Months 1984 Head and Wife/"Wife" Received Supplemental Security Income (SSI) in 1983 (Question K28:b)',
    42: 'Amount of Supplemental Security Income Received in 1983 by 1984 Head and Wife/"Wife" in 1983 (Questions K26b-28b) The values for this variable in the range 00001-99998 represent the SSI income in whole dollars; all missing data were assigned.',
    43: 'Number of Months 1984 Head and Wife/"Wife" Received Social Security in 1983 (Question K28:c)',
    44: 'Amount of Social Security Payments Received in 1983 by 1984 Head and Wife/"Wife" (Question K32) The values for this variable in the range 00001-99998 represent the Social Security income in whole dollars; all missing data were assigned.',
    45: "K31. Was that disability, retirement, survivor's benefits, or what?",
    46: 'Number of Months 1984 Head Received Pension(s) from the Veterans Administration in 1983 (Question K37)',
    47: 'Amount of Veterans Administration Pension Payments Received in 1983 by 1984 Head (Question K36) The values for this variable in the range 00001-99998 represent the Veterans Administration pension income in whole dollars; all missing data were assigned.',
    48: 'Number of Months 1984 Head Received Other Retirement Pensions and Annuities in 1983 (Question K40)',
    49: "Amount of 1984 Head's Other Retirement, Pensions and Annuities Received in 1983 (Question K39) The values for this variable in the range 00001-99998 represent the retirement, pension, and annuity income in whole dollars; all missing data were assigned.",
    50: 'K41. How many of these other pensions (not including Veterans Administration pensions) did you get?',
    51: 'Total 1983 Asset Income of All Other FU Members in FU during 1983 Values in the range 00001-99998 represent the asset income in whole dollars. All missing data were assigned. The amount represented by this variable is included in the total taxable income of others (V10382).',
    52: 'Total 1983 Supplemental Security Income of All Other FU Members in FU during 1983 The values for this variable in the range 00001-99998 represent the SSI income in whole dollars; all missing data were assigned.',
    53: 'Total 1983 Social Security Payments Received by All Other FU Members in FU during 1983 The values for this variable in the range 00001-99998 represent the amount of Social Security in whole dollars; all missing data were assigned.',
    54: 'Total 1983 Veterans Administration Pension(s) Received by All Other FU Members in FU in 1983 The values for this variable in the range 00001-99998 represent the amount of Veterans Administration Pension income in whole dollars; all missing data were assigned.',
    55: 'Total 1983 Other Retirement, Pensions, and Annuities Received by All Other FU Members in FU during 1983 The values for this variable in the range 00001-99998 represent the amount of other retirement, pensions and annuities in whole dollars; all missing data were assigned.',
    56: 'C29. Now I need to get some information about any pension or retirement plan you (HEAD) may be eligible for at your place of work.',
    57: 'C30. How many years have you been included in the main or basic pension plan? The values for this variable represent the actual number of years (01-96) Head has been covered by a pension or retirement plan.',
    58: 'C31. Will you be covered by such a plan if you continue to work for this employer?',
    59: 'C32. How many more years must you work for this employer to be included in this plan? The values for this variable represent the actual number of years (01-96) Head must be employed to be included in a pension or retirement plan.',
    60: 'C33. There is a law that states that once you have been in a pension plan for enough years, you can be sure of some pension benefits even if you leave that employer. This is called "vesting." Have you worked under the main or basic plan long enough to earn this right to be "vested"?',
    61: 'C34. How many more years must you be included in this plan in order to eventually earn the right to receive some benefits from it at retirement even if you leave your present employer? The values for this variable represent the actual number of additional years (01-96) Head must be in this plan in order to become vested.',
    62: 'C36. Are you (HEAD) making any contributions to your pension, such as by having money deducted from your pay?',
    63: 'C37. Are you required to contribute?',
    64: 'C38. What amount or percent of pay are you required to contribute?- PERCENT The values for this variable represent the actual percent (01-96) of pay required. If dollar amounts were given, they were divided by the salary or wage for that time period from questions C12 or C15 and thus converted to percents.',
    65: 'C38. What amount or percent of pay are you required to contribute?- TYPE OF RESPONSE',
    66: 'C39. Do you also make voluntary contributions?',
    67: 'C40. What amount or percent of pay do you voluntary contribute currently?-PERCENT The values for this variable represent the actual percent (01-96) Head voluntarily contributes. If dollar amounts were given, they were divided by the salary or wage for that time period from questions C12 or C15 and thus converted to percents.',
    68: 'C40. What amount or percent of pay do you voluntary contribute currently?-TYPE OF RESPONSE',
    69: "C41. Some plans base benefits on how much money has accumulated in a person's retirement account. Other plans use both ways of setting benefits. How are the benefits for your (HEAD'S) pension determined--by a definite formula based on years of service or salary, or by the amount of money in your account, or in both ways?",
    70: 'C42. Does your employer make contributions to your account?',
    71: "C43. What amount or percent of pay does your employer contribute to your account?-PERCENT The values for this variable represent the actual percent (01-96) of Head's pay that the employer contributes. If dollar amounts were given, they were divided by the salary or wage for that time period from questions C12 or C15 and thus converted to percents.",
    72: 'C43. What amount or percent of pay does your employer contribute to your account?-TYPE OF RESPONSE',
    73: "C44. At what age could you first receive retirement benefits that include your employer's contributions? The values for this variable represent the actual age in years (45-96) at which employer contributions could first be received.",
    74: "C45. What is the approximate dollar amount in your account now? The values for this variable in the range 000001-999996 represent the amount in Head's account in whole dollars.",
    75: 'C46. How much could you take out of this account today if you were to leave this employer? The values for this variable in the range 000001-999996 represent the actual dollar amount Head could take out of the account if he/she left.',
    76: 'C48. What is the formula for determining when you (HEAD) could receive full benefits--is it based on your age, the number of years of service, a combination of age and years of service, or what?',
    77: 'C49. How old must you be? The values for this variable represent the actual age in years (45-96) at which Head may retire with full benefits.',
    78: 'C50. How many years is that? The values for this variable represent the actual number of years (01-96) until Head can retire with full benefits.',
    79: 'C51a. How is that?',
    80: 'C52. Could you (HEAD) retire before (AGE OR YEARS) and receive part but not full retirement benefits from this plan?',
    81: 'C53. What is the formula for determining the earliest date you (HEAD) could retire and begin drawing at least partial benefits--is it based on your age, the number of years of service, a combination of age and years of service, or what?',
    82: 'C54. How old must you be? The values for this variable represent the actual age in years (45-96) at which Head can receive at least partial benefits.',
    83: 'C55. How many years is that? The values for this variable represent the actual number of years (01-96) until Head can receive at least partial benefits.',
    84: 'C56a. How is that?',
    85: 'C57. At what age do you (HEAD) expect to start receiving retirement benefits from this pension plan? The values for this variable represent the actual age (45-94) at which Head expects to start receiving retirement benefits.',
    86: 'C58. Some people can estimate what their pension will be in dollars per month or year, but others find it easier to estimate it as a fraction of their final pay. Can you (HEAD) estimate what your pension from this plan will be?',
    87: "C59. How much will that be?-ANNUAL AMOUNT The values for this variable in the range 00001-99996 represent the actual annual dollar amount of Head's retirement benefits.",
    88: 'C59. How much will that be?-PERCENT The values for this variable represent the actual percent of final pay (01-96) Head will receive as pension payments.',
    89: 'C59. How much will that be?-LUMP SUM The values for this variable in the range 000001-999996 represent the actual lump sum amount Head will receive at retirement.',
    90: 'C62. (In addition to the pension plan you already mentioned,) do you (HEAD) have any tax- deferred compensation or savings plans on this job, such as a "thrift", a profit-sharing, or a Keogh plan?',
    91: 'C63. Does your employer make contributions to any such plan for you?',
    92: "C64. What amount or percent of pay does your employer contribute?- PERCENT The values for this variable represent the actual percent (01-96) of Head's pay that the employer contributes. If dollar amounts were given, they were divided by the salary or wage for that time period from questions C12 or C15 and thus converted to percents.",
    93: 'C64. What amount or percent of pay does your employer contribute?- TYPE OF RESPONSE',
    94: 'C145. Will you be eligible for retirement pensions from jobs other than your present main job when you are 65?',
    95: 'D61. Will you be eligible for other retirement pensions when you are 65?',
    96: 'F26. Now I need to get some information about any pension or retirement plan your (Wife/friend) may be eligible for at her place of work. Not including Social Security or Railroad Retirement, is she covered by a pension or retirement plan on her present job?',
    97: 'F27. How many years has she been included in the main or basic pension plan? The values for this variable represent the actual number of years (01-96) Wife/"Wife" has been covered by a pension or retirement plan.',
    98: 'F28. Will she be covered by such a plan if she continues to work for this employer?',
    99: 'F29. How many more years must she work for this employer to be included in this plan? The values for this variable represent the actual number of years (01-96) Wife/"Wife" must be employed to be included in a pension or retirement plan.',
    100: 'F30. There is a law that states that once you have been in a pension plan for enough years, you can be sure of some pension benefits even if you leave that employer. This is called "vesting." Has your (Wife/friend) worked under the main or basic plan long enough to earn this right to be "vested"?',
    101: 'F31. How many more years must she be included in this plan in order to eventually earn the right to receive some benefits from it at retirement even if she leaves her present employer? The values for this variable represent the actual number of additional years (01-96) Wife/"Wife" must be in this plan in order to become vested.',
    102: 'F33. Is she making any contributions to her pension, such as by having money deducted from her pay?',
    103: 'F34. Is she required to contribute?',
    104: 'F35. What amount or percent of pay is she required to contribute?- PERCENT The values for this variable represent the actual percent (01-96) of pay required. If dollar amounts were given, they were divided by the salary or wage for that time period from questions F13 or F14 and thus converted to percents.',
    105: 'F35. What amount or percent of pay is she required to contribute?- TYPE OF RESPONSE',
    106: 'F36. Does she also make voluntary contributions?',
    107: 'F37. What amount or percent of pay does she voluntarily contribute currently?-PERCENT The values for this variable represent the actual percent (01-96) Wife/"Wife" voluntarily contributes. If dollar amounts were given, they were divided by the salary or wage for that time period from questions F13 or F14 and thus converted to percents.',
    108: 'F37. What amount or percent of pay does she voluntarily contribute?- TYPE OF RESPONSE',
    109: 'F38. How are the benefits for her pension determined--by a definite formula based on years of service or salary, or by the amount of money in her account, or in both ways?',
    110: 'F39. Does her employer make contributions to her account?',
    111: 'F40. What amount or percent of pay does her employer contribute to her account?-PERCENT The values for this variable represent the actual percent (01-96) of Wife\'s/"Wife\'s" pay that the employer contributes. If dollar amounts were given, they were divided by the salary or wage for that time period from questions F13 or F14 and thus converted to percents.',
    112: 'F40. What amount or percent of pay does her employer contribute?-TYPE OF RESPONSE',
    113: "F41. At what age could she first receive retirement benefits that include her employer's contributions? The values for this variable represent the actual age in years (45-96) at which employer contributions could first be received.",
    114: 'F42. What is the approximate dollar amount in her account now? The values for this variable in the range 000001-999996 represent the amount in Wife\'s/"Wife\'s" account in whole dollars.',
    115: 'F43. How much could she take out of this account today if she were to leave this employer? The values for this variable in the range 000001-999996 represent the actual dollar amount Wife/"Wife" could take out of the account if she left.',
    116: 'F45. What is the formula for determining when she could receive full benefits--is it based on her age, the number of years of service, a combination of age and years of service, or what?',
    117: 'F46. How old must she be? The values for this variable represent the actual age in years (45-96) at which Wife/"Wife" may retire with full benefits.',
    118: 'F47. How many years is that? The values for this variable represent the actual number of years (01-96) until Wife/"Wife" can retire with full benefits.',
    119: 'F48a. How is that?',
    120: 'F49. Could your (Wife/friend) retire before (AGE OR YEARS) and receive part but not full retirement benefits from this plan?',
    121: 'F50. What is the formula for determining the earliest date she could retire and begin drawing at least partial benefits--is it based on her age, the number of years of service, a combination of age and years of service, or what?',
    122: 'F51. How old must she be? The values for this variable represent the actual age in years (45-96) at which Wife/"Wife" can receive at least partial benefits.',
    123: 'F52. How many years is that? The values for this variable represent the actual number of years (01-96) until Wife/"Wife" can receive at least partial benefits.',
    124: 'F53a. How is that?',
    125: 'F54. At what age does your (Wife/friend) expect to start receiving retirement benefits from this pension plan? The values for this variable represent the actual age (45-94) at which Wife/"Wife" expects to start receiving retirement benefits.',
    126: 'F55. Some people can estimate what their pension will be in dollars per month or year, but others find it easier to estimate it as a fraction of their final pay. Can your (Wife/friend) estimate what her pension from this plan will be, either way?',
    127: 'F56. How much will that be?-ANNUAL AMOUNT The values for this variable in the range 00001-99996 represent the actual annual dollar amount of Wife\'s/"Wife\'s" retirement benefits.',
    128: 'F56. How much will that be?-PERCENT The values for this variable represent the actual percent of final pay (01-96) Wife/"Wife" will receive as pension payments.',
    129: 'F56. How much will that be?-LUMP SUM The values for this variable in the range 000001-999996 represent the actual lump sum amount Wife/"Wife" will receive at retirement.',
    130: 'F59. (In addition to the pension plan you already mentioned,) does your (Wife/friend) have any tax-deferred compensation or savings plans on this job, such as a "thrift", a profit-sharing, or a Keogh plan?',
    131: 'F60. Does her employer make contributions to any such plan for her?',
    132: 'F61. What amount or percent of pay does her employer contribute?- PERCENT The values for this variable represent the actual percent (01-96) of Wife\'s/"Wife\'s" pay that the employer contributes. If dollar amounts were given, they were divided by the salary or wage for that time period from questions F13 or F14 and thus converted to percents.',
    133: 'F61. What amount or percent of pay does her employer contribute?-TYPE OF RESPONSE',
    134: 'F132. Will she be eligible for retirement pensions from jobs other than her present main job when she is 65?',
    135: 'G58. Will she be eligible for other retirement pensions of her own when she is 65?',
    136: 'K142. Do you (HEAD) have any rights in pensions from previous jobs?',
    137: 'K143. Can you tell me either what benefits those pensions will provide or what amount of money is accumulated in them?-ANNUAL AMOUNT The values for this variable represent the actual annual dollar income amount (00001- 99996) expected.',
    138: "K143. Can you tell me either what benefits those pensions will provide or what amount of money is accumulated in them?-PERCENT OF PAY The values for this variable represent the percent (01-96) of pay that Head's pension(s) will provide.",
    139: 'K143. Can you tell me either what benefits those pensions will provide or what amount of money is accumulated in them?-LUMP SUM The values for this variable represent the total dollar lump sum amount (000001-999996).',
    140: 'K144. About how many years of employment does that represent? The values for this variable represent the total number of years (01-96) that Head has accumulated benefits from previous employers.',
    141: '1985 INTERVIEW NUMBER',
    142: 'Number of Months 1985 Head and Wife/"Wife" Received Supplemental Security Income (SSI) in 1984 (Question F29:b)',
    143: 'Amount of Supplemental Security Income Received in 1984 by 1985 Head and Wife/"Wife" in 1984 (Question F29:b) The values for this variable in the range 00001-99998 represent the SSI income in whole dollars; all missing data were assigned.',
    144: 'Total 1984 Supplemental Security Income of All Other FU Members in FU during 1984 The values for this variable in the range 00001-99998 represent the SSI income in whole dollars; all missing data were assigned.',
    145: '1986 INTERVIEW NUMBER',
    146: 'Number of Months 1986 Head Received Supplemental Security Income (SSI) in 1985 (Question G29:b)',
    147: 'Amount of Supplemental Security Income Received in 1985 by 1986 Head (Question G29:b) The values for this variable in the range 00001-99998 represent the SSI income in whole dollars; all missing data were assigned.',
    148: 'Number of Months 1986 Wife/"Wife" Received Supplemental Security Income (SSI) in 1985 (Question G62)',
    149: 'Amount of Supplemental Security Income Received in 1985 by 1986 Wife/ "Wife" in 1985 (Question G61) The values for this variable in the range 00001-99998 represent the SSI income in whole dollars; all missing data were assigned.',
    150: 'Total 1985 Supplemental Security Income Received by All Other FU Members in FU during 1985 The values for this variable in the range 00001-99998 represent the SSI income in whole dollars; all missing data were assigned.',
    151: '1987 INTERVIEW NUMBER',
    152: 'Number of Months 1987 Head Received Supplemental Security Income (SSI) in 1986 (Question G29:b)',
    153: 'Amount of Supplemental Security Income Received in 1986 by 1987 Head (Question G29:b) The values for this variable in the range 00001-99998 represent the SSI income in whole dollars; all missing data were assigned.',
    154: 'Number of Months 1987 Wife/"Wife" Received Supplemental Security Income (SSI) in 1986 (Question G62)',
    155: 'Amount of Supplemental Security Income Received in 1986 by 1987 Wife/ "Wife" in 1986 (Question G61) The values for this variable in the range 00001-99998 represent the SSI income in whole dollars; all missing data were assigned.',
    156: 'Total 1986 Supplemental Security Income Received by All Other FU Members in FU during 1986 The values for this variable in the range 00001-99998 represent the SSI income in whole dollars; all missing data were assigned.',
    157: '1988 INTERVIEW NUMBER',
    158: 'Number of Months 1988 Head Received Supplemental Security Income (SSI) in 1987 (Question G29:b)',
    159: 'Amount of Supplemental Security Income Received in 1987 by 1988 Head (Question G29:b) The values for this variable in the range 00001-99998 represent the SSI income in whole dollars; all missing data were assigned.',
    160: 'Number of Months 1988 Wife/"Wife" Received Supplemental Security Income (SSI) in 1987 (Question G62)',
    161: 'Amount of Supplemental Security Income Received in 1987 by 1988 Wife/ "Wife" in 1987 (Question G61) The values for this variable in the range 00001-99998 represent the SSI income in whole dollars; all missing data were assigned.',
    162: 'Total 1987 Supplemental Security Income Received by All Other FU Members in FU during 1987 The values for this variable in the range 00001-99998 represent the SSI income in whole dollars; all missing data were assigned.',
    163: '1989 INTERVIEW NUMBER',
    164: '1989 Head\'s and Wife\'s/"Wife\'s" Asset Portion of Unincorporated Business Income in 1988 (Question G11) The data coded here represent both Head\'s and Wife\'s/"Wife\'s" asset portion of the income reported at G11 in whole dollars. The range of values for this variable is -99999 through 999999; 000000 represents zero income and negative values represent overall income losses. All missing data were assigned. The labor portion of business income is located at V16412 for Heads, at V16420 for Wives/"Wives" See the note at V16422 for labor-asset split rules. If the Head and the Wife/"Wife" co-owned the business, then labor income is prorated according to any work hours of each; the assets are split half and half.',
    165: 'Wife\'s/"Wife\'s" Share of Assets in V16422-V16425 The data coded here represent the Wife\'s/"Wife\'s" asset portion from V16423-V16424 (questions G5, G11, G19b, G19c and G52) in whole dollars. If any assets from farming, business, market gardening, or roomers/boarders are joint with the Head, then one-half of those assets is coded for the Wife/"Wife" here; if solely owned by the Wife/ "Wife", then all assets are entered here. The range of values for this variable is -99999 through 999999; 000000 represents zero income and negative values represent overall income losses. All missing data were assigned.',
    166: 'Number of Months 1989 Head Received Income from Rent in 1988 (Question G27:a)',
    167: "1989 Head's Income from Rent in 1988 (Question G26:a) The range of values for this variable is -99999 through 999999; 000000 represents zero income and negative values represent overall income losses. All missing data were assigned.",
    168: 'Number of Months 1989 Head Received Income from Dividends, Interest, Trust Funds, and Royalties in 1988 (Question G27:b)',
    169: "1989 Head's Income From Dividends, Interest, Trust Funds, and Royalties in 1988 (Question G26:b) The values for this variable in the range 000001-999998 represent asset income from dividends, interest, trust funds, or royalties in whole dollars; all missing data were assigned.",
    170: '1989 Wife\'s/"Wife\'s" Other Income from Assets in 1988 (Including rent, interest, dividends, alimony, trust funds, and royalties) The range of values for this variable is -99999 through 999999; 000000 represents zero income and negative values represent overall income losses. All missing data were assigned. The amount coded here excludes asset portions of income from any unincorporated business, farming, market gardening, or roomers and boarders that the Wife/ "Wife" might have had. These assets are included in V16422, V16423, V16424, and V16425, and the Wife\'s/"Wife\'s" portion is totaled in V16426.',
    171: 'Number of Months 1989 Head Received Supplemental Security Income (SSI) in 1988 (Question G29:b)',
    172: 'Amount of Supplemental Security Income Received in 1988 by 1989 Head (Question G29:b) The values for this variable in the range 00001-99998 represent the SSI income in whole dollars; all missing data were assigned.',
    173: 'Number of Months 1989 Head Received Social Security in 1988 (Question G35)',
    174: 'Amount of Social Security Payments Received in 1988 by 1989 Head (Question G34) The values for this variable in the range 00001-99998 represent the Social Security income in whole dollars; all missing data were assigned.',
    175: "G33. Was that disability, retirement, survivor's benefits, or what?- HEAD",
    176: 'Number of Months 1989 Head Received Pension(s) from the Veterans Administration in 1988 (Question G39)',
    177: 'Amount of Veterans Administration Pension Payments Received in 1988 by 1989 Head (Question G38) The values for this variable in the range 00001-99998 represent the Veterans Administration pension income in whole dollars; all missing data were assigned.',
    178: 'Number of Months 1989 Head Received Other Retirement Pensions and Annuities in 1988 (Question G42)',
    179: "Amount of 1989 Head's Other Retirement, Pensions and Annuities Received in 1988 (Question G41) The values for this variable in the range 00001-99998 represent the retirement, pension, and annuity income in whole dollars; all missing data were assigned.",
    180: 'G43. How many of these other pensions (not including Veterans Administration pensions) did you get?-HEAD',
    181: 'Number of Months 1989 Wife/"Wife" Received Supplemental Security Income (SSI) in 1988 (Question G62)',
    182: 'Amount of Supplemental Security Income Received in 1988 by 1989 Wife/ "Wife" in 1988 (Question G61) The values for this variable in the range 00001-99998 represent the SSI income in whole dollars; all missing data were assigned.',
    183: 'Number of Months 1989 Wife/"Wife" Received Social Security in 1988 (Question G35)',
    184: 'Amount of Social Security Payments Received in 1988 by 1989 Wife/ "Wife" (Question G34) The values for this variable in the range 00001-99998 represent the Social Security income in whole dollars; all missing data were assigned.',
    185: 'G33. Was that disability, retirement, survivor\'s benefits, or what?- WIFE/"WIFE"',
    186: 'Number of Months 1989 Wife/"Wife" Received Pension(s) from the Veterans Administration in 1988 (Question G62)',
    187: 'Amount of Veterans Administration Pension Payments Received in 1988 by 1989 Wife/"Wife" (Question G61) The values for this variable in the range 00001-99998 represent the Veterans Administration pension income in whole dollars; all missing data were assigned.',
    188: 'Number of Months 1989 Wife/"Wife" Received Other Retirement Pensions and Annuities in 1988 (Question G62)',
    189: 'Amount of 1989 Wife\'s/"Wife\'s" Other Retirement, Pensions and Annuities Received in 1988 (Question G61) The values for this variable in the range 00001-99998 represent the retirement, pension, and annuity income in whole dollars; all missing data were assigned.',
    190: 'Total 1988 Asset Income of All Other FU Members in FU during 1988 The range of values for this variable is -9999 through 99999; 00000 represents zero income and negative values represent overall income losses. All missing data were assigned. The amount represented by this variable is included in the total taxable income of others (V16585).',
    191: 'Total 1988 Supplemental Security Income Received by All Other FU Members in FU during 1988 The values for this variable in the range 00001-99998 represent the SSI income in whole dollars; all missing data were assigned.',
    192: 'Total 1988 Social Security Payments Received by All Other FU Members in FU during 1988 The values for this variable in the range 00001-99998 represent the amount of Social Security in whole dollars; all missing data were assigned.',
    193: 'Total 1988 Veterans Administration Pension(s) Received by All Other FU Members in FU in 1988 The values for this variable in the range 00001-99998 represent the amount of Veterans Administration Pension income in whole dollars; all missing data were assigned.',
    194: 'Total 1988 Other Retirement, Pensions, and Annuities Received by All Other FU Members in FU during 1988 The values for this variable in the range 00001-99998 represent the amount of other retirement, pensions and annuities in whole dollars; all missing data were assigned.',
    195: 'B108. Now I need to get some information about any pension or retirement plan you (HEAD) may be eligible for at your place of work. Not including Social Security or Railroad Retirement, are you covered by a pension or retirement plan at your place of work?',
    196: 'B109. Do you (HEAD) contribute to this pension plan, such as by having money deducted from your pay?',
    197: 'B110. On the average, what amount or percent of pay have you contributed over the last five years since 1984?-PERCENT The values for this variable in the range 01-96 represent a five-year average annual percent of pay contributed by Head to his or her employee pension or retirement plan with the current main job employer from 1984 to 1989.',
    198: 'B110. On the average, what amount or percent of pay have you contributed over the last five years since 1984?-TYPE If marginal notes indicate that Head contributed for fewer years than he/she had worked, then code 5 below was used. This code takes priority over codes 2-4.',
    199: 'B111. (In addition to the pension plan you already mentioned,) do you have any tax- deferred compensation or saving plans on this job, such as thrift or profit-sharing plans (not counting IRAs)?',
    200: 'B112. On the average, what amount or percent of pay have you contributed over the last five years since 1984?-PERCENT The values for this variable in the range 01-96 represent a five-year average annual percent of pay contributed by Head to any employment related tax-deferred compensation or savings plan with the current main job employer from 1984 to 1989.',
    201: 'B112. On the average, what amount or percent of pay have you contributed over the last five years since 1984?-TYPE If marginal notes indicate that Head contributed for fewer years than he/she had worked, then code 5 below was used. This code takes priority over codes 2-4.',
    202: 'B113. Now I need to get some information about any pension or retirement plan you (HEAD) may be eligible for at any place you have worked since 1984. Not including Social Security or Railroad Retirement, have you been covered by a pension or retirement plan at any place you have worked during the past five years?',
    203: 'B114. Did you (HEAD) contribute to this pension plan, such as by having money deducted from your pay?',
    204: 'B115. On the average, what amount or percent of pay have you contributed over the last five years since 1984?-PERCENT The values for this variable in the range 01-96 represent a five-year average annual percent of pay contributed by Head to any employee pension or retirement plan from 1984 to 1989.',
    205: 'B115. On the average, what amount or percent of pay have you contributed over the last five years since 1984?-TYPE If marginal notes indicate that Head contributed for fewer years than he/she had worked, then code 5 below was used. This code takes priority over codes 2-4.',
    206: 'B116. (In addition to the pension plan you already mentioned,) did you have any tax- deferred compensation or saving plans on any job during the past five years, such as thrift or profit-sharing plans (not counting IRAs)?',
    207: 'B117. On the average, what amount or percent of pay did you contribute to this plan over the last five years?-PERCENT The values for this variable in the range 01-96 represent a five-year average annual percent of pay contributed by Head to any employment related tax-deferred compensation or savings plan from 1984 to 1989.',
    208: 'B117. On the average, what amount or percent of pay did you contribute to this plan over the last five years?-TYPE If marginal notes indicate that Head contributed for fewer years than he/she had worked, then code 5 below was used. This code takes priority over codes 2-4.',
    209: 'C100. Did you (HEAD) contribute to a pension plan at any place you worked during the past five years since January 1984, or contribute to any tax-deferred compensation or saving plans at work over that period, such as thrift or profit-sharing plans (not counting IRAs)?',
    210: 'C101. Over the five year period since 1984, what amount or percent of pay did you contribute on the average?-PERCENT The values for this variable in the range 01-96 represent a five-year average annual percent of pay contributed by Head to employee pension plans or other employment related tax-deferred compensation or savings plans from 1984 to 1989.',
    211: 'C101. Over the five year period since 1984, what amount or percent of pay did you contribute on the average?-TYPE',
    212: 'D108. Now I need to get some information about any pension or retirement plan your (Wife/"WIFE") may be eligible for at her place of work. Not including Social Security or Railroad Retirement, is she covered by a pension or retirement plan at her place of work?',
    213: 'D109. Does she contribute to this pension plan, such as by having money deducted from her pay?',
    214: 'D110. On the average, what amount or percent of pay has she contributed over the last five years since 1984?-PERCENT The values for this variable in the range 01-96 represent a five-year average annual percent of pay contributed by Wife/"Wife" to her employee pension or retirement plan with the current main job employer from 1984 to 1989.',
    215: 'D110. On the average, what amount or percent of pay has she contributed over the last five years since 1984?-TYPE If marginal notes indicate that Wife/"Wife" contributed for fewer years than she had worked, then code 5 below was used. This code takes priority over codes 2-4.',
    216: 'D111. (In addition to the pension plan you already mentioned,) does she have any tax- deferred compensation or saving plans on this job, such as thrift or profit-sharing plans (not counting IRAs)?',
    217: 'D112. On the average, what amount or percent of pay has she contributed over the last five years since 1984?-PERCENT The values for this variable in the range 01-96 represent a five-year average annual percent of pay contributed by Wife/"Wife" to any employment related tax-deferred compensation or savings plan with the current main job employer from 1984 to 1989.',
    218: 'D112. On the average, what amount or percent of pay has she contributed over the last five years since 1984?-TYPE If marginal notes indicate that Wife/"Wife" contributed for fewer years than she had worked, then code 5 below was used. This code takes priority over codes 2-4.',
    219: 'D113. Now I need to get some information about any pension or retirement plan your (Wife/"WIFE") may be eligible for at any place she has worked since 1984. Not including Social Security or Railroad Retirement, has she been covered by a pension or retirement plan at any place she has worked during the past five years?',
    220: 'D114. Did she contribute to this pension plan, such as by having money deducted from her pay?',
    221: 'D115. On the average, what amount or percent of pay has she contributed over the last five years since 1984?-PERCENT The values for this variable in the range 01-96 represent a five-year average annual percent of pay contributed by Wife/"Wife" to any employee pension or retirement plan from 1984 to 1989.',
    222: 'D115. On the average, what amount or percent of pay has she contributed over the last five years since 1984?-TYPE If marginal notes indicate that Wife/"Wife" contributed for fewer years than she had worked, then code 5 below was used. This code takes priority over codes 2-4.',
    223: 'D116. (In addition to the pension plan you already mentioned,) did she have any tax- deferred compensation or saving plans on any job during the past five years, such as thrift or profit-sharing plans (not counting IRAs)?',
    224: 'D117. On the average, what amount or percent of pay did she contribute to this plan over the last five years?-PERCENT The values for this variable in the range 01-96 represent a five-year average annual percent of pay contributed by Wife/"Wife" to any employment related tax-deferred compensation or savings plan from 1984 to 1989.',
    225: 'D117. On the average, what amount or percent of pay did she contribute to this plan over the last five years?-TYPE If marginal notes indicate that Wife/"Wife" contributed for fewer years than she had worked, then code 5 below was used. This code takes priority over codes 2-4.',
    226: 'E100. Did she contribute to a pension plan at any place she worked during the past five years since January 1984, or contribute to any tax-deferred compensation or saving plans at work over that period, such as thrift or profit-sharing plans (not counting IRAs)?',
    227: 'E101. Over the five year period since 1984, what amount or percent of pay did she contribute on the average?-PERCENT The values for this variable in the range 01-96 represent a five-year average annual percent of pay contributed by Wife/"Wife" to employee pension plans or other employment related tax-deferred compensation or savings plans from 1984 to 1989.',
    228: 'E101. Over the five year period since 1984, what amount or percent of pay did she contribute on the average?-TYPE',
    229: 'G152. We\'re interested in how much of earnings will be replaced by pensions. Thinking of your (and your (Wife\'s/"WIFE\'S")) total pension benefits when you (both) retire, including Social Security, how will they compare with your (and your (Wife\'s/ "WIFE\'S")) pre- retirement earnings--I mean, about what percent of your pre-retirement earnings will they be? Values for this variable in the range 001 through 996 represent the percentage of retirement income to pre-retirement earnings.',
    230: 'G153. Since January 1984, did you (or your family living with you) put aside money in any private annuities?',
    231: 'G154. How much did that amount to?-ADDED TO PRIVATE ANNUITIES Values for this variable in the range 000001 through 999999 represent the dollar amount put in private annuities. All missing data were assigned. See The 1989 Wealth Supplement in Section I, Part 5 for details about imputation procedures.',
    232: 'G155. Was it $10,000 or more? G156. $50,000 or more? G157. $5,000 or more?-ADDED TO PRIVATE ANNUITIES This variable has a nonzero value if the respondent was unable to give a dollar amount for the above variable. Codes below allow the user to identify the imputation method. See The 1989 Wealth Supplement in Section I, Part 5 of this volume.',
    233: 'G158. Since January 1984, did you (or your family living with you) cash in any part of a pension or annuity?',
    234: 'G159. How much did that amount to?-TAKEN OUT OF PENSIONS/ANNUITIES Values for this variable in the range 0000001 through 9999999 represent the dollar amount taken out of private annuities. All missing data were assigned. See The 1989 Wealth Supplement in Section I, Part 5 for details about imputation procedures.',
    235: 'G160. Was it $10,000 or more? G161. $50,000 or more? G162. $100,000 or more? G163. $5,000 or more?-TAKEN OUT OF PENSIONS/ANNUITIES This variable has a nonzero value if the respondent was unable to give a dollar amount for the above variable. Codes below allow the user to identify the imputation method. See The 1989 Wealth Supplement in Section I, Part 5 of this volume.',
    236: '1990 INTERVEW NUMBER',
    237: 'Number of Months 1990 Head Received Supplemental Security Income (SSI) in 1989 (Question G29:b)',
    238: 'Amount of Supplemental Security Income Received in 1989 by 1990 Head (Question G29:b) The values for this variable in the range 00001-99998 represent the SSI income in whole dollars; all missing data were assigned.',
    239: 'Number of Months 1990 Wife/"Wife" Received Supplemental Security Income (SSI) in 1989 (Question G62)',
    240: 'Amount of Supplemental Security Income Received in 1989 by 1990 Wife/ "Wife" in 1989 (Question G61) The values for this variable in the range 00001-99998 represent the SSI income in whole dollars; all missing data were assigned.',
    241: 'Total 1989 Supplemental Security Income Received by All Other FU Members in FU during 1989 The values for this variable in the range 00001-99998 represent the SSI income in whole dollars; all missing data were assigned.',
    242: '1991 INTERVIEW NUMBER',
    243: 'Number of Months 1991 Head Received Supplemental Security Income (SSI) in 1990 (Question G29:b)',
    244: 'Amount of Supplemental Security Income Received in 1990 by 1991 Head (Question G29:b) The values for this variable in the range 00001-99998 represent the SSI income in whole dollars; all missing data were assigned.',
    245: 'Number of Months 1991 Wife/"Wife" Received Supplemental Security Income (SSI) in 1990 (Question G62)',
    246: 'Amount of Supplemental Security Income Received in 1990 by 1991 Wife/ "Wife" in 1990 (Question G61) The values for this variable in the range 00001-99998 represent the SSI income in whole dollars; all missing data were assigned.',
    247: 'Total 1990 Supplemental Security Income Received by All Other FU Members in FU during 1990 The values for this variable in the range 00001-99998 represent the SSI income in whole dollars; all missing data were assigned.',
    248: '1992 INTERVIEW NUMBER',
    249: 'Number of Months 1992 Head Received Supplemental Security Income (SSI) in 1991 (Question G29:b)',
    250: 'Amount of Supplemental Security Income Received in 1991 by 1992 Head (Question G29:b) The values for this variable in the range 00001-99998 represent the SSI income in whole dollars; all missing data were assigned.',
    251: 'Number of Months 1992 Wife/"Wife" Received Supplemental Security Income (SSI) in 1991 (Question G62)',
    252: 'Amount of Supplemental Security Income Received in 1991 by 1992 Wife/ "Wife" in 1991 (Question G61) The values for this variable in the range 00001-99998 represent the SSI income in whole dollars; all missing data were assigned.',
    253: 'Total 1991 Supplemental Security Income Received by All Other FU Members in FU during 1991 The values for this variable in the range 00001-99998 represent the SSI income in whole dollars; all missing data were assigned.',
    254: '1993 INTERVIEW NUMBER',
    255: 'G25f. (Did you [HEAD] receive any income in 1992) from Supplemental Security Income? G26f. How much was it? - AMOUNT',
    256: 'G25f. (Did you [HEAD] receive any income in 1992) from Supplemental Security Income? G26f. How much was it? - TIME UNIT',
    257: "Head's Income: Whether Head Received Supplemental Security Income - January 1992",
    258: "Head's Income: Whether Head Received Supplemental Security Income - February 1992",
    259: "Head's Income: Whether Head Received Supplemental Security Income - March 1992",
    260: "Head's Income: Whether Head Received Supplemental Security Income - April 1992",
    261: "Head's Income: Whether Head Received Supplemental Security Income - May 1992",
    262: "Head's Income: Whether Head Received Supplemental Security Income - June 1992",
    263: "Head's Income: Whether Head Received Supplemental Security Income - July 1992",
    264: "Head's Income: Whether Head Received Supplemental Security Income - August 1992",
    265: "Head's Income: Whether Head Received Supplemental Security Income - September 1992",
    266: "Head's Income: Whether Head Received Supplemental Security Income - October 1992",
    267: "Head's Income: Whether Head Received Supplemental Security Income - November 1992",
    268: "Head's Income: Whether Head Received Supplemental Security Income - December 1992",
    269: 'Amount of Supplemental Security Income Received in 1992 by 1993 Head (Question G26f) The values for this variable represent the SSI income in whole dollars. All missing data were assigned.',
    270: "Accuracy of V21994 (Head's Supplemental Security Income)",
    271: 'G60. Did she receive any (other) income in 1992 from Supplemental Security Income, ADC/AFDC, child support or other welfare? -- WIFE/"WIFE" G60a. How much was the SSI? -- AMOUNT',
    272: 'G60. Did she receive any (other) income in 1992 from Supplemental Security Income, ADC/AFDC, child support or other welfare? -- WIFE/"WIFE" G60a. How much was the SSI? -- TIME UNIT',
    273: 'Wife/"Wife"\'s Income: Whether Wife/"Wife" Received Supplemental Security Income - January 1992',
    274: 'Wife/"Wife"\'s Income: Whether Wife/"Wife" Received Supplemental Security Income - February 1992',
    275: 'Wife/"Wife"\'s Income: Whether Wife/"Wife" Received Supplemental Security Income - March 1992',
    276: 'Wife/"Wife"\'s Income: Whether Wife/"Wife" Received Supplemental Security Income - April 1992',
    277: 'Wife/"Wife"\'s Income: Whether Wife/"Wife" Received Supplemental Security Income - May 1992',
    278: 'Wife/"Wife"\'s Income: Whether Wife/"Wife" Received Supplemental Security Income - June 1992',
    279: 'Wife/"Wife"\'s Income: Whether Wife/"Wife" Received Supplemental Security Income - July 1992',
    280: 'Wife/"Wife"\'s Income: Whether Wife/"Wife" Received Supplemental Security Income - August 1992',
    281: 'Wife/"Wife"\'s Income: Whether Wife/"Wife" Received Supplemental Security Income - September 1992',
    282: 'Wife/"Wife"\'s Income: Whether Wife/"Wife" Received Supplemental Security Income - October 1992',
    283: 'Wife/"Wife"\'s Income: Whether Wife/"Wife" Received Supplemental Security Income - November 1992',
    284: 'Wife/"Wife"\'s Income: Whether Wife/"Wife" Received Supplemental Security Income - December 1992',
    285: 'Amount of Supplemental Security Income Received in 1992 by 1993 Wife/"Wife" in 1992 (Question G60a) The values for this variable represent the SSI income in whole dollars. All missing data were assigned.',
    286: 'Accuracy of V22236 (Wife/"Wife"\'s SSI Income)',
    287: 'Total 1992 Supplemental Security Income Received by All Other FU Members in FU during 1992 The values for this variable represent the SSI income of all other FU members in the FU in 1992 in whole dollars. Some or all of this amount may have been imputed. See the following accuracy variable and the separately released OFUM Income Detail File for further information.',
    288: "Accuracy of V22376 (1993 OFUM's SSI Income in 1992)",
    289: '1994 INTERVIEW #',
    290: 'G25a. Did you (HEAD) receive any other income in 1993 from rent?',
    291: 'G26a. How much was it?--AMOUNT',
    292: 'G26a. How much was it?--TIME UNIT',
    293: 'G25b. Did you (HEAD) receive any other income in 1993 from dividends?',
    294: 'G26b. How much was it?--AMOUNT',
    295: 'G26b. How much was it?--TIME UNIT',
    296: 'G25c. Did you (HEAD) receive any other income in 1993 from interest?',
    297: 'G26c. How much was it?--AMOUNT',
    298: 'G26c. How much was it?--TIME UNIT',
    299: 'G25d. Did you (HEAD) receive any other income in 1993 from trust funds and royalties?',
    300: 'G26d. How much was it?--AMOUNT',
    301: 'G26d. How much was it?--TIME UNIT',
    302: 'G25f. Did you (HEAD) receive any income in 1993 from Supplemental Security Income?',
    303: 'G26f. How much was it?--AMOUNT',
    304: 'G26f. How much was it?--TIME UNIT',
    305: 'G27f. During which months of 1993 did you get this income?--SSI IN JANUARY 1993',
    306: 'G27f. During which months of 1993 did you get this income?--SSI IN FEBRUARY 1993',
    307: 'G27f. During which months of 1993 did you get this income?--SSI IN MARCH 1993',
    308: 'G27f. During which months of 1993 did you get this income?--SSI IN APRIL 1993',
    309: 'G27f. During which months of 1993 did you get this income?--SSI IN MAY 1993',
    310: 'G27f. During which months of 1993 did you get this income?--SSI IN JUNE 1993',
    311: 'G27f. During which months of 1993 did you get this income?--SSI IN JULY 1993',
    312: 'G27f. During which months of 1993 did you get this income?--SSI IN AUGUST 1993',
    313: 'G27f. During which months of 1993 did you get this income?--SSI IN SEPTEMBER 1993',
    314: 'G27f. During which months of 1993 did you get this income?--SSI IN OCTOBER 1993',
    315: 'G27f. During which months of 1993 did you get this income?--SSI IN NOVEMBER 1993',
    316: 'G27f. During which months of 1993 did you get this income?--SSI IN DECEMBER 1993',
    317: 'G31. Did you (HEAD) or anyone else in the family there receive any income in 1993 from Social Security?',
    318: "G37. Did you (HEAD) receive any income in 1993 from the Veteran's Administration for a servicemen's, (widow's) or survivor's pension, service disability, or the GI bill?--FIRST MENTION",
    319: "G37. Did you (HEAD) receive any income in 1993 from the Veteran's Administration for a servicemen's, (widow's) or survivor's pension, service disability, or the GI bill?--SECOND MENTION",
    320: 'G38. How much was it?--AMOUNT',
    321: 'G38. How much was it?--TIME UNIT',
    322: 'G40. Did you (HEAD) receive any income in 1993 from other retirement pay, pensions, or annuities? G40a. Whether Head Received Income from Retirement Pay or Pensions in 1993',
    323: 'G41a. How much was it?--AMOUNT',
    324: 'G41a. How much was it?--TIME UNIT',
    325: 'G42a. During which months of 1993 did you get this income?--OTHER RETIREMENT PAY OR PENSIONS IN JANUARY 1993',
    326: 'G42a. During which months of 1993 did you get this income?--OTHER RETIREMENT PAY OR PENSIONS IN FEBRUARY 1993',
    327: 'G42a. During which months of 1993 did you get this income?--OTHER RETIREMENT PAY OR PENSIONS IN MARCH 1993',
    328: 'G42a. During which months of 1993 did you get this income?--OTHER RETIREMENT PAY OR PENSIONS IN APRIL 1993',
    329: 'G42a. During which months of 1993 did you get this income?--OTHER RETIREMENT PAY OR PENSIONS IN MAY 1993',
    330: 'G42a. During which months of 1993 did you get this income?--OTHER RETIREMENT PAY OR PENSIONS IN JUNE 1993',
    331: 'G42a. During which months of 1993 did you get this income?--OTHER RETIREMENT PAY OR PENSIONS IN JULY 1993',
    332: 'G42a. During which months of 1993 did you get this income?--OTHER RETIREMENT PAY OR PENSIONS IN AUGUST 1993',
    333: 'G42a. During which months of 1993 did you get this income?--OTHER RETIREMENT PAY OR PENSIONS IN SEPTEMBER 1993',
    334: 'G42a. During which months of 1993 did you get this income?--OTHER RETIREMENT PAY OR PENSIONS IN OCTOBER 1993',
    335: 'G42a. During which months of 1993 did you get this income?--OTHER RETIREMENT PAY OR PENSIONS IN NOVEMBER 1993',
    336: 'G42a. During which months of 1993 did you get this income?--OTHER RETIREMENT PAY OR PENSIONS IN DECEMBER 1993',
    337: 'G40b. Whether Head Received Income from Annuities or IRAs in 1993',
    338: 'G41b. How much was it?--AMOUNT',
    339: 'G41b. How much was it?--TIME UNIT',
    340: 'G42b. During which months of 1993 did you get this income?--ANNUITIES OR IRAS IN JANUARY 1993',
    341: 'G42b. During which months of 1993 did you get this income?--ANNUITIES OR IRAS IN FEBRUARY 1993',
    342: 'G42b. During which months of 1993 did you get this income?--ANNUITIES OR IRAS IN MARCH 1993',
    343: 'G42b. During which months of 1993 did you get this income?--ANNUITIES OR IRAS IN APRIL 1993',
    344: 'G42b. During which months of 1993 did you get this income?--ANNUITIES OR IRAS IN MAY 1993',
    345: 'G42b. During which months of 1993 did you get this income?--ANNUITIES OR IRAS IN JUNE 1993',
    346: 'G42b. During which months of 1993 did you get this income?--ANNUITIES OR IRAS IN JULY 1993',
    347: 'G42b. During which months of 1993 did you get this income?--ANNUITIES OR IRAS IN AUGUST 1993',
    348: 'G42b. During which months of 1993 did you get this income?--ANNUITIES OR IRAS IN SEPTEMBER 1993',
    349: 'G42b. During which months of 1993 did you get this income?--ANNUITIES OR IRAS IN OCTOBER 1993',
    350: 'G42b. During which months of 1993 did you get this income?--ANNUITIES OR IRAS IN NOVEMBER 1993',
    351: 'G42b. During which months of 1993 did you get this income?--ANNUITIES OR IRAS IN DECEMBER 1993',
    352: 'G40c. Whether Head Received Any Income in 1993 from Other Sources for Retirement',
    353: 'G41c. How much was it?--AMOUNT',
    354: 'G41c. How much was it?--TIME UNIT',
    355: 'G42c. During which months of 1993 did you get this income?--OTHER SOURCES FOR RETIREMENT IN JANUARY 1993',
    356: 'G42c. During which months of 1993 did you get this income?--OTHER SOURCES FOR RETIREMENT IN FEBRUARY 1993',
    357: 'G42c. During which months of 1993 did you get this income?--OTHER SOURCES FOR RETIREMENT IN MARCH 1993',
    358: 'G42c. During which months of 1993 did you get this income?--OTHER SOURCES FOR RETIREMENT IN APRIL 1993',
    359: 'G42c. During which months of 1993 did you get this income?--OTHER SOURCES FOR RETIREMENT IN MAY 1993',
    360: 'G42c. During which months of 1993 did you get this income?--OTHER SOURCES FOR RETIREMENT IN JUNE 1993',
    361: 'G42c. During which months of 1993 did you get this income?--OTHER SOURCES FOR RETIREMENT IN JULY 1993',
    362: 'G42c. During which months of 1993 did you get this income?--OTHER SOURCES FOR RETIREMENT IN AUGUST 1993',
    363: 'G42c. During which months of 1993 did you get this income?--OTHER SOURCES FOR RETIREMENT IN SEPTEMBER 1993',
    364: 'G42c. During which months of 1993 did you get this income?--OTHER SOURCES FOR RETIREMENT IN OCTOBER 1993',
    365: 'G42c. During which months of 1993 did you get this income?--OTHER SOURCES FOR RETIREMENT IN NOVEMBER 1993',
    366: 'G42c. During which months of 1993 did you get this income?--OTHER SOURCES FOR RETIREMENT IN DECEMBER 1993',
    367: 'G43. How many of these other pensions (not including Veterans Administration pensions) did you get?',
    368: 'G59. Did she receive any (other) income in 1993 from dividends, interest, trust funds or other assets?--DIVIDENDS',
    369: 'G59a. How much were the dividends?--AMOUNT',
    370: 'G59a. How much were the dividends?--TIME UNIT',
    371: 'G59. Did she receive any (other) income in 1993 from dividends, interest, trust funds or other assets?--INTEREST',
    372: 'G59b. How much was the interest?--AMOUNT',
    373: 'G59b. How much was the interest?--TIME UNIT',
    374: 'G59. Did she receive any (other) income in 1993 from dividends, interest, trust funds or other assets?--TRUST FUNDS',
    375: 'G59c. How much did she receive from trust funds?--AMOUNT',
    376: 'G59c. How much did she receive from trust funds?--TIME UNIT',
    377: 'G59. Did she receive any (other) income in 1993 from dividends, interest, trust funds or other assets?--OTHER ASSETS',
    378: 'G59d. How much from other assets?--AMOUNT',
    379: 'G59d. How much from other assets?--TIME UNIT',
    380: 'G60. Did she receive any (other) income in 1993 from Supplemental Security Income, ADC/AFDC, child support or other welfare?--SSI',
    381: 'G60a. How much did she receive from Supplemental Security Income in 1993?--AMOUNT',
    382: 'G60a. How much did she receive from Supplemental Security Income in 1993?--TIME UNIT',
    383: 'G60aa. During which months of 1993 did she get this income?--SSI IN JANUARY 1993',
    384: 'G60aa. During which months of 1993 did she get this income?--SSI IN FEBRUARY 1993',
    385: 'G60aa. During which months of 1993 did she get this income?--SSI IN MARCH 1993',
    386: 'G60aa. During which months of 1993 did she get this income?--SSI IN APRIL 1993',
    387: 'G60aa. During which months of 1993 did she get this income?--SSI IN MAY 1993',
    388: 'G60aa. During which months of 1993 did she get this income?--SSI IN JUNE 1993',
    389: 'G60aa. During which months of 1993 did she get this income?--SSI IN JULY 1993',
    390: 'G60aa. During which months of 1993 did she get this income?--SSI IN AUGUST 1993',
    391: 'G60aa. During which months of 1993 did she get this income?--SSI IN SEPTEMBER 1993',
    392: 'G60aa. During which months of 1993 did she get this income?--SSI IN OCTOBER 1993',
    393: 'G60aa. During which months of 1993 did she get this income?--SSI IN NOVEMBER 1993',
    394: 'G60aa. During which months of 1993 did she get this income?--SSI IN DECEMBER 1993',
    395: 'G61. Did she receive any (other) income in 1993 from pensions or annuities?',
    396: 'G61a. How much did she receive from pensions or annuities in 1993?--AMOUNT',
    397: 'G61a. How much did she receive from pensions or annuities in 1993?--TIME UNIT',
    398: 'G61b. During which months of 1993 did she get this income?--PENSIONS OR ANNUITIES IN JANUARY 1993',
    399: 'G61b. During which months of 1993 did she get this income?--PENSIONS OR ANNUITIES IN FEBRUARY 1993',
    400: 'G61b. During which months of 1993 did she get this income?--PENSIONS OR ANNUITIES IN MARCH 1993',
    401: 'G61b. During which months of 1993 did she get this income?--PENSIONS OR ANNUITIES IN APRIL 1993',
    402: 'G61b. During which months of 1993 did she get this income?--PENSIONS OR ANNUITIES IN MAY 1993',
    403: 'G61b. During which months of 1993 did she get this income?--PENSIONS OR ANNUITIES IN JUNE 1993',
    404: 'G61b. During which months of 1993 did she get this income?--PENSIONS OR ANNUITIES IN JULY 1993',
    405: 'G61b. During which months of 1993 did she get this income?--PENSIONS OR ANNUITIES IN AUGUST 1993',
    406: 'G61b. During which months of 1993 did she get this income?--PENSIONS OR ANNUITIES IN SEPTEMBER 1993',
    407: 'G61b. During which months of 1993 did she get this income?--PENSIONS OR ANNUITIES IN OCTOBER 1993',
    408: 'G61b. During which months of 1993 did she get this income?--PENSIONS OR ANNUITIES IN NOVEMBER 1993',
    409: 'G61b. During which months of 1993 did she get this income?--PENSIONS OR ANNUITIES IN DECEMBER 1993',
    410: 'G153. Since January 1989, did you (or your family living with you) put aside money in private annuities?',
    411: 'G154. How much did that amount to?',
    412: 'G155. Was it $10,000 or more?',
    413: 'G156. Was it $50,000 or more?',
    414: 'G157. Was it $5,000 or more?',
    415: 'G158. Since January 1989, did you (or anyone in your family living there) cash in any part of a pension or annuity?',
    416: 'G159. How much did that amount to?',
    417: 'G160. Was it $10,000 or more?',
    418: 'G161. Was it $50,000 or more?',
    419: 'G162. Was it $100,000 or more?',
    420: 'G163. Was it $5,000 or more?',
    421: 'G239. We\'re interested in how much of earnings will be replaced by pensions. Thinking of your (and your (wife\'s/"wife\'s")) total pension benefits when you (both) retire, including Social Security, how will they compare with your (and your (wife\'s/"wife\'s")) pre- retirement earnings--I mean, about what percent of your preretirement earnings will they be?',
    422: "1994 Head's Asset Part of Business Income from Unincorporated Businesses in 1993 The income reported here is the asset part of Head's business income in 1993. The Head's asset business income is equal to the Head's total business income if the Head did not put in any work hours at all in any unincorporated businesses. Also see the note at ER4119. All missing data were assigned. Values were not calculated for the Latino sample; see the codeframe below.",
    423: '1994 Wife\'s/"Wife\'s" Asset Part of Business Income from Unincorporated Businesses in 1993 The income reported here is asset part of the business income for the Wife/"Wife" in 1993. The Wife/"Wife\'s" asset business income is equal to her total business income if she did not put in any work hours at all for unincorporated businesses. Also see the note at ER4120. All missing data were assigned. Values were not calculated for the Latino sample; see the codeframe below.',
    424: 'Total Family Income from Social Security in 1993 The values for this variable represent Social Security income of all family unit members in whole dollars. All missing data were assigned. Values were not calculated for the Latino sample; see the codeframe below.',
    425: '1995 INTERVIEW #',
    426: 'G25f. Did you (HEAD) receive any income in 1994 from Supplemental Security Income?',
    427: 'G25ff. Did you receive it for yourself, or for someone else?--SSI',
    428: 'G27f. During which months of 1994 did you get this income?--SSI IN JANUARY 1994',
    429: 'G27f. During which months of 1994 did you get this income?--SSI IN FEBRUARY 1994',
    430: 'G27f. During which months of 1994 did you get this income?--SSI IN MARCH 1994',
    431: 'G27f. During which months of 1994 did you get this income?--SSI IN APRIL 1994',
    432: 'G27f. During which months of 1994 did you get this income?--SSI IN MAY 1994',
    433: 'G27f. During which months of 1994 did you get this income?--SSI IN JUNE 1994',
    434: 'G27f. During which months of 1994 did you get this income?--SSI IN JULY 1994',
    435: 'G27f. During which months of 1994 did you get this income?--SSI IN AUGUST 1994',
    436: 'G27f. During which months of 1994 did you get this income?--SSI IN SEPTEMBER 1994',
    437: 'G27f. During which months of 1994 did you get this income?--SSI IN OCTOBER 1994',
    438: 'G27f. During which months of 1994 did you get this income?--SSI IN NOVEMBER 1994',
    439: 'G27f. During which months of 1994 did you get this income?--SSI IN DECEMBER 1994',
    440: 'G60. Did she receive any (other) income in 1994 from Supplemental Security Income, ADC/AFDC, child support or other welfare?--SSI',
    441: 'G60a1. Did she receive it for herself, or for someone else?--SSI',
    442: 'G60a. How much did she receive from Supplemental Security Income in 1994?--AMOUNT',
    443: 'G60a. How much did she receive from Supplemental Security Income in 1994?--TIME UNIT',
    444: 'G60aa. During which months of 1994 did she get this income?--SSI IN JANUARY 1994',
    445: 'G60aa. During which months of 1994 did she get this income?--SSI IN FEBRUARY 1994',
    446: 'G60aa. During which months of 1994 did she get this income?--SSI IN MARCH 1994',
    447: 'G60aa. During which months of 1994 did she get this income?--SSI IN APRIL 1994',
    448: 'G60aa. During which months of 1994 did she get this income?--SSI IN MAY 1994',
    449: 'G60aa. During which months of 1994 did she get this income?--SSI IN JUNE 1994',
    450: 'G60aa. During which months of 1994 did she get this income?--SSI IN JULY 1994',
    451: 'G60aa. During which months of 1994 did she get this income?--SSI IN AUGUST 1994',
    452: 'G60aa. During which months of 1994 did she get this income?--SSI IN SEPTEMBER 1994',
    453: 'G60aa. During which months of 1994 did she get this income?--SSI IN OCTOBER 1994',
    454: 'G60aa. During which months of 1994 did she get this income?--SSI IN NOVEMBER 1994',
    455: 'G60aa. During which months of 1994 did she get this income?--SSI IN DECEMBER 1994',
    456: '1996 INTERVIEW #',
    457: 'G25f. Did you (HEAD) receive any income in 1995 from Supplemental Security Income?',
    458: 'G27f. During which months of 1995 did you get this income?--SSI IN JANUARY 1995',
    459: 'G27f. During which months of 1995 did you get this income?--SSI IN FEBRUARY 1995',
    460: 'G27f. During which months of 1995 did you get this income?--SSI IN MARCH 1995',
    461: 'G27f. During which months of 1995 did you get this income?--SSI IN APRIL 1995',
    462: 'G27f. During which months of 1995 did you get this income?--SSI IN MAY 1995',
    463: 'G27f. During which months of 1995 did you get this income?--SSI IN JUNE 1995',
    464: 'G27f. During which months of 1995 did you get this income?--SSI IN JULY 1995',
    465: 'G27f. During which months of 1995 did you get this income?--SSI IN AUGUST 1995',
    466: 'G27f. During which months of 1995 did you get this income?--SSI IN SEPTEMBER 1995',
    467: 'G27f. During which months of 1995 did you get this income?--SSI IN OCTOBER 1995',
    468: 'G27f. During which months of 1995 did you get this income?--SSI IN NOVEMBER 1995',
    469: 'G27f. During which months of 1995 did you get this income?--SSI IN DECEMBER 1995',
    470: 'G60. Did she receive any (other) income in 1995 from Supplemental Security Income, ADC/AFDC, child support or other welfare?--SSI',
    471: 'G60a. How much did she receive from Supplemental Security Income in 1995?--AMOUNT',
    472: 'G60a. How much did she receive from Supplemental Security Income in 1995?--TIME UNIT',
    473: 'G60aa. During which months of 1995 did she get this income?--SSI IN JANUARY 1995',
    474: 'G60aa. During which months of 1995 did she get this income?--SSI IN FEBRUARY 1995',
    475: 'G60aa. During which months of 1995 did she get this income?--SSI IN MARCH 1995',
    476: 'G60aa. During which months of 1995 did she get this income?--SSI IN APRIL 1995',
    477: 'G60aa. During which months of 1995 did she get this income?--SSI IN MAY 1995',
    478: 'G60aa. During which months of 1995 did she get this income?--SSI IN JUNE 1995',
    479: 'G60aa. During which months of 1995 did she get this income?--SSI IN JULY 1995',
    480: 'G60aa. During which months of 1995 did she get this income?--SSI IN AUGUST 1995',
    481: 'G60aa. During which months of 1995 did she get this income?--SSI IN SEPTEMBER 1995',
    482: 'G60aa. During which months of 1995 did she get this income?--SSI IN OCTOBER 1995',
    483: 'G60aa. During which months of 1995 did she get this income?--SSI IN NOVEMBER 1995',
    484: 'G60aa. During which months of 1995 did she get this income?--SSI IN DECEMBER 1995',
    485: '1997 INTERVIEW #',
    486: 'G25f. Did you (HEAD) receive any income in 1996 from Supplemental Security Income?',
    487: 'G27f. During which months of 1996 did you get this income?--SSI IN JANUARY 1996',
    488: 'G27f. During which months of 1996 did you get this income?--SSI IN FEBRUARY 1996',
    489: 'G27f. During which months of 1996 did you get this income?--SSI IN MARCH 1996',
    490: 'G27f. During which months of 1996 did you get this income?--SSI IN APRIL 1996',
    491: 'G27f. During which months of 1996 did you get this income?--SSI IN MAY 1996',
    492: 'G27f. During which months of 1996 did you get this income?--SSI IN JUNE 1996',
    493: 'G27f. During which months of 1996 did you get this income?--SSI IN JULY 1996',
    494: 'G27f. During which months of 1996 did you get this income?--SSI IN AUGUST 1996',
    495: 'G27f. During which months of 1996 did you get this income?--SSI IN SEPTEMBER 1996',
    496: 'G27f. During which months of 1996 did you get this income?--SSI IN OCTOBER 1996',
    497: 'G27f. During which months of 1996 did you get this income?--SSI IN NOVEMBER 1996',
    498: 'G27f. During which months of 1996 did you get this income?--SSI IN DECEMBER 1996',
    499: 'G60. Did she receive any (other) income in 1996 from Supplemental Security Income, ADC/AFDC, child support or other welfare?--SSI',
    500: 'G60a. How much did she receive from Supplemental Security Income in 1996?--AMOUNT',
    501: 'G60a. How much did she receive from Supplemental Security Income in 1996?--TIME UNIT',
    502: 'G60aa. During which months of 1996 did she get this income?--SSI IN JANUARY 1996',
    503: 'G60aa. During which months of 1996 did she get this income?--SSI IN FEBRUARY 1996',
    504: 'G60aa. During which months of 1996 did she get this income?--SSI IN MARCH 1996',
    505: 'G60aa. During which months of 1996 did she get this income?--SSI IN APRIL 1996',
    506: 'G60aa. During which months of 1996 did she get this income?--SSI IN MAY 1996',
    507: 'G60aa. During which months of 1996 did she get this income?--SSI IN JUNE 1996',
    508: 'G60aa. During which months of 1996 did she get this income?--SSI IN JULY 1996',
    509: 'G60aa. During which months of 1996 did she get this income?--SSI IN AUGUST 1996',
    510: 'G60aa. During which months of 1996 did she get this income?--SSI IN SEPTEMBER 1996',
    511: 'G60aa. During which months of 1996 did she get this income?--SSI IN OCTOBER 1996',
    512: 'G60aa. During which months of 1996 did she get this income?--SSI IN NOVEMBER 1996',
    513: 'G60aa. During which months of 1996 did she get this income?--SSI IN DECEMBER 1996',
    514: '1999 FAMILY INTERVIEW (ID) NUMBER',
    515: 'G25a. Did you (HEAD) receive any other income in 1998 from rent?',
    516: 'G25b. Did you (HEAD) receive any other income in 1998 from dividends?',
    517: 'G25c. Did you (HEAD) receive any other income in 1998 from interest?',
    518: 'G25d. Did you (HEAD) receive any other income in 1998 from trust funds and royalties?',
    519: "G37. Did you (HEAD) receive any income in 1998 from the Veteran's Administration for a servicemen's, (widow's) or survivor's pension, service disability, or the GI bill?--FIRST MENTION",
    520: "G37. Did you (HEAD) receive any income in 1998 from the Veteran's Administration for a servicemen's, (widow's) or survivor's pension, service disability, or the GI bill?--SECOND MENTION",
    521: "G37. Did you (HEAD) receive any income in 1998 from the Veteran's Administration for a servicemen's, (widow's) or survivor's pension, service disability, or the GI bill?--THIRD MENTION",
    522: 'G40. Did you (HEAD) receive any income in 1998 from other retirement pay, pensions, or annuities? [CHECK ALL THAT APPLY.] G40a. Whether Head Received Income from Retirement Pay or Pensions in 1998',
    523: 'G40b. Whether Head Received Income from Annuities or IRAs in 1998',
    524: 'G40c. Whether Head Received Any Income in 1998 from Other Sources for Retirement',
    525: 'G59. Did she receive any (other) income in 1998 from dividends, interest, trust funds or other assets?--DIVIDENDS',
    526: 'G59. Did she receive any (other) income in 1998 from dividends, interest, trust funds or other assets?--INTEREST',
    527: 'G59. Did she receive any (other) income in 1998 from dividends, interest, trust funds or other assets?--TRUST FUNDS',
    528: 'G59. Did she receive any (other) income in 1998 from dividends, interest, trust funds or other assets?--OTHER ASSETS',
    529: 'G61. Did she receive any (other) income in 1998 from pensions or annuities?',
    530: 'G61a. How much did she receive from pensions or annuities in 1998?--AMOUNT',
    531: 'G61a. How much did she receive from pensions or annuities in 1998?--TIME UNIT',
    532: 'W43. These next questions are about changes in your wealth during the last five years. In these questions, when I refer to you I mean you and any family members living with you during that time. Since January 1994, did you (or your family) put aside money in any private annuities or IRAs?',
    533: 'W44. How much did that amount to?',
    534: 'W45. Was it $10,000 or more?',
    535: 'W46. Was it $50,000 or more?',
    536: 'W47. Was it $5,000 or more?',
    537: 'W48. Since January 1994, did you (or anyone in your family) cash in any part of a pension, private annuity, or IRA?',
    538: 'W49. How much did that amount to?',
    539: 'W50. Was it $10,000 or more?',
    540: 'W51. Was it $50,000 or more?',
    541: 'W52. Was it $100,000 or more?',
    542: 'W53. Was it $5,000 or more?',
    543: 'P1. Next, I need to get some information about any pension or retirement plan you may be eligible for at your place of work. Not including Social Security or Railroad Retirement, are you covered by a pension or retirement plan on your present job?',
    544: 'P7. Will you be covered by such a plan if you continue to work for this employer?',
    545: 'P8. How many more years must you work for this employer to be included in this plan?',
    546: 'P9. There is a law that states that once you have been in a pension plan for enough years, you can be sure of some pension benefits even if you leave that employer. This is called "vesting". Have you worked under the main or basic plan long enough to earn this right to be "vested"?',
    547: 'P10. How many more years must you be included in this plan in order to eventually earn the right to receive some benefits from it at retirement even if you leave your present employer?',
    548: 'P11. Are you making any contributions to your pension such as having money deducted from your pay?',
    549: 'P12. Are you required to contribute?',
    550: 'P13. What amount or percent of pay are you required to contribute?--AMOUNT',
    551: 'P13. What amount or percent of pay are you required to contribute?--TIME UNIT',
    552: 'P13. What amount or percent of pay are you required to contribute?--PERCENT OF PAY',
    553: 'P14. Do you also make voluntary contributions?',
    554: 'P15. What amount or percent of pay do you voluntarily contribute currently?--AMOUNT',
    555: 'P15. What amount or percent of pay do you voluntarily contribute currently?--TIME UNIT',
    556: 'P15. What amount or percent of pay do you voluntarily contribute currently?--PERCENT OF PAY',
    557: "P16. Some pension plans have a definite formula based on years of service or salary, often called defined benefit plan. Some plans base benefits on how much money has accumulated in a person's retirement account. Other plans use both ways of setting benefits. How are the benefits for your pension determined -- by a defined benefit formula based on years of service or salary, by the amount of money in your account, or in both ways?",
    558: 'P17. Does your employer make contributions to your account?',
    559: 'P18. What amount or percent of pay does your employer contribute to your account?--AMOUNT',
    560: 'P18. What amount or percent of pay does your employer contribute to your account?--TIME UNIT',
    561: 'P18. What amount or percent of pay does your employer contribute to your account?-- PERCENT OF PAY',
    562: "P19. At what age could you first receive retirement benefits that include your employer's contributions?",
    563: 'P20. What is the approximate dollar amount in your account now?',
    564: 'P21. How much could you take out of this account today if you were to leave this employer?--AMOUNT',
    565: 'P21. How much could you take out of this account today if you were to leave this employer?--TIME UNIT',
    566: 'P21. How much could you take out of this account today if you were to leave this employer?--PERCENT OF ACCOUNT BALANCE',
    567: 'P23. What is the formula for determining when you could receive full benefits -- is it based on your age, the number of years of service, a combination of age and years of service, or what?',
    568: 'P24. How old must you be?',
    569: 'P25. How many years is that?',
    570: 'P26. How old must you be and how many years is that?--AGE',
    571: 'P26. How old must you be and how many years is that?--YEARS OF SERVICE',
    572: 'P27. Could you retire early and receive part but not full retirement benefits from this plan?',
    573: 'P28. What is the formula for determining the earliest date you could retire and begin drawing at least partial benefits--is it based on your age, the number of years of service, a combination of age and years of service, or what?',
    574: 'P29. How old must you be?',
    575: 'P30. How many years is that?',
    576: 'P31. How old must you be and how many years of service is that?--AGE',
    577: 'P31. How old must you be and how many years of service is that?--YEARS OF SERVICE',
    578: 'P32. At what age do you expect to start receiving benefits from this pension plan?',
    579: 'P33. Some people can estimate what their pension will be in dollars per month or year, but others find it easier to estimate it as a fraction of their final pay. Can you estimate what your pension from this plan will be, either way?',
    580: 'P34. How much will that be?--AMOUNT',
    581: 'P34. How much will that be?--TIME UNIT',
    582: 'P34. How much will that be?--PERCENT OF PAY',
    583: 'P34. How much will that be?--LUMP SUM BENEFIT',
    584: 'P42. (In addition to the pension plan you already mentioned,) do you have any tax- deferred compensation or savings plans on this job, such as a "thrift", profit-sharing, or Keogh plan?',
    585: 'P43. Does your employment make contributions to any such plan for you?',
    586: 'P44. What amount or percent of pay does your employer contribute?--AMOUNT',
    587: 'P44. What amount or percent of pay does your employer contribute?--TIME UNIT',
    588: 'P44. What amount or percent of pay does your employer contribute?--PERCENT OF PAY',
    589: 'P45. These next questions are about pensions through a former employer. Aside from IRA or Keogh Plans, were you included in a pension or retirement plan, or in any tax-deferred savings plan, through a former employer?',
    590: 'P46. I would like to know what type of plan this was. In some retirement plans, Type A, benefits are usually based on a formula involving age, years of service, and salary. In other plans, Type B, money is accumulated in an account for you. Was that a Type A or Type B plan?--FIRST PENSION',
    591: 'P47. For the part of your pension where money is accumulated in an account, how much money was in your account when you left that employer?--FIRST PENSION',
    592: 'P48. When you left that employer, did you withdraw this money, roll it over into an IRA, leave it to accumulate in the old plan, convert it to an annuity, or what?--FIRST PENSION',
    593: 'P49. How much is in your account now?--FIRST PENSION',
    594: 'P50. How old were you when you started receiving the benefits from that annuity?--FIRST PENSION',
    595: 'P51. How much are the annuity benefits per month or year? [IF BENEFITS HAVE NOT YET STARTED, RECORD WHAT BENEFITS WILL BE]--AMOUNT',
    596: 'P51. How much are the annuity benefits per month or year? [IF BENEFITS HAVE NOT YET STARTED, RECORD WHAT BENEFITS WILL BE]--TIME UNIT',
    597: 'P52. (Now about the part of your pension where benefits are based on a formula.) Do you expect to receive benefits from this plan in the future, are you receiving them now, did you get a cash settlement when you left, did you lose your benefits, or what?--FIRST MENTION FOR FIRST PENSION',
    598: 'P52. (Now about the part of your pension where benefits are based on a formula.) Do you expect to receive benefits from this plan in the future, are you receiving them now, did you get a cash settlement when you left, did you lose your benefits, or what?--SECOND MENTION FOR FIRST PENSION',
    599: 'P52. Now about the part of your pension where benefits are based on a formula. Do you expect to receive benefits from this plan in the future, are you receiving them now, did you get a cash settlement when you left, did you lose your benefits, or what?--THIRD MENTION FOR FIRST PENSION',
    600: 'P52. (Now about the part of your pension where benefits are based on a formula.) Do you expect to receive benefits from this plan in the future, are you receiving them now, did you get a cash settlement when you left, did you lose your benefits, or what?--FOURTH MENTION FOR FIRST PENSION',
    601: 'P52. (Now about the part of your pension where benefits are based on a formula.) Do you expect to receive benefits from this plan in the future, are you receiving them now, did you get a cash settlement when you left, did you lose your benefits, or what?--FIFTH MENTION FOR FIRST PENSION',
    602: 'P52. (Now about the part of your pension where benefits are based on a formula.) Do you expect to receive benefits from this plan in the future, are you receiving them now, did you get a cash settlement when you left, did you lose your benefits, or what?--SIXTH MENTION FOR FIRST PENSION',
    603: 'P53. In what month and year did you start to receive these benefits?--MONTH FOR FIRST PENSION',
    604: 'P53. In what month and year did you start to receive these benefits?--YEAR FOR FIRST PENSION',
    605: 'P54. How much are the benefits per month or year?--AMOUNT FOR FIRST PENSION',
    606: 'P54. How much are the benefits per month or year?--TIME UNIT FOR FIRST PENSION',
    607: 'P57. How much did that cash settlement amount to?--FIRST PENSION',
    608: 'P58. What did you do with the money?--FIRST MENTION FOR FIRST PENSION',
    609: 'P58. What did you do with the money?--SECOND MENTION FOR FIRST PENSION',
    610: 'P58. What did you do with the money?--THIRD MENTION FOR FIRST PENSION',
    611: 'P58. What did you do with the money?--FOURTH MENTION FOR FIRST PENSION',
    612: 'P58. What did you do with the money?--FIFTH MENTION FOR FIRST PENSION',
    613: 'P58. What did you do with the money?--SIXTH MENTION FOR FIRST PENSION',
    614: 'P59. How much did that IRA rollover amount to?--FIRST PENSION',
    615: 'P61. At what age do you expect to start receiving the rest of your benefits from this plan?--FIRST PENSION',
    616: 'P62. Can you estimate what you expect these benefits to be? Either in dollars per month or year, or as a percent of your pay when you left that job?--AMOUNT FOR FIRST PENSION',
    617: 'P62. Can you estimate what you expect these benefits to be? Either in dollars per month or year, or as a percent of your pay when you left that job?--TIME UNIT FOR FIRST PENSION',
    618: 'P62. Can you estimate what you expect these benefits to be? Either in dollars per month or year, or as a percent of your pay when you left that job?--PERCENT OF PAY FOR FIRST PENSION',
    619: 'P62. Can you estimate what you expect these benefits to be? Either in dollars per month or year, or as a percent of your pay when you left that job?--LUMP SUM PAYMENT FOR FIRST PENSION',
    620: 'P63. How much was in your account when you left that employer?--FIRST PENSION',
    621: 'P64. When you left that employer, did you transfer your account to a new employer, roll it over into an IRA, leave it to accumulate in your old plan, convert it to an annuity or what?--FIRST PENSION',
    622: 'P65. How much is in your account now?--FIRST PENSION',
    623: 'P66. How old were you when you started receiving the benefits from that annuity? [IF BENEFITS HAVE NOT YET BEGUN: At what age will you begin receiving them?]--FIRST PENSION',
    624: 'P67. How much are the annuity benefits per month or year? [IF BENEFITS HAVE NOT YET STARTED, RECORD WHAT BENEFITS WILL BE]--AMOUNT FOR FIRST PENSION',
    625: 'P67. How much are the annuity benefits per month or year? [IF BENEFITS HAVE NOT YET STARTED, RECORD WHAT BENEFITS WILL BE]--TIME UNIT FOR FIRST PENSION',
    626: 'P68. What is the earliest age at which you could have left that employer and begun to receive pension benefits?--FIRST PENSION',
    627: "P69. Do you have any other pensions from a former employer (that you haven't already told me about)?",
    628: 'P46. I would like to know what type of plan this was. In some retirement plans, Type A, benefits are usually based on a formula involving age, years of service, and salary. In other plans, Type B, money is accumulated in an account for you. Was that a Type A or Type B plan?--SECOND PENSION',
    629: 'P47. For the part of your pension where money is accumulated in an account, how much money was in your account when you left that employer?--SECOND PENSION',
    630: 'P48. When you left that employer, did you withdraw this money, roll it over into an IRA, leave it to accumulate in the old plan, convert it to an annuity, or what?--SECOND PENSION',
    631: 'P49. How much is in your account now?--SECOND PENSION',
    632: 'P50. How old were you when you started receiving the benefits from that annuity?--SECOND PENSION',
    633: 'P51. How much are the annuity benefits per month or year--AMOUNT',
    634: 'P51. How much are the annuity benefits per month or year--TIME UNIT',
    635: 'P52. Now about the part of your pension where benefits are based on a formula. Do you expect to receive benefits from this plan in the future, are you receiving them now, did you get a cash settlement when you left, did you lose your benefits, or what?--FIRST MENTION FOR SECOND PENSION',
    636: 'P52. Now about the part of your pension where benefits are based on a formula. Do you expect to receive benefits from this plan in the future, are you receiving them now, did you get a cash settlement when you left, did you lose your benefits, or what?--SECOND MENTION FOR SECOND PENSION',
    637: 'P52. Now about the part of your pension where benefits are based on a formula. Do you expect to receive benefits from this plan in the future, are you receiving them now, did you get a cash settlement when you left, did you lose your benefits, or what?--THIRD MENTION FOR SECOND PENSION',
    638: 'P52. Now about the part of your pension where benefits are based on a formula. Do you expect to receive benefits from this plan in the future, are you receiving them now, did you get a cash settlement when you left, did you lose your benefits, or what?--FOURTH MENTION FOR SECOND PENSION',
    639: 'P52. Now about the part of your pension where benefits are based on a formula. Do you expect to receive benefits from this plan in the future, are you receiving them now, did you get a cash settlement when you left, did you lose your benefits, or what?--FIFTH MENTION FOR SECOND MENTION',
    640: 'P52. Now about the part of your pension where benefits are based on a formula. Do you expect to receive benefits from this plan in the future, are you receiving them now, did you get a cash settlement when you left, did you lose your benefits, or what?--SIXTH MENTION FOR SECOND PENSION',
    641: 'P53. In what month and year did you start to receive these benefits?--MONTH FOR SECOND PENSION',
    642: 'P53. In what month and year did you start to receive these benefits?--YEAR FOR SECOND PENSION',
    643: 'P54. How much are the benefits per month or year?--AMOUNT FOR SECOND PENSION',
    644: 'P54. How much are the benefits per month or year?--TIME UNIT FOR SECOND PENSION',
    645: 'P57. How much did that cash settlement amount to?--SECOND PENSION',
    646: 'P58. What did you do with the money?--FIRST MENTION FOR SECOND PENSION',
    647: 'P58. What did you do with the money?--SECOND MENTION FOR SECOND PENSION',
    648: 'P58. What did you do with the money?--THIRD MENTION FOR SECOND PENSION',
    649: 'P58. What did you do with the money?--FOURTH MENTION FOR SECOND PENSION',
    650: 'P58. What did you do with the money?--FIFTH MENTION FOR SECOND MENTION',
    651: 'P58. What did you do with the money?--SIXTH MENTION FOR SECOND PENSION',
    652: 'P59. How much did that IRA rollover amount to?--SECOND PENSION',
    653: 'P61. At what age do you expect to start receiving the rest of your benefits from this plan?--SECOND PENSION',
    654: 'P62. Can you estimate what you expect these benefits to be? Either in dollars per month or year, or as a percent of your pay when you left that job?--AMOUNT FOR SECOND PENSION',
    655: 'P62. Can you estimate what you expect these benefits to be? Either in dollars per month or year, or as a percent of your pay when you left that job?--TIME UNIT FOR SECOND PENSION',
    656: 'P62. Can you estimate what you expect these benefits to be? Either in dollars per month or year, or as a percent of your pay when you left that job?--PERCENT OF PAY FOR SECOND PENSION',
    657: 'P62. Can you estimate what you expect these benefits to be? Either in dollars per month or year, or as a percent of your pay when you left that job?--LUMP SUM PAYMENT FOR SECOND PENSION',
    658: 'P63. How much was in your account when you left that employer?--SECOND PENSION',
    659: 'P64. When you left that employer, did you transfer your account to a new employer, roll it over into an IRA, leave it to accumulate in your old plan, convert it to an annuity or what?--SECOND PENSION',
    660: 'P65. How much is in your account now?--SECOND PENSION',
    661: 'P66. How old were you when you started receiving the benefits from that annuity? [IF BENEFITS HAVE NOT YET BEGUN: At what age will you begin receiving them?]--SECOND PENSION',
    662: 'P67. How much are the annuity benefits per month or year?--AMOUNT FOR SECOND PENSION',
    663: 'P67. How much are the annuity benefits per month or year? [IF BENEFITS HAVE NOT YET STARTED, RECORD WHAT BENEFITS WILL BE]--TIME UNIT FOR SECOND PENSION',
    664: 'P68. What is the earliest age at which you could have left that employer and begun to receive pension benefits?--SECOND PENSION',
    665: 'P71. Next I need to get some information about any pension or retirement plan your wife/"wife" may be eligible for at her place of work. Not including Social Security or Railroad Retirement, is she covered by a pension or retirement plan on her present job?',
    666: 'P77. Will she be covered by such a plan if she continues to work for this employer?',
    667: 'P78. How many more years must she work for this employer to be included in this plan?',
    668: 'P79. There is a law that states that once you have been in a pension plan for enough years, you can be sure of some pension benefits even if you leave that employer. This is called "vesting". Has she worked under the main or basic plan long enough to earn this right to be "vested"?',
    669: 'P80. How many more years must she be included in this plan in order to eventually earn the right to receive some benefits from it at retirement even if she leaves her present employer?',
    670: 'P81. Is she making any contributions to her pension such as having money deducted from her pay?',
    671: 'P82. Is she required to contribute?',
    672: 'P83. What amount or percent of pay is she required to contribute?--AMOUNT',
    673: 'P83. What amount or percent of pay is she required to contribute?--TIME UNIT',
    674: 'P83. What amount or percent of pay is she required to contribute?--PERCENT OF PAY',
    675: 'P84. Does she also make voluntary contributions?',
    676: 'P85. What amount or percent of pay does she voluntarily contribute currently?--AMOUNT',
    677: 'P85. What amount or percent of pay does she voluntarily contribute currently?--TIME UNIT',
    678: 'P85. What amount or percent of pay does she voluntarily contribute currently?--PERCENT OF PAY',
    679: "P86. Some pension plans have a definite formula based on years of service or salary, often called defined benefit plan. Some plans base benefits on how much money has accumulated in a person's retirement account. Other plans use both ways of setting benefits. How are the benefits for her pension determined -- by a defined benefit formula based on years of service or salary, by the amount of money in her account, or in both ways?",
    680: 'P87. Does her employer make contributions to her account?',
    681: 'P88. What amount or percent of pay does her employer contribute to her account?--AMOUNT',
    682: 'P88. What amount or percent of pay does her employer contribute to her account?--TIME UNIT',
    683: 'P88. What amount or percent of pay does her employer contribute to her account?--PERCENT OF PAY',
    684: "P89. At what age could she first receive retirement benefits that include her employer's contributions?",
    685: 'P90. What is the approximate dollar amount in her account now?',
    686: 'P91. How much could she take out of this account today if she were to leave this employer?--AMOUNT',
    687: 'P91. How much could she take out of this account today if she were to leave this employer?--TIME UNIT',
    688: 'P91. How much could she take out of this account today if she were to leave this employer?--PERCENT OF ACCOUNT BALANCE',
    689: 'P93. What is the formula for determining when she could receive full benefits -- is it based on her age, the number of years of service, a combination of age and years of service, or what?',
    690: 'P94. How old must she be?',
    691: 'P95. How many years is that?',
    692: 'P96. How old must she be and how many years is that?--AGE',
    693: 'P96. How old must she be and how many years is that?--YEARS',
    694: 'P97. Could she retire early and receive part but not full retirement benefits from this plan?',
    695: 'P98. What is the formula for determining the earliest date she could retire and begin drawing at least partial benefits--is it based on her age, the number of years of service, a combination of age and years of service, or what?',
    696: 'P99. How old must she be?',
    697: 'P100. How many years is that?',
    698: 'P101. How old must she be and how many years of service is that?--AGE',
    699: 'P101. How old must she be and how many years of service is that?--YEARS OF SERVICE',
    700: 'P102. At what age does she expect to start receiving benefits from this pension plan?',
    701: 'P103. Some people can estimate what their pension will be in dollars per month or year, but others find it easier to estimate it as a fraction of their final pay. Can she estimate what her pension from this plan will be, either way?',
    702: 'P104. How much will that be?--AMOUNT',
    703: 'P104. How much will that be?--TIME UNIT',
    704: 'P104. How much will that be?--PERCENT OF PAY',
    705: 'P104. How much will that be?--LUMP SUM BENEFIT',
    706: 'P112. In addition to the pension plan you already mentioned, does she have any tax- deferred compensation or savings plans on this job, such as a "thrift", profit-sharing, or Keogh plan?',
    707: 'P113. Does her employment make contributions to any such plan for her?',
    708: 'P114. What amount or percent of pay does her employer contribute?--AMOUNT',
    709: 'P114. What amount or percent of pay does her employer contribute?--TIME UNIT',
    710: 'P114. What amount or percent of pay does her employer contribute?--PERCENT OF PAY',
    711: 'P115. These next questions are about pensions through a former employer. Aside from IRA or Keogh Plans, was she included in a pension or retirement plan, or in any tax-deferred savings plan, through a former employer?',
    712: 'P116. I would like to know what type of plan this was. In some retirement plans, Type A, benefits are usually based on a formula involving age, years of service, and salary. In other plans, Type B, money is accumulated in an account for you. Was that a Type A or Type B plan?',
    713: 'P117. For the part of her pension where money is accumulated in an account, how much money was in her account when she left that employer?--FIRST PENSION',
    714: 'P118. When she left that employer, did she withdraw this money, roll it over into an IRA, leave it to accumulate in the old plan, convert it to an annuity, or what?--FIRST PENSION',
    715: 'P119. How much is in her account now?--FIRST PENSION',
    716: 'P120. How old was she when she started receiving the benefits from that annuity?--FIRST PENSION',
    717: 'P121. How much are the annuity benefits per month or year--AMOUNT',
    718: 'P121. How much are the annuity benefits per month or year--TIME UNIT',
    719: 'P122. Now about the part of her pension where benefits are based on a formula. Does she expect to receive benefits from this plan in the future, is she receiving them now, did she get a cash settlement when she left, did she lose her benefits, or what?--FIRST MENTION FOR FIRST PENSION',
    720: 'P122. Now about the part of her pension where benefits are based on a formula. Does she expect to receive benefits from this plan in the future, is she receiving them now, did she get a cash settlement when she left, did she lose her benefits, or what?--SECOND MENTION FOR FIRST PENSION',
    721: 'P122. Now about the part of her pension where benefits are based on a formula. Does she expect to receive benefits from this plan in the future, is she receiving them now, did she get a cash settlement when she left, did she lose her benefits, or what?--THIRD MENTION FOR FIRST PENSION',
    722: 'P122. Now about the part of her pension where benefits are based on a formula. Does she expect to receive benefits from this plan in the future, is she receiving them now, did she get a cash settlement when she left, did she lose her benefits, or what?--FOURTH MENTION FOR FIRST PENSION',
    723: 'P122. Now about the part of her pension where benefits are based on a formula. Does she expect to receive benefits from this plan in the future, is she receiving them now, did she get a cash settlement when she left, did she lose her benefits, or what?--FIFTH MENTION FOR FIRST PENSION',
    724: 'P122. Now about the part of her pension where benefits are based on a formula. Does she expect to receive benefits from this plan in the future, is she receiving them now, did she get a cash settlement when she left, did she lose her benefits, or what?--SIXTH MENTION FOR FIRST PENSION',
    725: 'P123. In what month and year did she start to receive these benefits?--MONTH FOR FIRST PENSION',
    726: 'P123. In what month and year did you start to receive these benefits?--YEAR FOR FIRST PENSION',
    727: 'P124. How much are the benefits per month or year?--AMOUNT FOR FIRST PENSION',
    728: 'P124. How much are the benefits per month or year?--TIME UNIT FOR FIRST PENSION',
    729: 'P127. How much did that cash settlement amount to?--FIRST PENSION',
    730: 'P128. What did she do with the money?--FIRST MENTION FOR FIRST PENSION',
    731: 'P128. What did she do with the money?--SECOND MENTION FOR FIRST PENSION',
    732: 'P128. What did you do with the money?--THIRD MENTION FOR FIRST PENSION',
    733: 'P128. What did she do with the money?--FOURTH MENTION FOR FIRST PENSION',
    734: 'P128. What did she do with the money?--FIFTH MENTION FOR FIRST PENSION',
    735: 'P128. What did you do with the money?--SIXTH MENTION FOR FIRST PENSION',
    736: 'P129. How much did that IRA rollover amount to?--FIRST PENSION',
    737: 'P131. At what age does she expect to start receiving the rest of her benefits from this plan?--FIRST PENSION',
    738: 'P132. Can she estimate what she expects these benefits to be? Either in dollars per month or year, or as a percent of her pay when she left that job?--FIRST PENSION--AMOUNT',
    739: 'P132. Can she estimate what she expects these benefits to be? Either in dollars per month or year, or as a percent of her pay when she left that job?--FIRST PENSION--TIME UNIT',
    740: 'P132. Can she estimate what she expects these benefits to be? Either in dollars per month or year, or as a percent of her pay when she left that job?--FIRST PENSION--PERCENT OF PAY',
    741: 'P132. Can she estimate what she expects these benefits to be? Either in dollars per month or year, or as a percent of her pay when she left that job?--FIRST PENSION--LUMP SUM PAYMENT',
    742: 'P133. How much was in her account when she left that employer?--FIRST PENSION',
    743: 'P134. When she left that employer, did she transfer her account to a new employer, roll it over into an IRA, leave it to accumulate in her old plan, convert it to an annuity or what?--FIRST PENSION',
    744: 'P135. How much is in her account now?--FIRST PENSION',
    745: 'P136. How old was she when she started receiving the benefits from that annuity?--FIRST PENSION',
    746: 'P137. How much are the annuity benefits per month or year?--FIRST PENSION--AMOUNT',
    747: 'P137. How much are the annuity benefits per month or year?--FIRST PENSION--TIME UNIT',
    748: 'P138. What is the earliest age at which she could have left that employer and begun to receive pension benefits?--FIRST PENSION',
    749: "P139. Does she have any other pensions from a former employer that you haven't already told me about?",
    750: 'P116. I would like to know what type of plan this was. In some retirement plans, Type A, benefits are usually based on a formula involving age, years of service, and salary. In other plans, Type B, money is accumulated in an account for you. Was that a Type A or Type B plan?--SECOND PENSION',
    751: 'P117. For the part of her pension where money is accumulated in an account, how much money was in her account when she left that employer?--SECOND PENSION',
    752: 'P118. When she left that employer, did she withdraw this money, roll it over into an IRA, leave it to accumulate in the old plan, convert it to an annuity, or what?--SECOND PENSION',
    753: 'P119. How much is in her account now?--SECOND PENSION',
    754: 'P120. How old was she when she started receiving the benefits from that annuity?--SECOND PENSION',
    755: 'P122. Now about the part of her pension where benefits are based on a formula. Does she expect to receive benefits from this plan in the future, is she receiving them now, did you get a cash settlement when you left, did you lose her benefits, or what?--FIRST MENTION FOR SECOND PENSION',
    756: 'P122. Now about the part of her pension where benefits are based on a formula. Does she expect to receive benefits from this plan in the future, is she receiving them now, did you get a cash settlement when you left, did you lose her benefits, or what?--SECOND MENTION FOR SECOND PENSION',
    757: 'P122. Now about the part of her pension where benefits are based on a formula. Does she expect to receive benefits from this plan in the future, is she receiving them now, did you get a cash settlement when you left, did you lose her benefits, or what?--THIRD MENTION FOR SECOND PENSION',
    758: 'P122. Now about the part of her pension where benefits are based on a formula. Does she expect to receive benefits from this plan in the future, is she receiving them now, did you get a cash settlement when you left, did you lose her benefits, or what?--FOURTH MENTION FOR SECOND PENSION',
    759: 'P122. Now about the part of her pension where benefits are based on a formula. Does she expect to receive benefits from this plan in the future, is she receiving them now, did you get a cash settlement when you left, did you lose her benefits, or what?--FIFTH MENTION FOR SECOND PENSION',
    760: 'P122. Now about the part of her pension where benefits are based on a formula. Does she expect to receive benefits from this plan in the future, is she receiving them now, did you get a cash settlement when you left, did you lose her benefits, or what?--SIXTH MENTION FOR SECOND PENSION',
    761: 'P123. In what month and year did she start to receive these benefits?--MONTH FOR SECOND PENSION',
    762: 'P123. In what month and year did she start to receive these benefits?--YEAR FOR SECOND PENSION',
    763: 'P124. How much are the benefits per month or year?--AMOUNT FOR SECOND PENSION',
    764: 'P124. How much are the benefits per month or year?--TIME UNIT FOR SECOND PENSION',
    765: 'P127. How much did that cash settlement amount to?--SECOND PENSION',
    766: 'P128. What did she do with the money?--FIRST MENTION FOR SECOND PENSION',
    767: 'P128. What did she do with the money?--SECOND MENTION FOR SECOND PENSION',
    768: 'P128. What did she do with the money?--THIRD MENTION FOR SECOND PENSION',
    769: 'P128. What did she do with the money?--FOURTH MENTION FOR SECOND PENSION',
    770: 'P128. What did she do with the money?--FIFTH MENTION FOR SECOND PENSION',
    771: 'P128. What did she do with the money?--SIXTH MENTION FOR SECOND PENSION',
    772: 'P129. How much did that IRA rollover amount to?--SECOND PENSION',
    773: 'P131. At what age does she expect to start receiving the rest of her benefits from this plan?--SECOND PENSION',
    774: 'P132. Can she estimate what she expects these benefits to be? Either in dollars per month or year, or as a percent of her pay when she left that job?--SECOND PENSION--AMOUNT',
    775: 'P132. Can she estimate what she expects these benefits to be? Either in dollars per month or year, or as a percent of her pay when she left that job?--SECOND PENSION--TIME UNIT',
    776: 'P132. Can she estimate what she expects these benefits to be? Either in dollars per month or year, or as a percent of her pay when she left that job?--SECOND PENSION--PERCENT OF PAY',
    777: 'P132. Can she estimate what she expects these benefits to be? Either in dollars per month or year, or as a percent of her pay when she left that job?--SECOND PENSION--LUMP SUM PAYMENT',
    778: 'P133. How much was in her account when she left that employer?--SECOND PENSION',
    779: 'P134. When she left that employer, did she transfer her account to a new employer, roll it over into an IRA, leave it to accumulate in her old plan, convert it to an annuity or what?--SECOND PENSION',
    780: 'P135. How much is in her account now?--SECOND PENSION',
    781: 'P136. How old was she when she started receiving the benefits from that annuity?--SECOND PENSION',
    782: 'P137. How much are the annuity benefits per month or year?--SECOND PENSION--AMOUNT',
    783: 'P137. How much are the annuity benefits per month or year?--SECOND PENSION--TIME UNIT',
    784: 'P138. What is the earliest age at which she could have left that employer and begun to receive pension benefits?--SECOND PENSION',
    785: "1999 Head's Asset Part of Business Income from Unincorporated Businesses in 1998 The income reported here is the asset part of Head's business income in 1998. The Head's asset business income is equal to the Head's total business income if the Head did not put in any work hours at all in any unincorporated businesses. Also see the note at ER16490. All missing data were assigned.",
    786: 'Wife\'s/"Wife\'s" Asset Part of Business Income from Unincorporated Businesses in 1998 The income reported here is asset part of the business income for the Wife/"Wife" in 1998. The Wife/"Wife\'s" asset business income is equal to her total business income if she did not put in any work hours at all for unincorporated businesses. Also see the note at ER16490. All missing data were assigned.',
    787: '2001 FAMILY INTERVIEW (ID) NUMBER',
    788: 'G25a. Did you (HEAD) receive any other income in 2000 from rent?',
    789: 'G25b. Did you (HEAD) receive any other income in 2000 from dividends?',
    790: 'G25c. Did you (HEAD) receive any other income in 2000 from interest?',
    791: 'G25d. Did you (HEAD) receive any other income in 2000 from trust funds and royalties?',
    792: "G37. Did you (HEAD) receive any income in 2000 from the Veteran's Administration for a servicemen's, (widow's) or survivor's pension, service disability, or the GI bill?--FIRST MENTION",
    793: "G37. Did you (HEAD) receive any income in 2000 from the Veteran's Administration for a servicemen's, (widow's) or survivor's pension, service disability, or the GI bill?--SECOND MENTION",
    794: "G37. Did you (HEAD) receive any income in 2000 from the Veteran's Administration for a servicemen's, (widow's) or survivor's pension, service disability, or the GI bill?--THIRD MENTION",
    795: 'G40. Did you (HEAD) receive any income in 2000 from other retirement pay, pensions, or annuities? [CHECK ALL THAT APPLY.] G40a. Whether Head Received Income from Retirement Pay or Pensions in 2000',
    796: 'G40b. Whether Head Received Income from Annuities or IRAs in 2000',
    797: 'G40c. Whether Head Received Any Income in 2000 from Other Sources for Retirement',
    798: 'G59. Did she receive any (other) income in 2000 from dividends, interest, trust funds or other assets?--DIVIDENDS',
    799: 'G59. Did she receive any (other) income in 2000 from dividends, interest, trust funds or other assets?--INTEREST',
    800: 'G59. Did she receive any (other) income in 2000 from dividends, interest, trust funds or other assets?--TRUST FUNDS',
    801: 'G59. Did she receive any (other) income in 2000 from dividends, interest, trust funds or other assets?--OTHER ASSETS',
    802: 'G61. Did she receive any (other) income in 2000 from pensions or annuities?',
    803: 'G61a. How much did she receive from pensions or annuities in 2000?--AMOUNT',
    804: 'G61a. How much did she receive from pensions or annuities in 2000?--TIME UNIT',
    805: 'W43. These next questions are about changes in your wealth during the last five years. In these questions, when I refer to you I mean you and any family members living with you during that time. Since January 1999, did you (or your family) put aside money in any private annuities or IRAs?',
    806: 'W48. Since January 1999, did you (or anyone in your family) cash in any part of a pension, private annuity, or IRA?',
    807: 'P52. Now about the part of your pension where benefits are based on a formula. Do you expect to receive benefits from this plan in the future, are you receiving them now, did you get a cash settlement when you left, did you lose your benefits, or what?--FIFTH MENTION FOR SECOND PENSION',
    808: "2001 Head's Asset Part of Business Income from Unincorporated Businesses in 2000 The income reported here is the asset part of Head's business income in 2000. The Head's asset business income is equal to the Head's total business income if the Head did not put in any work hours at all in any unincorporated businesses. Also see the note at ER20422. All missing data were assigned.",
    809: '2001 Wife\'s/"Wife\'s" Asset Part of Business Income from Unincorporated Businesses in 2000 The income reported here is asset part of the business income for the Wife/"Wife" in 2000. The Wife/"Wife\'s" asset business income is equal to her total business income if she did not put in any work hours at all for unincorporated businesses. Also see the note at ER20422. All missing data were assigned.',
    810: '2003 FAMILY INTERVIEW (ID) NUMBER',
    811: 'G25a. Did you (HEAD) receive any (other) income in 2002 from rent?',
    812: 'G25b. (Did you [HEAD] receive any other income in 2002) from dividends?',
    813: 'G25c. (Did you [HEAD] receive any other income in 2002) from interest?',
    814: 'G25c. How much was it?--AMOUNT',
    815: 'G25d. (Did you [HEAD] receive any other income in 2002) from trust funds and royalties?',
    816: 'G25d. How much was it?--AMOUNT',
    817: "G37. Did you (HEAD) receive any income in 2002 from the Veteran's Administration for a servicemen's, (widow's) or survivor's pension, service disability, or the GI bill?",
    818: 'G40. Did you (HEAD) receive any income in 2002 from other retirement pay, pensions, or annuities? [CHECK ALL THAT APPLY] G40a. Whether Head Received Income from Retirement Pay or Pensions in 2002',
    819: 'G41a. How much was from retirement pay, pensions?--AMOUNT',
    820: 'G41a. How much was from retirement pay, pensions?--TIME UNIT',
    821: 'G40b. Whether Head Received Income from Annuities or IRAs in 2002',
    822: 'G40c. Whether Head Received Any Income in 2002 from Other Sources for Retirement',
    823: 'G59. Did she receive any (other) income in 2002 from rent, dividends or interest (besides the amounts you reported earlier), trust funds or royalties? [CHECK all that apply.]-- RENT',
    824: 'G59a. How much was the rent?--AMOUNT',
    825: 'G59a. How much was the rent?--TIME UNIT',
    826: 'G59. Did she receive any (other) income in 2002 from dividends, interest, trust funds or other assets?--DIVIDENDS',
    827: 'G59b. How much were the dividends?--AMOUNT',
    828: 'G59b. How much were the dividends?--TIME UNIT',
    829: 'G59. Did she receive any (other) income in 2002 from dividends, interest, trust funds or other assets?--INTEREST',
    830: 'G59c. How much was the interest?--AMOUNT',
    831: 'G59c. How much was the interest?--TIME UNIT',
    832: 'G59. Did she receive any (other) income in 2002 from dividends, interest, trust funds or other assets?--TRUST FUNDS',
    833: 'G59d. How much did she receive from trust funds or royalties?--AMOUNT',
    834: 'G59d. How much did she receive from trust funds or royalties?--TIME UNIT',
    835: 'G61. Did she receive any (other) income in 2002 from pensions or annuities?',
    836: 'G61a. How much was from pensions or annuities?--AMOUNT',
    837: 'G61a. How much was from pensions or annuities in 2002?--TIME UNIT',
    838: 'W20e. How much was it altogether (for both of you)?--AMOUNT',
    839: 'W20e. How much was it altogether (for both of you)? --TIME UNIT',
    840: 'W31e. How much was it altogether (for both of you)?--AMOUNT',
    841: 'W31e. How much was it altogether (for both of you)?--TIME UNIT',
    842: 'W43. These next questions are about changes in your wealth during the last two years. In these questions, when I refer to you I mean you and any family members living with you during that time. Since January 2001, did you (or your family living there) put aside money in any private annuities or IRAs?',
    843: 'W48. Since January 2001, did you (or anyone in your family living there) cash in any part of a pension, private annuity, or IRA?',
    844: 'P1. Next, I need to get some information about any pension or retirement plan you (HEAD) may be eligible for at your place of work. Not including Social Security or Railroad Retirement, are you covered by a pension or retirement plan on your present job?',
    845: 'P50. How old were you when you started receiving the benefits from that annuity? [IF BENEFITS HAVE NOT YET BEGUN: At what age will you begin receiving them]--FIRST PENSION',
    846: 'P52. (Now about the part of your pension where benefits are based on a formula.) Do you expect to receive benefits from this plan in the future, are you receiving them now, did you get a cash settlement when you left, did you lose your benefits, or what? [ENTER ALL THAT APPLY]--FIRST MENTION FOR FIRST PENSION',
    847: 'P58. What did you do with the money? [ENTER ALL THAT APPLY]--FIRST MENTION FOR FIRST PENSION',
    848: 'P61. At what age do you expect to start receiving (the rest of) your benefits from this plan?--FIRST PENSION',
    849: 'P63. How much money was in your account when you left that employer?--FIRST PENSION',
    850: 'P51. How much are the annuity benefits per month or year--AMOUNT FOR SECOND PENSION',
    851: 'P51. How much are the annuity benefits per month or year--TIME UNIT FOR SECOND PENSION',
    852: 'P52. Now about the part of your pension where benefits are based on a formula. Do you expect to receive benefits from this plan in the future, are you receiving them now, did you get a cash settlement when you left, did you lose your benefits, or what? [ENTER ALL THAT APPLY]--FIRST MENTION FOR SECOND PENSION',
    853: 'P58. What did you do with the money? [ENTER ALL THAT APPLY]--FIRST MENTION FOR SECOND PENSION',
    854: 'P61. At what age do you expect to start receiving (the rest of) your benefits from this plan?--SECOND PENSION',
    855: 'P63. How much money was in your account when you left that employer?--SECOND PENSION',
    856: 'P67. How much are the annuity benefits per month or year? [IF BENEFITS HAVE NOT YET STARTED, RECORD WHAT BENEFITS WILL BE]--AMOUNT FOR SECOND PENSION',
    857: 'P71. Next I need to get some information about any pension or retirement plan your (wife/"WIFE") may be eligible for at her place of work. Not including Social Security or Railroad Retirement, is she covered by a pension or retirement plan on her present job?',
    858: 'P120. How old was she when she started receiving the benefits from that annuity? [IF BENEFITS HAVE NOT YET BEGUN: At what age will you begin receiving them?]--FIRST PENSION',
    859: 'P121. How much are the annuity benefits per month or year? [IF BENEFITS HAVE NOT YET STARTED, RECORD WHAT BENEFITS WILL BE]--AMOUNT',
    860: 'P121. How much are the annuity benefits per month or year? [IF BENEFITS HAVE NOT YET STARTED, RECORD WHAT BENEFITS WILL BE]--TIME UNIT',
    861: 'P122. Now about the part of her pension where benefits are based on a formula. Does she expect to receive benefits from this plan in the future, is she receiving them now, did she get a cash settlement when she left, did she lose her benefits, or what? [ENTER ALL THAT APPLY]--FIRST MENTION FOR FIRST PENSION',
    862: 'P128. What did she do with the money? [ENTER ALL THAT APPLY]--FIRST MENTION FOR FIRST PENSION',
    863: 'P136. How old was she when she started receiving the benefits from that annuity? [IF BENEFITS HAVE NOT YET BEGUN: At what age will she begin receiving them?]--FIRST PENSION',
    864: 'P137. How much are the annuity benefits per month or year? [IF BENEFITS HAVE NOT YET STARTED, RECORD WHAT BENEFITS WILL BE]--FIRST PENSION--AMOUNT',
    865: 'P120. How old was she when she started receiving the benefits from that annuity? [IF BENEFITS HAVE NOT YET BEGUN: At what age will she begin receiving them?]--SECOND PENSION',
    866: 'P121. How much are the annuity benefits per month or year [IF BENEFITS HAVE NOT YET STARTED, RECORD WHAT BENEFITS WILL BE]--AMOUNT',
    867: 'P122. Now about the part of her pension where benefits are based on a formula. Does she expect to receive benefits from this plan in the future, is she receiving them now, did you get a cash settlement when you left, did you lose her benefits, or what? [ENTER ALL THAT APPLY]--FIRST MENTION FOR SECOND PENSION',
    868: 'P128. What did she do with the money? [ENTER ALL THAT APPLY]--FIRST MENTION FOR SECOND PENSION',
    869: 'P131. At what age does she expect to start receiving (the rest of) her benefits from this plan?--SECOND PENSION',
    870: 'P136. How old was she when she started receiving the benefits from that annuity? [IF BENEFITS HAVE NOT YET BEGUN: At what age will she begin receiving them?)--SECOND PENSION',
    871: "Head's Asset Part of 2002 Business Income from Unincorporated Businesses The income reported here is the asset part of Head's business income in 2002. The Head's asset business income is equal to the Head's total business income if the Head did not put in any work hours at all in any unincorporated businesses. Also see the note at ER24109. All missing data were assigned.",
    872: 'Wife\'s/"Wife\'s" Asset Part of 2002 Business Income from Unincorporated Businesses The income reported here is asset part of the business income for the Wife/"Wife" in 2002. The Wife/"Wife\'s" asset business income is equal to her total business income if she did not put in any work hours at all for unincorporated businesses. Also see the note at ER24109. All missing data were assigned.',
    873: '2005 FAMILY INTERVIEW (ID) NUMBER',
    874: 'G25a. Did you (HEAD) receive any (other) income in 2004 from rent?',
    875: 'G25b. Did you (HEAD) receive any other income in 2004 from dividends?',
    876: 'G25c. Did you (HEAD) receive any other income in 2004 from interest?',
    877: 'G25d. Did you (HEAD) receive any other income in 2004 from trust funds and royalties?',
    878: "G37. Did you (HEAD) receive any income in 2004 from the Veteran's Administration for a servicemen's, (widow's) or survivor's pension, service disability, or the GI bill?",
    879: 'G40a. Whether Head Received Income from Retirement Pay or Pensions in 2004',
    880: 'G40b. Whether Head Received Income from Annuities [and IRAs] in 2004',
    881: 'G41b. How much was from annuities [and IRAs]?--AMOUNT',
    882: 'G41b. How much was from annuities [and IRAs]?--TIME UNIT',
    883: 'G40c. Whether Head Received Any Income in 2004 from Other Sources for Retirement',
    884: 'G59. Did she receive any (other) income in 2004 from rent, dividends or interest (besides the amounts you reported earlier), trust funds or royalties? [ENTER all that apply.] G59a. Whether Wife/"Wife" Received Any Income from Rent in 2004',
    885: 'G59b. Whether Wife/"Wife" Received Any Income from Dividends in 2004',
    886: 'G59c. Whether Wife/"Wife" Received Any Income from Interest in 2004',
    887: 'G59d. Whether Wife/"Wife" Received Any Income from Trust Funds or Royalties in 2004',
    888: 'G61. Did she receive any (other) income in 2004 from pensions or annuities?',
    889: 'G61a. How much was from pensions or annuities?--TIME UNIT',
    890: 'W43. These next questions are about changes in your wealth during the last two years. In these questions, when I refer to you I mean you and any family members living with you during that time. Since January 2003, did you (or your family living there) put aside money in any private annuities or IRAs?',
    891: 'W48. Since January 2003, did you (or anyone in your family living there) cash in any part of a pension, private annuity, or IRA?',
    892: "R25. At any time during 2003, did you (or anyone else living with you) receive any pension income from a former employer or survivor's benefits from another family member's pension (not including a veteran's pension)?",
    893: 'R26. How much did you (and these members of the family) receive altogether from all pensions during 2003?--AMOUNT',
    894: 'R26. How much did you (and these members of the family) receive altogether from all pensions during 2003?--TIME UNIT',
    895: "R29. At any time during 2003, did you or (anyone else living with you) receive any pension income from the Veteran's Administration -- such as pension or disability payments?",
    896: 'R31. How much did you (and these members of the family) receive altogether from the Veterans Administration during 2003?--AMOUNT',
    897: 'R31. How much did you (and these members of the family) receive altogether from the Veterans Administration during 2003?--TIME UNIT',
    898: "Head's Asset Part of Business Income from Unincorporated Businesses in 2004 The income reported here is the asset part of Head's business income in 2004. The Head's asset business income is equal to the Head's total business income if the Head did not put in any work hours at all in any unincorporated businesses. Also see the note at ER27910. All missing data were assigned.",
    899: 'Head\'s Income from Rent in 2004 The amount here is annualized from questions G25a-G27a. Note that reported amounts in G25a or G59a may be split between this variable and ER27945 if G26a2 was answered "yes". The values for this variable represent overall income profits or losses. All missing data were assigned.',
    900: 'Head\'s Income from Dividends in 2004 The amount here is annualized from questions G25b-G27b. Note that reported amounts in G25b or G59b may be split between this variable and ER27947 if G26b2 was answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W20d-f. All missing data were assigned.',
    901: 'Head\'s Income from Interest in 2004 The amount here is annualized from questions G25c-G27c. Note that reported amounts in G25b or G59b may be split between this variable and ER27949 if G26c2 was answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W31d-f. All missing data were assigned.',
    902: "Head's Income from Trust Funds and Royalties in 2004 All missing data were assigned.",
    903: 'Wife\'s/"Wife\'s" Asset Part of Business Income from Unincorporated Businesses in 2004 The income reported here is asset part of the business income for the Wife/"Wife" in 2004. The Wife/"Wife\'s" asset business income is equal to her total business income if she did not put in any work hours at all for unincorporated businesses. Also see the note at ER27910. All missing data were assigned.',
    904: 'Wife\'s Income from Rent in 2004 The amount here is annualized from questions in the G59a series. Note that the reported amount at G59a or in G25a may be split between this variable and ER27932 if G26a2 was answered "yes". The values for this variable represent overall income profits or losses. All missing data were assigned.',
    905: 'Wife\'s/"Wife\'s" Income from Dividends in 2004 The amount here is annualized from questions in the G59b series. Note that the reported amount at G59b or in G25b may be split between this variable and ER27934 if G26b2 was answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W20d-f. All missing data were assigned.',
    906: 'Wife\'s/"Wife\'s" Income from Interest in 2004 The amount here is annualized from questions in the G59c series. Note that the reported amount at G59c or in G25c may be split between this variable and ER27938 if G26c2 was answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W31d-f. All missing data were assigned.',
    907: 'Wife\'s/"Wife\'s" Income from Trust Funds and Royalties in 2004 All missing data were assigned.',
    908: "Head's Income from Veterans Administration Pension Payments in 2004 The values for this variable represent the Veterans Administration pension income in whole dollars. All missing data were assigned.",
    909: "Head's Income from Other Retirement Pay and Pensions in 2004 All missing data were assigned.",
    910: "Head's Income from Annuities and IRAs in 2004 All missing data were assigned.",
    911: "Head's Other Retirement Income in 2004 All missing data were assigned.",
    912: 'Wife\'s/"Wife\'s" Income from Pensions and Annuities in 2004 All missing data were assigned.',
    913: 'Total Asset Income of All Other FU Members in FU during 2004--NOT PRORATED The values for this variable represent the asset income of all other FU members in the FU in 2004. Some or all of this amount may have been imputed. The amount represented by this variable is included in the total taxable income of others (ER28009). All missing data were assigned.',
    914: 'Total Veterans Administration Pension(s) of All Other FU Members in FU in 2004--NOT PRORATED The values for this variable represent the Veterans Administration Pension income of all other FU members in the FU in 2004 in whole dollars. Some or all of this amount may have been imputed. See the following accuracy variable for further information. All missing data were assigned.',
    915: 'Total Other Retirement, Pensions, and Annuities of All Other FU Members in FU during 2004- -NOT PRORATED The values for this variable represent the other retirement, pension, and annuities income of all other FU members in the FU in 2004 in whole dollars. Some or all of this amount may have been imputed. See the following accuracy variable for further information. All missing data were assigned.',
    916: '2007 FAMILY INTERVIEW (ID) NUMBER',
    917: 'G25a. Did you (HEAD) receive any (other) income in 2006 from rent?',
    918: 'G25b. Did you (HEAD) receive any other income in 2006 from dividends?',
    919: 'G25c. Did you (HEAD) receive any other income in 2006 from interest?',
    920: 'G25d. Did you (HEAD) receive any other income in 2006 from trust funds and royalties?',
    921: "G37. Did you (HEAD) receive any income in 2006 from the Veteran's Administration for a servicemen's, (widow's) or survivor's pension, service disability, or the GI bill?",
    922: 'G40a. Whether Head Received Income from Retirement Pay or Pensions in 2006',
    923: 'G40b. Whether Head Received Income from Annuities [and IRAs] in 2006',
    924: 'G40c. Whether Head Received Any Income in 2006 from Other Sources for Retirement',
    925: 'G59. Did she receive any (other) income in 2006 from rent, dividends or interest (besides the amounts you reported earlier), trust funds or royalties? [ENTER all that apply.] G59a. Whether Wife/"Wife" Received Any Income from Rent in 2006',
    926: 'G59b. Whether Wife/"Wife" Received Any Income from Dividends in 2006',
    927: 'G59c. Whether Wife/"Wife" Received Any Income from Interest in 2006',
    928: 'G59d. Whether Wife/"Wife" Received Any Income from Trust Funds or Royalties in 2006',
    929: 'G61. Did she receive any (other) income in 2006 from pensions or annuities?',
    930: 'W43. These next questions are about changes in your wealth during the last two years. In these questions, when I refer to you I mean you and any family members living with you during that time. Since January 2005, did you (or your family living there) put aside money in any private annuities or IRAs?',
    931: 'W48. Since January 2005, did you (or anyone in your family living there) cash in any part of a pension, private annuity, or IRA?',
    932: 'P121. How much are the annuity benefits per month or year? [IF BENEFITS HAVE NOT YET STARTED, RECORD WHAT BENEFITS WILL BE]--AMOUNT FOR FIRST PENSION',
    933: 'P121. How much are the annuity benefits per month or year? [IF BENEFITS HAVE NOT YET STARTED, RECORD WHAT BENEFITS WILL BE]--TIME UNIT FOR FIRST PENSION',
    934: 'P137. How much are the annuity benefits per month or year?--AMOUNT FOR SECOND PENSION',
    935: 'P137. How much are the annuity benefits per month or year?--TIME UNIT FOR SECOND PENSION',
    936: "R25. At any time during 2005, did you (or anyone else living with you) receive any pension income from a former employer or survivor's benefits from another family member's pension (not including a veteran's pension)?",
    937: 'R26. How much did you (and these members of the family) receive altogether from all pensions during 2005?--AMOUNT',
    938: 'R26. How much did you (and these members of the family) receive altogether from all pensions during 2005?--TIME UNIT',
    939: "R29. At any time during 2005, did you or (anyone else living with you) receive any pension income from the Veteran's Administration -- such as pension or disability payments?",
    940: 'R31. How much did you (and these members of the family) receive altogether from the Veterans Administration during 2005?--AMOUNT',
    941: 'R31. How much did you (and these members of the family) receive altogether from the Veterans Administration during 2005?--TIME UNIT',
    942: "Head's Asset Part of Business Income from Unincorporated Businesses in 2006 The income reported here is the asset part of Head's business income in 2006. The Head's asset business income is equal to the Head's total business income if the Head did not put in any work hours at all in any unincorporated businesses. Also see the note at ER40900. All missing data were assigned.",
    943: 'Head\'s Income from Rent in 2006 The amount here is annualized from questions G25a-G27a. Note that reported amounts in G25a or G59a may be split between this variable and ER40935 if G26a2 was answered "yes". The values for this variable represent overall income profits or losses. All missing data were assigned.',
    944: 'Head\'s Income from Dividends in 2006 The amount here is annualized from questions G25b-G27b. Note that reported amounts in G25b or G59b may be split between this variable and ER40937 if G26b2 was answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W20d-f. All missing data were assigned.',
    945: 'Head\'s Income from Interest in 2006 The amount here is annualized from questions G25c-G27c. Note that reported amounts in G25b or G59b may be split between this variable and ER40939 if G26c2 was answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W31d-f. All missing data were assigned.',
    946: "Head's Income from Trust Funds and Royalties in 2006 All missing data were assigned.",
    947: 'Wife\'s/"Wife\'s" Asset Part of Business Income from Unincorporated Businesses in 2006 The income reported here is asset part of the business income for the Wife/"Wife" in 2006. The Wife/"Wife\'s" asset business income is equal to her total business income if she did not put in any work hours at all for unincorporated businesses. Also see the note at ER40900. All missing data were assigned.',
    948: 'Wife\'s Income from Rent in 2006 The amount here is annualized from questions in the G59a series. Note that the reported amount at G59a or in G25a may be split between this variable and ER40922 if G26a2 was answered "yes". The values for this variable represent overall income profits or losses. All missing data were assigned.',
    949: 'Wife\'s/"Wife\'s" Income from Dividends in 2006 The amount here is annualized from questions in the G59b series. Note that the reported amount at G59b or in G25b may be split between this variable and ER40924 if G26b2 was answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W20d-f. All missing data were assigned.',
    950: 'Wife\'s/"Wife\'s" Income from Interest in 2006 The amount here is annualized from questions in the G59c series. Note that the reported amount at G59c or in G25c may be split between this variable and ER40928 if G26c2 was answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W31d-f. All missing data were assigned.',
    951: 'Wife\'s/"Wife\'s" Income from Trust Funds and Royalties in 2006 All missing data were assigned.',
    952: "Head's Income from Veterans Administration Pension Payments in 2006 The values for this variable represent the Veterans Administration pension income in whole dollars. All missing data were assigned.",
    953: "Head's Income from Other Retirement Pay and Pensions in 2006 All missing data were assigned.",
    954: "Head's Income from Annuities and IRAs in 2006 All missing data were assigned.",
    955: "Head's Other Retirement Income in 2006 All missing data were assigned.",
    956: 'Wife\'s/"Wife\'s" Income from Pensions and Annuities in 2006 All missing data were assigned.',
    957: 'Total Asset Income of All Other FU Members in FU during 2006--NOT PRORATED The values for this variable represent the asset income of all other FU members in the FU in 2006. Some or all of this amount may have been imputed. The amount represented by this variable is included in the total taxable income of others (ER40999). All missing data were assigned.',
    958: 'Total Veterans Administration Pension(s) of All Other FU Members in FU in 2006--NOT PRORATED The values for this variable represent the Veterans Administration Pension income of all other FU members in the FU in 2006 in whole dollars. Some or all of this amount may have been imputed. See the following accuracy variable for further information. All missing data were assigned.',
    959: 'Total Other Retirement, Pensions, and Annuities of All Other FU Members in FU during 2006- -NOT PRORATED The values for this variable represent the other retirement, pension, and annuities income of all other FU members in the FU in 2006 in whole dollars. Some or all of this amount may have been imputed. See the following accuracy variable for further information. All missing data were assigned.',
    960: '2009 FAMILY INTERVIEW (ID) NUMBER',
    961: 'G25a. Did you (HEAD) receive any (other) income in 2008 from rent?',
    962: 'G25b. Did (you/HEAD) receive any other income in 2008 from dividends?',
    963: 'G25c. Did (you/HEAD) receive any other income in 2008 from interest?',
    964: 'G25d. Did (you /HEAD) receive any other income in 2008 from trust funds and royalties?',
    965: "G37. Did (you/HEAD) receive any income in 2008 from the Veteran's Administration for a servicemen's, (widow's) or survivor's pension, service disability, or the GI bill?",
    966: 'G40a. Whether Head Received Income from Retirement Pay or Pensions in 2008',
    967: 'G40b. Whether Head Received Income from Annuities (and IRAs) in 2008',
    968: 'G41b. How much was from annuities (and IRAs)?--AMOUNT',
    969: 'G41b. How much was from annuities (and IRAs)?--TIME UNIT',
    970: 'G40c. Whether Head Received Any Income in 2008 from Other Sources for Retirement',
    971: 'G59. Did (you/she) receive any (other) income in 2008 from rent, dividends or interest (besides the amounts you reported earlier), trust funds or royalties? [ENTER all that apply.] G59a. Whether Wife/"Wife" Received Any Income from Rent in 2008',
    972: 'G59b. Whether Wife/"Wife" Received Any Income from Dividends in 2008',
    973: 'G59c. Whether Wife/"Wife" Received Any Income from Interest in 2008',
    974: 'G59d. Whether Wife/"Wife" Received Any Income from Trust Funds or Royalties in 2008',
    975: 'G59d. How much did (you/she) receive from trust funds or royalties?--AMOUNT',
    976: 'G59d. How much did (you/she) receive from trust funds or royalties?--TIME UNIT',
    977: 'G61. Did (you/she) receive any (other) income in 2008 from pensions or annuities?',
    978: 'W43. These next questions are about changes in your wealth during the last two years. In these questions, when I refer to you I mean you and any family members living with you during that time. Since January 2007, did you (or your family living there) put aside money in any private annuities or IRAs?',
    979: 'W48. (Since January 2007, did you [or anyone in your family living there]) cash in any part of a pension, private annuity, or IRA?',
    980: 'R25. (At any time during 2007, did you [or anyone else living with you] receive any income) from other retirement pay, pensions, or annuities?',
    981: "R29. (At any time during 2007, did you [or anyone else in your family there] receive any income) from the Veteran's Administration for a servicemen's, (widow's,) or survivor's pension, service disability, or the GI bill?",
    982: "Head's Asset Part of Business Income from Unincorporated Businesses in 2008 The income reported here is the asset part of Head's business income in 2008. The Head's asset business income is equal to the Head's total business income if the Head did not put in any work hours at all in any unincorporated businesses. Also see the note at ER46808. All missing data were assigned.",
    983: 'Head\'s Income from Rent in 2008 The amount here is annualized from questions G25a-G27a. Note that reported amounts in G25a or G59a may be split between this variable and ER46843 if G26a2 was answered "yes". The values for this variable represent overall income profits or losses. All missing data were assigned.',
    984: 'Head\'s Income from Dividends in 2008 The amount here is annualized from questions G25b-G27b. Note that reported amounts in G25b or G59b may be split between this variable and ER46845 if G26b2 was answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W20d-f. All missing data were assigned.',
    985: 'Head\'s Income from Interest in 2008 The amount here is annualized from questions G25c-G27c. Note that reported amounts in G25b or G59b may be split between this variable and ER46847 if G26c2 was answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W31d-f. All missing data were assigned.',
    986: "Head's Income from Trust Funds and Royalties in 2008 All missing data were assigned.",
    987: 'Wife\'s/"Wife\'s" Asset Part of Business Income from Unincorporated Businesses in 2008 The income reported here is asset part of the business income for the Wife/"Wife" in 2008. The Wife/"Wife\'s" asset business income is equal to her total business income if she did not put in any work hours at all for unincorporated businesses. Also see the note at ER46808. All missing data were assigned.',
    988: 'Wife\'s Income from Rent in 2008 The amount here is annualized from questions in the G59a series. Note that the reported amount at G59a or in G25a may be split between this variable and ER46830 if G26a2 was answered "yes". The values for this variable represent overall income profits or losses. All missing data were assigned.',
    989: 'Wife\'s/"Wife\'s" Income from Dividends in 2008 The amount here is annualized from questions in the G59b series. Note that the reported amount at G59b or in G25b may be split between this variable and ER46832 if G26b2 was answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W20d-f. All missing data were assigned.',
    990: 'Wife\'s/"Wife\'s" Income from Interest in 2008 The amount here is annualized from questions in the G59c series. Note that the reported amount at G59c or in G25c may be split between this variable and ER46836 if G26c2 was answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W31d-f. All missing data were assigned.',
    991: 'Wife\'s/"Wife\'s" Income from Trust Funds and Royalties in 2008 All missing data were assigned.',
    992: "Head's Income from Veterans Administration Pension Payments in 2008 The values for this variable represent the Veterans Administration pension income in whole dollars. All missing data were assigned.",
    993: "Head's Income from Other Retirement Pay and Pensions in 2008 All missing data were assigned.",
    994: "Head's Income from Annuities and IRAs in 2008 All missing data were assigned.",
    995: "Head's Other Retirement Income in 2008 All missing data were assigned.",
    996: 'Wife\'s/"Wife\'s" Income from Pensions and Annuities in 2008 All missing data were assigned.',
    997: 'Total Asset Income of All Other FU Members in FU during 2008--NOT PRORATED The values for this variable represent the asset income of all other FU members in the FU in 2008. Some or all of this amount may have been imputed. The amount represented by this variable is included in the total taxable income of others (ER46907). All missing data were assigned.',
    998: 'Total Veterans Administration Pension(s) of All Other FU Members in FU in 2008--NOT PRORATED The values for this variable represent the Veterans Administration Pension income of all other FU members in the FU in 2008 in whole dollars. Some or all of this amount may have been imputed. See the following accuracy variable for further information. All missing data were assigned.',
    999: 'Total Other Retirement, Pensions, and Annuities of All Other FU Members in FU during 2008- -NOT PRORATED The values for this variable represent the other retirement, pension, and annuities income of all other FU members in the FU in 2008 in whole dollars. Some or all of this amount may have been imputed. See the following accuracy variable for further information. All missing data were assigned.',
    1000: '2011 FAMILY INTERVIEW (ID) NUMBER',
    1001: 'G25a. Did you (HEAD) receive any (other) income in 2010 from rent?',
    1002: 'G25b. Did (you/HEAD) receive any other income in 2010 from dividends?',
    1003: 'G25c. Did (you/HEAD) receive any other income in 2010 from interest?',
    1004: 'G25d. Did (you /HEAD) receive any other income in 2010 from trust funds and royalties?',
    1005: "G37a. Did (you/HEAD) receive any income in 2010 from the Veteran's Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?-- SERVICEMEN'S/WIDOW'S/SURVIVOR'S PENSION",
    1006: "G37a. Did (you/HEAD) receive any income in 2010 from the Veteran's Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?--SERVICE DISABILITY",
    1007: "G37a. Did (you/HEAD) receive any income in 2010 from the Veteran's Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?--GI BILL",
    1008: "G37a. Did (you/HEAD) receive any income in 2010 from the Veteran's Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?--OTHER",
    1009: 'G40a. Whether Head Received Income from Retirement Pay or Pensions in 2010',
    1010: 'G40b. Whether Head Received Income from Annuities (and IRAs) in 2010',
    1011: 'G40c. Whether Head Received Any Income in 2010 from Other Sources for Retirement',
    1012: 'G59A. Did (you/she) receive any (other) income in 2010 from rent, dividends or interest (besides the amounts you reported earlier), trust funds or royalties? [ENTER all that apply.] G59a. Whether WIFE/"WIFE" Received Any Income from Rent in 2010',
    1013: 'G59b. Whether WIFE/"WIFE" Received Any Income from Dividends in 2010',
    1014: 'G59c. Whether WIFE/"WIFE" Received Any Income from Interest in 2010',
    1015: 'G59d. Whether WIFE/"WIFE" Received Any Income from Trust Funds or Royalties in 2010',
    1016: 'G61. Did (you/she) receive any (other) income in 2010 from pensions or annuities?',
    1017: 'W43. These next questions are about changes in your wealth during the last two years. In these questions, when I refer to you I mean you and any family members living with you during that time. Since January 2009, did you (or your family living there) put aside money in any private annuities or IRAs?',
    1018: 'W48. (Since January 2009, did you [or anyone in your family living there]) cash in any part of a pension, private annuity, or IRA?',
    1019: "P1. Next, I need to get some information about pensions and retirement plans. Not including Social Security or Railroad Retirement, (are you/is HEAD) participating in a pension or retirement plan through (your/his/her) present job, or through (your/his/her) union? For questions P1-P44pct, current employer's name was pre-loaded and included in the question text.",
    1020: 'P1a. (Are you/Is he/Is she) currently eligible for such a plan?',
    1021: 'P7. Will (you/he/she) become eligible for such a plan if (you/he/she) continue(s) to work for this employer?',
    1022: 'P8. How many more years must (you/he/she) work for this employer to become eligible for this plan?',
    1023: 'P9. There is a law that states that once you have been in a pension plan for enough years, you can be sure of some pension benefits even if you leave that employer. This is called "vesting". (Have/has) (you/he/she) worked under the main or basic plan long enough to earn this right to be "vested"?',
    1024: 'P10. How many more years must (you/he/she) be included in this plan in order to eventually earn the right to receive some benefits from it at retirement even if (you/he/she) leave(s) (your/his/her) present employer?',
    1025: 'P11. Are (you/he/she) making any contributions to (your/his/her) pension such as having money deducted from (your/his/her) pay?',
    1026: 'P12. (Are/is) (you/he/she) required to contribute?',
    1027: 'P13. What amount or percent of pay (are/is) (you/he/she) required to contribute?-- AMOUNT',
    1028: 'P13. What amount or percent of pay (are/is) (you/he/she) required to contribute?--TIME UNIT',
    1029: 'P13. What percent of pay (are/is) (you/he/she) required to contribute?',
    1030: 'P14. (Do/Does) (you/he/she) also make voluntary contributions?',
    1031: 'P15. What amount or percent of pay (do/does) (you/he/she) voluntarily contribute currently?--AMOUNT',
    1032: 'P15. What amount or percent of pay (do/does) (you/he/she) voluntarily contribute currently?--TIME UNIT',
    1033: 'P15. What percent of pay (do/does) (you/he/she) voluntarily contribute currently?',
    1034: "P16. Some pension and retirement plans base benefits on a formula involving age, years of service and salary, often called a defined benefit plan. Some plans base benefits on how much money has accumulated in a person's pension or retirement account, often called a defined contribution plan. Other plans use both ways of setting benefits. What type of plan (do you/does HEAD) have?",
    1035: 'P17. Does (your/his/her) employer make contributions to (your/his/her) account?',
    1036: 'P18. What amount or percent of pay does (your/his/her) employer contribute to (your/his/her) account?--AMOUNT',
    1037: 'P18. What amount or percent of pay does (your/his/her) employer contribute to (your/his/her) account?--TIME UNIT',
    1038: 'P18. What percent of pay does (your/his/her) employer contribute to (your/his/her) account?',
    1039: "P19. At what age could (you/he/she) first receive retirement benefits that include (your/his/her) employer's contributions?",
    1040: 'P20. What is the approximate dollar amount in (your/his/her) account now?',
    1041: 'P22a. What is the earliest age at which (you/he/she) would be eligible to receive "full" or "normal" pension or retirement benefits?--YEARS',
    1042: 'P22b. What is the earliest age at which (you/he/she) would be eligible to receive "full" or "normal" pension or retirement benefits?--MONTHS',
    1043: 'P22c. What is the earliest age at which (you/he/she) could leave (your/his/her) employer and receive any (pension or retirement) benefits immediately?--YEARS',
    1044: 'P22d. What is the earliest age at which (you/he/she) could leave (your/his/her) employer and receive any (pension or retirement) benefits immediately?--MONTHS',
    1045: 'P32. At what age do (you/he/she) expect to start receiving benefits from this pension plan?',
    1046: 'P34. How much (do you/does he/does she) expect to receive (either as a percent of [your/his/her] pay at retirement or as an amount per month or year)?--AMOUNT',
    1047: 'P34. How much (do you/does he/does she) expect to receive (either as a percent of [your/his/her] pay at retirement or as an amount per month or year)?--TIME UNIT',
    1048: 'P34. How much (do you/does he/does she) expect to receive (as a percent of [your/his/her] pay at retirement)?',
    1049: 'P42. (In addition to the pension or retirement plan you already mentioned, [do you/does HEAD] )/ (Do you /Does HEAD) have any tax-deferred compensation or savings plans on this job, such as a "thrift", profit-sharing, or Keogh plan?',
    1050: 'P43. Does (your/his/her) employer make contributions to any such plan for (you/him/her)?',
    1051: 'P44. What amount or percent of pay does (your/his/her) employer contribute?--AMOUNT',
    1052: 'P44. What percent of pay does (your/his/her) employer contribute?--TIME UNIT',
    1053: 'P44. What percent of pay does (your/ his/ her) employer contribute?',
    1054: 'P45. These next questions are about pensions through a former employer. Aside from IRA or Keogh Plans, (do you/does HEAD) have any pensions or retirement plans from previous employers from which (you/he/she) expect(s) to receive benefits?',
    1055: "P46. (What type of plan was this second pension or retirement plan?/I would like to know what type of plan this was.) (A/Was it a) defined benefit plan that bases benefits on a formula involving age, years of service and salary, or a defined contribution plan that bases benefits on how much money has accumulated in a person's pension or retirement account?--FIRST PENSION FROM PREVIOUS EMPLOYER Defined contribution plans include 401-K, 403-B, ESOP, SRA, thrift/savings, stock/profit sharing, and money purchase plans",
    1056: 'P47. For the part of (your/his/her) pension where money is accumulated in an account, how much money was in (your/his/her) account when (you/he/she) left that employer?--FIRST PENSION FROM PREVIOUS EMPLOYER',
    1057: 'P48. When (you/he/she) left that employer, did (you/he/she) withdraw this money, roll it over into an IRA, leave it to accumulate in the old plan, convert it to an annuity, or what?--FIRST PENSION FROM PREVIOUS EMPLOYER',
    1058: 'P49. How much is in (your/his/her) account now?--FIRST PENSION',
    1059: 'P50. How old (were you/was he/was she) when (you/he/she) started receiving the benefits from that annuity? [if benefits have not yet begun, PROBE: At what age will (you/he/she) begin receiving them]--FIRST PENSION FROM PREVIOUS EMPLOYER',
    1060: 'P51. How much are the annuity benefits per month or year? [if benefits have not yet begun, PROBE: What will the benefits be once (you/he/she) begin receiving them?]--AMOUNT',
    1061: 'P51. How much are the annuity benefits per month or year?--TIME UNIT',
    1062: 'P52. (Now about the part of your pension where benefits are based on a formula.) (Do/Does) (you/he/she) expect to receive benefits from this plan in the future, (are/is) (you/he/she) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose (your/his/her) benefits, or what? [ENTER ALL THAT APPLY]-- FIRST MENTION FOR FIRST PENSION FROM FORMER EMPLOYER',
    1063: 'P52. (Now about the part of your pension where benefits are based on a formula.) (Do/Does) (you/he/she) expect to receive benefits from this plan in the future, (are/is) (you/he/she) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose (your/his/her) benefits, or what?--SECOND MENTION FOR FIRST PENSION FROM FORMER EMPLOYER',
    1064: 'P52. (Now about the part of your pension where benefits are based on a formula.) (Do/Does) (you/he/she) expect to receive benefits from this plan in the future, (are/is) (you/he/she) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose (your/his/her) benefits, or what?--THIRD MENTION FOR FIRST PENSION FROM FORMER EMPLOYER',
    1065: 'P52. (Now about the part of your pension where benefits are based on a formula.) (Do/Does) (you/he/she) expect to receive benefits from this plan in the future, (are/is) (you/he/she) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose (your/his/her) benefits, or what?--FOURTH MENTION FOR FIRST PENSION FROM FORMER EMPLOYER',
    1066: 'P52. (Now about the part of your pension where benefits are based on a formula.) (Do/Does) (you/he/she) expect to receive benefits from this plan in the future, (are/is) (you/he/she) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose (your/his/her) benefits, or what?--FIFTH MENTION FOR FIRST PENSION FROM FORMER EMPLOYER',
    1067: 'P52. (Now about the part of your pension where benefits are based on a formula.) (Do/Does) (you/he/she) expect to receive benefits from this plan in the future, (are/is) (you/he/she) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose (your/his/her) benefits, or what?--SIXTH MENTION FOR FIRST PENSION FROM FORMER EMPLOYER',
    1068: 'P53. In what month and year did (you/he/she) start to receive these benefits?--MONTH FOR FIRST PENSION FROM FORMER EMPLOYER',
    1069: 'P53. In what month and year did (you/he/she) start to receive these benefits?--YEAR FOR FIRST PENSION FROM FORMER EMPLOYER',
    1070: 'P54. How much are the benefits per month or year?--AMOUNT FOR FIRST PENSION FROM FORMER EMPLOYER',
    1071: 'P54. How much are the benefits per month or year?--TIME UNIT FOR FIRST PENSION FROM FORMER EMPLOYER',
    1072: 'P57. How much did that cash settlement amount to?--FIRST PENSION FROM FORMER EMPLOYER',
    1073: 'P58. What did (you/he/she) do with the money? [ENTER ALL THAT APPLY]--FIRST MENTION FOR FIRST PENSION FROM FORMER EMPLOYER',
    1074: 'P58. What did (you/he/she) do with the money?--SECOND MENTION FOR FIRST PENSION FROM FORMER EMPLOYER',
    1075: 'P58. What did (you/he/she) do with the money?--THIRD MENTION FOR FIRST PENSION FROM FORMER EMPLOYER',
    1076: 'P58. What did (you/he/she) do with the money?--FOURTH MENTION FOR FIRST PENSION FROM FORMER EMPLOYER',
    1077: 'P58. What did (you/he/she) do with the money?--FIFTH MENTION FOR FIRST PENSION FROM FORMER EMPLOYER',
    1078: 'P58. What did (you/he/she) do with the money?--SIXTH MENTION FOR FIRST PENSION FROM FORMER EMPLOYER',
    1079: 'P59. How much did that IRA rollover amount to?--FIRST PENSION FROM FORMER EMPLOYER',
    1080: 'P61. At what age (do/does) (you/he/she) expect to start receiving (the rest of) (your/his/her) benefits from this plan?--FIRST PENSION FROM FORMER EMPLOYER',
    1081: 'P62. How much (do you/does he/does she) expect to receive (, as a percent of [your/his/her] pay when [you/he/she] left that job or as an amount per month or year)?-- AMOUNT FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1082: 'P62. How much (do you/does he/does she) expect to receive (, as a percent of [your/his/her] pay when [you/he/she] left that job or as an amount per month or year)?-- TIME UNIT FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1083: 'P62. How much (do you/does he/does she) expect to receive (, as a percent of [your/his/her] pay when [you/he/she] left that job)?--FIRST PENSION FROM FORMER EMPLOYER',
    1084: 'P63. How much money was in (your/his/her) account when (you/he/she) left that employer?-- FIRST PENSION FROM FORMER EMPLOYER',
    1085: 'P64. When (you/he/she) left that employer, did (you/he/she) transfer (your/his/her) account to a new employer, roll it over into an IRA, leave it to accumulate in (your/his/her) old plan, convert it to an annuity or what?--FIRST PENSION FROM FORMER EMPLOYER',
    1086: 'P65. How much is in (your/his/her) account now?--FIRST PENSION FROM FORMER EMPLOYER',
    1087: 'P66. How old (were/was) (you/he/she) when (you/he/she) started receiving the benefits from that annuity? [If benefits have not begun, PROBE: At what age will (you/he/she) begin receiving them?]--FIRST PENSION FROM FORMER EMPLOYER',
    1088: 'P67. How much are the annuity benefits per month or year? [If benefits have not begun, PROBE: What will the benefits be once (you/he/she) begin receiving them?]--AMOUNT FOR FIRST PENSION FROM FORMER EMPLOYER',
    1089: 'P67. How much are the annuity benefits per month or year? [If benefits have not begun, PROBE: What will the benefits be once (you/he/she) begin receiving them?]--TIME UNIT FOR FIRST PENSION FROM FORMER EMPLOYER',
    1090: 'P68. What is the earliest age at which (you/he/she) could have left that employer and begun to receive pension benefits?--FIRST PENSION FROM FORMER EMPLOYER',
    1091: "P69. (Do/Does) (you/he/she) have any other pensions from a former employer (that you haven't already told me about)?",
    1092: "P46. (What type of plan was this second pension or retirement plan?/I would like to know what type of plan this was.) (A/Was it a) defined benefit plan that bases benefits on a formula involving age, years of service and salary, or a defined contribution plan that bases benefits on how much money has accumulated in a person's pension or retirement account?--SECOND PENSION FROM PREVIOUS EMPLOYER Defined contribution plans include 401-K, 403-B, ESOP, SRA, thrift/savings, stock/profit sharing, and money purchase plans",
    1093: 'P47. For the part of (your/his/her) pension where money is accumulated in an account, how much money was in (your/his/her) account when (you/he/she) left that employer?--SECOND PENSION FROM PREVIOUS EMPLOYER',
    1094: 'P48. When (you/he/she) left that employer, did (you/he/she) withdraw this money, roll it over into an IRA, leave it to accumulate in the old plan, convert it to an annuity, or what?--SECOND PENSION FROM PREVIOUS EMPLOYER',
    1095: 'P49. How much is in (your/his/her) account now?--SECOND PENSION FROM PREVIOUS EMPLOYER',
    1096: 'P50. How old (were you/was he/was she) when (you/he/she) started receiving the benefits from that annuity? [if benefits have not yet begun, PROBE: At what age will (you/he/she) begin receiving them]--SECOND PENSION FROM PREVIOUS EMPLOYER',
    1097: 'P51. How much are the annuity benefits per month or year [if benefits have not yet begun, PROBE: What will the benefits be once (you/he/she) begin receiving them?]--AMOUNT FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1098: 'P51. How much are the annuity benefits per month or year?--TIME UNIT FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1099: 'P52. Now about the part of (your/his/her) pension where benefits are based on a formula. (Do/Does) (you/he/she) expect to receive benefits from this plan in the future, (are/is) (you/he/she) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose your benefits, or what? [ENTER ALL THAT APPLY]--FIRST MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1100: 'P52. Now about the part of (your/his/her) pension where benefits are based on a formula. (Do/Does) (you/he/she) expect to receive benefits from this plan in the future, (are/is) (you/he/she) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose your benefits, or what?--SECOND MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1101: 'P52. Now about the part of (your/his/her) pension where benefits are based on a formula. (Do/Does) (you/he/she) expect to receive benefits from this plan in the future, (are/is) (you/he/she) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose your benefits, or what?--THIRD MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1102: 'P52. Now about the part of (your/his/her) pension where benefits are based on a formula. (Do/Does) (you/he/she) expect to receive benefits from this plan in the future, (are/is) (you/he/she) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose your benefits, or what?--FOURTH MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1103: 'P52. Now about the part of (your/his/her) pension where benefits are based on a formula. (Do/Does) (you/he/she) expect to receive benefits from this plan in the future, (are/is) (you/he/she) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose your benefits, or what?--FIFTH MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1104: 'P52. Now about the part of (your/his/her) pension where benefits are based on a formula. (Do/Does) (you/he/she) expect to receive benefits from this plan in the future, (are/is) (you/he/she) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose your benefits, or what?--SIXTH MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1105: 'P53. In what month and year did (you/he/she) start to receive these benefits?--MONTH FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1106: 'P53. In what month and year did (you/he/she) start to receive these benefits?--YEAR FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1107: 'P54. How much are the benefits per month or year?--AMOUNT FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1108: 'P54. How much are the benefits per month or year?--TIME UNIT FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1109: 'P57. How much did that cash settlement amount to?--SECOND PENSION FROM PREVIOUS EMPLOYER',
    1110: 'P58. What did (you/he/she) do with the money? [ENTER ALL THAT APPLY]--FIRST MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1111: 'P58. What did (you/he/she) do with the money?--SECOND MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1112: 'P58. What did (you/he/she) do with the money?--THIRD MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1113: 'P58. What did (you/he/she) do with the money?--FOURTH MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1114: 'P58. What did (you/he/she) do with the money?--FIFTH MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1115: 'P58. What did (you/he/she) do with the money?--SIXTH MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1116: 'P59. How much did that IRA rollover amount to?--SECOND PENSION FROM PREVIOUS EMPLOYER',
    1117: 'P61. At what age (do/does) (you/he/she) expect to start receiving (the rest of) (your/his/her) benefits from this plan?--SECOND PENSION FROM PREVIOUS EMPLOYER',
    1118: 'P62. How much (do you/does he/does she) expect to receive (, either as a percent of [your/his/her] pay when ]you/he/she] left that job or as an amount per month or year)? -- AMOUNT FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1119: 'P62. How much (do you/does he/does she) expect to receive (, either as a percent of [your/his/her] pay when [you/he/she] left that job or as an amount per month or year)?-- TIME UNIT FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1120: 'P62. How much (do you/does he/does she) expect to receive (, as a percent of [your/his/her] pay when [you/he/she] left that job)? --PERCENT OF PAY FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1121: 'P63. How much money was in (your/his/her) account when (you/he/she) left that employer?-- SECOND PENSION FROM PREVIOUS EMPLOYER',
    1122: 'P64. When (you/he/she) left that employer, did (you/he/she) transfer (your/his/her) account to a new employer, roll it over into an IRA, leave it to accumulate in (your/his/her) old plan, convert it to an annuity or what?--SECOND PENSION FROM PREVIOUS EMPLOYER',
    1123: 'P65. How much is in (your/his/her) account now?--SECOND PENSION FROM PREVIOUS EMPLOYER',
    1124: 'P66. How old (were/was) (you/he/she) when (you/he/she) started receiving the benefits from that annuity? [If benefits have not begun, PROBE: At what age will (you/he/she) begin receiving them?]--SECOND PENSION FROM PREVIOUS EMPLOYER',
    1125: 'P67. How much are the annuity benefits per month or year? [If benefits have not begun, PROBE: What will the benefits be once (you/he/she) begin receiving them?]--AMOUNT FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1126: 'P67. How much are the annuity benefits per month or year? [If benefits have not begun, PROBE: What will the benefits be once (you/he/she) begin receiving them?]--TIME UNIT FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1127: 'P68. What is the earliest age at which (you/he/she) could have left that employer and begun to receive pension benefits?--SECOND PENSION FROM PREVIOUS EMPLOYER',
    1128: 'P1. Not including Social Security or Railroad Retirement, (are you/is WIFE/"WIFE") participating in a pension or retirement plan through (your/her) present job, or through (your/her) union? For questions P1-P44pct, current employer\'s name was pre-loaded and included in the question text.',
    1129: 'P1a. (Are you/Is she) currently eligible for such a plan?',
    1130: 'P7. Will (you/she) become eligible for such a plan if (you/she) continue(s) to work for this employer?',
    1131: 'P8. How many more years must (you/she) work for this employer to become eligible for this plan?',
    1132: 'P9. There is a law that states that once you have been in a pension plan for enough years, you can be sure of some pension benefits even if you leave that employer. This is called "vesting". (Have/Has) (you/she) worked under the main or basic plan long enough to earn this right to be "vested"?',
    1133: 'P10. How many more years must (you/she) be included in this plan in order to eventually earn the right to receive some benefits from it at retirement even if (you/she) leaves (your/her) present employer?',
    1134: 'P11. (Are/Is) (you/she) making any contributions to (your/her) pension such as having money deducted from (your/her) pay?',
    1135: 'P12. (Are/Is) (you/she) required to contribute?',
    1136: 'P13. What amount or percent of pay (are/is) (you/she) required to contribute?--AMOUNT',
    1137: 'P13. What amount or percent of pay (are/is) (you/she) required to contribute?--TIME UNIT',
    1138: 'P13. What percent of pay (are/is) (you/she) required to contribute?',
    1139: 'P14. (Do/Does) (you/she) also make voluntary contributions?',
    1140: 'P15. What amount or percent of pay (do/does) (you/she) voluntarily contribute currently?- -AMOUNT',
    1141: 'P15. What amount or percent of pay (do/does) (you/she) voluntarily contribute currently?- -TIME UNIT',
    1142: 'P15. What percent of pay (do/does) (you/she) voluntarily contribute currently?',
    1143: 'P16. Some pension and retirement plans base benefits on a formula involving age, years of service and salary, often called a defined benefit plan. Some plans base benefits on how much money has accumulated in a person\'s pension or retirement account, often called a defined contribution plan. Other plans use both ways of setting benefits. What type of plan (do you/does [WIFE/"WIFE"]) have?',
    1144: 'P17. Does (your/her) employer make contributions to (your/her) account?',
    1145: 'P18. What amount or percent of pay does (your/her) employer contribute to (your/her) account?--AMOUNT',
    1146: 'P18. What amount or percent of pay does (your/her) employer contribute to (your/her) account?--TIME UNIT',
    1147: 'P18. What percent of pay does (your/her) employer contribute to (your/her) account?',
    1148: "P19. At what age could (you/she) first receive retirement benefits that include (your/her) employer's contributions?",
    1149: 'P20. What is the approximate dollar amount in (your/her) account now?',
    1150: 'P22a. What is the earliest age at which (you/she) would be eligible to receive "full" or "normal" pension or retirement benefits?--YEARS',
    1151: 'P22b. What is the earliest age at which (you/she) would be eligible to receive "full" or "normal" pension or retirement benefits?--MONTHS',
    1152: 'P22c. What is the earliest age at which (you/she) could leave (your/her) employer and receive any (pension or retirement) benefits immediately?--YEARS',
    1153: 'P22d. What is the earliest age at which (you/she) could leave (your/her) employer and receive any (pension or retirement) benefits immediately?--MONTHS',
    1154: 'P32. At what age (do/does) (you/she) expect to start receiving benefits from this pension or retirement plan?',
    1155: 'P34. How much (do you/does she) expect to receive (either as a percent of [your/her] pay at retirement or as an amount per month or year)?--AMOUNT',
    1156: 'P34. How much (do you/does she) expect to receive (either as a percent of [your/her] pay at retirement or as an amount per month or year)?--TIME UNIT',
    1157: 'P34. How much (do you/does she) expect to receive (as a percent of [your/her] pay at retirement)?--PERCENT OF PAY',
    1158: 'P42. (In addition to the pension or retirement plan you already mentioned, [do you/does WIFE/"WIFE"] / [Do you /Does WIFE/"WIFE"] ) have any tax-deferred compensation or savings plans on this job, such as a "thrift", profit-sharing, or Keogh plan?',
    1159: 'P43. Does (your/her) employment make contributions to any such plan for (you/her)?',
    1160: 'P44. What amount or percent of pay does (your/her) employer contribute?--AMOUNT',
    1161: 'P44. What amount or percent of pay does (your/her) employer contribute?--TIME UNIT',
    1162: 'P44. What percent of pay does (your/her) employer contribute?',
    1163: 'P45. These next questions are about pensions through a former employer. Aside from IRA or Keogh Plans, (do you/does WIFE/"WIFE") have any pension or retirement plan from previous employers from which (you/she) expect(s) to receive benefits?',
    1164: 'P47. For the part of (your/her) pension where money is accumulated in an account, how much money was in (your/her) account when (you/she) left that employer?--FIRST PENSION FROM PREVIOUS EMPLOYER',
    1165: 'P48. When (you/she) left that employer, did (you/she) withdraw this money, roll it over into an IRA, leave it to accumulate in the old plan, convert it to an annuity, or what?-- FIRST PENSION FROM PREVIOUS EMPLOYER',
    1166: 'P49. How much is in (you/her) account now?--FIRST PENSION FROM PREVIOUS EMPLOYER',
    1167: 'P50. How old (were you/was she) when (you/she) started receiving the benefits from that annuity? [if benefits have not yet begun, PROBE: At what age will (you/she) begin receiving them]--FIRST PENSION FROM PREVIOUS EMPLOYER',
    1168: 'P51. How much are the annuity benefits per month or year? [if benefits have not yet begun, PROBE: What will the benefits be once (you/she) begin receiving them?]--AMOUNT FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1169: 'P51. How much are the annuity benefits per month or year? --TIME UNIT FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1170: 'P52. Now about the part of (your/her) pension where benefits are based on a formula. (Do/Does) (you/she) expect to receive benefits from this plan in the future, (are/is) (you/she) receiving them now, did (you/she) get a cash settlement when (you/she) left, did (you/she) lose (your/her) benefits, or what? [ENTER ALL THAT APPLY]--FIRST MENTION FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1171: 'P52. Now about the part of (your/her) pension where benefits are based on a formula. (Do/Does) (you/she) expect to receive benefits from this plan in the future, (are/is) (you/she) receiving them now, did (you/she) get a cash settlement when (you/she) left, did (you/she) lose (your/her) benefits, or what?--SECOND MENTION FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1172: 'P52. Now about the part of (your/her) pension where benefits are based on a formula. (Do/Does) (you/she) expect to receive benefits from this plan in the future, (are/is) (you/she) receiving them now, did (you/she) get a cash settlement when (you/she) left, did (you/she) lose (your/her) benefits, or what?--THIRD MENTION FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1173: 'P52. Now about the part of (your/her) pension where benefits are based on a formula. (Do/Does) (you/she) expect to receive benefits from this plan in the future, (are/is) (you/she) receiving them now, did (you/she) get a cash settlement when (you/she) left, did (you/she) lose (your/her) benefits, or what?--FOURTH MENTION FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1174: 'P52. Now about the part of (your/her) pension where benefits are based on a formula. (Do/Does) (you/she) expect to receive benefits from this plan in the future, (are/is) (you/she) receiving them now, did (you/she) get a cash settlement when (you/she) left, did (you/she) lose (your/her) benefits, or what?--FIFTH MENTION FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1175: 'P52. Now about the part of (your/her) pension where benefits are based on a formula. (Do/Does) (you/she) expect to receive benefits from this plan in the future, (are/is) (you/she) receiving them now, did (you/she) get a cash settlement when (you/she) left, did (you/she) lose (your/her) benefits, or what?--SIXTH MENTION FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1176: 'P53. In what month and year did (you/she) start to receive these benefits?--MONTH FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1177: 'P53. In what month and year did (you/she) start to receive these benefits?--YEAR FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1178: 'P54. How much are the benefits per month or year?--AMOUNT FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1179: 'P54. How much are the benefits per month or year?--TIME UNIT FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1180: 'P57. How much did that cash settlement amount to?--FIRST PENSION FROM PREVIOUS EMPLOYER',
    1181: 'P58. What did (you/she) do with the money? [ENTER ALL THAT APPLY]--FIRST MENTION FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1182: 'P58. What did (you/she) do with the money?--SECOND MENTION FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1183: 'P58. What did (you/she) do with the money?--THIRD MENTION FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1184: 'P58. What did (you/she) do with the money?--FOURTH MENTION FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1185: 'P58. What did (you/she) do with the money?--FIFTH MENTION FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1186: 'P58. What did (you/she) do with the money?--SIXTH MENTION FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1187: 'P59. How much did that IRA rollover amount to?--FIRST PENSION FROM PREVIOUS EMPLOYER',
    1188: 'P61. At what age (do/does) (you/she) expect to start receiving the rest of (your/her) benefits from this plan?--FIRST PENSION FROM PREVIOUS EMPLOYER',
    1189: 'P62. How much (do you/does she) expect to receive (, either as a percent of [your/her] pay when [you/she] left that job or as an amount per month or year)?--FIRST PENSION FROM PREVIOUS EMPLOYER--AMOUNT',
    1190: 'P62. How much (do you/does she) expect to receive (, either as a percent of [your/her] pay when [you/she] left that job or as an amount per month or year)?--FIRST PENSION FROM PREVIOUS EMPLOYER--TIME UNIT',
    1191: 'P62. How much (do/does) (you/she] expect to receive (, as a percent of [your/her] pay when [you/she] left that job)--FIRST PENSION FROM PREVIOUS EMPLOYER',
    1192: 'P63. How much was in (you/her) account when (you/she) left that employer?--FIRST PENSION FROM PREVIOUS EMPLOYER',
    1193: 'P64. When (you/she) left that employer, did (you/she) transfer (your/her) account to a new employer, roll it over into an IRA, leave it to accumulate in (your/her) old plan, convert it to an annuity or what?--FIRST PENSION FROM PREVIOUS EMPLOYER',
    1194: 'P65. How much is in (your/her) account now?--FIRST PENSION FROM PREVIOUS EMPLOYER',
    1195: 'P66. How old (were/was) (you/she) when (you/she) started receiving the benefits from that annuity? [If benefits have not begun, PROBE: At what age will (you/she) begin receiving them?]--FIRST PENSION FROM PREVIOUS EMPLOYER',
    1196: 'P67. How much are the annuity benefits per month or year? [If benefits have not begun, PROBE: What will the benefits be once (you/she) begin (s) receiving them?]--FIRST PENSION FROM PREVIOUS EMPLOYER--AMOUNT',
    1197: 'P67. How much are the annuity benefits per month or year? [If benefits have not begun, PROBE: What will the benefits be once (you/she) begin(s) receiving them?]--FIRST PENSION FROM PREVIOUS EMPLOYER--TIME UNIT',
    1198: 'P68. What is the earliest age at which (you/she) could have left that employer and begun to receive pension benefits?--FIRST PENSION FROM PREVIOUS EMPLOYER',
    1199: "P69. (Do/Does) (you/she) have any other pensions from a former employer that you haven't already told me about?",
    1200: 'P47. For the part of (your/her) pension where money is accumulated in an account, how much money was in (your/her) account when (you/she) left that employer?--SECOND PENSION FROM PREVIOUS EMPLOYER',
    1201: 'P48. When (you/she) left that employer, did (you/she) withdraw this money, roll it over into an IRA, leave it to accumulate in the old plan, convert it to an annuity, or what?-- SECOND PENSION FROM PREVIOUS EMPLOYER',
    1202: 'P49. How much is in (your/her) account now?--SECOND PENSION FROM PREVIOUS EMPLOYER',
    1203: 'P50. How old (were you/was she) when (you/she) started receiving the benefits from that annuity? [if benefits have not yet begun, PROBE: At what age will (you/she) begin receiving them]--SECOND PENSION FROM PREVIOUS EMPLOYER',
    1204: 'P51. How much are the annuity benefits per month or year [if benefits have not yet begun, PROBE: What will the benefits be once (you/she) begin receiving them?]--AMOUNT',
    1205: 'P52. Now about the part of her pension where benefits are based on a formula. (Do/Does) (you/she) expect to receive benefits from this plan in the future, (are/is) (you/she) receiving them now, did (you/she) get a cash settlement when (you/she) left, did (you/she) lose (your/her) benefits, or what? [ENTER ALL THAT APPLY]--FIRST MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1206: 'P52. Now about the part of (your/her) pension where benefits are based on a formula. (Do/Does) (you/she) expect to receive benefits from this plan in the future, (are/is) (you/she) receiving them now, did (she/you) get a cash settlement when (you/she) left, did (you/she) lose (your/her) benefits, or what?--SECOND MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1207: 'P52. Now about the part of her pension where benefits are based on a formula. (Do/Does) (you/she) expect to receive benefits from this plan in the future, (are/is) (you/she) receiving them now, did (you/she) get a cash settlement when (you/she) left, did (you/she) lose (your/her) benefits, or what?--THIRD MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1208: 'P52. Now about the part of her pension where benefits are based on a formula. (Do/Does) (you/she) expect to receive benefits from this plan in the future, (are/is) (you/she) receiving them now, did (you/she) get a cash settlement when (you/she) left, did (you/she) lose (your/her) benefits, or what?--FOURTH MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1209: 'P52. Now about the part of her pension where benefits are based on a formula. (Do/Does) (you/she) expect to receive benefits from this plan in the future, (are/is) (you/she) receiving them now, did (you/she) get a cash settlement when (you/she) left, did (you/she) lose (your/her) benefits, or what?--FIFTH MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1210: 'P52. Now about the part of her pension where benefits are based on a formula. (Do/Does) (you/she) expect to receive benefits from this plan in the future, (are/is) (you/she) receiving them now, did (you/she) get a cash settlement when (you/she) left, did (you/she) lose (your/her) benefits, or what?--SIXTH MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1211: 'P53. In what month and year did (you/she) start to receive these benefits?--MONTH FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1212: 'P53. In what month and year did (you/she) start to receive these benefits?--YEAR FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1213: 'P58. What did (you/she) do with the money? [ENTER ALL THAT APPLY]--FIRST MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1214: 'P58. What did (you/she) do with the money?--SECOND MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1215: 'P58. What did (you/she) do with the money?--THIRD MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1216: 'P58. What did (you/she) do with the money?--FOURTH MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1217: 'P58. What did (you/she) do with the money?--FIFTH MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1218: 'P58. What did (you/she) do with the money?--SIXTH MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1219: 'P61. At what age (do/does) (you/she) expect to start receiving (the rest of) (your/her) benefits from this plan?--SECOND PENSION FROM PREVIOUS EMPLOYER',
    1220: 'P62. How much (do you/does she) expect to receive (, either as a percent of [your/her] pay when [you/she] left that job or as an amount per month or year)?--SECOND PENSION-- AMOUNT FROM PREVIOUS EMPLOYER',
    1221: 'P62. How much (do you/does she) expect to receive (, either as a percent of [your/her] pay when [you/she] left that job or as an amount per month or year)?--SECOND PENSION FROM PREVIOUS EMPLOYER--TIME UNIT',
    1222: 'P62. How much (do/does) (you/she) expect to receive (, as a percent of [your/her] pay when [you/she] left that job)?--SECOND PENSION FROM PREVIOUS EMPLOYER',
    1223: 'P63. How much was in (your/her) account when (you/she) left that employer?--SECOND PENSION FROM PREVIOUS EMPLOYER',
    1224: 'P64. When (you/she) left that employer, did (you/she) transfer (your/her) account to a new employer, roll it over into an IRA, leave it to accumulate in (your/her) old plan, convert it to an annuity or what?--SECOND PENSION FROM PREVIOUS EMPLOYER',
    1225: 'P65. How much is in (your/her) account now?--SECOND PENSION FROM PREVIOUS EMPLOYER',
    1226: 'P66. How old (were/was) (you/she) when (you/she) started receiving the benefits from that annuity? [If benefits have not begun, PROBE: At what age will (you/she) begin receiving them?]--SECOND PENSION FROM PREVIOUS EMPLOYER',
    1227: 'P67. How much are the annuity benefits per month or year? [If benefits have not begun, PROBE: What will the benefits be once (you/she) begin receiving them?]--AMOUNT FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1228: 'P67. How much are the annuity benefits per month or year? [If benefits have not begun, PROBE: What will the benefits be once (you/she) begin receiving them?]--TIME UNIT FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1229: 'P68. What is the earliest age at which (you/she) could have left that employer and begun to receive pension benefits?--SECOND PENSION FROM PREVIOUS EMPLOYER',
    1230: "P69. Do/Does (you/she) have any other pensions from a former employer that you haven't already told me about?",
    1231: 'R25. (At any time during 2009, did you [or anyone else living with you] receive any income) from other retirement pay, pensions, or annuities?',
    1232: "R29. (At any time during 2009, did you [or anyone else in your family there] receive any income) from the Veteran's Administration for a servicemen's, (widow's,) or survivor's pension, service disability, or the GI bill?",
    1233: "Head's Asset Part of Business Income from Unincorporated Businesses in 2010 The income reported here is the asset part of Head's business income in 2010. The Head's asset business income is equal to the Head's total business income if the Head did not put in any work hours at all in any unincorporated businesses. Also see the note at ER52216. All missing data were assigned.",
    1234: 'Head\'s Income from Rent in 2010 The amount here is annualized from questions G25a-G27a. Note that reported amounts in G25a or G59a may be split between this variable and ER52251 if G26a2 was answered "yes". The values for this variable represent overall income profits or losses. All missing data were assigned.',
    1235: 'Head\'s Income from Dividends in 2010 The amount here is annualized from questions G25b-G27b. Note that reported amounts in G25b or G59b may be split between this variable and ER52253 if G26b2 was answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W20d-f. All missing data were assigned.',
    1236: 'Head\'s Income from Interest in 2010 The amount here is annualized from questions G25c-G27c. Note that reported amounts in G25b or G59b may be split between this variable and ER52255 if G26c2 was answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W31d-f. All missing data were assigned.',
    1237: "Head's Income from Trust Funds and Royalties in 2010 All missing data were assigned.",
    1238: 'Wife\'s/"Wife\'s" Asset Part of Business Income from Unincorporated Businesses in 2010 The income reported here is asset part of the business income for the Wife/"Wife" in 2010. The Wife/"Wife\'s" asset business income is equal to her total business income if she did not put in any work hours at all for unincorporated businesses. Also see the note at ER52216. All missing data were assigned.',
    1239: 'Wife\'s Income from Rent in 2010 The amount here is annualized from questions in the G59a series. Note that the reported amount at G59a or in G25a may be split between this variable and ER52238 if G26a2 was answered "yes". The values for this variable represent overall income profits or losses. All missing data were assigned.',
    1240: 'Wife\'s/"Wife\'s" Income from Dividends in 2010 The amount here is annualized from questions in the G59b series. Note that the reported amount at G59b or in G25b may be split between this variable and ER52240 if G26b2 was answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W20d-f. All missing data were assigned.',
    1241: 'Wife\'s/"Wife\'s" Income from Interest in 2010 The amount here is annualized from questions in the G59c series. Note that the reported amount at G59c or in G25c may be split between this variable and ER52244 if G26c2 was answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W31d-f. All missing data were assigned.',
    1242: 'Wife\'s/"Wife\'s" Income from Trust Funds and Royalties in 2010 All missing data were assigned.',
    1243: "Head's Income from Veterans Administration Pension Payments in 2010 The values for this variable represent the Veterans Administration pension income in whole dollars. All missing data were assigned.",
    1244: "Head's Income from Other Retirement Pay and Pensions in 2010 All missing data were assigned.",
    1245: "Head's Income from Annuities and IRAs in 2010 All missing data were assigned.",
    1246: "Head's Other Retirement Income in 2010 All missing data were assigned.",
    1247: 'Wife\'s/"Wife\'s" Income from Pensions and Annuities in 2010 All missing data were assigned.',
    1248: 'Total Asset Income of All Other FU Members in FU during 2010--NOT PRORATED The values for this variable represent the asset income of all other FU members in the FU in 2010. Some or all of this amount may have been imputed. The amount represented by this variable is included in the total taxable income of others (ER52315). All missing data were assigned.',
    1249: 'Total Veterans Administration Pension(s) of All Other FU Members in FU in 2010--NOT PRORATED The values for this variable represent the Veterans Administration Pension income of all other FU members in the FU in 2010 in whole dollars. Some or all of this amount may have been imputed. See the following accuracy variable for further information. All missing data were assigned.',
    1250: 'Total Other Retirement, Pensions, and Annuities of All Other FU Members in FU during 2010- -NOT PRORATED The values for this variable represent the other retirement, pension, and annuities income of all other FU members in the FU in 2010 in whole dollars. Some or all of this amount may have been imputed. See the following accuracy variable for further information. All missing data were assigned.',
    1251: '2013 FAMILY INTERVIEW (ID) NUMBER',
    1252: 'G25a. Did you (HEAD) receive any (other) income in 2012 from rent?',
    1253: 'G25b. Did (you/HEAD) receive any other income in 2012 from dividends?',
    1254: 'G25c. Did (you/HEAD) receive any other income in 2012 from interest?',
    1255: 'G25d. Did (you /HEAD) receive any other income in 2012 from trust funds and royalties?',
    1256: "G37a. Did (you/HEAD) receive any income in 2012 from the Veteran's Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?-- SERVICEMEN'S/WIDOW'S/SURVIVOR'S PENSION",
    1257: "G37a. Did (you/HEAD) receive any income in 2012 from the Veteran's Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?--SERVICE DISABILITY",
    1258: "G37a. Did (you/HEAD) receive any income in 2012 from the Veteran's Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?--GI BILL",
    1259: "G37a. Did (you/HEAD) receive any income in 2012 from the Veteran's Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?--OTHER",
    1260: 'G40a. Whether Head Received Income from Retirement Pay or Pensions in 2012',
    1261: 'G40b. Whether Head Received Income from Annuities in 2012',
    1262: 'G41b. How much was from annuities?--AMOUNT',
    1263: 'G41b. How much was from annuities?--TIME UNIT',
    1264: 'G40c. Whether Head Received Any Income in 2012 from Other Sources for Retirement',
    1265: 'G40d. Whether Head Received Income from IRAs in 2012',
    1266: 'G41d. How much was from IRAs?--AMOUNT',
    1267: 'G41d. How much was from IRAs?--TIME UNIT',
    1268: 'G59A. Did (you/she) receive any (other) income in 2012 from rent, dividends or interest (besides the amounts you reported earlier), trust funds or royalties? [ENTER all that apply.] G59a. Whether WIFE/"WIFE" Received Any Income from Rent in 2012',
    1269: 'G59b. Whether WIFE/"WIFE" Received Any Income from Dividends in 2012',
    1270: 'G59c. Whether WIFE/"WIFE" Received Any Income from Interest in 2012',
    1271: 'G59d. Whether WIFE/"WIFE" Received Any Income from Trust Funds or Royalties in 2012',
    1272: 'G61a. Whether Wife/"Wife Received Any Income from retirement pay or pensions in 2012',
    1273: 'G61a. How much was from retirement pay or pensions?--AMOUNT',
    1274: 'G61a. How much was from retirement pay or pensions?--TIME UNIT',
    1275: 'G61c. Whether Wife/"Wife Received Any Income from Annuities in 2012',
    1276: 'G61c. How much was from annuities?--AMOUNT',
    1277: 'G61c. How much was from annuities?--TIME UNIT',
    1278: 'G61e. Whether Wife/"Wife Received Any Income from IRAs in 2012',
    1279: 'G61e. How much was from IRAs?--AMOUNT',
    1280: 'G61e. How much was from IRAs?--TIME UNIT',
    1281: 'G61g. Whether Wife/"Wife Received Any Income from Other Retirement in 2012',
    1282: 'G61g. How much was the other (retirement) income?--AMOUNT',
    1283: 'G61g. How much was the other (retirement) income?--TIME UNIT',
    1284: 'W20e. (For both you and [ WIFE/"WIFE"]/you and [HEAD]) how much in dividends did you receive altogether in 2012?--AMOUNT',
    1285: 'W20e. (For both you and [WIFE/"WIFE"]/you and [HEAD]), how much in dividends did you receive altogether in 2012?--TIME UNIT',
    1286: 'W31e. For both (you and [WIFE/"WIFE"]/you and [HEAD]), how much interest did you receive altogether in 2012?--AMOUNT',
    1287: 'W31e. For both (you and [WIFE/"WIFE"]/you and [HEAD]), how much interest did you receive altogether in 2012?--TIME UNIT',
    1288: 'W43. These next questions are about changes in your wealth during the last two years. In these questions, when I refer to you I mean you and any family members living with you during that time. Since January 2011, did (you/you or your family living there/they) put aside money in any private annuities or IRAs?',
    1289: 'W48. (Since January 2011, did [you/you or anyone in your family living there/they]) cash in any part of a pension, private annuity, or IRA?',
    1290: 'P18. What percent of pay does (your/his/her) employer contribute to (your/his/her) account?--PERCENT OF EMPLOYER CONTRIBUTION',
    1291: 'P18b. What percent of (your/his/her) contribution does (your/his/her) employer contribute to (your/his/her) account?--PERCENTAGE OF EMPLOYEE CONTRIBUTION',
    1292: 'P32. At what age (do/does) (you/he/she) expect to start receiving retirement benefits from this pension or retirement plan?',
    1293: 'P44. What percent of pay does (your/ his/ her) employer contribute?--EMPLOYER CONTRIBUTION (Head)',
    1294: 'P44b. What percent of (your/his/her) contribution does (your/his/her) employer contribute?--EMPLOYEE CONTRIBUTION (Head)',
    1295: 'P45. These next questions are about pensions through a former employer. Aside from IRA or Keogh Plans, (do you/does HEAD) have any pensions or retirement plans from previous employers from which (you/he/she) [have/has not begun to receive regular benefit payments but] expect(s) to receive benefits?',
    1296: 'P45a. How many such (pension or retirement) plans (through a former employer) do you have from which you expect to receive benefits?',
    1297: "P46. What type of plan was this second pension or retirement plan? A defined benefit plan that bases benefits on a formula involving age, years of service and salary, or a defined contribution plan that bases benefits on how much money has accumulated in a person's pension or retirement account?--FIRST PENSION FROM PREVIOUS EMPLOYER Defined contribution plans include 401-K, 403-B, ESOP, SRA, thrift/savings, stock/profit sharing, and money purchase plans",
    1298: "P46. I would like to know what type of plan this was. (Was it a defined benefit plan that bases benefits on a formula involving age, years of service and salary, or a defined contribution plan that bases benefits on how much money has accumulated in a person's pension or retirement account?)--SECOND PENSION FROM PREVIOUS EMPLOYER Defined contribution plans include 401-K, 403-B, ESOP, SRA, thrift/savings, stock/profit sharing, and money purchase plans",
    1299: 'P18. What percent of pay does (your/her) employer contribute to (your/her) account?-- PERCENT OF EMPLOYER CONTRIBUTION',
    1300: 'P18b. What percent of (your/her) contribution does (your/her) employer contribute to (your/her) account?--PERCENTAGE OF EMPLOYEE CONTRIBUTION',
    1301: 'P32. At what age (do/does) (you/she) expect to start receiving retirement benefits from this pension or retirement plan?',
    1302: 'P44. What percent of pay does (your/her) employer contribute?--EMPLOYER CONTRIBUTION (Wife)',
    1303: 'P44b. What percent of (your/her) contribution does (your/her) employer contribute?-- EMPLOYEE CONTRIBUTION (Wife)',
    1304: 'P45. These next questions are about pensions through a former employer. Aside from IRA or Keogh Plans, (do you/does WIFE/"WIFE") have any pension or retirement plan from previous employers from which (you/she) [have/has not begun to receive regular benefit payments but] expect(s) to receive benefits?',
    1305: 'R25. (At any time during 2011, did you [or anyone else living with you] receive any income) from other retirement pay, pensions, or annuities?',
    1306: "R29. (At any time during 2011, did you [or anyone else in your family there] receive any income) from the Veteran's Administration for a servicemen's, (widow's,) or survivor's pension, service disability, or the GI bill?",
    1307: "Head's Asset Part of Business Income from Unincorporated Businesses in 2012 The income reported here is the asset part of Head's business income in 2012. The Head's asset business income is equal to the Head's total business income if the Head did not put in any work hours at all in any unincorporated businesses. Also see the note at ER58017. All missing data were assigned.",
    1308: 'Head\'s Income from Rent in 2012 The amount here is annualized from questions G25a-G27a. Note that reported amounts in G25a or G59a may be split between this variable and ER58052 if G26a2 was answered "yes". The values for this variable represent overall income profits or losses. All missing data were assigned.',
    1309: 'Head\'s Income from Dividends in 2012 The amount here is annualized from questions G25b-G27b. Note that reported amounts in G25b or G59b may be split between this variable and ER58054 if G26b2 was answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W20d-f. All missing data were assigned.',
    1310: 'Head\'s Income from Interest in 2012 The amount here is annualized from questions G25c-G27c. Note that reported amounts in G25b or G59b may be split between this variable and ER58056 if G26c2 was answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W31d-f. All missing data were assigned.',
    1311: "Head's Income from Trust Funds and Royalties in 2012 All missing data were assigned.",
    1312: 'Wife\'s/"Wife\'s" Asset Part of Business Income from Unincorporated Businesses in 2012 The income reported here is asset part of the business income for the Wife/"Wife" in 2012. The Wife/"Wife\'s" asset business income is equal to her total business income if she did not put in any work hours at all for unincorporated businesses. Also see the note at ER58017. All missing data were assigned.',
    1313: 'Wife\'s Income from Rent in 2012 The amount here is annualized from questions in the G59a series. Note that the reported amount at G59a or in G25a may be split between this variable and ER58039 if G26a2 was answered "yes". The values for this variable represent overall income profits or losses. All missing data were assigned.',
    1314: 'Wife\'s/"Wife\'s" Income from Dividends in 2012 The amount here is annualized from questions in the G59b series. Note that the reported amount at G59b or in G25b may be split between this variable and ER58041 if G26b2 was answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W20d-f. All missing data were assigned.',
    1315: 'Wife\'s/"Wife\'s" Income from Interest in 2012 The amount here is annualized from questions in the G59c series. Note that the reported amount at G59c or in G25c may be split between this variable and ER58045 if G26c2 was answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W31d-f. All missing data were assigned.',
    1316: 'Wife\'s/"Wife\'s" Income from Trust Funds and Royalties in 2012 All missing data were assigned.',
    1317: "Head's Income from Veterans Administration Pension Payments in 2012 The values for this variable represent the Veterans Administration pension income in whole dollars. All missing data were assigned.",
    1318: "Head's Income from Other Retirement Pay and Pensions in 2012 All missing data were assigned.",
    1319: "Head's income from annuities. All missing data were assigned.",
    1320: "Head's Income from IRAs in 2012 All missing data were assigned.",
    1321: "Head's Other Retirement Income in 2012 All missing data were assigned.",
    1322: 'Wife/"Wife\'s" income from retirement pay or pensions. The values for this variable represent the income from retirement pay or pensions in whole dollars. All missing data were assigned.',
    1323: 'Wife/"Wife\'s" income from annuities. The values for this variable represent the income from annuities in whole dollars. All missing data were assigned.',
    1324: 'Wife/"Wife" income from IRAs in 2012. The values for this variable represent the income from IRAs in whole dollars. All missing data were assigned.',
    1325: 'Wife/"Wife\'s" income from other (retirement). The values for this variable represent the income from other (retirement) in whole dollars. All missing data were assigned.',
    1326: 'Total Asset Income of All Other FU Members in FU during 2012--NOT PRORATED The values for this variable represent the asset income of all other FU members in the FU in 2012. Some or all of this amount may have been imputed. The amount represented by this variable is included in the total taxable income of others (ER58124). All missing data were assigned.',
    1327: 'Total Veterans Administration Pension(s) of All Other FU Members in FU in 2012--NOT PRORATED The values for this variable represent the Veterans Administration Pension income of all other FU members in the FU in 2012 in whole dollars. Some or all of this amount may have been imputed. See the following accuracy variable for further information. All missing data were assigned.',
    1328: 'Total Other Retirement, Pensions, and Annuities of All Other FU Members in FU during 2012- -NOT PRORATED The values for this variable represent the other retirement, pension, and annuities income of all other FU members in the FU in 2012 in whole dollars. Some or all of this amount may have been imputed. See the following accuracy variable for further information. All missing data were assigned.',
    1329: '2015 FAMILY INTERVIEW (ID) NUMBER',
    1330: 'G25a. Did (you/HEAD) receive any (other) income in 2014 from rent?',
    1331: 'G25b. (Did [you/HEAD] receive any other income in 2014...) from dividends?',
    1332: 'G25c. (Did [you/HEAD] receive any other income in 2014...) from interest?',
    1333: 'G25d. (Did [you/HEAD] receive any other income in 2014...) from trust funds and royalties?',
    1334: "G37a. Did (you/HEAD) receive any income in 2014 from the Veteran's Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?-- SERVICEMEN'S/WIDOW'S/SURVIVOR'S PENSION",
    1335: "G37a. Did (you/HEAD) receive any income in 2014 from the Veteran's Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?--SERVICE DISABILITY",
    1336: "G37a. Did (you/HEAD) receive any income in 2014 from the Veteran's Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?--GI BILL",
    1337: "G37a. Did (you/HEAD) receive any income in 2014 from the Veteran's Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?--OTHER",
    1338: 'G40a. Did (you/HEAD) receive any income in 2014 from other retirement pay, pensions, IRAs or annuities?--RETIREMENT PAY, PENSIONS',
    1339: 'G40b. Did (you/HEAD) receive any income in 2014 from other retirement pay, pensions, IRAs or annuities?--ANNUITIES',
    1340: 'G40C. Did (you/HEAD) receive any income in 2014 from other retirement pay, pensions, IRAs or annuities?--OTHER SOURCES OF RETIREMENT INCOME',
    1341: 'G40d. Did (you/HEAD) receive any income in 2014 from other retirement pay, pensions, IRAs or annuities?--IRAs',
    1342: 'G59a. Did (you/she) receive any (other) income in 2014 from rent, dividends or interest (besides the amounts you reported earlier), trust funds or royalties?-- RENT INCOME',
    1343: 'G59b. Did (you/she) receive any (other) income in 2014 from rent, dividends or interest (besides the amounts you reported earlier), trust funds or royalties?-- DIVIDENDS INCOME',
    1344: 'G59c. Did (you/she) receive any (other) income in 2014 from rent, dividends or interest (besides the amounts you reported earlier), trust funds or royalties?-- INTEREST INCOME',
    1345: 'G59d. Did (you/she) receive any (other) income in 2014 from rent, dividends or interest (besides the amounts you reported earlier), trust funds or royalties?--TRUST FUNDS OR ROYALTIES',
    1346: 'G59d. How much did (you/he/she) receive from trust funds or royalties?--TIME UNIT',
    1347: "G60f. Did (you/[Spouse/Partner]) receive any income in 2014 from the Veteran's Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?--SERVICEMEN'S/WIDOW'S/SURVIVOR'S PENSION",
    1348: "G60f. Did (you/[Spouse/Partner]) receive any income in 2014 from the Veteran's Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?--SERVICE DISABILITY",
    1349: "G60f. Did (you/[Spouse/Partner]) receive any income in 2014 from the Veteran's Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?--GI BILL",
    1350: "G60f. Did (you/[Spouse/Partner]) receive any income in 2014 from the Veteran's Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?--OTHER",
    1351: 'G60g. How much was the total amount?--AMOUNT',
    1352: 'G60g. How much was the total amount?--TIME UNIT',
    1353: 'G61a. Did (you/she) receive any (other) income in 2014 from retirement pay, pensions, IRAs or annuities?--RETIREMENT PAY OR PENSIONS',
    1354: 'G61c. Did (you/she) receive any (other) income in 2014 from retirement pay, pensions, IRAs or annuities?--ANNUITIES',
    1355: 'G61e. Did (you/she) receive any (other) income in 2014 from retirement pay, pensions, IRAs or annuities?--IRAs',
    1356: 'G61g. Did (you/she) receive any (other) income in 2014 from retirement pay, pensions, IRAs or annuities?--OTHER RETIREMENT INCOME',
    1357: 'W20e. (For both you and [SPOUSE/PARTNER]/For both you and HEAD), how much in dividends did you receive altogether in 2014?--AMOUNT',
    1358: 'W20e. (For both you and [SPOUSE/PARTNER]/For both you and HEAD), how much in dividends did you receive altogether in 2014?--TIME UNIT',
    1359: 'W31e. (For both you and [SPOUSE/PARTNER]/For both you and HEAD), how much interest did you receive altogether in 2014?--AMOUNT',
    1360: 'W31e. (For both you and [SPOUSE/PARTNER]/For both you and HEAD), how much interest did you receive altogether in 2014?--TIME UNIT',
    1361: 'W43. These next questions are about changes in your wealth during the last two years. In these questions, when I refer to you I mean you and any family members living with you during that time. Since January 2013, did (you/you or your family living there/they) put aside money in any private annuities or IRAs?',
    1362: 'W48. (Since January 2013, did [you/you or anyone in your family living there/they]) cash in any part of a pension, private annuity, or IRA?',
    1363: 'P1a. (Are/is) (you/he/she) currently eligible for such a plan?',
    1364: "P16. Some pension and retirement plans base benefits on a formula involving age, years of service and salary, often called a defined benefit plan. Some plans base benefits on how much money has accumulated in a person's pension or retirement account, often called a defined contribution plan. Other plans use both ways of setting benefits. What type of plan (do you/does HEAD) have? Defined Contribution plans include 401-K 403-B, ESOP, SRA, thrift/savings, stock/profit sharing, and money purchase plans, and target date funds (TDF).",
    1365: 'P34. How much (do/does) (you/he/she) expect to receive (either as a percent of [your/his/her] pay at retirement or as an amount per month or year)?--AMOUNT',
    1366: 'P34. How much (do/does) (you/he/she) expect to receive (either as a percent of [your/his/her] pay at retirement or as an amount per month or year)?--TIME UNIT',
    1367: 'P34. How much (do/does) (you/he/she) expect to receive (as a percent of [your/his/her] pay at retirement)?',
    1368: 'P44. What percent of pay does (your/his/her) employer contribute?--EMPLOYER CONTRIBUTION (Head)',
    1369: "P46. What type of plan was this second pension or retirement plan? A defined benefit plan that bases benefits on a formula involving age, years of service and salary, or a defined contribution plan that bases benefits on how much money has accumulated in a person's pension or retirement account?--FIRST PENSION FROM PREVIOUS EMPLOYER Defined contribution plans include 401-K, 403-B, ESOP, SRA, thrift/savings, stock/profit sharing, and money purchase plans, and target date funds (TDF).",
    1370: 'P50. How old (were/was) (you/he/she) when (you/he/she) started receiving the benefits from that annuity? [if benefits have not yet begun, PROBE: At what age will (you/he/she) begin receiving them]--FIRST PENSION FROM PREVIOUS EMPLOYER',
    1371: "P46. I would like to know what type of plan this was. (Was it a defined benefit plan that bases benefits on a formula involving age, years of service and salary, or a defined contribution plan that bases benefits on how much money has accumulated in a person's pension or retirement account?)--SECOND PENSION FROM PREVIOUS EMPLOYER Defined contribution plans include 401-K, 403-B, ESOP, SRA, thrift/savings, stock/profit sharing, and money purchase plans, and target date funds (TDF).",
    1372: 'P62. How much (do/does) (you/he/she) expect to receive (, either as a percent of [your/his/her] pay when [you/he/she] left that job or as an amount per month or year)? -- AMOUNT FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1373: 'P62. How much (do /does) (you/he/she) expect to receive (, either as a percent of [your/his/her] pay when [you/he/she] left that job or as an amount per month or year)?-- TIME UNIT FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1374: 'P62. How much (do/does) (you/he/she) expect to receive (as a percent of [your/his/her] pay when [you/he/she] left that job)? --PERCENT OF PAY FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1375: "P1. Not including Social Security or Railroad Retirement, (are/is) (you/SPOUSE/PARTNER) participating in a pension or retirement plan through (your/her) present job, or through (your/her) union? For questions P1-P44pct, current employer's name was pre-loaded and included in the question text.",
    1376: 'P1a. (Are/Is) (you/she) currently eligible for such a plan?',
    1377: "P16. Some pension and retirement plans base benefits on a formula involving age, years of service and salary, often called a defined benefit plan. Some plans base benefits on how much money has accumulated in a person's pension or retirement account, often called a defined contribution plan. Other plans use both ways of setting benefits. What type of plan (do you/does [SPOUSE/PARTNER]) have? Defined Contribution plans include 401-K 403-B, ESOP, SRA, thrift/savings, stock/profit sharing, and money purchase plans, and target date funds (TDF).",
    1378: 'P34. How much (do/does) (you/she) expect to receive (either as a percent of [your/her] pay at retirement or as an amount per month or year)?--AMOUNT',
    1379: 'P34. How much (do/does) (you/she) expect to receive (either as a percent of [your/her] pay at retirement or as an amount per month or year)?--TIME UNIT',
    1380: 'P34. How much (do/does) (you/she) expect to receive (as a percent of [your/her] pay at retirement)?--PERCENT OF PAY',
    1381: 'P42. (In addition to the pension or retirement plan you already mentioned, [do you/does SPOUSE/PARTNER] / [Do you /Does SPOUSE/PARTNER] ) have any tax-deferred compensation or savings plans on this job, such as a "thrift", profit-sharing, or Keogh plan?',
    1382: 'P43. Does (your/her) employment make contributions to any such plan for (you/him/her)?',
    1383: 'P44. What percent of pay does (your/her) employer contribute?--EMPLOYER CONTRIBUTION (Spouse/Partner)',
    1384: 'P44b. What percent of (your/her) contribution does (your/her) employer contribute?-- EMPLOYEE CONTRIBUTION (Spouse/Partner)',
    1385: 'P45. These next questions are about pensions through a former employer. Aside from IRA or Keogh Plans, (do you/does SPOUSE/PARTNER) have any pension or retirement plan from previous employers from which (you/she) [have/has not begun to receive regular benefit payments but] expect(s) to receive benefits?',
    1386: 'P49. How much is in (your/her) account now?--FIRST PENSION FROM PREVIOUS EMPLOYER',
    1387: 'P50. How old (were/was) (you/she) when (you/she) started receiving the benefits from that annuity? [if benefits have not yet begun, PROBE: At what age will (you/she) begin receiving them]--FIRST PENSION FROM PREVIOUS EMPLOYER',
    1388: 'P62. How much (do/does) (you/she) expect to receive (, either as a percent of [your/her] pay when [you/she] left that job or as an amount per month or year)?--FIRST PENSION FROM PREVIOUS EMPLOYER--AMOUNT',
    1389: 'P62. How much (do/does) (you/she) expect to receive (, either as a percent of [your/her] pay when [you/she] left that job or as an amount per month or year)?--FIRST PENSION FROM PREVIOUS EMPLOYER--TIME UNIT',
    1390: 'P63. How much was in (your/her) account when (you/she) left that employer?--FIRST PENSION FROM PREVIOUS EMPLOYER',
    1391: 'P50. How old (were/was) (you/she) when (you/she) started receiving the benefits from that annuity? [if benefits have not yet begun, PROBE: At what age will (you/she) begin receiving them]--SECOND PENSION FROM PREVIOUS EMPLOYER',
    1392: 'P62. How much (do/does) (you/she) expect to receive (, either as a percent of [your/her] pay when [you/she] left that job or as an amount per month or year)?--SECOND PENSION-- AMOUNT FROM PREVIOUS EMPLOYER',
    1393: 'P62. How much (do/does) (you/she) expect to receive (, either as a percent of [your/her] pay when [you/she] left that job or as an amount per month or year)?--SECOND PENSION FROM PREVIOUS EMPLOYER--TIME UNIT',
    1394: 'R25. (At any time during 2013, did you [or anyone else living with you] receive any income) from other retirement pay, pensions, or annuities? [HU/CS IN FU: Remind R not to include amounts received by HU or HUCS people]',
    1395: "R29. (At any time during 2013, did you [or anyone else in your family there] receive any income) from the Veteran's Administration for a servicemen's, (widow's,) or survivor's pension, service disability, or the GI bill? [HU/CS IN FU: Remind R not to include amounts received by HU or HUCS people]",
    1396: "Head's Asset Part of Business Income from Unincorporated Businesses in 2014 The income reported here is the asset part of Head's business income in 2014. The Head's asset business income is equal to the Head's total business income if the Head did not put in any work hours at all in any unincorporated businesses. Also see the note at ER65197. All missing data were assigned.",
    1397: 'Head\'s Income from Rent in 2014 The amount here is annualized from questions G25a-G27a. Note that reported amounts in G25a or G59a may be split between this variable and ER65245 if G26a2 was answered "yes". The values for this variable represent overall income profits or losses. All missing data were assigned.',
    1398: 'Head\'s Income from Dividends in 2014 The amount here is annualized from questions G25b-G27b. Note that reported amounts in G25b or G59b may be split between this variable and ER65247 if G26b2 was answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W20d-f. All missing data were assigned.',
    1399: 'Head\'s Income from Interest in 2014 The amount here is annualized from questions G25c-G27c. Note that reported amounts in G25b or G59b may be split between this variable and ER65249 if G26c2 was answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W31d-f. All missing data were assigned.',
    1400: "Head's Income from Trust Funds and Royalties in 2014 All missing data were assigned.",
    1401: "Spouse's/Partner's Asset Part of Business Income from Unincorporated Businesses in 2014 The income reported here is asset part of the business income for the Spouse/Partner in 2014. The Spouse's/Partner's asset business income is equal to total business income if Spouse/Partner did not put in any work hours at all for unincorporated businesses. Also see the note at ER65197. All missing data were assigned.",
    1402: 'Spouse\'s/Partner\'s Income from Rent in 2014 The amount here is annualized from questions in the G59a series. Note that the reported amount at G59a or in G25a may be split between this variable and ER65217 if G26a2 was answered "yes". The values for this variable represent overall income profits or losses. All missing data were assigned.',
    1403: 'Spouse\'s/Partner\'s Income from Dividends in 2014 The amount here is annualized from questions in the G59b series. Note that the reported amount at G59b or in G25b may be split between this variable and ER65219 if G26b2 was answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W20d-f. All missing data were assigned.',
    1404: 'Spouse\'s/Partner\'s Income from Interest in 2014 The amount here is annualized from questions in the G59c series. Note that the reported amount at G59c or in G25c may be split between this variable and ER65221 if G26c2 was answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W31d-f. All missing data were assigned.',
    1405: "Spouse's/Partner's Income from Trust Funds and Royalties in 2014 All missing data were assigned.",
    1406: "Head's Income from Veterans Administration Pension Payments in 2014 The values for this variable represent Head's Veterans Administration pension income, in 2014, in whole dollars. All missing data were assigned.",
    1407: "Head's Income from Other Retirement Pay and Pensions in 2014 The values for this variable represent Head's income from other retirement pay and pensions, in 2014, in whole dollars. All missing data were assigned.",
    1408: "Head's Income from Annuities. The values for this variable represent Head's income from annuities, in 2014, in whole dollars. All missing data were assigned.",
    1409: "Head's Income from IRAs in 2014 The values for this variable represent Head's income from IRAs, in 2014, in whole dollars. All missing data were assigned.",
    1410: "Head's Other Retirement Income in 2014 The values for this variable represent Head's income from other sources for retirement, in 2014, in whole dollars. All missing data were assigned.",
    1411: "Spouse's/Partner's Income from Veterans Administration Pension Payments in 2014 The values for this variable represent Spouse's/Partner's income from Veterans Administration pension, in 2014, in whole dollars. All missing data were assigned.",
    1412: "Spouse's/Partner's Income from Retirement Pay or Pensions in 2014 The values for this variable represent Spouse's/Partner's income from retirement pay or pensions, in 2014, in whole dollars. All missing data were assigned.",
    1413: "Spouse's/Partner's Income from Annuities in 2014 The values for this variable represent Spouse's/Partner's income from annuities, in 2014, in whole dollars. All missing data were assigned.",
    1414: "Spouse's/Partner's income from IRAs in 2014. The values for this variable represent Spouse's/Partner's income from IRAs, in 2014, in whole dollars. All missing data were assigned.",
    1415: "Spouse's/Partner's Income from Other Retirement in 2014 The values for this variable represent Spouse's/Partner's income from other retirement, in 2014, in whole dollars. All missing data were assigned.",
    1416: 'Total Asset Income of All Other FU Members in FU during 2014--NOT PRORATED The values for this variable represent the asset income of all other FU members in the FU in 2014. Some or all of this amount may have been imputed. The amount represented by this variable is included in the total taxable income of others (ER65321). All missing data were assigned.',
    1417: 'Total Veterans Administration Pension(s) of All Other FU Members in FU in 2014--NOT PRORATED The values for this variable represent the Veterans Administration Pension income of all other FU members in the FU in 2014 in whole dollars. Some or all of this amount may have been imputed. See the following accuracy variable for further information. All missing data were assigned.',
    1418: 'Total Other Retirement, Pensions, and Annuities of All Other FU Members in FU during 2014- -NOT PRORATED The values for this variable represent the other retirement, pension, and annuities income of all other FU members in the FU in 2014 in whole dollars. Some or all of this amount may have been imputed. See the following accuracy variable for further information. All missing data were assigned.',
    1419: '2017 FAMILY INTERVIEW (ID) NUMBER',
    1420: 'G25a. Did (you/Reference Person) receive any (other) income in 2016 from rent?',
    1421: 'G26a. How much was it?--RENT--AMOUNT',
    1422: 'G26a. How much was it?--RENT--TIME UNIT',
    1423: 'G25b. (Did [you/Reference Person] receive any other income in 2016...) From dividends?',
    1424: 'G26b. How much was it?--DIVIDENDS--AMOUNT',
    1425: 'G26b. How much was it?--DIVIDENDS--TIME UNIT',
    1426: 'G25c. (Did [you/Reference Person] receive any other income in 2016...) From interest?',
    1427: 'G26c. How much was it?--INTEREST--AMOUNT',
    1428: 'G26c. How much was it?--INTEREST--TIME UNIT',
    1429: 'G25d. (Did [you/Reference Person] receive any other income in 2016...) From trust funds and royalties?',
    1430: 'G26d. How much was it?--TRUST FUNDS AND ROYALTIES--AMOUNT',
    1431: 'G26d. How much was it?--TRUST FUNDS AND ROYALTIES--TIME UNIT',
    1432: "G37a. Did (you/Reference Person) receive any income in 2016 from the Veterans Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?--SERVICEMEN'S/WIDOW'S/SURVIVOR'S PENSION",
    1433: "G37a. Did (you/Reference Person) receive any income in 2016 from the Veterans Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?--SERVICE DISABILITY",
    1434: "G37a. Did (you/Reference Person) receive any income in 2016 from the Veterans Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?--GI BILL",
    1435: "G37a. Did (you/Reference Person) receive any income in 2016 from the Veterans Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?--OTHER",
    1436: 'G38. How much was the total amount? (2+ VA INCOMES: Please include all amounts from all types of VA [Veterans Administration] income [you/he/she] received in 2016.)--AMOUNT',
    1437: 'G38. How much was the total amount? (2+ VA INCOMES: Please include all amounts from all types of VA [Veterans Administration] income [you/he/she] received in 2016.)--TIME UNIT',
    1438: 'G40a. Did (you/Reference Person) receive any income in 2016 from other retirement pay, pensions, I.R.A.s (Individual Retirement Account), or annuities?--RETIREMENT PAY OR PENSIONS',
    1439: 'G41a. How much was from retirement pay or pensions?--AMOUNT',
    1440: 'G41a. How much was from retirement pay or pensions?--TIME UNIT',
    1441: 'G40b. Did (you/Reference Person) receive any income in 2016 from other retirement pay, pensions, I.R.A.s (Individual Retirement Account), or annuities?--ANNUITIES',
    1442: 'G40C. Did (you/Reference Person) receive any income in 2016 from other retirement pay, pensions, I.R.A.s (Individual Retirement Account), or annuities?--OTHER SOURCES OF RETIREMENT',
    1443: 'G41c. How much was the other (retirement) income?--AMOUNT',
    1444: 'G41c. How much was the other (retirement) income?--TIME UNIT',
    1445: 'G40d. Did (you/Reference Person) receive any income in 2016 from other retirement pay, pensions, I.R.A.s (Individual Retirement Account), or annuities?--I.R.A.s (INDIVIDUAL RETIREMENT ACCOUNT)',
    1446: 'G41d. How much was from I.R.A.s (Individual Retirement Account)?--AMOUNT',
    1447: 'G41d. How much was from I.R.A.s (Individual Retirement Account)?--TIME UNIT',
    1448: 'G25a. Did (you/Spouse/Partner) receive any (other) income in 2016 from rent?',
    1449: 'G26a. How much was it?--RENT INCOME--AMOUNT',
    1450: 'G26a. How much was it?--RENT INCOME--TIME UNIT',
    1451: 'G25b. (Did [you/Spouse/Partner] receive any other income in 2016...) From dividends?',
    1452: 'G25c. (Did [you/Spouse/Partner] receive any other income in 2016...) From interest?',
    1453: 'G25d. (Did [you/Spouse/Partner] receive any other income in 2016...) From trust funds and royalties?',
    1454: "G37a. Did (you/Spouse/Partner) receive any income in 2016 from the Veterans Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?-- SERVICEMEN'S/WIDOW'S/SURVIVOR'S PENSION",
    1455: "G37a. Did (you/Spouse/Partner) receive any income in 2016 from the Veterans Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?-- SERVICE DISABILITY",
    1456: "G37a. Did (you/Spouse/Partner) receive any income in 2016 from the Veterans Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?-- GI BILL",
    1457: "G37a. Did (you/Spouse/Partner) receive any income in 2016 from the Veterans Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?-- OTHER",
    1458: 'G40a. Did (you/Spouse/Partner) receive any income in 2016 from other retirement pay, pensions, I.R.A.s (Individual Retirement Account) or annuities?--RETIREMENT PAY OR PENSIONS',
    1459: 'G40b. Did (you/Spouse/Partner) receive any income in 2016 from other retirement pay, pensions, I.R.A.s (Individual Retirement Account) or annuities?--ANNUITIES',
    1460: 'G40c. Did (you/Spouse/Partner) receive any income in 2016 from other retirement pay, pensions, I.R.A.s (Individual Retirement Account) or annuities?--OTHER RETIREMENT INCOME',
    1461: 'G40d. Did (you/Spouse/Partner) receive any income in 2016 from other retirement pay, pensions, I.R.A.s (Individual Retirement Account) or annuities?--I.R.A.s (INDIVIDUAL RETIREMENT ACCOUNT)',
    1462: 'W20e. (For both you and [Spouse/Partner]/For both you and Reference Person), how much in dividends did (you/he/she) receive altogether in 2016?--AMOUNT',
    1463: 'W20e. (For both you and [Spouse/Partner]/For both you and Reference Person), how much in dividends did (you/he/she) receive altogether in 2016--TIME UNIT',
    1464: 'W31e. (For both you and [Spouse/Partner]/For both you and Reference Person), how much interest did you receive altogether in 2016?--AMOUNT',
    1465: 'W31e. (For both you and [Spouse/Partner]/For both you and Reference Person), how much interest did you receive altogether in 2016?--TIME UNIT',
    1466: 'W43. These next questions are about changes in your wealth during the last two years. In these questions, when I refer to you I mean you and any family members living with you during that time. Since January 2015, did you (or anyone in your family living there) put aside money in any private annuities or I.R.A.s (Individual Retirement Account)?',
    1467: 'W48. (Since January 2015, did you [or anyone in your family living there]) cash in any part of a pension, private annuity, or I.R.A. (Individual Retirement Account)?',
    1468: "P1. Next, I need to get some information about pensions and retirement plans. Not including Social Security Railroad Retirement, or I.R.A.s (Individual Retirement Accounts) (are you/is Reference Person) participating in a pension or retirement plan through (your/his/her) present job, or through (your/his/her) union? For questions P1-P44pct, current employer's name was pre-loaded and included in the question text.",
    1469: 'P1a. (Are you/Is [he/she]) currently eligible for such a plan?',
    1470: 'P11. (Are you/Is [he/she]) making any contributions to (your/his/her) pension such as having money deducted from (your/his/her) pay?',
    1471: 'P12. (Are you/Is [he/she]) required to contribute?',
    1472: 'P13. What amount or percent of pay (are you/is [he/she]) required to contribute?-- AMOUNT',
    1473: 'P13. What amount or percent of pay (are you/is [he/she]) required to contribute?--TIME UNIT',
    1474: 'P13. What percent of pay (are you/is [he/she]) required to contribute?',
    1475: 'P14. (Do you/Does [he/she]) also make voluntary contributions?',
    1476: 'P15. What amount or percent of pay (do you/does [he/she]) voluntarily contribute currently?--AMOUNT',
    1477: 'P15. What amount or percent of pay (do you/does [he/she]) voluntarily contribute currently?--TIME UNIT',
    1478: 'P15. What percent of pay (do you/does [he/she]) voluntarily contribute currently?',
    1479: "P16. Some pension and retirement plans base benefits on a formula involving age, years of service and salary, often called a defined benefit plan. Some plans, such as a 401K, base benefits on how much money has accumulated in a person's pension or retirement account, often called a defined contribution plan. Other plans use both ways of setting benefits. What type of plan (do you/does Reference Person) have? Defined Contribution plans include 401-K 403-B, ESOP, SRA, thrift/savings, stock/profit sharing, and money purchase plans, and target date funds (TDF).",
    1480: 'P22a. (For the part of [your/his/her] pension or retirement plan where benefits are based on a formula, what/What) is the earliest age at which (you/he/she) would be eligible to receive "full" or "normal" pension or retirement benefits?--YEARS',
    1481: 'P22b. (For the part of [your/his/her] pension or retirement plan where benefits are based on a formula, what/What) is the earliest age at which (you/he/she) would be eligible to receive "full" or "normal" pension or retirement benefits?--MONTHS',
    1482: 'P22c. (For the part of [your/his/her] pension or retirement plan where benefits are based on a formula, what/What) is the earliest age at which (you/he/she) could leave (your/his/her) employer and receive any (pension or retirement) benefits immediately?-- YEARS',
    1483: 'P22d. (For the part of [your/his/her] pension or retirement plan where benefits are based on a formula, what/What) is the earliest age at which (you/he/she) could leave (your/his/her) employer and receive any (pension or retirement) benefits immediately?-- MONTHS',
    1484: 'P32. ([For the part of [your/his/her] pension or retirement plan where benefits are based on a formula,] at/At) what age (do you/does [he/she]) expect to start receiving retirement benefits from this pension or retirement plan?',
    1485: 'P34. ([For the part of [your/his/her] pension or retirement plan where benefits are based on a formula,] how/How) much (do you/does [he/she]) expect to receive (either as a percent of [your/his/her] pay at retirement or as an amount per month or year)?--AMOUNT',
    1486: 'P34. ([For the part of [your/his/her] pension or retirement plan where benefits are based on a formula,] how/How) much (do you/does [he/she]) expect to receive (either as a percent of [your/his/her] pay at retirement or as an amount per month or year)?--TIME UNIT',
    1487: 'P34. ([For the part of [your/his/her] pension or retirement plan where benefits are based on a formula,] how/ How) much (do you/does [he/she]) expect to receive (as a percent of [your/his/her] pay at retirement)?',
    1488: 'P42. (In addition to the pension or retirement plan you already mentioned, [do you/does Reference Person] )/ (Do you /Does Reference Person) have any tax-deferred compensation or savings plans on (your/his/her) present job, such as a "thrift", profit-sharing, or Keogh plan?',
    1489: 'P44. What percent of pay does (your/his/her) employer contribute?--EMPLOYER CONTRIBUTION (Reference Person)',
    1490: 'P44b. What percent of (your/his/her) contribution does (your/his/her) employer contribute?--EMPLOYEE CONTRIBUTION (Reference Person)',
    1491: 'P45. These next questions are about pensions through a former employer. Aside from I.R.A. (Individual Retirement Account) or Keogh Plans already reported, (do you/does Reference Person) have any pensions or retirement plans from previous employers from which (you/he/she) ([have/has] not begun to receive regular benefit payments but) expect(s) to receive benefits?',
    1492: 'P45a. How many such (pension or retirement) plans (through a former employer) (do you/does [he/she]) have from which (you/he/she) expect(s) to receive benefits?',
    1493: 'P48. When (you/he/she) left that employer, did (you/he/she) withdraw this money, roll it over into an I.R.A. (Individual Retirement Account), leave it to accumulate in the old plan, convert it to an annuity, or what?--FIRST PENSION FROM PREVIOUS EMPLOYER',
    1494: 'P50. How old (were you/was [he/she]) when (you/he/she) started receiving the benefits from that annuity? (IF benefits have not yet begun, PROBE: At what age will [you/he/she] begin receiving them)--FIRST PENSION FROM PREVIOUS EMPLOYER',
    1495: 'P51. How much are the annuity benefits per month or year? (IF benefits have not yet begun, PROBE: What will the benefits be once [you/he/she] begin[s] receiving them?)--AMOUNT',
    1496: 'P52. (Now about the part of your pension where benefits are based on a formula.) (Do you/Does Reference Person) expect to receive benefits from this plan in the future, (are you/is [he/she]) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose (your/his/her) benefits, or what? [ENTER ALL THAT APPLY]--FIRST MENTION FOR FIRST PENSION FROM FORMER EMPLOYER',
    1497: 'P52. (Now about the part of your pension where benefits are based on a formula.) (Do you/Does Reference Person) expect to receive benefits from this plan in the future, (are you/is [he/she]) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose (your/his/her) benefits, or what?--SECOND MENTION FOR FIRST PENSION FROM FORMER EMPLOYER',
    1498: 'P52. (Now about the part of your pension where benefits are based on a formula.) (Do you/Does Reference Person) expect to receive benefits from this plan in the future, (are you/is [he/she]) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose (your/his/her) benefits, or what?--THIRD MENTION FOR FIRST PENSION FROM FORMER EMPLOYER',
    1499: 'P52. (Now about the part of your pension where benefits are based on a formula.) (Do you/Does Reference Person) expect to receive benefits from this plan in the future, (are you/is [he/she]) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose (your/his/her) benefits, or what?--FOURTH MENTION FOR FIRST PENSION FROM FORMER EMPLOYER',
    1500: 'P52. (Now about the part of your pension where benefits are based on a formula.) (Do you/Does Reference Person) expect to receive benefits from this plan in the future, (are you/is [he/she]) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose (your/his/her) benefits, or what?--FIFTH MENTION FOR FIRST PENSION FROM FORMER EMPLOYER',
    1501: 'P52. (Now about the part of your pension where benefits are based on a formula.) (Do you/Does Reference Person) expect to receive benefits from this plan in the future, (are you/is [he/she]) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose (your/his/her) benefits, or what?--SIXTH MENTION FOR FIRST PENSION FROM FORMER EMPLOYER',
    1502: 'P59. How much did that I.R.A. rollover amount to?--FIRST PENSION FROM FORMER EMPLOYER',
    1503: 'P61. At what age (do you/does [he/she]) expect to start receiving (the rest of) (your/his/her) benefits from this plan?--FIRST PENSION FROM FORMER EMPLOYER',
    1504: 'P62. How much (do you/does [he/she]) expect to receive (, as a percent of [your/his/her] pay when [you/he/she] left that job or as an amount per month or year)?--AMOUNT FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1505: 'P62. How much (do you/does [he/she]) expect to receive (, as a percent of [your/his/her] pay when [you/he/she] left that job or as an amount per month or year)?--TIME UNIT FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1506: 'P62. How much (do you/does [he/she]) expect to receive (, as a percent of [your/his/her] pay when [you/he/she] left that job)?--FIRST PENSION FROM FORMER EMPLOYER',
    1507: 'P64. When (you/he/she) left that employer, did (you/he/she) transfer (your/his/her) account to a new employer, roll it over into an I.R.A., leave it to accumulate in (your/his/her) old plan, convert it to an annuity or what?--FIRST PENSION FROM FORMER EMPLOYER',
    1508: 'P66. How old (were you/was [he/she]) when (you/he/she) started receiving the benefits from that annuity? (IF benefits have not begun, PROBE: At what age will [you/he/she] begin receiving them?)--FIRST PENSION FROM FORMER EMPLOYER',
    1509: 'P67. How much are the annuity benefits per month or year? (IF benefits have not begun, PROBE: What will the benefits be once [you/he/she] begin receiving them?)--AMOUNT FOR FIRST PENSION FROM FORMER EMPLOYER',
    1510: 'P67. How much are the annuity benefits per month or year? (IF benefits have not begun, PROBE: What will the benefits be once [you/he/she] begin receiving them?)--TIME UNIT FOR FIRST PENSION FROM FORMER EMPLOYER',
    1511: "P69. (Do you/Does Reference Person) have any other pensions from a former employer (that you haven't already told me about)?",
    1512: 'P48. When (you/he/she) left that employer, did (you/he/she) withdraw this money, roll it over into an I.R.A. (Individual Retirement Account), leave it to accumulate in the old plan, convert it to an annuity, or what?--SECOND PENSION FROM PREVIOUS EMPLOYER',
    1513: 'P50. How old (were you/was he/was she) when (you/he/she) started receiving the benefits from that annuity? (IF benefits have not yet begun, PROBE: At what age will [you/he/she] begin receiving them)--SECOND PENSION FROM PREVIOUS EMPLOYER',
    1514: 'P51. How much are the annuity benefits per month or year (IF benefits have not yet begun, PROBE: What will the benefits be once (you/he/she) begin[s] receiving them?)--AMOUNT FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1515: 'P52. Now about the part of (your/his/her) pension where benefits are based on a formula. (Do you/Does Reference Person) expect to receive benefits from this plan in the future, (are you/is [he/she]) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose your benefits, or what? [ENTER ALL THAT APPLY]-- FIRST MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1516: 'P52. Now about the part of (your/his/her) pension where benefits are based on a formula. (Do you/Does Reference Person) expect to receive benefits from this plan in the future, (are you/is [he/she]) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose your benefits, or what?--SECOND MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1517: 'P52. Now about the part of (your/his/her) pension where benefits are based on a formula. (Do you/Does Reference Person) expect to receive benefits from this plan in the future, (are you/is [he/she]) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose your benefits, or what?--THIRD MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1518: 'P52. Now about the part of (your/his/her) pension where benefits are based on a formula. (Do you/Does Reference Person) expect to receive benefits from this plan in the future, (are you/is [he/she]) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose your benefits, or what?--FOURTH MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1519: 'P52. Now about the part of (your/his/her) pension where benefits are based on a formula. (Do you/Does Reference Person) expect to receive benefits from this plan in the future, (are you/is [he/she]) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose your benefits, or what?--FIFTH MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1520: 'P52. Now about the part of (your/his/her) pension where benefits are based on a formula. (Do you/Does Reference Person) expect to receive benefits from this plan in the future, (are you/is [he/she]) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose your benefits, or what?--SIXTH MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1521: 'P59. How much did that I.R.A. rollover amount to?--SECOND PENSION FROM PREVIOUS EMPLOYER',
    1522: 'P61. At what age (do you/does [he/she]) expect to start receiving (the rest of) (your/his/her) benefits from this plan?--SECOND PENSION FROM PREVIOUS EMPLOYER',
    1523: 'P62. How much (do you/does [he/she]) expect to receive (, either as a percent of [your/his/her] pay when [you/he/she] left that job or as an amount per month or year)? -- AMOUNT FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1524: 'P62. How much (do you/does [he/she]) expect to receive (, either as a percent of [your/his/her] pay when [you/he/she] left that job or as an amount per month or year)?-- TIME UNIT FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1525: 'P62. How much (do you/does [he/she]) expect to receive (as a percent of [your/his/her] pay when [you/he/she] left that job)? --PERCENT OF PAY FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1526: 'P64. When (you/he/she) left that employer, did (you/he/she) transfer (your/his/her) account to a new employer, roll it over into an I.R.A., leave it to accumulate in (your/his/her) old plan, convert it to an annuity or what?--SECOND PENSION FROM PREVIOUS EMPLOYER',
    1527: 'P66. How old (were you/was [he/she]) when (you/he/she) started receiving the benefits from that annuity? (If benefits have not begun, PROBE: At what age will [you/he/she] begin receiving them?)--SECOND PENSION FROM PREVIOUS EMPLOYER',
    1528: 'P67. How much are the annuity benefits per month or year? (If benefits have not begun, PROBE: What will the benefits be once [you/he/she] begin receiving them?)--AMOUNT FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1529: 'P67. How much are the annuity benefits per month or year? (If benefits have not begun, PROBE: What will the benefits be once [you/he/she] begin receiving them?)--TIME UNIT FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1530: "P1. Not including Social Security Railroad Retirement, or I.R.A.s (Individual Retirement Accounts) (are you/is [Spouse/Partner]) participating in a pension or retirement plan through (your/his/her) present job, or through (your/his/her) union? For questions P1-P44pct, current employer's name was pre-loaded and included in the question text.",
    1531: 'P13. What amount or percent of pay (are you/is [he/she]) required to contribute?--AMOUNT',
    1532: "P16. Some pension and retirement plans base benefits on a formula involving age, years of service and salary, often called a defined benefit plan. Some plans, such as a 401K, base benefits on how much money has accumulated in a person's pension or retirement account, often called a defined contribution plan. Other plans use both ways of setting benefits. What type of plan (do you/does [Spouse/Partner]) have? Defined Contribution plans include 401-K 403-B, ESOP, SRA, thrift/savings, stock/profit sharing, and money purchase plans, and target date funds (TDF).",
    1533: 'P32. ([For the part of [your/his/her] pension or retirement plan where benefits are based on a formula,] at/ At) what age (do you/does [he/she]) expect to start receiving retirement benefits from this pension or retirement plan?',
    1534: 'P34. ([For the part of [your/his/her] pension or retirement plan where benefits are based on a formula,] how/ How) much (do you/does [he/she]) expect to receive (either as a percent of [your/his/her] pay at retirement or as an amount per month or year)?--AMOUNT',
    1535: 'P34. ([For the part of [your/his/her] pension or retirement plan where benefits are based on a formula,] how/ How) much (do you/does [he/she]) expect to receive (either as a percent of [your/his/her] pay at retirement or as an amount per month or year)?--TIME UNIT',
    1536: 'P34. ([For the part of [your/his/her] pension or retirement plan where benefits are based on a formula,] how/ How) much (do you/does [he/she]) expect to receive (as a percent of [your/his/her] pay at retirement)?--PERCENT OF PAY',
    1537: 'P42. (In addition to the pension or retirement plan you already mentioned, [do you/does [Spouse/Partner]] / [Do you /Does [Spouse/Partner]] ) have any tax-deferred compensation or savings plans on (your/his/her) present job, such as a "thrift", profit-sharing, or Keogh plan?',
    1538: 'P43. Does (your/his/her) employment make contributions to any such plan for (you/him/her)?',
    1539: 'P44. What amount or percent of pay does (your/his/her) employer contribute?--TIME UNIT',
    1540: 'P44. What percent of pay does (your/his/her) employer contribute?--EMPLOYER CONTRIBUTION (Spouse/Partner)',
    1541: 'P44b. What percent of (your/his/her) contribution does (your/his/her) employer contribute?--EMPLOYEE CONTRIBUTION (Spouse/Partner)',
    1542: 'P45. These next questions are about pensions through a former employer. Aside from I.R.A. (Individual Retirement Account) or Keogh Plans already reported, (do you/does [Spouse/Partner]) have any pensions or retirement plans from previous employers from which (you/he/she) ([have/has] not begun to receive regular benefit payments but) expect(s) to receive benefits?',
    1543: 'P49. How much is in (your/his/her) account now?--FIRST PENSION FROM PREVIOUS EMPLOYER',
    1544: 'P51. How much are the annuity benefits per month or year? (IF benefits have not yet begun, PROBE: What will the benefits be once [you/he/she] begin receiving them?)--AMOUNT FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1545: 'P51. How much are the annuity benefits per month or year?--TIME UNIT FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1546: 'P52. Now about the part of (your/his/her) pension where benefits are based on a formula. (Do you/Does [Spouse/Partner]) expect to receive benefits from this plan in the future, (are you/is [he/she]) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose (your/his/her) benefits, or what? [ENTER ALL THAT APPLY]--FIRST MENTION FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1547: 'P52. Now about the part of (your/his/her) pension where benefits are based on a formula. (Do you/Does [Spouse/Partner]) expect to receive benefits from this plan in the future, (are you/is [he/she]) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose (your/his/her) benefits, or what?--SECOND MENTION FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1548: 'P52. Now about the part of (your/his/her) pension where benefits are based on a formula. (Do you/Does [Spouse/Partner]) expect to receive benefits from this plan in the future, (are you/is [he/she]) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose (your/his/her) benefits, or what?--THIRD MENTION FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1549: 'P52. Now about the part of (your/his/her) pension where benefits are based on a formula. (Do you/Does [Spouse/Partner]) expect to receive benefits from this plan in the future, (are you/is [he/she]) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose (your/his/her) benefits, or what?--FOURTH MENTION FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1550: 'P52. Now about the part of (your/his/her) pension where benefits are based on a formula. (Do you/Does [Spouse/Partner]) expect to receive benefits from this plan in the future, (are you/is [he/she]) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose (your/his/her) benefits, or what?--FIFTH MENTION FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1551: 'P52. Now about the part of (your/his/her) pension where benefits are based on a formula. (Do you/Does [Spouse/Partner]) expect to receive benefits from this plan in the future, (are you/is [he/she]) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose (your/his/her) benefits, or what?--SIXTH MENTION FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1552: 'P53. In what month and year did (you/he/she) start to receive these benefits?--YEAR FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1553: 'P58. What did (you/he/she) do with the money? [ENTER ALL THAT APPLY]--FIRST MENTION FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1554: 'P58. What did (you/he/she) do with the money?--SECOND MENTION FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1555: 'P58. What did (you/he/she) do with the money?--THIRD MENTION FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1556: 'P58. What did (you/he/she) do with the money?--FOURTH MENTION FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1557: 'P58. What did (you/he/she) do with the money?--FIFTH MENTION FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1558: 'P58. What did (you/he/she) do with the money?--SIXTH MENTION FOR FIRST PENSION FROM PREVIOUS EMPLOYER',
    1559: 'P59. How much did that I.R.A. rollover amount to?--FIRST PENSION FROM PREVIOUS EMPLOYER',
    1560: 'P61. At what age (do you/does [he/she]) expect to start receiving the rest of (your/his/her) benefits from this plan?--FIRST PENSION FROM PREVIOUS EMPLOYER',
    1561: 'P62. How much (do you/does [he/she]) expect to receive (, either as a percent of [your/his/her] pay when [you/he/she] left that job or as an amount per month or year)?-- FIRST PENSION FROM PREVIOUS EMPLOYER--AMOUNT',
    1562: 'P62. How much (do you/does [he/she]) expect to receive (, either as a percent of [your/his/her] pay when [you/he/she] left that job or as an amount per month or year)?-- FIRST PENSION FROM PREVIOUS EMPLOYER--TIME UNIT',
    1563: 'P62. How much (do you/does [he/she]) expect to receive (, as a percent of [your/his/her] pay when [you/he/she] left that job)--FIRST PENSION FROM PREVIOUS EMPLOYER',
    1564: 'P63. How much was in (your/his/her) account when (you/he/she) left that employer?--FIRST PENSION FROM PREVIOUS EMPLOYER',
    1565: 'P64. When (you/he/she) left that employer, did (you/he/she) transfer (your/his/her) account to a new employer, roll it over into an I.R.A., leave it to accumulate in (your/his/her) old plan, convert it to an annuity or what?--FIRST PENSION FROM PREVIOUS EMPLOYER',
    1566: 'P65. How much is in (your/his/her) account now?--FIRST PENSION FROM PREVIOUS EMPLOYER',
    1567: 'P66. How old (were you/was [he/she]) when (you/he/she) started receiving the benefits from that annuity? [If benefits have not begun, PROBE: At what age will (you/he/she) begin receiving them?]--FIRST PENSION FROM PREVIOUS EMPLOYER',
    1568: 'P67. How much are the annuity benefits per month or year? [If benefits have not begun, PROBE: What will the benefits be once (you/he/she) begin(s) receiving them?]--FIRST PENSION FROM PREVIOUS EMPLOYER--AMOUNT',
    1569: 'P67. How much are the annuity benefits per month or year? [If benefits have not begun, PROBE: What will the benefits be once (you/he/she) begin(s) receiving them?]--FIRST PENSION FROM PREVIOUS EMPLOYER--TIME UNIT',
    1570: "P69. (Do you/does [he/she]) have any other pensions from a former employer (that you haven't already told me about)?",
    1571: 'P50. How old (were you/was [he/she]) when (you/he/she) started receiving the benefits from that annuity? (IF benefits have not yet begun, PROBE: At what age will [you/he/she] begin receiving them)--SECOND PENSION FROM PREVIOUS EMPLOYER',
    1572: 'P51. How much are the annuity benefits per month or year? (IF benefits have not yet begun, PROBE: What will the benefits be once [you/he/she] begin receiving them?)--AMOUNT',
    1573: 'P52. Now about the part of her pension where benefits are based on a formula. (Do you/Does [Spouse/Partner]) expect to receive benefits from this plan in the future, (are you/is [he/she]) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose (your/his/her) benefits, or what? [ENTER ALL THAT APPLY]--FIRST MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1574: 'P52. Now about the part of her pension where benefits are based on a formula. (Do you/Does [Spouse/Partner]) expect to receive benefits from this plan in the future, (are you/is [he/she]) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose (your/his/her) benefits, or what?--SECOND MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1575: 'P52. Now about the part of her pension where benefits are based on a formula. (Do you/Does [Spouse/Partner]) expect to receive benefits from this plan in the future, (are you/is [he/she]) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose (your/his/her) benefits, or what?--THIRD MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1576: 'P52. Now about the part of her pension where benefits are based on a formula. (Do you/Does [Spouse/Partner]) expect to receive benefits from this plan in the future, (are you/is [he/she]) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose (your/his/her) benefits, or what?--FOURTH MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1577: 'P52. Now about the part of her pension where benefits are based on a formula. (Do you/Does [Spouse/Partner]) expect to receive benefits from this plan in the future, (are you/is [he/she]) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose (your/his/her) benefits, or what?--FIFTH MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1578: 'P52. Now about the part of her pension where benefits are based on a formula. (Do you/Does [Spouse/Partner]) expect to receive benefits from this plan in the future, (are you/is [he/she]) receiving them now, did (you/he/she) get a cash settlement when (you/he/she) left, did (you/he/she) lose (your/his/her) benefits, or what?--SIXTH MENTION FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1579: 'P61. At what age (do you/does [he/she]) expect to start receiving (the rest of [your/his/her]) benefits from this plan?--SECOND PENSION FROM PREVIOUS EMPLOYER',
    1580: 'P62. How much (do you/does [he/she]) expect to receive (, either as a percent of [your/his/her] pay when [you/he/she] left that job or as an amount per month or year)?-- SECOND PENSION--AMOUNT FROM PREVIOUS EMPLOYER',
    1581: 'P62. How much (do you/does [he/she]) expect to receive (, either as a percent of [your/his/her] pay when [you/he/she] left that job or as an amount per month or year)?-- SECOND PENSION FROM PREVIOUS EMPLOYER--TIME UNIT',
    1582: 'P62. How much (do you/does [he/she]) expect to receive (, as a percent of [your/his/her] pay when [you/he/she] left that job)?--SECOND PENSION FROM PREVIOUS EMPLOYER',
    1583: 'P63. How much was in (your/his/her) account when (you/he/she) left that employer?--SECOND PENSION FROM PREVIOUS EMPLOYER',
    1584: 'P67. How much are the annuity benefits per month or year? (If benefits have not begun, PROBE: What will the benefits be once [you/he/she] begin[s] receiving them?)--AMOUNT FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1585: 'P67. How much are the annuity benefits per month or year? (If benefits have not begun, PROBE: What will the benefits be once [you/he/she] begin[s] receiving them?)--TIME UNIT FOR SECOND PENSION FROM PREVIOUS EMPLOYER',
    1586: "Reference Person's Asset Part of Business Income from Unincorporated Businesses in 2016 The income reported here is the asset part of Reference Person's business income in 2016. The Reference Person's asset business income is equal to the Reference Person's total business income if the Reference Person did not put in any work hours at all in any unincorporated businesses. Also see the note at ER71274. All missing data were assigned.",
    1587: 'Reference Person\'s Income from Rent in 2016 The amount here is annualized from questions G25a-G27a. Note: reported amounts in G25a may be split between this variable, for Reference Person, and ER71322, for Spouse/Partner, if G26a2 and/or G26a3 were answered "yes". The values for this variable represent overall income profits or losses. All missing data were assigned.',
    1588: 'Reference Person\'s Income from Dividends in 2016 The amount here is annualized from questions G25b-G27b. Note: reported amounts in G25b may be split between this variable, for Reference Person, and, ER71324, for Spouse/Partner, if G26b2 and/or G26b3 were answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W20d-f. All missing data were assigned.',
    1589: 'Reference Person\'s Income from Interest in 2016 The amount here is annualized from questions G25c-G27c. Note: reported amounts in G25c may be split between this variable, for Reference Person, and, ER71326, for Spouse/Partner, if G26c2 and/or G26c3 were answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W31d-f. All missing data were assigned.',
    1590: "Reference Person's Income from Trust Funds and Royalties in 2016 All missing data were assigned.",
    1591: "Spouse's/Partner's Asset Part of Business Income from Unincorporated Businesses in 2016 The income reported here is asset part of the business income for the Spouse/Partner in 2016. The Spouse's/Partner's asset business income is equal to total business income if Spouse/Partner did not put in any work hours at all for unincorporated businesses. Also see the note at ER71274. All missing data were assigned.",
    1592: 'Spouse\'s/Partner\'s Income from Rent in 2016 The amount here is annualized from questions G25a-G27a. Note: reported amounts in G25a may be split between this variable, for Spouse/Partner, and ER71294, for Reference Person, if G62a2 and/or G26a3 were answered "yes". The values for this variable represent overall income profits or losses. All missing data were assigned.',
    1593: 'Spouse\'s/Partner\'s Income from Dividends in 2016 The amount here is annualized from questions G25b-G27b. Note: reported amounts in G25b may be split between this variable, for Spouse/Partner, and, ER71296, for Reference Person, if G26b2 and/or G26b3 were answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W20d-f. All missing data were assigned.',
    1594: 'Spouse\'s/Partner\'s Income from Interest in 2016 The amount here is annualized from questions G25c-G27c. Note: reported amounts in G25c may be split between this variable, for Spouse/Partner, and, ER71298, for Reference Person, if G26c2 and/or G26c3 were answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W31d-f. All missing data were assigned.',
    1595: "Spouse's/Partner's Income from Trust Funds and Royalties in 2016 All missing data were assigned.",
    1596: "Reference Person's Income from Veterans Administration Pension Payments in 2016 The values for this variable represent Reference Person's Veterans Administration pension income, in 2016, in whole dollars. All missing data were assigned.",
    1597: "Reference Person's Income from Other Retirement Pay and Pensions in 2016 The values for this variable represent Reference Person's income from other retirement pay and pensions, in 2016, in whole dollars. All missing data were assigned.",
    1598: "Reference Person's Income from Annuities. The values for this variable represent Reference Person's income from annuities, in 2016, in whole dollars. All missing data were assigned.",
    1599: "Reference Person's Income from I.R.A.s in 2016 The values for this variable represent Reference Person's income from IRAs, in 2016, in whole dollars. All missing data were assigned.",
    1600: "Reference Person's Other Retirement Income in 2016 The values for this variable represent Reference Person's income from other sources for retirement, in 2016, in whole dollars. All missing data were assigned.",
    1601: "Spouse's/Partner's Income from Veterans Administration Pension Payments in 2016 The values for this variable represent Spouse's/Partner's income from Veterans Administration pension, in 2016, in whole dollars. All missing data were assigned.",
    1602: "Spouse's/Partner's Income from Retirement Pay or Pensions in 2016 The values for this variable represent Spouse's/Partner's income from retirement pay or pensions, in 2016, in whole dollars. All missing data were assigned.",
    1603: "Spouse's/Partner's Income from Annuities in 2016 The values for this variable represent Spouse's/Partner's income from annuities, in 2016, in whole dollars. All missing data were assigned.",
    1604: "Spouse's/Partner's income from I.R.A.s in 2016. The values for this variable represent Spouse's/Partner's income from IRAs, in 2016, in whole dollars. All missing data were assigned.",
    1605: "Spouse's/Partner's Income from Other Retirement in 2016 The values for this variable represent Spouse's/Partner's income from other retirement, in 2016, in whole dollars. All missing data were assigned.",
    1606: 'Total Asset Income of All Other FU Members in FU during 2016--NOT PRORATED The values for this variable represent the asset income of all other FU members in the FU in 2016. Some or all of this amount may have been imputed. The amount represented by this variable is included in the total taxable income of others (ER71398). All missing data were assigned.',
    1607: 'Total Veterans Administration Pension(s) of All Other FU Members in FU in 2016--NOT PRORATED The values for this variable represent the Veterans Administration Pension income of all other FU members in the FU in 2016 in whole dollars. Some or all of this amount may have been imputed. See the following accuracy variable for further information. All missing data were assigned.',
    1608: 'Total Other Retirement, Pensions, and Annuities of All Other FU Members in FU during 2016- -NOT PRORATED The values for this variable represent the other retirement, pension, and annuities income of all other FU members in the FU in 2016 in whole dollars. Some or all of this amount may have been imputed. See the following accuracy variable for further information. All missing data were assigned.',
    1609: '2019 FAMILY INTERVIEW (ID) NUMBER',
    1610: 'G25a. Did (you/Reference Person) receive any (other) income in 2018 from rent?',
    1611: 'G25b. (Did [you/Reference Person] receive any other income in 2018...) From dividends?',
    1612: 'G25c. (Did [you/Reference Person] receive any other income in 2018...) From interest?',
    1613: 'G25d. (Did [you/Reference Person] receive any other income in 2018...) From trust funds and royalties?',
    1614: "G37a. Did (you/Reference Person) receive any income in 2018 from the Veterans Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?--SERVICEMEN'S/WIDOW'S/SURVIVOR'S PENSION",
    1615: "G37a. Did (you/Reference Person) receive any income in 2018 from the Veterans Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?--SERVICE DISABILITY",
    1616: "G37a. Did (you/Reference Person) receive any income in 2018 from the Veterans Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?--GI BILL",
    1617: "G37a. Did (you/Reference Person) receive any income in 2018 from the Veterans Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?--OTHER",
    1618: 'G38. How much was the total amount? (2+ VA INCOMES: Please include all amounts from all types of VA [Veterans Administration] income [you/he/she] received in 2018.)--AMOUNT',
    1619: 'G38. How much was the total amount? (2+ VA INCOMES: Please include all amounts from all types of VA [Veterans Administration] income [you/he/she] received in 2018.)--TIME UNIT',
    1620: 'G40a. Did (you/Reference Person) receive any income in 2018 from other retirement pay, pensions, I.R.A.s (Individual Retirement Account), or annuities?--RETIREMENT PAY OR PENSIONS',
    1621: 'G40b. Did (you/Reference Person) receive any income in 2018 from other retirement pay, pensions, I.R.A.s (Individual Retirement Account), or annuities?--ANNUITIES',
    1622: 'G40C. Did (you/Reference Person) receive any income in 2018 from other retirement pay, pensions, I.R.A.s (Individual Retirement Account), or annuities?--OTHER SOURCES OF RETIREMENT',
    1623: 'G40d. Did (you/Reference Person) receive any income in 2018 from other retirement pay, pensions, I.R.A.s (Individual Retirement Account), or annuities?--I.R.A.s (INDIVIDUAL RETIREMENT ACCOUNT)',
    1624: 'G25a. Did (you/Spouse/Partner) receive any (other) income in 2018 from rent?',
    1625: 'G25b. (Did [you/Spouse/Partner] receive any other income in 2018...) From dividends?',
    1626: 'G25c. (Did [you/Spouse/Partner] receive any other income in 2018...) From interest?',
    1627: 'G25d. (Did [you/Spouse/Partner] receive any other income in 2018...) From trust funds and royalties?',
    1628: "G37a. Did (you/Spouse/Partner) receive any income in 2018 from the Veterans Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?-- SERVICEMEN'S/WIDOW'S/SURVIVOR'S PENSION",
    1629: "G37a. Did (you/Spouse/Partner) receive any income in 2018 from the Veterans Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?-- SERVICE DISABILITY",
    1630: "G37a. Did (you/Spouse/Partner) receive any income in 2018 from the Veterans Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?-- GI BILL",
    1631: "G37a. Did (you/Spouse/Partner) receive any income in 2018 from the Veterans Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?-- OTHER",
    1632: 'G40a. Did (you/Spouse/Partner) receive any income in 2018 from other retirement pay, pensions, I.R.A.s (Individual Retirement Account) or annuities?--RETIREMENT PAY OR PENSIONS',
    1633: 'G40b. Did (you/Spouse/Partner) receive any income in 2018 from other retirement pay, pensions, I.R.A.s (Individual Retirement Account) or annuities?--ANNUITIES',
    1634: 'G40c. Did (you/Spouse/Partner) receive any income in 2018 from other retirement pay, pensions, I.R.A.s (Individual Retirement Account) or annuities?--OTHER RETIREMENT INCOME',
    1635: 'G40d. Did (you/Spouse/Partner) receive any income in 2018 from other retirement pay, pensions, I.R.A.s (Individual Retirement Account) or annuities?--I.R.A.s (INDIVIDUAL RETIREMENT ACCOUNT)',
    1636: 'W20e. (For both you and [Spouse/Partner]/For both you and Reference Person), how much in dividends did (you/he/she) receive altogether in 2018?--AMOUNT',
    1637: 'W20e. (For both you and [Spouse/Partner]/For both you and Reference Person), how much in dividends did (you/he/she) receive altogether in 2018--TIME UNIT',
    1638: 'W31e. (For both you and [Spouse/Partner]/For both you and Reference Person), how much interest did you earn altogether in 2018?--AMOUNT',
    1639: 'W31e. (For both you and [Spouse/Partner]/For both you and Reference Person), how much interest did you receive altogether in 2018?--TIME UNIT',
    1640: 'W43. These next questions are about changes in your wealth during the last two years. In these questions, when I refer to you I mean you and any family members living with you during that time. Since January 2017, did you (or anyone in your family living there) put aside money in any private annuities or I.R.A.s (Individual Retirement Account)?',
    1641: 'W48. (Since January 2017, did you [or anyone in your family living there]) cash in any part of a pension, private annuity, or I.R.A. (Individual Retirement Account)?',
    1642: 'P16. Some pension and retirement plans base benefits on a formula involving age, years of service and salary. Other plans, such as a 401K, base benefits on how much money has accumulated in a person’s pension or retirement account. And some plans use both ways of setting benefits. What type of plan (do you/does Reference Person) have (through [EMPLOYER NAME])? Defined Contribution plans include 401-K 403-B, ESOP, SRA, thrift/savings, stock/profit sharing, and money purchase plans, and target date funds (TDF).',
    1643: 'P43. Does (your/his/her) employmer make contributions to any such plan for (you/him/her)?',
    1644: "P46. What type of plan was this second pension or retirement plan? One that bases benefits on a formula formula involving age, years of service and salary, or one that bases benefits on how much money has accumulated in a person's pension or retirement account, such as a 401K?)--FIRST PENSION FROM PREVIOUS EMPLOYER Defined contribution plans include 401-K, 403-B, ESOP, SRA, thrift/savings, stock/profit sharing, and money purchase plans, and target date funds (TDF).",
    1645: "P46. I would like to know what type of plan this was. (One that bases benefits on a formula formula involving age, years of service and salary, or one that bases benefits on how much money has accumulated in a person's pension or retirement account, such as a 401K?)--SECOND PENSION FROM PREVIOUS EMPLOYER Defined contribution plans include 401-K, 403-B, ESOP, SRA, thrift/savings, stock/profit sharing, and money purchase plans, and target date funds (TDF).",
    1646: 'P16. Some pension and retirement plans base benefits on a formula involving age, years of service and salary. Other plans, such as a 401K, base benefits on how much money has accumulated in a person’s pension or retirement account. And some plans use both ways of setting benefits. What type of plan (do you/does [Spouse/Partner]) have (through [EMPLOYER NAME])? Defined Contribution plans include 401-K 403-B, ESOP, SRA, thrift/savings, stock/profit sharing, and money purchase plans, and target date funds (TDF).',
    1647: 'P42. (In addition to the pension or retirement plan you already mentioned, [do you/does [Spouse/Partner]] / [Do you /Does [Spouse/Partner]] ) have any tax-deferred compensation or savings plans on on (your/his/her) present job, such as a "thrift", profit-sharing, or Keogh plan?',
    1648: "P46. What type of plan was this second pension or retirement plan? One that bases benefits on a formula formula involving age, years of service and salary, or one that bases benefits on how much money has accumulated in a person's pension or retirement account, such as a 401K?--FIRST PENSION FROM PREVIOUS EMPLOYER Defined contribution plans include 401-K, 403-B, ESOP, SRA, thrift/savings, stock/profit sharing, and money purchase plans, and target date funds (TDF).",
    1649: "Reference Person's Asset Part of Business Income from Unincorporated Businesses in 2018 The income reported here is the asset part of Reference Person's business income in 2018. The Reference Person's asset business income is equal to the Reference Person's total business income if the Reference Person did not put in any work hours at all in any unincorporated businesses. Also see the note at ER77296. All missing data were assigned.",
    1650: 'Reference Person\'s Income from Rent in 2018 The amount here is annualized from questions G25a-G27a. Note: reported amounts in G25a may be split between this variable, for Reference Person, and ER77344, for Spouse/Partner, if G26a2 and/or G26a3 were answered "yes". The values for this variable represent overall income profits or losses. All missing data were assigned.',
    1651: 'Reference Person\'s Income from Dividends in 2018 The amount here is annualized from questions G25b-G27b. Note: reported amounts in G25b may be split between this variable, for Reference Person, and, ER77346, for Spouse/Partner, if G26b2 and/or G26b3 were answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W20d-f. All missing data were assigned.',
    1652: 'Reference Person\'s Income from Interest in 2018 The amount here is annualized from questions G25c-G27c. Note: reported amounts in G25c may be split between this variable, for Reference Person, and, ER77348, for Spouse/Partner, if G26c2 and/or G26c3 were answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W31d-f. All missing data were assigned.',
    1653: "Reference Person's Income from Trust Funds and Royalties in 2018 All missing data were assigned.",
    1654: "Spouse's/Partner's Asset Part of Business Income from Unincorporated Businesses in 2018 The income reported here is asset part of the business income for the Spouse/Partner in 2018. The Spouse's/Partner's asset business income is equal to total business income if Spouse/Partner did not put in any work hours at all for unincorporated businesses. Also see the note at ER77296. All missing data were assigned.",
    1655: 'Spouse\'s/Partner\'s Income from Rent in 2018 The amount here is annualized from questions G25a-G27a. Note: reported amounts in G25a may be split between this variable, for Spouse/Partner, and ER77316, for Reference Person, if G62a2 and/or G26a3 were answered "yes". The values for this variable represent overall income profits or losses. All missing data were assigned.',
    1656: 'Spouse\'s/Partner\'s Income from Dividends in 2018 The amount here is annualized from questions G25b-G27b. Note: reported amounts in G25b may be split between this variable, for Spouse/Partner, and, ER77318, for Reference Person, if G26b2 and/or G26b3 were answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W20d-f. All missing data were assigned.',
    1657: 'Spouse\'s/Partner\'s Income from Interest in 2018 The amount here is annualized from questions G25c-G27c. Note: reported amounts in G25c may be split between this variable, for Spouse/Partner, and, ER77320, for Reference Person, if G26c2 and/or G26c3 were answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W31d-f. All missing data were assigned.',
    1658: "Spouse's/Partner's Income from Trust Funds and Royalties in 2018 All missing data were assigned.",
    1659: "Reference Person's Income from Veterans Administration Pension Payments in 2018 The values for this variable represent Reference Person's Veterans Administration pension income, in 2018, in whole dollars. All missing data were assigned.",
    1660: "Reference Person's Income from Other Retirement Pay and Pensions in 2018 The values for this variable represent Reference Person's income from other retirement pay and pensions, in 2018, in whole dollars. All missing data were assigned.",
    1661: "Reference Person's Income from Annuities. The values for this variable represent Reference Person's income from annuities, in 2018, in whole dollars. All missing data were assigned.",
    1662: "Reference Person's Income from I.R.A.s in 2018 The values for this variable represent Reference Person's income from IRAs, in 2018, in whole dollars. All missing data were assigned.",
    1663: "Reference Person's Other Retirement Income in 2018 The values for this variable represent Reference Person's income from other sources for retirement, in 2018, in whole dollars. All missing data were assigned.",
    1664: "Spouse's/Partner's Income from Veterans Administration Pension Payments in 2018 The values for this variable represent Spouse's/Partner's income from Veterans Administration pension, in 2018, in whole dollars. All missing data were assigned.",
    1665: "Spouse's/Partner's Income from Retirement Pay or Pensions in 2018 The values for this variable represent Spouse's/Partner's income from retirement pay or pensions, in 2018, in whole dollars. All missing data were assigned.",
    1666: "Spouse's/Partner's Income from Annuities in 2018 The values for this variable represent Spouse's/Partner's income from annuities, in 2018, in whole dollars. All missing data were assigned.",
    1667: "Spouse's/Partner's income from I.R.A.s in 2018. The values for this variable represent Spouse's/Partner's income from IRAs, in 2018, in whole dollars. All missing data were assigned.",
    1668: "Spouse's/Partner's Income from Other Retirement in 2018 The values for this variable represent Spouse's/Partner's income from other retirement, in 2018, in whole dollars. All missing data were assigned.",
    1669: 'Total Asset Income of All Other FU Members in FU during 2018--NOT PRORATED The values for this variable represent the asset income of all other FU members in the FU in 2018. Some or all of this amount may have been imputed. The amount represented by this variable is included in the total taxable income of others (ER77420). All missing data were assigned.',
    1670: 'Total Veterans Administration Pension(s) of All Other FU Members in FU in 2018--NOT PRORATED The values for this variable represent the Veterans Administration Pension income of all other FU members in the FU in 2018 in whole dollars. Some or all of this amount may have been imputed. See the following accuracy variable for further information. All missing data were assigned.',
    1671: 'Total Other Retirement, Pensions, and Annuities of All Other FU Members in FU during 2018- -NOT PRORATED The values for this variable represent the other retirement, pension, and annuities income of all other FU members in the FU in 2018 in whole dollars. Some or all of this amount may have been imputed. See the following accuracy variable for further information. All missing data were assigned.',
    1672: '2021 FAMILY INTERVIEW (ID) NUMBER',
    1673: 'G25a. Did (you/Reference Person) receive any (other) income in 2020 from rent?',
    1674: 'G25b. (Did [you/Reference Person] receive any other income in 2020...) From dividends?',
    1675: 'G25c. (Did [you/Reference Person] receive any other income in 2020...) From interest?',
    1676: 'G25d. (Did [you/Reference Person] receive any other income in 2020...) From trust funds and royalties?',
    1677: "G37a. Did (you/Reference Person) receive any income in 2020 from the Veterans Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?--SERVICEMEN'S/WIDOW'S/SURVIVOR'S PENSION",
    1678: "G37a. Did (you/Reference Person) receive any income in 2020 from the Veterans Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?--SERVICE DISABILITY",
    1679: "G37a. Did (you/Reference Person) receive any income in 2020 from the Veterans Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?--GI BILL",
    1680: "G37a. Did (you/Reference Person) receive any income in 2020 from the Veterans Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?--OTHER",
    1681: 'G38. How much was the total amount? (2+ VA INCOMES: Please include all amounts from all types of VA [Veterans Administration] income [you/he/she] received in 2020.)--AMOUNT',
    1682: 'G38. How much was the total amount? (2+ VA INCOMES: Please include all amounts from all types of VA [Veterans Administration] income [you/he/she] received in 2020.)--TIME UNIT',
    1683: 'G40a. Did (you/Reference Person) receive any income in 2020 from other retirement pay, pensions, I.R.A.s (Individual Retirement Account), or annuities?--RETIREMENT PAY OR PENSIONS',
    1684: 'G40b. Did (you/Reference Person) receive any income in 2020 from other retirement pay, pensions, I.R.A.s (Individual Retirement Account), or annuities?--ANNUITIES',
    1685: 'G40C. Did (you/Reference Person) receive any income in 2020 from other retirement pay, pensions, I.R.A.s (Individual Retirement Account), or annuities?--OTHER SOURCES OF RETIREMENT',
    1686: 'G40d. Did (you/Reference Person) receive any income in 2020 from other retirement pay, pensions, I.R.A.s (Individual Retirement Account), or annuities?--I.R.A.s (INDIVIDUAL RETIREMENT ACCOUNT)',
    1687: 'G25a. Did (you/Spouse/Partner) receive any (other) income in 2020 from rent?',
    1688: 'G25b. (Did [you/Spouse/Partner] receive any other income in 2020...) From dividends?',
    1689: 'G25c. (Did [you/Spouse/Partner] receive any other income in 2020...) From interest?',
    1690: 'G25d. (Did [you/Spouse/Partner] receive any other income in 2020...) From trust funds and royalties?',
    1691: "G37a. Did (you/Spouse/Partner) receive any income in 2020 from the Veterans Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?-- SERVICEMEN'S/WIDOW'S/SURVIVOR'S PENSION",
    1692: "G37a. Did (you/Spouse/Partner) receive any income in 2020 from the Veterans Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?-- SERVICE DISABILITY",
    1693: "G37a. Did (you/Spouse/Partner) receive any income in 2020 from the Veterans Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?-- GI BILL",
    1694: "G37a. Did (you/Spouse/Partner) receive any income in 2020 from the Veterans Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?-- OTHER",
    1695: 'G40a. Did (you/Spouse/Partner) receive any income in 2020 from other retirement pay, pensions, I.R.A.s (Individual Retirement Account) or annuities?--RETIREMENT PAY OR PENSIONS',
    1696: 'G40b. Did (you/Spouse/Partner) receive any income in 2020 from other retirement pay, pensions, I.R.A.s (Individual Retirement Account) or annuities?--ANNUITIES',
    1697: 'G40c. Did (you/Spouse/Partner) receive any income in 2020 from other retirement pay, pensions, I.R.A.s (Individual Retirement Account) or annuities?--OTHER RETIREMENT INCOME',
    1698: 'G40d. Did (you/Spouse/Partner) receive any income in 2020 from other retirement pay, pensions, I.R.A.s (Individual Retirement Account) or annuities?--I.R.A.s (INDIVIDUAL RETIREMENT ACCOUNT)',
    1699: 'W20e. (For both you and [Spouse/Partner]/For both you and Reference Person), how much in dividends did (you/he/she) receive altogether in 2020?--AMOUNT',
    1700: 'W20e. (For both you and [Spouse/Partner]/For both you and Reference Person), how much in dividends did (you/he/she) receive altogether in 2020--TIME UNIT',
    1701: 'W31e. (For both you and [Spouse/Partner]/For both you and Reference Person), how much interest did you earn altogether in 2020?--AMOUNT',
    1702: 'W31e. (For both you and [Spouse/Partner]/For both you and Reference Person), how much interest did you receive altogether in 2020?--TIME UNIT',
    1703: 'W43. These next questions are about changes in your wealth during the last two years. In these questions, when I refer to you I mean you and any family members living with you during that time. Since January 2019, did you (or anyone in your family living there) put aside money in any private annuities or I.R.A.s (Individual Retirement Account)?',
    1704: 'W48. (Since January 2019, did you [or anyone in your family living there]) cash in any part of a pension, private annuity, or I.R.A. (Individual Retirement Account)?',
    1705: "P46. What type of plan was this second pension or retirement plan? One that bases benefits on a formula involving age, years of service and salary, or one that bases benefits on how much money has accumulated in a person's pension or retirement account, such as a 401K?)--FIRST PENSION FROM PREVIOUS EMPLOYER Please refer to the note about missing values of DK and NA;refused at the Release number (ER78001) We have corrected the data for values of DK and NA; refused values at this particular variable as pathing is different for each option. Defined contribution plans include 401-K, 403-B, ESOP, SRA, thrift/savings, stock/profit sharing, and money purchase plans, and target date funds (TDF).",
    1706: "P46. I would like to know what type of plan this was. (One that bases benefits on a formula involving age, years of service and salary, or one that bases benefits on how much money has accumulated in a person's pension or retirement account, such as a 401K?)--SECOND PENSION FROM PREVIOUS EMPLOYER Please refer to the note about missing values of DK and NA;refused at the Release number (ER78001) We have corrected the data for values of DK and NA; refused values at this particular variable as pathing is different for each option. Defined contribution plans include 401-K, 403-B, ESOP, SRA, thrift/savings, stock/profit sharing, and money purchase plans, and target date funds (TDF).",
    1707: "P46. What type of plan was this second pension or retirement plan? One that bases benefits on a formula involving age, years of service and salary, or one that bases benefits on how much money has accumulated in a person's pension or retirement account, such as a 401K?--FIRST PENSION FROM PREVIOUS EMPLOYER Please refer to the note about missing values of DK and NA;refused at the Release number (ER78001) We have corrected the data for values of DK and NA; refused values at this particular variable as pathing is different for each option. Defined contribution plans include 401-K, 403-B, ESOP, SRA, thrift/savings, stock/profit sharing, and money purchase plans, and target date funds (TDF).",
    1708: "Reference Person's Asset Part of Business Income from Unincorporated Businesses in 2020 The income reported here is the asset part of Reference Person's business income in 2020. The Reference Person's asset business income is equal to the Reference Person's total business income if the Reference Person did not put in any work hours at all in any unincorporated businesses. Also see the note at ER81623. All missing data were assigned.",
    1709: 'Reference Person\'s Income from Rent in 2020 The amount here is annualized from questions G25a-G27a. Note: reported amounts in G25a may be split between this variable, for Reference Person, and ER81671, for Spouse/Partner, if G26a2 and/or G26a3 were answered "yes". The values for this variable represent overall income profits or losses. All missing data were assigned.',
    1710: 'Reference Person\'s Income from Dividends in 2020 The amount here is annualized from questions G25b-G27b. Note: reported amounts in G25b may be split between this variable, for Reference Person, and, ER81673, for Spouse/Partner, if G26b2 and/or G26b3 were answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W20d-f. All missing data were assigned.',
    1711: 'Reference Person\'s Income from Interest in 2020 The amount here is annualized from questions G25c-G27c. Note: reported amounts in G25c may be split between this variable, for Reference Person, and, ER81675, for Spouse/Partner, if G26c2 and/or G26c3 were answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W31d-f. All missing data were assigned.',
    1712: "Reference Person's Income from Trust Funds and Royalties in 2020 All missing data were assigned.",
    1713: "Spouse's/Partner's Asset Part of Business Income from Unincorporated Businesses in 2020 The income reported here is asset part of the business income for the Spouse/Partner in 2020. The Spouse's/Partner's asset business income is equal to total business income if Spouse/Partner did not put in any work hours at all for unincorporated businesses. Also see the note at ER81623. All missing data were assigned.",
    1714: 'Spouse\'s/Partner\'s Income from Rent in 2020 The amount here is annualized from questions G25a-G27a. Note: reported amounts in G25a may be split between this variable, for Spouse/Partner, and ER81643, for Reference Person, if G62a2 and/or G26a3 were answered "yes". The values for this variable represent overall income profits or losses. All missing data were assigned.',
    1715: 'Spouse\'s/Partner\'s Income from Dividends in 2020 The amount here is annualized from questions G25b-G27b. Note: reported amounts in G25b may be split between this variable, for Spouse/Partner, and, ER81645, for Reference Person, if G26b2 and/or G26b3 were answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W20d-f. All missing data were assigned.',
    1716: 'Spouse\'s/Partner\'s Income from Interest in 2020 The amount here is annualized from questions G25c-G27c. Note: reported amounts in G25c may be split between this variable, for Spouse/Partner, and, ER81647, for Reference Person, if G26c2 and/or G26c3 were answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W31d-f. All missing data were assigned.',
    1717: "Spouse's/Partner's Income from Trust Funds and Royalties in 2020 All missing data were assigned.",
    1718: "Reference Person's Income from Veterans Administration Pension Payments in 2020 The values for this variable represent Reference Person's Veterans Administration pension income, in 2020, in whole dollars. All missing data were assigned.",
    1719: "Reference Person's Income from Other Retirement Pay and Pensions in 2020 The values for this variable represent Reference Person's income from other retirement pay and pensions, in 2020, in whole dollars. All missing data were assigned.",
    1720: "Reference Person's Income from Annuities. The values for this variable represent Reference Person's income from annuities, in 2020, in whole dollars. All missing data were assigned.",
    1721: "Reference Person's Income from I.R.A.s in 2020 The values for this variable represent Reference Person's income from IRAs, in 2020, in whole dollars. All missing data were assigned.",
    1722: "Reference Person's Other Retirement Income in 2020 The values for this variable represent Reference Person's income from other sources for retirement, in 2020, in whole dollars. All missing data were assigned.",
    1723: "Spouse's/Partner's Income from Veterans Administration Pension Payments in 2020 The values for this variable represent Spouse's/Partner's income from Veterans Administration pension, in 2020, in whole dollars. All missing data were assigned.",
    1724: "Spouse's/Partner's Income from Retirement Pay or Pensions in 2020 The values for this variable represent Spouse's/Partner's income from retirement pay or pensions, in 2020, in whole dollars. All missing data were assigned.",
    1725: "Spouse's/Partner's Income from Annuities in 2020 The values for this variable represent Spouse's/Partner's income from annuities, in 2020, in whole dollars. All missing data were assigned.",
    1726: "Spouse's/Partner's income from I.R.A.s in 2020. The values for this variable represent Spouse's/Partner's income from IRAs, in 2020, in whole dollars. All missing data were assigned.",
    1727: "Spouse's/Partner's Income from Other Retirement in 2020 The values for this variable represent Spouse's/Partner's income from other retirement, in 2020, in whole dollars. All missing data were assigned.",
    1728: 'Total Asset Income of All Other FU Members in FU during 2020--NOT PRORATED The values for this variable represent the asset income of all other FU members in the FU in 2020. Some or all of this amount may have been imputed. The amount represented by this variable is included in the total taxable income of others (ER81747). All missing data were assigned.',
    1729: 'Total Veterans Administration Pension(s) of All Other FU Members in FU in 2020--NOT PRORATED The values for this variable represent the Veterans Administration Pension income of all other FU members in the FU in 2020 in whole dollars. Some or all of this amount may have been imputed. See the following accuracy variable for further information. All missing data were assigned.',
    1730: 'Total Other Retirement, Pensions, and Annuities of All Other FU Members in FU during 2020- -NOT PRORATED The values for this variable represent the other retirement, pension, and annuities income of all other FU members in the FU in 2020 in whole dollars. Some or all of this amount may have been imputed. See the following accuracy variable for further information. All missing data were assigned.',
    1731: '2023 FAMILY INTERVIEW (ID) NUMBER',
    1732: 'G25a. Did (you/Reference Person) receive any (other) income in 2022 from rent?',
    1733: 'G25b. (Did [you/Reference Person] receive any other income in 2022...) From dividends?',
    1734: 'G25c. (Did [you/Reference Person] receive any other income in 2022...) From interest?',
    1735: 'G25d. (Did [you/Reference Person] receive any other income in 2022...) From trust funds and royalties?',
    1736: "G37a. Did (you/Reference Person) receive any income in 2022 from the Veterans Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?--SERVICEMEN'S/WIDOW'S/SURVIVOR'S PENSION",
    1737: "G37a. Did (you/Reference Person) receive any income in 2022 from the Veterans Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?--SERVICE DISABILITY",
    1738: "G37a. Did (you/Reference Person) receive any income in 2022 from the Veterans Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?--GI BILL",
    1739: "G37a. Did (you/Reference Person) receive any income in 2022 from the Veterans Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?--OTHER",
    1740: 'G38. How much was the total amount? (2+ VA INCOMES: Please include all amounts from all types of VA [Veterans Administration] income [you/he/she] received in 2022.)--AMOUNT',
    1741: 'G38. How much was the total amount? (2+ VA INCOMES: Please include all amounts from all types of VA [Veterans Administration] income [you/he/she] received in 2022.)--TIME UNIT',
    1742: 'G40a. Did (you/Reference Person) receive any income in 2022 from other retirement pay, pensions, I.R.A.s (Individual Retirement Account), or annuities?--RETIREMENT PAY OR PENSIONS',
    1743: 'G40b. Did (you/Reference Person) receive any income in 2022 from other retirement pay, pensions, I.R.A.s (Individual Retirement Account), or annuities?--ANNUITIES',
    1744: 'G40C. Did (you/Reference Person) receive any income in 2022 from other retirement pay, pensions, I.R.A.s (Individual Retirement Account), or annuities?--OTHER SOURCES OF RETIREMENT',
    1745: 'G40d. Did (you/Reference Person) receive any income in 2022 from other retirement pay, pensions, I.R.A.s (Individual Retirement Account), or annuities?--I.R.A.s (INDIVIDUAL RETIREMENT ACCOUNT)',
    1746: 'G25a. Did (you/Spouse/Partner) receive any (other) income in 2022 from rent?',
    1747: 'G25b. (Did [you/Spouse/Partner] receive any other income in 2022...) From dividends?',
    1748: 'G25c. (Did [you/Spouse/Partner] receive any other income in 2022...) From interest?',
    1749: 'G25d. (Did [you/Spouse/Partner] receive any other income in 2022...) From trust funds and royalties?',
    1750: "G37a. Did (you/Spouse/Partner) receive any income in 2022 from the Veterans Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?-- SERVICEMEN'S/WIDOW'S/SURVIVOR'S PENSION",
    1751: "G37a. Did (you/Spouse/Partner) receive any income in 2022 from the Veterans Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?-- SERVICE DISABILITY",
    1752: "G37a. Did (you/Spouse/Partner) receive any income in 2022 from the Veterans Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?-- GI BILL",
    1753: "G37a. Did (you/Spouse/Partner) receive any income in 2022 from the Veterans Administration for a servicemen's, widow's, or survivor's pension, service disability, or the GI bill?-- OTHER",
    1754: 'G40a. Did (you/Spouse/Partner) receive any income in 2022 from other retirement pay, pensions, I.R.A.s (Individual Retirement Account) or annuities?--RETIREMENT PAY OR PENSIONS',
    1755: 'G40b. Did (you/Spouse/Partner) receive any income in 2022 from other retirement pay, pensions, I.R.A.s (Individual Retirement Account) or annuities?--ANNUITIES',
    1756: 'G40c. Did (you/Spouse/Partner) receive any income in 2022 from other retirement pay, pensions, I.R.A.s (Individual Retirement Account) or annuities?--OTHER RETIREMENT INCOME',
    1757: 'G40d. Did (you/Spouse/Partner) receive any income in 2022 from other retirement pay, pensions, I.R.A.s (Individual Retirement Account) or annuities?--I.R.A.s (INDIVIDUAL RETIREMENT ACCOUNT)',
    1758: 'W20e. (For both you and [Spouse/Partner]/For both you and Reference Person), how much in dividends did (you/he/she) receive altogether in 2022?--AMOUNT',
    1759: 'W20e. (For both you and [Spouse/Partner]/For both you and Reference Person), how much in dividends did (you/he/she) receive altogether in 2022--TIME UNIT',
    1760: 'W31e. (For both you and [Spouse/Partner]/For both you and Reference Person), how much interest did you earn altogether in 2022?--AMOUNT',
    1761: 'W31e. (For both you and [Spouse/Partner]/For both you and Reference Person), how much interest did you receive altogether in 2022?--TIME UNIT',
    1762: 'W43. These next questions are about changes in your wealth during the last two years. In these questions, when I refer to you I mean you and any family members living with you during that time. Since January 2021, did you (or anyone in your family living there) put aside money in any private annuities or I.R.A.s (Individual Retirement Account)?',
    1763: 'W48. (Since January 2021, did you [or anyone in your family living there]) cash in any part of a pension, private annuity, or I.R.A. (Individual Retirement Account)?',
    1764: "P46. What type of plan was this second pension or retirement plan? One that bases benefits on a formula involving age, years of service and salary, or one that bases benefits on how much money has accumulated in a person's pension or retirement account, such as a 401K?)--FIRST PENSION FROM PREVIOUS EMPLOYER Please refer to the note about missing values of DK and NA;refused at the Release number (ER82001) We have corrected the data for values of DK and NA; refused values at this particular variable as pathing is different for each option. Defined contribution plans include 401-K, 403-B, ESOP, SRA, thrift/savings, stock/profit sharing, and money purchase plans, and target date funds (TDF).",
    1765: "P46. I would like to know what type of plan this was. (One that bases benefits on a formula involving age, years of service and salary, or one that bases benefits on how much money has accumulated in a person's pension or retirement account, such as a 401K?)--SECOND PENSION FROM PREVIOUS EMPLOYER Please refer to the note about missing values of DK and NA;refused at the Release number (ER82001) We have corrected the data for values of DK and NA; refused values at this particular variable as pathing is different for each option. Defined contribution plans include 401-K, 403-B, ESOP, SRA, thrift/savings, stock/profit sharing, and money purchase plans, and target date funds (TDF).",
    1766: "P46. What type of plan was this second pension or retirement plan? One that bases benefits on a formula involving age, years of service and salary, or one that bases benefits on how much money has accumulated in a person's pension or retirement account, such as a 401K?--FIRST PENSION FROM PREVIOUS EMPLOYER Please refer to the note about missing values of DK and NA;refused at the Release number (ER82001) We have corrected the data for values of DK and NA; refused values at this particular variable as pathing is different for each option. Defined contribution plans include 401-K, 403-B, ESOP, SRA, thrift/savings, stock/profit sharing, and money purchase plans, and target date funds (TDF).",
    1767: "Reference Person's Asset Part of Business Income from Unincorporated Businesses in 2022 The income reported here is the asset part of Reference Person's business income in 2022. The Reference Person's asset business income is equal to the Reference Person's total business income if the Reference Person did not put in any work hours at all in any unincorporated businesses. Also see the note at ER85477. All missing data were assigned.",
    1768: 'Reference Person\'s Income from Rent in 2022 The amount here is annualized from questions G25a-G27a. Note: reported amounts in G25a may be split between this variable, for Reference Person, and ER85525, for Spouse/Partner, if G26a2 and/or G26a3 were answered "yes". The values for this variable represent overall income profits or losses. All missing data were assigned.',
    1769: 'Reference Person\'s Income from Dividends in 2022 The amount here is annualized from questions G25b-G27b. Note: reported amounts in G25b may be split between this variable, for Reference Person, and, ER85527, for Spouse/Partner, if G26b2 and/or G26b3 were answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W20d-f. All missing data were assigned.',
    1770: 'Reference Person\'s Income from Interest in 2022 The amount here is annualized from questions G25c-G27c. Note: reported amounts in G25c may be split between this variable, for Reference Person, and, ER85529, for Spouse/Partner, if G26c2 and/or G26c3 were answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W31d-f. All missing data were assigned.',
    1771: "Reference Person's Income from Trust Funds and Royalties in 2022 All missing data were assigned.",
    1772: "Spouse's/Partner's Asset Part of Business Income from Unincorporated Businesses in 2022 The income reported here is asset part of the business income for the Spouse/Partner in 2022. The Spouse's/Partner's asset business income is equal to total business income if Spouse/Partner did not put in any work hours at all for unincorporated businesses. Also see the note at ER85477. All missing data were assigned.",
    1773: 'Spouse\'s/Partner\'s Income from Rent in 2022 The amount here is annualized from questions G25a-G27a. Note: reported amounts in G25a may be split between this variable, for Spouse/Partner, and ER85497, for Reference Person, if G62a2 and/or G26a3 were answered "yes". The values for this variable represent overall income profits or losses. All missing data were assigned.',
    1774: 'Spouse\'s/Partner\'s Income from Dividends in 2022 The amount here is annualized from questions G25b-G27b. Note: reported amounts in G25b may be split between this variable, for Spouse/Partner, and, ER85499, for Reference Person, if G26b2 and/or G26b3 were answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W20d-f. All missing data were assigned.',
    1775: 'Spouse\'s/Partner\'s Income from Interest in 2022 The amount here is annualized from questions G25c-G27c. Note: reported amounts in G25c may be split between this variable, for Spouse/Partner, and, ER85501, for Reference Person, if G26c2 and/or G26c3 were answered "yes". In addition, values for this variable may have been modified if the respondent reported a revised amount at W31d-f. All missing data were assigned.',
    1776: "Spouse's/Partner's Income from Trust Funds and Royalties in 2022 All missing data were assigned.",
    1777: "Reference Person's Income from Veterans Administration Pension Payments in 2022 The values for this variable represent Reference Person's Veterans Administration pension income, in 2022, in whole dollars. All missing data were assigned.",
    1778: "Reference Person's Income from Other Retirement Pay and Pensions in 2022 The values for this variable represent Reference Person's income from other retirement pay and pensions, in 2022, in whole dollars. All missing data were assigned.",
    1779: "Reference Person's Income from Annuities. The values for this variable represent Reference Person's income from annuities, in 2022, in whole dollars. All missing data were assigned.",
    1780: "Reference Person's Income from I.R.A.s in 2022 The values for this variable represent Reference Person's income from IRAs, in 2022, in whole dollars. All missing data were assigned.",
    1781: "Reference Person's Other Retirement Income in 2022 The values for this variable represent Reference Person's income from other sources for retirement, in 2022, in whole dollars. All missing data were assigned.",
    1782: "Spouse's/Partner's Income from Veterans Administration Pension Payments in 2022 The values for this variable represent Spouse's/Partner's income from Veterans Administration pension, in 2022, in whole dollars. All missing data were assigned.",
    1783: "Spouse's/Partner's Income from Retirement Pay or Pensions in 2022 The values for this variable represent Spouse's/Partner's income from retirement pay or pensions, in 2022, in whole dollars. All missing data were assigned.",
    1784: "Spouse's/Partner's Income from Annuities in 2022 The values for this variable represent Spouse's/Partner's income from annuities, in 2022, in whole dollars. All missing data were assigned.",
    1785: "Spouse's/Partner's income from I.R.A.s in 2022. The values for this variable represent Spouse's/Partner's income from IRAs, in 2022, in whole dollars. All missing data were assigned.",
    1786: "Spouse's/Partner's Income from Other Retirement in 2022 The values for this variable represent Spouse's/Partner's income from other retirement, in 2022, in whole dollars. All missing data were assigned.",
    1787: 'Total Asset Income of All Other FU Members in FU during 2022--NOT PRORATED The values for this variable represent the asset income of all other FU members in the FU in 2022. Some or all of this amount may have been imputed. The amount represented by this variable is included in the total taxable income of others (ER85601). All missing data were assigned.',
    1788: 'Total Veterans Administration Pension(s) of All Other FU Members in FU in 2022--NOT PRORATED The values for this variable represent the Veterans Administration Pension income of all other FU members in the FU in 2022 in whole dollars. Some or all of this amount may have been imputed. See the following accuracy variable for further information. All missing data were assigned.',
    1789: 'Total Other Retirement, Pensions, and Annuities of All Other FU Members in FU during 2022- -NOT PRORATED The values for this variable represent the other retirement, pension, and annuities income of all other FU members in the FU in 2022 in whole dollars. Some or all of this amount may have been imputed. See the following accuracy variable for further information. All missing data were assigned.',
}

_CLAUSES = {
    0: 'Inap.: none',
    1: 'no others in FU',
    2: 'Inap.: no income from welfare or ADC, AFDC',
    3: '{} = 5',
    4: 'Inap.: no income from Social Security',
    5: 'Inap.: no other family members with income',
    6: 'no others',
    7: 'Inap.: received SSI in 1979',
    8: '"Yes" to K11f',
    9: 'Inap.: no Other FU Members had income from SSI',
    10: '"No" to K23b',
    11: 'Inap.: "No" to K23b',
    12: 'Wife/"Wife" had no income from assets',
    13: 'no Wife/"Wife" ({}=00)',
    14: '"No" to K26b',
    15: '"No" to K29',
    16: 'Inap.: "No" to K29',
    17: '"No" to K35',
    18: 'Inap.: "No" to K35',
    19: '"No" to K38',
    20: 'Inap.: "No" to K38',
    21: 'Inap.: no Other FU Members had asset income',
    22: 'Inap.: no Other FU Members had income from Social Security',
    23: 'Inap.: no Other FU Members had income from Veterans Administration',
    24: 'Inap.: no Other FU Members had income from other retirement',
    25: 'Inap.: unemployed and looking for work ({}=3)',
    26: 'retired, permanently disabled, keeping house, student and not working or working 10 hours or less per week ({}=4-8 and {}=5 or 9 or {}=5 or 9)',
    27: 'works for self only ({}=3 or 9)',
    28: 'not covered by a pension or retirement plan ({}=5, 8 or 9)',
    29: 'covered by a pension or retirement plan ({}=1, 8 or 9)',
    30: 'will not become covered by a pension or retirement plan ({}=5, 8 or 9)',
    31: 'already vested ({}=1, 8 or 9)',
    32: 'Inap.: under age 45 ({}=16-44 or 99)',
    33: 'unemployed and looking for work ({}=3)',
    34: 'does not contribute ({}=5, 8 or 9)',
    35: 'is not required to contribute ({}=5, 8 or 9)',
    36: 'makes no voluntary contributions ({}=5, 8 or 9)',
    37: 'definite benefit formula ({}=1, 8 or 9)',
    38: 'employer does not contribute ({}=5, 8 or 9)',
    39: 'retired, permanently disabled, keeping house, student and not working or working 10 hours or less per week ({}=4-8 and {}=5 or 9 or {}=5 or 9) works for self only ({}=3 or 9)',
    40: 'money accumulated in account ({}=5, 8 or 9)',
    41: 'retirement not based on age at all ({}=2, 7, 8 or 9)',
    42: 'retirement not based on years of service at all ({}=1, 7, 8 or 9)',
    43: 'any combination of age or years of service ({}=1-5, 8 or 9)',
    44: 'no early retirement allowed ({}=5, 8 or 9)',
    45: 'cannot estimate pension amount ({}=5, 8 or 9)',
    46: 'no additional tax-deferred plan ({}=5 or 9)',
    47: 'Head is under age 45 or is age 65 or older ({}=1, 3 or 9)',
    48: 'Inap.: working now, only temporarily laid off, retired, permanently disabled, temporarily disabled, keeping house, student ({}=1-2 or 4-7)',
    49: 'Inap.: no Wife/"Wife" in FU ({}=2 or 3)',
    50: 'Inap.: under age 45 ({}=14-44 or 99)',
    51: 'no Wife/ "Wife" in FU ({}=2 or 3)',
    52: 'no Wife/"Wife" in FU ({}=2 or 3)',
    53: 'Wife/"Wife" is under age 45 or is age 65 or older ({}=1, 3 or 9)',
    54: 'working now, only temporarily laid off, retired, permanently disabled, temporarily disabled, keeping house, student ({}=1-2 or 4-7)',
    55: 'Inap.: no rights in pensions from previous jobs ({}=5 or 9)',
    56: 'not answered in terms of annual amount',
    57: 'not answered in terms of percent of pay',
    58: 'not answered in terms of lump sum',
    59: '"No" to F28b',
    60: 'Inap.: no Other FU Member with transfer income ({}=5)',
    61: 'no Other FU Members with income from SSI',
    62: 'Inap.: none ({}=00)',
    63: 'no Wife/"Wife" ({}=5/{}=00)',
    64: 'Inap.: no Wife/"Wife" ({}=5/{}=00)',
    65: "any asset income in {}-{} is Head's only",
    66: 'Inap.: received no Social Security ({}=00)',
    67: '"No" to G31',
    68: 'no Wife/"Wife" ({}=5/ {}=00)',
    69: 'received no Social Security ({}=00)',
    70: 'received no VA pension ({}=00)',
    71: 'no other retirement ({}=00)',
    72: 'no Other FU Members with taxable income ({}=5)',
    73: 'no Other FU Members with income from Social Security',
    74: 'no Other FU Members with income from Veterans Administration',
    75: 'no Other FU Members with income from other retirement',
    76: 'Inap.: working for money now but reported employment status is unemployed, retired, permanently disabled, keeping house, student or other ({}=3-8 and {}=1)',
    77: 'not working for money now ({}=5)',
    78: 'Inap.: nothing',
    79: 'working for money now but reported employment status is unemployed, retired, permanently disabled, keeping house, student or other ({}=3-8 and {}=1)',
    80: 'not covered by a tax-deferred compensation or saving plan ({}=5, 8 or 9)',
    81: 'Inap.: reported employment status is working or only temporarily laid off, on sick or maternity leave ({}=1-2)',
    82: 'did not contribute ({}=5, 8 or 9)',
    83: 'reported employment status is working or only temporarily laid off, on sick or maternity leave ({}=1-2)',
    84: 'Inap.: working now or only temporarily laid off ({}=1 or 2 or {}=1)',
    85: 'last worked before 1984 ({}=01-83, 97-99)',
    86: 'not covered by a tax deferred compensation or saving plan ({}=5, 8 or 9)',
    87: 'working now or only temporarily laid off ({}=1 or 2 or {}=1)',
    88: 'expects no post-retirement income or has no pre-retirement earnings',
    89: 'Head is under age 45 or age 45 or older and retired either with no Wife/"Wife" in FU or with retired Wife/"Wife" in FU ({}=1, 3 or 5)',
    90: 'Inap.: put no money into private annuities ({}=5)',
    91: 'Inap.: the value in {} above was not imputed',
    92: 'did not invest in private annuities ({}=5)',
    93: 'Inap.: took no money out of pensions or annuities ({}=5)',
    94: 'did not cash in pensions or annuities ({}=5)',
    95: 'Inap.: no Supplemental Security Income',
    96: 'Inap.: was not received this month',
    97: 'Inap.',
    98: 'no wife/"wife"',
    99: 'Inap.: no Other FU Member with transfer income',
    100: 'Inap.: did not receive income from rent in 1993',
    101: 'broke even',
    102: 'Inap.: no income from dividends in 1993',
    103: 'Inap.: no income from interest in 1993',
    104: 'Inap.: no income from trust funds or royalties in 1993',
    105: 'Inap.: no income from SSI in 1993',
    106: 'Inap.: did not receive income from SSI this month',
    107: 'did not receive income from SSI in 1993',
    108: 'Inap.: no veterans pension',
    109: 'no second mention',
    110: 'Inap.: no VA pension in 1993',
    111: 'Inap.: did not receive other non-VA retirement pay or pensions in 1993',
    112: 'Inap.: did not receive other retirement pay or pensions this month',
    113: 'did not receive other retirement pay or pensions in 1993',
    114: 'Inap.: did not receive income from annuities or IRAs in 1993',
    115: 'Inap.: did not receive income from annuities or IRAs this month',
    116: 'did not receive income from annuities or IRAs in 1993',
    117: 'Inap.: did not receive any income in 1993 from other sources for retirement',
    118: 'Inap.: did not receive income from other sources for retirement this month',
    119: 'did not receive income from other sources for retirement in 1993',
    120: 'Inap.: did not receive other (non-VA) retirement, pensions, annuities, IRAs etc., in 1993',
    121: 'Inap.: no wife/"wife" in FU',
    122: 'did not receive any income in 1993',
    123: 'no income from dividends in 1993',
    124: 'no income from interest in 1993',
    125: 'no income from trust funds or royalties in 1993',
    126: 'did not receive income from other assets in 1993',
    127: 'no income from SSI in 1993',
    128: 'did not receive income from SSI this month',
    129: 'did not receive any income from pensions or annuities in 1993',
    130: 'Inap.: Inap.: no wife/"wife" in FU',
    131: 'did not receive income from pensions or annuities this month',
    132: 'did not receive income from pensions or annuities in 1993',
    133: 'Inap.: Latino sample family',
    134: 'core sample family but interview taken in Spanish',
    135: 'put no money into private annuities',
    136: 'actual amount put into private annuities was reported',
    137: 'amount put into private annuities was less than $10,000',
    138: 'amount put into private annuities was $10,000 or more',
    139: 'took no money out of a pension or annuity',
    140: 'actual amount taken out of pensions or annuities was reported',
    141: 'amount taken out of pensions or annuities was less than $10,000',
    142: 'amount taken out of pensions or annuities was less than $50,000',
    143: 'head is under age 45',
    144: 'head is age 45 or older and retired and no wife/"wife" in the FU',
    145: 'head is age 45 or older and he and wife/"wife" are both retired',
    146: 'did not own a business',
    147: 'business is incorporated',
    148: 'none',
    149: 'Inap.: no income from Social Security in 1993',
    150: 'Inap.: did not receive SSI in 1994',
    151: 'Inap.: no income from SSI in 1994',
    152: 'did not receive income from SSI in 1994',
    153: 'did not receive any income in 1994',
    154: 'Inap.: no wife/"wife" in the FU',
    155: 'did not receive SSI in 1994',
    156: 'no income from SSI in 1994',
    157: 'Inap.: did not receive SSI in 1995',
    158: 'Inap.: no income from SSI in 1995',
    159: 'did not receive income from SSI in 1995',
    160: 'did not receive any income in 1995',
    161: 'did not receive SSI in 1995',
    162: 'no income from SSI in 1995',
    163: 'Inap.: did not receive SSI in 1996',
    164: 'Inap.: no income from SSI in 1996',
    165: 'did not receive income from SSI in 1996',
    166: 'did not receive any income in 1996',
    167: 'did not receive SSI in 1996',
    168: 'no income from SSI in 1996',
    169: 'Inap.: did not receive income from rent in 1998',
    170: 'Inap.: no income from dividends in 1998',
    171: 'Inap.: no income from interest in 1998',
    172: 'Inap.: no income from trust funds or royalties in 1998',
    173: 'Inap.: no VA pension in 1998',
    174: 'Inap.: did not receive other non-VA retirement pay or pensions in 1998',
    175: 'Inap.: did not receive income from annuities or IRAs in 1998',
    176: 'Inap.: did not receive any income in 1998 from other sources for retirement',
    177: 'did not receive any income in 1998',
    178: 'no income from dividends in 1998',
    179: 'no income from interest in 1998',
    180: 'no income from trust funds or royalties in 1998',
    181: 'did not receive income from other assets in 1998',
    182: 'did not receive any income from pensions or annuities in 1998',
    183: 'Inap.: put no money into private annuities or IRAs',
    184: 'actual amount put into private annuities or IRAs was reported',
    185: 'amount put into private annuities or IRAs was less than $10,000',
    186: 'amount put into private annuities or IRAs was $10,000 or more',
    187: 'Inap.: took no money out of a pension, annuity or IRA',
    188: 'Inap.: took no money out of a pension, annuity, or IRA',
    189: 'actual amount taken out of pensions, annuities, or IRAs was reported',
    190: 'amount taken out of pensions, annuities, or IRAs was less than $10,000',
    191: 'amount taken out of pensions, annuities, or IRAs was less than $50,000',
    192: 'Inap.: not currently employed',
    193: 'covered by pension plan on current job',
    194: 'will not be covered by pension plan at current job',
    195: 'not covered by pension or retirement plan on current job',
    196: 'already vested',
    197: 'not contributing to pension',
    198: 'Inap.: response given as percent of pay',
    199: 'not currently employed',
    200: 'contribution not required',
    201: 'Inap.: response given as dollar amount',
    202: 'does not make voluntary contributions',
    203: 'defined benefit formula',
    204: 'employer does not contribute',
    205: 'Inap.: amount given as percent of pay',
    206: "couldn't take any out today",
    207: 'Inap.: amount given as dollar amount',
    208: 'pension based only on money accumulated in account',
    209: 'full benefits not dependent on age alone',
    210: 'full benefits not dependent on years of service alone',
    211: 'Inap.: years of service only',
    212: 'full benefits not dependent on a combination of age and years of service',
    213: 'Inap.: age only',
    214: 'NA, DK whether defined benefit formula, money accumulated or accrued, or both',
    215: 'could not receive partial benefits',
    216: 'partial benefits not dependent on age alone',
    217: 'partial benefits not dependent on years alone',
    218: 'Inap.: years only',
    219: 'partial benefits not dependent on a combination of age and years of service',
    220: 'Inap.: response given as percent or lump sum',
    221: 'cannot estimate benefits',
    222: 'Inap.: response given as periodic dollar amount or percent of pay',
    223: 'no tax-deferred compensation or savings plans',
    224: 'Inap.: has never worked for money',
    225: 'no pensions through a former employer',
    226: 'has never worked for money',
    227: 'Type A or B plan, DK or refused type',
    228: 'withdrew the money or converted to an annuity',
    229: 'withdrew the money, rolled over into IRA or left to accumulate',
    230: 'Type B plan or refused type',
    231: 'Inap.: only one mention',
    232: 'NA, DK to first mention',
    233: 'Inap.: less than three mentions',
    234: 'Inap.: less than four mentions',
    235: 'Inap.: less than five mentions',
    236: 'Inap.: less than six mentions',
    237: 'not receiving benefits now',
    238: 'did not receive a cash settlement',
    239: 'did not roll over into an IRA',
    240: 'did not expect future benefits',
    241: 'Inap.: response given as percent of pay or lump sum',
    242: 'Inap.: response given as dollar amount or lump sum',
    243: 'Inap.: response given as percent of pay or dollar amount',
    244: 'Type A or combination plan',
    245: 'transferred to new employer',
    246: 'no second pension through a former employer',
    247: 'response given as percent of pay',
    248: 'response given as dollar amount',
    249: 'amount given as percent of pay',
    250: 'amount given as dollar amount',
    251: 'years of service only',
    252: 'age only',
    253: 'years only',
    254: 'response given as percent or lump sum',
    255: 'response given as periodic dollar amount or percent of pay',
    256: 'nothing',
    257: 'only one mention',
    258: 'less than three mentions',
    259: 'less than four mentions',
    260: 'less than five mentions',
    261: 'less than six mentions',
    262: 'response given as percent of pay or lump sum',
    263: 'response given as dollar amount or lump sum',
    264: 'response given as percent of pay or dollar amount',
    265: 'Inap.: did not receive income from rent in 2000',
    266: 'Inap.: no income from dividends in 2000',
    267: 'Inap.: no income from interest in 2000',
    268: 'Inap.: no income from trust funds or royalties in 2000',
    269: 'Inap.: no VA pension in 2000',
    270: 'Inap.: did not receive other non-VA retirement pay or pensions in 2000',
    271: 'Inap.: did not receive income from annuities or IRAs in 2000',
    272: 'Inap.: did not receive any income in 2000 from other sources for retirement',
    273: 'did not receive any income in 2000',
    274: 'no income from dividends in 2000',
    275: 'no income from interest in 2000',
    276: 'no income from trust funds or royalties in 2000',
    277: 'did not receive income from other assets in 2000',
    278: 'did not receive any income from pensions or annuities in 2000',
    279: 'Inap.: broke even',
    280: 'did not receive income from rent in 2002',
    281: 'Inap.: did not receive income from rent in 2002',
    282: 'Inap.: did not receive income from dividends in 2002',
    283: 'Inap.: did not receive income from interest in 2002',
    284: 'Inap.: did not receive income from trust funds or royalties in 2002',
    285: 'Inap.: no income from trust funds or royalties in 2002',
    286: 'Inap.: did not receive income from VA pension in 2002',
    287: 'Inap.: no VA pension in 2002',
    288: 'Inap.: did not receive income from other retirement pay or pensions in 2002',
    289: 'Inap.: did not receive income from annuities or IRAs in 2002',
    290: 'Inap.: did not receive income from other sources for retirement in 2002',
    291: 'did not receive any income in 2002',
    292: 'no income from dividends in 2002',
    293: 'no income from interest in 2002',
    294: 'no income from trust funds or royalties in 2002',
    295: 'did not receive pensions or annuities in 2002',
    296: 'did not receive any income from pensions or annuities in 2002',
    297: 'Inap.: does not own stocks',
    298: 'dividends reported at G26b/G27b (for head) and G59b/G59b4 (if wife/"wife" in FU) are at least as much as one percent of the stock value reported at W16',
    299: 'amount reported for dividends was about right',
    300: 'Inap.: does not have cash assets',
    301: 'interest reported at G26c/G27c (head) and G59c/G59c4 (if wife/"wife" in FU) is at least as much as three percent of the cash assets value reported at W28',
    302: 'amount reported for interest was about right',
    303: 'NA, DK whether amount put into private annuities or IRAs was $10,000 or more',
    304: 'NA, DK whether amount taken out of pensions, annuities, or IRAs was $10,000 or more',
    305: 'NA, DK whether amount taken out of pensions, annuities, or IRAs was $50,000 or more',
    306: 'amount taken out of pensions, annuities, or IRAs was $10,000 or more',
    307: 'NA, DK whether covered by pension/retirement plan on current job',
    308: 'not covered by pension or retirement plan on current job and will not be',
    309: 'already vested or NA, DK whether vested',
    310: 'defined benefit formula only',
    311: 'full benefits dependent on years of service alone or a combination of age and years of service',
    312: 'NA, DK whether full benefits dependent on age, years of service, or both, or full benefits based on other factors',
    313: 'full benefits dependent on age alone or combination of age and years of service',
    314: 'full benefits dependent on years of service only or age only',
    315: 'partial benefits dependent on years alone or combination of age and years of service',
    316: 'NA, DK whether partial benefits based on age, years of service, or both, or partial benefits based on other factors',
    317: 'partial benefits dependent on age alone or combination of age and years of service',
    318: 'partial benefits dependent on age alone or years alone',
    319: 'Inap.: response given as periodic dollar amount or lump sum',
    320: '"other" or more than one response at P48',
    321: 'Inap.: fewer than three mentions',
    322: 'Inap.: fewer than four mentions',
    323: 'Inap.: fewer than five mentions',
    324: 'Inap.: fewer than six mentions',
    325: 'Type A or combination plan or refused type',
    326: 'future benefits estimated as percent of pay',
    327: 'converted to annuity',
    328: 'other or DK, RF at P64',
    329: 'rolled over or left to accumulate',
    330: 'refused type',
    331: '"other" or more than one response at P48-previous pension #2',
    332: 'other or DK, RF at P64--second pension',
    333: 'response given as periodic dollar amount or lump sum',
    334: '"other" or more than one response at P118',
    335: 'fewer than three mentions',
    336: 'fewer than four mentions',
    337: 'fewer than five mentions',
    338: 'fewer than six mentions',
    339: 'other or DK, RF at P134',
    340: '"other" or more than one response at P118- previous pension #2',
    341: '"other" or more than one response at P118-previous pension #2',
    342: 'other or DK, RF at P134--second pension',
    343: 'did not receive income from rent in 2004',
    344: 'Inap.: did not receive income from rent in 2004',
    345: 'Inap.: did not receive income from dividends in 2004',
    346: 'Inap.: did not receive income from interest in 2004',
    347: 'Inap.: did not receive income from trust funds or royalties in 2004',
    348: 'Inap.: no income from trust funds or royalties in 2004',
    349: 'Inap.: did not receive income from VA pension in 2004',
    350: 'Inap.: no VA pension in 2004',
    351: 'Inap.: did not receive income from other retirement pay or pensions in 2004',
    352: 'Inap.: did not receive income from annuities or IRAs in 2004',
    353: 'Inap.: did not receive income from other sources for retirement in 2004',
    354: 'did not receive any income in 2004',
    355: 'no wife/"wife" in FU',
    356: 'no income from dividends in 2004',
    357: 'no income from interest in 2004',
    358: 'no income from trust funds or royalties in 2004',
    359: 'did not receive pensions or annuities in 2004',
    360: 'did not receive any income from pensions or annuities in 2004',
    361: 'Inap.: did not receive income from other retirement pay or pensions in 2003 ({}=5, 8, or 9)',
    362: 'Inap.: did not receive income from the Veterans Administration in 2003 ({}=5, 8, or 9)',
    363: 'did not receive income from dividends in 2004',
    364: 'did not receive income from interest in 2004',
    365: 'did not receive income from trust funds or royalties in 2004',
    366: 'did not receive income from pensions or annuities in 2004',
    367: 'Inap.: no other family unit members',
    368: 'no other FU member with asset income',
    369: 'no other FU member with transfer income',
    370: 'no other FU member with income from the Veterans Administration',
    371: 'no other FU member with income from other retirement, pensions or annuities',
    372: 'did not receive income from rent in 2006',
    373: 'Inap.: did not receive income from rent in 2006',
    374: 'Inap.: did not receive income from dividends in 2006',
    375: 'Inap.: did not receive income from interest in 2006',
    376: 'Inap.: did not receive income from trust funds or royalties in 2006',
    377: 'Inap.: no income from trust funds or royalties in 2006',
    378: 'Inap.: did not receive income from VA pension in 2006',
    379: 'Inap.: no VA pension in 2006',
    380: 'Inap.: did not receive income from other retirement pay or pensions in 2006',
    381: 'Inap.: did not receive income from annuities or IRAs in 2006',
    382: 'Inap.: did not receive income from other sources for retirement in 2006',
    383: 'did not receive any income in 2006',
    384: 'no income from dividends in 2006',
    385: 'no income from interest in 2006',
    386: 'no income from trust funds or royalties in 2006',
    387: 'did not receive pensions or annuities in 2006',
    388: 'did not receive any income from pensions or annuities in 2006',
    389: 'NA, DK, or RF whether amount put into private annuities or IRAs was $10,000 or more',
    390: 'NA, DK, or RF whether amount taken out of pensions, annuities, or IRAs was $10,000 or more',
    391: 'NA, DK, or RF whether amount taken out of pensions, annuities, or IRAs was $50,000 or more',
    392: 'NA, DK, or RF whether covered by pension/retirement plan on current job',
    393: 'NA, DK, or RF whether defined benefit formula, money accumulated or accrued, or both',
    394: 'no money accumulated yet',
    395: 'Type A or B plan',
    396: 'NA, DK, or RF type',
    397: '"other", more than one response, NA, DK, or RF at P48',
    398: 'other, NA, DK, or RF at P64',
    399: '"other", more than one response, NA, DK, or RF at P48-previous pension #2',
    400: '"other", more than one response, NA, DK, or RF at P48- previous pension #2',
    401: 'other, NA, DK, or RF at P64--second pension',
    402: '"other", more than one response, NA, DK, or RF at P118',
    403: '"other", more than one response, NA, DK, or RF at P118-previous pension #2',
    404: 'other, NA, DK, or RF at P134--second pension',
    405: 'Inap.: did not receive income from other retirement pay or pensions in 2005 ({}=5, 8, or 9)',
    406: 'Inap.: did not receive income from the Veterans Administration in 2005 ({}=5, 8, or 9)',
    407: 'did not receive income from dividends in 2006',
    408: 'did not receive income from interest in 2006',
    409: 'did not receive income from trust funds or royalties in 2006',
    410: 'did not receive income from pensions or annuities in 2006',
    411: 'did not receive income from rent in 2008 ({}=5, 8, or 9)',
    412: 'Inap.: did not receive income from rent in 2008 ({}=5, 8, or 9)',
    413: 'Inap.: did not receive income from dividends in 2008 ({}=5, 8, or 9)',
    414: 'Inap.: did not receive income from interest in 2008 ({}=5, 8, or 9)',
    415: 'Inap.: did not receive income from trust funds or royalties in 2008 ({}=5, 8, or 9)',
    416: 'Inap.: no income from trust funds or royalties in 2008 ({}=5, 8, or 9)',
    417: 'Inap.: did not receive income from VA pension in 2008 ({}=5, 8, or 9)',
    418: 'Inap.: no VA pension in 2008 ({}=5, 8, or 9)',
    419: 'Inap.: did not receive income from other retirement pay or pensions in 2008 ({}=5, 8, or 9)',
    420: 'Inap.: did not receive income from annuities or IRAs in 2008 ({}=5, 8, or 9)',
    421: 'Inap.: did not receive income from other sources for retirement in 2008 ({}=5, 8, or 9)',
    422: 'Inap.: no wife/"wife" in FU ({}=0) ({}=5)',
    423: 'no income in 2008 ({}=5, 8, or 9)',
    424: 'no wife/"wife" in FU ({}=0) ({}=5)',
    425: 'no income from dividends in 2008 ({}=5, 8, or 9)',
    426: 'no income from interest in 2008 ({}=5, 8, or 9)',
    427: 'no income from trust funds or royalties in 2008 ({}=5, 8, or 9)',
    428: 'did not receive any income in 2008 ({}=5, 8, or 9)',
    429: 'did not receive pensions or annuities in 2008 ({}=5, 8, or 9)',
    430: 'Inap.: amount reported for dividends was zero',
    431: 'does not own stocks ({}=5, 8, or 9)',
    432: 'amount reported for dividends was about right ({}=1)',
    433: 'DK, NA, or RF whether amount reported for dividends was about right ({}=8 or 9)',
    434: 'Inap.: dividends reported at G26b/G27b (for head) and G59b/G59b4 (if wife/"wife" in FU) are at least as much as one percent of the stock value reported at W16',
    435: 'amount for dividends was zero ({}=0)',
    436: 'Inap.: interest was zero',
    437: 'interest reported at G26c/G27c (head) and G59c/G59c4 (if wife/"wife" in FU) is at least as much as three percent of the amount reported at W28',
    438: 'does not have cash assets ({}=5, 8, or 9)',
    439: 'amount reported for interest was about right ({}=5)',
    440: 'DK, NA, or RF whether amount reported for interest was about right (Er43592=8 or 9)',
    441: 'Inap.: interest reported at G26c/G27c (head) and G59c/G59c4 (if wife/"wife" in FU) is at least as much as three percent of the amount reported at W28',
    442: 'DK, NA, or RF whether amount reported for interest was about right ({}=8 or 9)',
    443: 'amount of interest reported was zero ({}=0)',
    444: 'Inap.: put no money into private annuities or IRAs ({}=5, 8, or 9)',
    445: 'Inap.: actual amount put into private annuities or IRAs was reported',
    446: 'put no money into private annuities or IRAs ({}=5, 8, or 9)',
    447: 'amount put into private annuities or IRAs less than $10,000 ({}=5)',
    448: 'DK, NA, or RF whether amount put into private annuities or IRAs $10,000 or more ({}=8 or 9)',
    449: 'amount put into private annuities or IRAs $10,000 or more ({}=1)',
    450: 'Inap.: took no money out of pensions, annuities, or IRAs ({}=5, 8, or 9)',
    451: 'Inap.: actual amount taken out of pensions, annuities, or IRAs was reported',
    452: 'took no money out of pensions, annuities, or IRAs ({}=5, 8, or 9)',
    453: 'amount taken out of pensions, annuities, or IRAs less than $10,000 ({}=5)',
    454: 'DK, NA, or RF whether amount taken out of pensions, annuities, or IRAs $10,000 or more ({}=8 or 9)',
    455: 'DK, NA, or RF whether amount taken out of pensions, annuities, or IRAs more than $10,000 ({}=8 or 9)',
    456: 'amount taken out of pensions, annuities, or IRAs less than $50,000 ({}=5)',
    457: 'DK, NA, or RF whether amount taken out of pensions, annuities, or IRAs $50,000 or more ({}=8 or 9)',
    458: 'amount taken out of pensions, annuities, or IRAs $10,000 or more ({}=1)',
    459: 'DK, NA, or RF whether covered by pension/retirement plan on current job',
    460: 'DK, NA, or RF whether defined benefit formula, money accumulated or accrued, or both',
    461: 'DK, NA, or RF type',
    462: '"other", more than one response, DK, NA, or RF at P48',
    463: 'other, DK, NA, or RF at P64',
    464: '"other", more than one response, DK, NA, or RF at P48-previous pension #2',
    465: '"other", more than one response, DK, NA, or RF at P48- previous pension #2',
    466: 'other, DK, NA, or RF at P64--second pension',
    467: 'Inap.: no wife/"wife" in FU ({}=0)',
    468: '"other", more than one response, DK, NA, or RF at P118',
    469: '"other", more than one response, DK, NA, or RF at P118-previous pension #2',
    470: 'other or DK, RF at P134-- second pension',
    471: 'other, DK, NA, or RF at P134--second pension',
    472: 'did not receive income from rent in 2008',
    473: 'Inap.: did not receive income from dividends in 2008',
    474: 'Inap.: did not receive income from interest in 2008',
    475: 'Inap.: did not receive income from trust funds or royalties in 2008',
    476: 'no wife/"wife" in FU ({}=0)',
    477: 'did not receive income from dividends in 2008',
    478: 'did not receive income from interest in 2008',
    479: 'did not receive income from trust funds or royalties in 2008',
    480: 'Inap.: did not receive income from VA pension in 2008',
    481: 'Inap.: did not receive income from other retirement pay or pensions in 2008',
    482: 'Inap.: did not receive income from annuities or IRAs in 2008',
    483: 'Inap.: did not receive income from other sources for retirement in 2008',
    484: 'did not receive income from pensions or annuities in 2008',
    485: 'did not receive income from rent in 2010 ({}=5)',
    486: 'NA, DK, RF whether received income from rent in 2010 ({}=8 or 9)',
    487: 'Inap.: did not receive income from rent in 2010 ({}=5)',
    488: 'amount of income from rent in 2010 is zero ({}=0)',
    489: 'Inap.: did not receive income from dividends in 2010 ({}=5)',
    490: 'NA, DK, RF whether received dividends in 2010 ({}=8 or 9)',
    491: 'amount of income from dividends in 2010 was zero ({}=0)',
    492: 'Inap.: did not receive income from interest in 2010 ({}=5)',
    493: 'NA, DK, RF whether received income from interest in 2010 ({}=8 or 9)',
    494: 'amount of income from interest in 2010 was zero ({}=0)',
    495: 'Inap.: did not receive income from trust funds or royalties in 2010 ({}=5)',
    496: 'NA, DK, RF whether had income from trust funds or royalties in 2010 ({}=8 or 9)',
    497: 'amount of income from trust funds or royalties in 2010 was zero ({}=0)',
    498: "Inap.: did not receive servicemen's, widow's, or survivor's pension",
    499: 'Inap.: did not receive service disability',
    500: 'Inap.: did not receive GI bill',
    501: "Inap.: did not receive other income from Veteran's Administration",
    502: 'Inap.: did not received income from VA pension in 2010 ',
    503: 'NA, DK, RF whether received income from VA pension in 2010',
    504: 'Inap.: did not receive income from other retirement pay or pensions in 2010 ({}=5)',
    505: 'NA, DK, RF whether received income from other retirement pay or pensions in 2010 ({}=8 or 9)',
    506: 'Inap.: did not receive income from annuities or IRAs in 2010 ({}=5)',
    507: 'NA, DK, RF whether received income from annuities or IRAs in 2010 ({}=8 or 9)',
    508: 'Inap.: did not receive income from other sources for retirement in 2010 ({}=5)',
    509: 'NA, DK, RF whether received income from other sources for retirement in 2010 ({}=8 or 9)',
    510: 'Inap.: no Wife/"Wife" in FU ({}=0) ({}=5)',
    511: 'no income in 2010 ({}=5)',
    512: 'NA, DK, RF whether received income in 2010 ({}=8 or 9)',
    513: 'no Wife/"Wife" in FU ({}=0) ({}=5)',
    514: 'NA, DK, RF whether received rent income in 2010 ({}=8 or 9)',
    515: 'no income from dividends in 2010 ({}=5)',
    516: 'NA, DK, RF whether received income from dividends in 2010 ({}=8 or 9)',
    517: 'NA, DK, RF whether had any income in 2010 ({}=8 or 9)',
    518: 'NA, DK, RF whether had income from dividends in 2010 ({}=8 or 9)',
    519: 'no income from interest in 2010 ({}=5)',
    520: 'NA, DK, RF whether had income from interest in 2010 ({}=8 or 9)',
    521: 'NA, DK, RF whether had income in 2010 ({}=8 or 9)',
    522: 'no income from trust funds or royalties in 2010 ({}=5)',
    523: 'did not receive pensions or annuities in 2010 ({}=5)',
    524: 'NA, DK, RF whether received pensions or annuities in 2010 ({}=8 or 9)',
    525: 'dividends reported at G26b/G27b (for Head) and G59b/G59b4 (if Wife/"Wife" in FU) are at least as much as one percent of the stock value reported at W16',
    526: 'does not own stocks ({}=5)',
    527: 'NA, DK, RF whether owns stocks ({}=8 or 9)',
    528: 'Inap.: dividends reported at G26b/G27b (for Head) and G59b/G59b4 (if Wife/"Wife" in FU) are at least as much as one percent of the stock value reported at W16',
    529: 'NA, DK, RF whether owned stocks ({}=8 or 9)',
    530: 'interest reported at G26c/G27c (Head) and G59c/G59c4 (if Wife/"Wife" in FU) is at least as much as three percent of the amount reported at W28',
    531: 'does not have cash assets ({}=5)',
    532: 'NA, DK, RF whether have cash assets ({}=8 or 9)',
    533: 'amount reported for interest was about right ({}=1)',
    534: 'DK, NA, or RF whether amount reported for interest was about right (Er43915=8 or 9)',
    535: 'Inap.: interest reported at G26c/G27c (Head) and G59c/G59c4 (if Wife/"Wife" in FU) is at least as much as three percent of the amount reported at W28',
    536: 'Inap.: put no money into private annuities or IRAs ({}=5)',
    537: 'NA. DK, RF whether put money into private annuities or IRAs ({}=8 or 9)',
    538: 'put no money into private annuities or IRAs ({}=5)',
    539: 'NA, DK, RF whether put money into private annuities or IRAs ({}=8 or 9)',
    540: 'Inap.: took no money out of pensions, annuities, or IRAs ({}=5)',
    541: 'NA, DK, RF whether took money out of pensions, annuities, or IRAs ({}=8 or 9)',
    542: 'took no money out of pensions, annuities, or IRAs ({}=5)',
    543: 'Inap.: not currently employed ({}, {}, or {} does not = 1 or 2 and {}=5)',
    544: 'DK, NA, or RF whether currently employed ({}=99)',
    545: 'DK, NA, or RF whether doing any work for money now ({}=8 or 9)',
    546: 'has never worked for money ({}=2)',
    547: 'is participating in a pension or retirement plan through current job or union ({}=1)',
    548: 'DK, NA, or RF whether participating in a pension or retirement plan through current job or union ({}=8 or 9)',
    549: 'is not participating in a pension or retirement plan through current job or union ({}=5)',
    550: 'already vested ({}=1)',
    551: 'NA, DK, RF whether vested ({}=8 or 9)',
    552: 'not contributing to pension ({}=5)',
    553: 'NA, DK, RF whether contributing to pension ({}=8 or 9)',
    554: 'not currently employed ({}, {}, or {} does not = 1 or 2 and {}=5)',
    555: 'contribution not required ({}=5)',
    556: 'NA, DK, RF whether contribution is required ({}=8 or 9)',
    557: 'does not make voluntary contributions ({}=5)',
    558: 'NA, DK, RF whether makes voluntary contributions ({}=8 or 9)',
    559: 'defined benefit formula only ({}=1)',
    560: 'DK, NA, or RF whether defined benefit formula, money accumulated or accrued, or both ({}=8 or 9)',
    561: 'employer does not contribute ({}=5)',
    562: 'NA, DK, RF whether employer contributes ({}=8 or 9)',
    563: 'not covered by a pension or retirement plan through current job or union ({}=5)',
    564: 'DK, NA, or RF whether covered by a pension or retirement plan through current job or union ({}=8 or 9)',
    565: 'defined contribution plan only ({}=5)',
    566: 'DK, NA, or RF whether defined contribution plan, or DK, NA, or RF whether both defined benefit and defined contribution plan ({}=8 or 9)',
    567: 'earliest age given in years for retirement with "full"/"normal" benefits ({}=31-100) and number of months for retirement is zero',
    568: 'retirement with "full"/"normal" benefits can be at any age ({}=997)',
    569: 'DK, NA, or RF earliest age at which eligible to receive "full"/"normal" benefits ({}=998 or 999)',
    570: 'earliest age given in years for retirement with some benefits ({}=31-100) and number of months for retirement is zero',
    571: 'retirement with some benefits can be at any age ({}=997)',
    572: 'DK, NA, or RF earliest age at which eligible to receive some benefits ({}=998 or 999)',
    573: 'no tax-deferred compensation or savings plans ({}=5)',
    574: 'NA, DK, RF whether has tax-deferred compensation or savings plans ({}=8 or 9)',
    575: 'NA, DK, RF whether has tax- deferred compensation or savings plans ({}=8 or 9)',
    576: 'Inap.: has never worked for money ({}=2)',
    577: 'no pensions through a former employer ({}=5)',
    578: 'NA, DK, RF whether had any pensions through a former employer ({}=8 or 9)',
    579: 'retirement plan either defined benefit plan OR defined contribution plan ({}=1 or 5)',
    580: 'NA, DK, RF type of retirement plan ({}=8 or 9)',
    581: 'retirement plan either defined benefit plan or defined contribution plan ({}=1 or 5)',
    582: 'Inap.: zero',
    583: 'withdrew the money or converted to an annuity ({}=1 or 4)',
    584: 'multiple mentions or other for pension from previous employer ({}=7)',
    585: 'NA, DK, RF what was done with pension from previous employer ({}=8 or 9)',
    586: 'pension from previous employer was withdrawn, rolled into IRA, or left to accumulate ({}=1, 2, or 3)',
    587: 'multiple mentions or other for status of pension from previous employer ({}=7)',
    588: 'multiple mention or other for status of pension from previous employer ({}=7)',
    589: 'defined contribution retirement plan ({}=5)',
    590: 'NA, DK, RF to first mention ({}=8 or 9)',
    591: 'no mention of receiving benefits now ({}-{} NE 2)',
    592: 'NA, DK, RF whether receiving previous pension ({}=8 or 9)',
    593: 'did not receive a cash settlement ({}-{} NE 3)',
    594: 'NA, DK to first mention ({}=8 or 9)',
    595: 'did not roll over into an IRA ({}- {} NE 4)',
    596: 'did not expect future benefits ({}-{} NE 1)',
    597: 'NA, DK, RF amount expected ({}=8 or 9)',
    598: 'Inap.: future benefits estimated as percent of pay',
    599: 'defined benefit retirement plan or combination plan ({}=1 or 7)',
    600: 'NA or RF type of retirement plan ({}=9)',
    601: 'did not expect future benefits ({}- {} NE 1)',
    602: 'transferred to new employer ({}=1)',
    603: 'converted to annuity ({}=4)',
    604: 'other, multiple responses given ({}=7)',
    605: 'DK, NA, or RF what was done with account when left employer ({}=8 or 9)',
    606: 'transferred to new employer, rolled over or left to accumulate ({}=1, 2 or 3)',
    607: 'no second pension through a former employer ({}=5)',
    608: 'withdrew the money ({}=1)',
    609: 'rolled over into IRA or left to accumulate ({}=2 or 3)',
    610: 'defined contribution plan ({}=5)',
    611: 'NA, RF type of retirement plan ({}=9)',
    612: 'no mention of receiving a cash settlement ({}-{} NE 3)',
    613: 'no mention of rolling over into an IRA ({}-{} NE 4)',
    614: 'Inap.: actual amount reported',
    615: 'rolled over or left to accumulate ({}=2 or 3)',
    616: 'Inap.: no Wife/"Wife" in FU ({}=0)',
    617: 'has never worked for money ({}=5)',
    618: 'DK, NA, or RF whether has ever worked ({}=8 or 9)',
    619: 'covered by pension or retirement plan through current job or union ({}=1)',
    620: 'will not be covered by pension plan at current job ({}=5)',
    621: 'DK, NA, or RF whether covered by pension/retirement plan on current job ({}=8 or 9)',
    622: 'not covered by pension or retirement plan through current job or union ({}=5)',
    623: 'NA, DK whether vested ({}=8 or 9)',
    624: 'DK, NA, or RF whether contributing to pension ({}=8 or 9)',
    625: 'no Wife/"Wife" in FU ({}=0)',
    626: 'DK, NA, or RF whether contribution is required ({}=8 or 9)',
    627: 'DK, NA, RF whether makes voluntary contributions ({}=8 or 9)',
    628: 'DK, NA, or RF whether defined benefit formula, money accumulated or accrued ({}=8 or 9)',
    629: 'Inap.: number of months for retirement is zero',
    630: 'earliest age given in years for retirement with "full"/"normal" benefits ({}=31- 100)',
    631: 'earliest age given in years for retirement with some benefits ({}=31-100)',
    632: 'DK, NA, or RF whether ever worked for money ({}=8 or 9)',
    633: 'DK, NA, RF whether have tax-deferred compensation or savings plans ({}=8 or 9)',
    634: 'DK, NA, RF whether employer contributes ({}=8 or 9)',
    635: 'never worked for money ({}=5)',
    636: 'DK, NA, RF whether have pensions through a former employer ({}=8 or 9)',
    637: 'defined benefit or defined contribution plan ({}=1 or 5)',
    638: 'DK, NA, or RF type of pension or retirement plan ({}=8 or 9)',
    639: 'other',
    640: 'more than one response given ({}=7)',
    641: 'DK, NA, or RF what was done with pension from previous employer ({}=8 or 9)',
    642: 'withdrew the money, rolled over into IRA or left to accumulate ({}=1, 2, or 3)',
    643: 'NA or RF type of pension or retirement plan ({}=9)',
    644: 'DK, NA, or RF to first mention ({}=8 or 9)',
    645: 'no mention of receiving cash settlement ({}-{} NE 3)',
    646: 'no mention of expecting future benefits ({}-{} NE 1)',
    647: 'defined benefit or combination plan ({}=1 or 7)',
    648: 'transferred to new employer, converted to annuity, or other/more than one response ({}=1, 4, or 7)',
    649: 'DK, NA, RF what was done with account ({}=8 or 9)',
    650: 'transferred to new employer, rolled over or left to accumulate, or other/more than one response ({}=1, 2, 3, or 7)',
    651: 'withdrew the money, converted to an annuity, or "other", more than one response ({}=1, 4, or 7)',
    652: 'withdrew the money, rolled over into IRA, left to accumulate, or more than one response ({}=1, 2, 3, or 7)',
    653: 'retirement plan defined contribution plan ({}=5)',
    654: 'no mention of roll over into an IRA ({}-{} NE 4)',
    655: 'retirement plan defined benefit or combination plan ({}=1 or 7)',
    656: 'transferred to new employer, converted to annuity, or other, multiple responses given ({}=1, 4, or 7)',
    657: 'transferred to new employer, rolled over, left to accumulate, or other, multiple responses given ({}=1, 4, or 7)',
    658: 'did not receive income from rent in 2010',
    659: 'Inap.: did not receive income from dividends in 2010',
    660: 'Inap.: did not receive income from interest in 2010',
    661: 'Inap.: did not receive income from trust funds or royalties in 2010',
    662: 'did not receive income from dividends in 2010',
    663: 'did not receive income from interest in 2010',
    664: 'did not receive income from trust funds or royalties in 2010',
    665: 'Inap.: did not receive income from VA pension in 2010',
    666: 'Inap.: did not receive income from other retirement pay or pensions in 2010',
    667: 'Inap.: did not receive income from annuities or IRAs in 2010',
    668: 'Inap.: did not receive income from other sources for retirement in 2010',
    669: 'did not receive income from pensions or annuities in 2010',
    670: 'did not receive income from rent in 2012 ({}=5)',
    671: 'DK, NA, or RF whether received income from rent in 2012 ({}=8 or 9)',
    672: 'Inap.: did not receive income from rent in 2012 ({}=5)',
    673: 'amount of income from rent in 2012 is zero ({}=0)',
    674: 'Inap.: did not receive income from dividends in 2012 ({}=5)',
    675: 'DK, NA, or RF whether received dividends in 2012 ({}=8 or 9)',
    676: 'amount of income from dividends in 2012 was zero ({}=0)',
    677: 'Inap.: did not receive income from interest in 2012 ({}=5)',
    678: 'DK, NA, or RF whether received income from interest in 2012 ({}=8 or 9)',
    679: 'amount of income from interest in 2012 was zero ({}=0)',
    680: 'Inap.: did not receive income from trust funds or royalties in 2012 ({}=5)',
    681: 'DK, NA, or RF whether had income from trust funds or royalties in 2012 ({}=8 or 9)',
    682: 'amount of income from trust funds or royalties in 2012 was zero ({}=0)',
    683: 'Inap.: did not received income from VA pension in 2012 ',
    684: 'DK, NA, or RF whether received income from VA pension in 2012',
    685: 'Inap.: did not receive income from non-VA retirement pay or pensions in 2012 ({}=5)',
    686: 'DK, NA, or RF whether received income from non-VA retirement pay or pensions in 2012 ({}=8 or 9)',
    687: 'Inap.: did not receive income from annuities in 2012 ({}=5)',
    688: 'DK, NA, or RF whether received income from annuities in 2012 ({}=8 or 9)',
    689: 'Inap.: did not receive income from other sources for retirement in 2012 ({}=5)',
    690: 'DK, NA, or RF whether received income from other sources for retirement in 2012 ({}=8 or 9)',
    691: 'Inap.: did not receive income from IRAs for retirement in 2012 ({}=5)',
    692: 'DK, NA, or RF whether received income from IRAs for retirement in 2012 ({}=8 or 9)',
    693: 'Inap.: did not receive income from IRAs in 2012 ({}=5)',
    694: 'DK, NA, or RF whether received income from IRAs in 2012 ({}=8 or 9)',
    695: 'Inap.: no Wife/"Wife" in FU ({}=5)',
    696: 'no income in 2012 ({}=5)',
    697: 'DK, NA, or RF whether received income in 2012 ({}=8 or 9)',
    698: 'no Wife/"Wife" in FU ({}=5)',
    699: 'DK, NA, or RF whether received rent income in 2012 ({}=8 or 9)',
    700: 'no income from dividends in 2012 ({}=5)',
    701: 'DK, NA, or RF whether received income from dividends in 2012 ({}=8 or 9)',
    702: 'DK, NA, or RF whether had any income in 2012 ({}=8 or 9)',
    703: 'DK, NA, or RF whether had income from dividends in 2012 ({}=8 or 9)',
    704: 'no income from interest in 2012 ({}=5)',
    705: 'DK, NA, or RF whether had income from interest in 2012 ({}=8 or 9)',
    706: 'DK, NA, or RF whether had income in 2012 ({}=8 or 9)',
    707: 'no income from trust funds or royalties in 2012 ({}=5)',
    708: 'did not receive income from retirement pay or pensions in 2012 ({}=5)',
    709: 'DK, NA, or RF whether received income from retirement pay or pensions in 2012 ({}=8 or 9)',
    710: 'did not receive income from annuities in 2012 ({}=5)',
    711: 'did not receive income from IRAs in 2012 ({}=5)',
    712: 'did not receive income from other (retirement) in 2012 ({}=5)',
    713: 'DK, NA, or RF whether received income from other (retirement) in 2012 ({}=8 or 9)',
    714: 'Inap.: dividends received was zero',
    715: 'dividend assets and dividend income reported ({}=5)',
    716: 'DK, NA, or RF if dividend assets and/or dividend income reported ({}=5)',
    717: 'Inap.: interest received was zero',
    718: 'interest assets and interest income reported ({}=5)',
    719: 'DK, NA, or RF whether put money into private annuities or IRAs ({}=8 or 9)',
    720: 'DK, NA, or RF whether took money out of pensions, annuities, or IRAs ({}=8 or 9)',
    721: 'Inap.: not currently employed ({}, {}, or {} ne 1 or 2 and {}=5)',
    722: 'not currently employed ({}, {}, or {} ne 1 or 2 and {}=5)',
    723: 'DK, NA, or RF whether makes voluntary contributions ({}=8 or 9)',
    724: 'DK, NA, or RF whether employer contributes ({}=8 or 9)',
    725: 'not currently employed ({}, {}, or {} does ne 1 or 2 and {}=5)',
    726: 'response given as percent of pay employer contributes',
    727: 'DK, NA, or RF whether has tax-deferred compensation or savings plans ({}=8 or 9)',
    728: 'response given as employer contribution',
    729: 'no pension or retirement plans through a former employer ({}=5)',
    730: 'DK, NA, or RF whether any pension or retirement plans through a former employer ({}=8 or 9)',
    731: 'DK, NA, or RF whether had any pensions through a former employer ({}=8 or 9)',
    732: 'DK, NA, or RF type of retirement plan ({}=8 or 9)',
    733: 'no mention of receiving benefits now ({}- {} NE 2)',
    734: 'DK, NA, or RF whether receiving previous pension ({}=8 or 9)',
    735: 'did not receive a cash settlement ({}- {} NE 3)',
    736: 'DK, NA to first mention ({}=8 or 9)',
    737: 'DK, NA to first mention',
    738: 'DK, NA, or RF amount expected ({}=8 or 9)',
    739: 'no mention of receiving a cash settlement ({}- {} NE 3)',
    740: 'no mention of rolling over into an IRA ({}- {} NE 4)',
    741: 'earliest age given in years for retirement with "full"/"normal" benefits ({}=31-100)',
    742: 'DK, NA, or RF whether have tax- deferred compensation or savings plans ({}=8 or 9)',
    743: 'no tax- deferred compensation or savings plans ({}=5)',
    744: 'DK, NA, or RF whether have tax-deferred compensation or savings plans ({}=8 or 9)',
    745: 'DK, NA, or RF whether have pensions through a former employer ({}=8 or 9)',
    746: 'no mention of receiving cash settlement ({}- {} NE 3)',
    747: 'no mention of expecting future benefits ({}- {} NE 1)',
    748: 'DK, NA, or RF what was done with account ({}=8 or 9)',
    749: 'no mention of roll over into an IRA ({}- {} NE 4)',
    750: 'did not receive income from rent in 2012',
    751: 'Inap.: did not receive income from dividends in 2012',
    752: 'Inap.: did not receive income from interest in 2012',
    753: 'Inap.: did not receive income from trust funds or royalties in 2012',
    754: 'did not receive income from dividends in 2012',
    755: 'did not receive income from interest in 2012',
    756: 'did not receive income from trust funds or royalties in 2012',
    757: 'Inap.: did not receive income from VA pension in 2012',
    758: 'Inap.: did not receive income from other retirement pay or pensions in 2012',
    759: 'Inap.: did not receive income from annuities in 2012',
    760: 'Inap.: did not receive income from IRAs in 2012',
    761: 'Inap.: did not receive income from other sources for retirement in 2012',
    762: 'did not receive income from retirement pay or pensions in 2012',
    763: 'did not receive income from annuities in 2012',
    764: 'did not receive income from IRAs in 2012',
    765: 'did not receive income from other (retirement) in 2012',
    766: 'did not receive income from rent in 2014 ({}=5)',
    767: 'DK, NA, or RF whether received income from rent in 2014 ({}=8 or 9)',
    768: 'Inap.: did not receive income from rent in 2014 ({}=5)',
    769: 'amount of income from rent in 2014 is zero ({}=0)',
    770: 'Inap.: did not receive income from dividends in 2014 ({}=5)',
    771: 'DK, NA, or RF whether received dividends in 2014 ({}=8 or 9)',
    772: 'Inap.: did not receive income from interest in 2014 ({}=5)',
    773: 'DK, NA, or RF whether received income from interest in 2014 ({}=8 or 9)',
    774: 'Inap.: did not receive income from trust funds or royalties in 2014 ({}=5)',
    775: 'DK, NA, or RF whether had income from trust funds or royalties in 2014 ({}=8 or 9)',
    776: 'Inap.: did not receive income from VA pension in 2014 or DK, NA, or RF whether received income from VA pension in 2014 ({}=0, 8, or 9 and {}=0, 8, or 9 and {}=0, 8, or 9 and {}=0, 8, or 9)',
    777: 'Inap.: did not receive income from non-VA retirement pay or pensions in 2014 ({}=5)',
    778: 'DK, NA, or RF whether received income from non-VA retirement pay or pensions in 2014 ({}=8 or 9)',
    779: 'Inap.: did not receive income from annuities in 2014 ({}=5)',
    780: 'DK, NA, or RF whether received income from annuities in 2014 ({}=8 or 9)',
    781: 'Inap.: did not receive income from other sources for retirement in 2014 ({}=5)',
    782: 'DK, NA, or RF whether received income from other sources for retirement in 2014 ({}=8 or 9)',
    783: 'Inap.: did not receive income from IRAs in 2014 ({}=5)',
    784: 'DK, NA, or RF whether received income from IRAs in 2014 ({}=8 or 9)',
    785: 'Inap.: no Spouse/Partner in FU ({}=5)',
    786: 'no Spouse/Partner in FU ({}=5)',
    787: 'DK, NA, or RF whether received rent income in 2014 ({}=8 or 9)',
    788: 'broke even ({}=0)',
    789: 'no income from dividends in 2014 ({}=5)',
    790: 'DK, NA, or RF whether received income from dividends in 2014 ({}=8 or 9)',
    791: 'DK, NA, or RF whether had income from dividends in 2014 ({}=8 or 9)',
    792: 'no income from interest in 2014 ({}=5)',
    793: 'DK, NA, or RF whether had income from interest in 2014 ({}=8 or 9)',
    794: 'no income from trust funds or royalties in 2014 ({}=5)',
    795: 'did not receive any income from VA Administration in 2014 or DK, NA, or RF whether received any income from VA Administration in 2014 ({}=5, 8, or 9 and {}=5, 8, or 9 and {}=5, 8, or 9 and {}=5, 8, or 9)',
    796: 'did not receive income from retirement pay or pensions in 2014 ({}=5)',
    797: 'DK, NA, or RF whether received income from retirement pay or pensions in 2014 ({}=8 or 9)',
    798: 'did not receive income from annuities in 2014 ({}=5)',
    799: 'did not receive income from IRAs in 2014 ({}=5)',
    800: 'did not receive income from other retirement in 2014 ({}=5)',
    801: 'DK, NA, or RF whether received income from other retirement in 2014 ({}=8 or 9)',
    802: 'dividend assets are greater than zero and dividend income reported for Head/Spouse/Partner or DK, NA, or RF amount of dividend assets ({}=5)',
    803: 'dividend assets less than or equal to zero ({}=0)',
    804: 'DK, NA, or RF whether has cash assets ({}=8 or 9)',
    805: 'DK, NA, or RF amount of interest assets ({}=5)',
    806: 'business is incorporated/a corporation',
    807: 'did not receive income from rent in 2014',
    808: 'Inap.: did not receive income from dividends in 2014',
    809: 'Inap.: did not receive income from interest in 2014',
    810: 'Inap.: did not receive income from trust funds or royalties in 2014',
    811: 'Inap.: did not receive income from VA pension in 2014',
    812: 'Inap.: did not receive income from other retirement pay or pensions in 2014',
    813: 'Inap.: did not receive income from annuities in 2014',
    814: 'Inap.: did not receive income from IRAs in 2014',
    815: 'Inap.: did not receive income from other sources for retirement in 2014',
    816: 'Inap.: did not receive income from retirement pay or pensions in 2014',
    817: 'Inap.: did not receive income from other retirement in 2014',
    818: 'no other FU member with transfer income in 2014',
    819: 'did not receive income from rent in 2016 ({}=5)',
    820: 'DK, NA, or RF whether received income from rent in 2016 ({}=8 or 9)',
    821: 'Inap.: did not receive income from rent in 2016 ({}=5)',
    822: 'amount of income from rent in 2016 is zero ({}=0)',
    823: 'Inap.: did not receive income from dividends in 2016 ({}=5)',
    824: 'DK, NA, or RF whether received dividends in 2016 ({}=8 or 9)',
    825: 'Inap.: did not receive income from interest in 2016 ({}=5)',
    826: 'DK, NA, or RF whether received income from interest in 2016 ({}=8 or 9)',
    827: 'Inap.: did not receive income from trust funds or royalties in 2016 ({}=5)',
    828: 'DK, NA, or RF whether had income from trust funds or royalties in 2016 ({}=8 or 9)',
    829: 'Inap.: did not receive other income from VA',
    830: 'Inap.: did not receive income from VA pension in 2016 or DK, NA, or RF whether received income from VA pension in 2016 ({}=0, 8, or 9 and {}=0, 8, or 9 and {}=0, 8, or 9 and {}=0, 8, or 9)',
    831: 'Inap.: did not receive income from non-VA retirement pay or pensions in 2016 ({}=5)',
    832: 'DK, NA, or RF whether received income from non-VA retirement pay or pensions in 2016 ({}=8 or 9)',
    833: 'Inap.: did not receive income from annuities in 2016 ({}=5)',
    834: 'DK, NA, or RF whether received income from annuities in 2016 ({}=8 or 9)',
    835: 'Inap.: did not receive income from other sources for retirement in 2016 ({}=5)',
    836: 'DK, NA, or RF whether received income from other sources for retirement in 2016 ({}=8 or 9)',
    837: 'Inap.: did not receive income from IRAs in 2016 ({}=5)',
    838: 'DK, NA, or RF whether received income from IRAs in 2016 ({}=8 or 9)',
    839: 'DK, NA, or RF whether received rent income in 2016 ({}=8 or 9)',
    840: 'no income from dividends in 2016 ({}=5)',
    841: 'DK, NA, or RF whether received income from dividends in 2016 ({}=8 or 9)',
    842: 'DK, NA, or RF whether had income from dividends in 2016 ({}=8 or 9)',
    843: 'no income from interest in 2016 ({}=5)',
    844: 'DK, NA, or RF whether had income from interest in 2016 ({}=8 or 9)',
    845: 'no income from trust funds or royalties in 2016 ({}=5)',
    846: 'did not receive any income from VA in 2016 or DK, NA, or RF whether received any income from VA in 2016 ({}=5, 8, or 9 and {}=5, 8, or 9 and {}=5, 8, or 9 and {}=5, 8, or 9)',
    847: 'did not receive income from retirement pay or pensions in 2016 ({}=5)',
    848: 'DK, NA, or RF whether received income from retirement pay or pensions in 2016 ({}=8 or 9)',
    849: 'did not receive income from annuities in 2016 ({}=5)',
    850: 'did not receive income from other retirement in 2016 ({}=5)',
    851: 'DK, NA, or RF whether received income from other retirement in 2016 ({}=8 or 9)',
    852: 'did not receive income from IRAs in 2016 ({}=5)',
    853: 'dividend assets are greater than zero and dividend income reported for Reference Person/Spouse/Partner or DK, NA, or RF amount of dividend assets ({}=5)',
    854: 'Inap.: not currently employed ({},{}, orER66166 ne 1 or 2 andER66168=5)',
    855: 'not currently employed ({},{}, orER66166 ne 1 or 2 andER66168=5)',
    856: 'not currently employed ({}, {}, orER66166 does ne 1 or 2 andER66168=5)',
    857: 'Inap.: not currently employed ({},{}, or {} ne 1 or 2 and {}=5)',
    858: 'Inap.: not currently employed ({}, {}, or {} ne 1 or 2 andER66168=5)',
    859: 'Inap.: no second mention',
    860: 'DK, NA, or RF to first mention',
    861: 'not currently employed ({},{}, orER66441 ne 1 or 2 andER66443=5)',
    862: 'not currently employed ({},{}, or {} ne 1 or 2 and {}=5)',
    863: 'not currently employed ({},{}, or {} ne 1 or 2 andER66443=5)',
    864: 'did not receive income from rent in 2016',
    865: 'Inap.: did not receive income from dividends in 2016',
    866: 'Inap.: did not receive income from interest in 2016',
    867: 'Inap.: did not receive income from trust funds or royalties in 2016',
    868: 'Inap.: did not receive income from VA pension in 2016',
    869: 'Inap.: did not receive income from other retirement pay or pensions in 2016',
    870: 'Inap.: did not receive income from annuities in 2016',
    871: 'Inap.: did not receive income from IRAs in 2016',
    872: 'Inap.: did not receive income from other sources for retirement in 2016',
    873: 'Inap.: did not receive income from retirement pay or pensions in 2016',
    874: 'Inap.: did not receive income from other retirement in 2016',
    875: 'no other FU member with transfer income in 2016',
    876: 'did not receive income from rent in 2018 ({}=5)',
    877: 'DK, NA, or RF whether received income from rent in 2018 ({}=8 or 9)',
    878: 'Inap.: did not receive income from rent in 2018 ({}=5)',
    879: 'amount of income from rent in 2018 is zero ({}=0)',
    880: 'Inap.: did not receive income from dividends in 2018 ({}=5)',
    881: 'DK, NA, or RF whether received dividends in 2018 ({}=8 or 9)',
    882: 'Inap.: did not receive income from interest in 2018 ({}=5)',
    883: 'DK, NA, or RF whether received income from interest in 2018 ({}=8 or 9)',
    884: 'Inap.: did not receive income from trust funds or royalties in 2018 ({}=5)',
    885: 'DK, NA, or RF whether had income from trust funds or royalties in 2018 ({}=8 or 9)',
    886: 'Inap.: did not receive income from VA pension in 2018 or DK, NA, or RF whether received income from VA pension in 2018 ({}=0, 8, or 9 and {}=0, 8, or 9 and {}=0, 8, or 9 and {}=0, 8, or 9)',
    887: 'Inap.: did not receive income from non-VA retirement pay or pensions in 2018 ({}=5)',
    888: 'DK, NA, or RF whether received income from non-VA retirement pay or pensions in 2018 ({}=8 or 9)',
    889: 'Inap.: did not receive income from annuities in 2018 ({}=5)',
    890: 'DK, NA, or RF whether received income from annuities in 2018 ({}=8 or 9)',
    891: 'Inap.: did not receive income from other sources for retirement in 2018 ({}=5)',
    892: 'DK, NA, or RF whether received income from other sources for retirement in 2018 ({}=8 or 9)',
    893: 'Inap.: did not receive income from IRAs in 2018 ({}=5)',
    894: 'DK, NA, or RF whether received income from IRAs in 2018 ({}=8 or 9)',
    895: 'DK, NA, or RF whether received rent income in 2018 ({}=8 or 9)',
    896: 'no income from dividends in 2018 ({}=5)',
    897: 'DK, NA, or RF whether received income from dividends in 2018 ({}=8 or 9)',
    898: 'DK, NA, or RF whether had income from dividends in 2018 ({}=8 or 9)',
    899: 'no income from interest in 2018 ({}=5)',
    900: 'DK, NA, or RF whether had income from interest in 2018 ({}=8 or 9)',
    901: 'no income from trust funds or royalties in 2018 ({}=5)',
    902: 'did not receive any income from VA in 2018 or DK, NA, or RF whether received any income from VA in 2018 ({}=5, 8, or 9 and {}=5, 8, or 9 and {}=5, 8, or 9 and {}=5, 8, or 9)',
    903: 'did not receive income from retirement pay or pensions in 2018 ({}=5)',
    904: 'DK, NA, or RF whether received income from retirement pay or pensions in 2018 ({}=8 or 9)',
    905: 'did not receive income from annuities in 2018 ({}=5)',
    906: 'did not receive income from other retirement in 2018 ({}=5)',
    907: 'DK, NA, or RF whether received income from other retirement in 2018 ({}=8 or 9)',
    908: 'did not receive income from IRAs in 2018 ({}=5)',
    909: 'does not have cash assets ({}=5 and {}=5)',
    910: 'DK, NA, or RF whether has cash assets ({}=8 or 9) and ({}=8 or 9) ',
    911: 'Inap.: not working now ({}=2, 3, or 5)',
    912: 'is eligible for pension or retirement plan through current job or union ({}=1)',
    913: 'DK, NA, or RF whether eligible for pension or retirement plan through current job or union ({}=8 or 9)',
    914: 'not working now ({}=2, 3, or 5)',
    915: 'DK, NA, or RF type of plan ({}=8)',
    916: 'age <40 ({}=9)',
    917: 'Inap.: response given as percent',
    918: "never or won't stay long enough to receive retirement benefits from this plan ({}=997)",
    919: 'DK, NA, or RF age expect to receive retirement benefits from this plan ({}=998 or 999)',
    920: 'has worked, not working now, current status retired, disabled, keeping house, student ({}=3)',
    921: 'Inap.: response given as percent of pay ({}=1-25)',
    922: 'Inap.: response given as dollar amt ({}=1-9999997)',
    923: 'DK, NA, or RF employer contribution amt ({}=9999998 or 9999999)',
    924: 'response given as percent of pay ({}=1-25)',
    925: 'DK, NA, or RF dollar amt or percent ({}=9999998 or 9999999 or {}=98 or 99)',
    926: 'has never worked for money({}=2)',
    927: 'DK, NA, or RF whether receiveing previous pension ({}=8 or 9)',
    928: 'DK, NA, or RF whether has tax- deferred compensation or savings plans ({}=8 or 9)',
    929: 'did not receive income from rent in 2018',
    930: 'Inap.: did not receive income from dividends in 2018',
    931: 'Inap.: did not receive income from interest in 2018',
    932: 'Inap.: did not receive income from trust funds or royalties in 2018',
    933: 'Inap.: did not receive income from VA pension in 2018',
    934: 'Inap.: did not receive income from other retirement pay or pensions in 2018',
    935: 'Inap.: did not receive income from annuities in 2018',
    936: 'Inap.: did not receive income from IRAs in 2018',
    937: 'Inap.: did not receive income from other sources for retirement in 2018',
    938: 'Inap.: did not receive income from retirement pay or pensions in 2018',
    939: 'Inap.: did not receive income from other retirement in 2018',
    940: 'no other FU member with transfer income in 2018',
    941: 'did not receive income from rent in 2020 ({}=5)',
    942: 'DK, NA, or RF whether received income from rent in 2020 ({}=8 or 9)',
    943: 'Inap.: did not receive income from rent in 2020 ({}=5)',
    944: 'amount of income from rent in 2020 is zero ({}=0)',
    945: 'Inap.: did not receive income from dividends in 2020 ({}=5)',
    946: 'DK, NA, or RF whether received dividends in 2020 ({}=8 or 9)',
    947: 'Inap.: did not receive income from interest in 2020 ({}=5)',
    948: 'DK, NA, or RF whether received income from interest in 2020 ({}=8 or 9)',
    949: 'Inap.: did not receive income from trust funds or royalties in 2020 ({}=5)',
    950: 'DK, NA, or RF whether had income from trust funds or royalties in 2020 ({}=8 or 9)',
    951: 'Inap.: did not receive income from VA pension in 2020 or DK, NA, or RF whether received income from VA pension in 2020 ({}=0, 8, or 9 and {}=0, 8, or 9 and {}=0, 8, or 9 and {}=0, 8, or 9)',
    952: 'Inap.: did not receive income from non-VA retirement pay or pensions in 2020 ({}=5)',
    953: 'DK, NA, or RF whether received income from non-VA retirement pay or pensions in 2020 ({}=8 or 9)',
    954: 'Inap.: did not receive income from annuities in 2020 ({}=5)',
    955: 'DK, NA, or RF whether received income from annuities in 2020 ({}=8 or 9)',
    956: 'Inap.: did not receive income from other sources for retirement in 2020 ({}=5)',
    957: 'DK, NA, or RF whether received income from other sources for retirement in 2020 ({}=8 or 9)',
    958: 'Inap.: did not receive income from IRAs in 2020 ({}=5)',
    959: 'DK, NA, or RF whether received income from IRAs in 2020 ({}=8 or 9)',
    960: 'DK, NA, or RF whether received rent income in 2020 ({}=8 or 9)',
    961: 'no income from dividends in 2020 ({}=5)',
    962: 'DK, NA, or RF whether received income from dividends in 2020 ({}=8 or 9)',
    963: 'DK, NA, or RF whether had income from dividends in 2020 ({}=8 or 9)',
    964: 'no income from interest in 2020 ({}=5)',
    965: 'DK, NA, or RF whether had income from interest in 2020 ({}=8 or 9)',
    966: 'no income from trust funds or royalties in 2020 ({}=5)',
    967: 'did not receive any income from VA in 2020 or DK, NA, or RF whether received any income from VA in 2020 ({}=5, 8, or 9 and {}=5, 8, or 9 and {}=5, 8, or 9 and {}=5, 8, or 9)',
    968: 'did not receive income from retirement pay or pensions in 2020 ({}=5)',
    969: 'DK, NA, or RF whether received income from retirement pay or pensions in 2020 ({}=8 or 9)',
    970: 'did not receive income from annuities in 2020 ({}=5)',
    971: 'did not receive income from other retirement in 2020 ({}=5)',
    972: 'DK, NA, or RF whether received income from other retirement in 2020 ({}=8 or 9)',
    973: 'did not receive income from IRAs in 2020 ({}=5)',
    974: 'did not receive income from rent in 2020',
    975: 'Inap.: did not receive income from dividends in 2020',
    976: 'Inap.: did not receive income from interest in 2020',
    977: 'Inap.: did not receive income from trust funds or royalties in 2020',
    978: 'Inap.: did not receive income from VA pension in 2020',
    979: 'Inap.: did not receive income from other retirement pay or pensions in 2020',
    980: 'Inap.: did not receive income from annuities in 2020',
    981: 'Inap.: did not receive income from IRAs in 2020',
    982: 'Inap.: did not receive income from other sources for retirement in 2020',
    983: 'Inap.: did not receive income from retirement pay or pensions in 2020',
    984: 'Inap.: did not receive income from other retirement in 2020',
    985: 'no other FU member with transfer income in 2020',
    986: 'did not receive income from rent in 2022 ({}=5)',
    987: 'DK, NA, or RF whether received income from rent in 2022 ({}=8 or 9)',
    988: 'Inap.: did not receive income from rent in 2022 ({}=5)',
    989: 'amount of income from rent in 2022 is zero ({}=0)',
    990: 'Inap.: did not receive income from dividends in 2022 ({}=5)',
    991: 'DK, NA, or RF whether received dividends in 2022 ({}=8 or 9)',
    992: 'Inap.: did not receive income from interest in 2022 ({}=5)',
    993: 'DK, NA, or RF whether received income from interest in 2022 ({}=8 or 9)',
    994: 'Inap.: did not receive income from trust funds or royalties in 2022 ({}=5)',
    995: 'DK, NA, or RF whether had income from trust funds or royalties in 2022 ({}=8 or 9)',
    996: 'Inap.: did not receive income from VA pension in 2022 or DK, NA, or RF whether received income from VA pension in 2022 ({}=0, 8, or 9 and {}=0, 8, or 9 and {}=0, 8, or 9 and {}=0, 8, or 9)',
    997: 'Inap.: did not receive income from non-VA retirement pay or pensions in 2022 ({}=5)',
    998: 'DK, NA, or RF whether received income from non-VA retirement pay or pensions in 2022 ({}=8 or 9)',
    999: 'Inap.: did not receive income from annuities in 2022 ({}=5)',
    1000: 'DK, NA, or RF whether received income from annuities in 2022 ({}=8 or 9)',
    1001: 'Inap.: did not receive income from other sources for retirement in 2022 ({}=5)',
    1002: 'DK, NA, or RF whether received income from other sources for retirement in 2022 ({}=8 or 9)',
    1003: 'Inap.: did not receive income from IRAs in 2022 ({}=5)',
    1004: 'DK, NA, or RF whether received income from IRAs in 2022 ({}=8 or 9)',
    1005: 'DK, NA, or RF whether received rent income in 2022 ({}=8 or 9)',
    1006: 'no income from dividends in 2022 ({}=5)',
    1007: 'DK, NA, or RF whether received income from dividends in 2022 ({}=8 or 9)',
    1008: 'DK, NA, or RF whether had income from dividends in 2022 ({}=8 or 9)',
    1009: 'no income from interest in 2022 ({}=5)',
    1010: 'DK, NA, or RF whether had income from interest in 2022 ({}=8 or 9)',
    1011: 'no income from trust funds or royalties in 2022 ({}=5)',
    1012: 'did not receive any income from VA in 2022 or DK, NA, or RF whether received any income from VA in 2022 ({}=5, 8, or 9 and {}=5, 8, or 9 and {}=5, 8, or 9 and {}=5, 8, or 9)',
    1013: 'did not receive income from retirement pay or pensions in 2022 ({}=5)',
    1014: 'DK, NA, or RF whether received income from retirement pay or pensions in 2022 ({}=8 or 9)',
    1015: 'did not receive income from annuities in 2022 ({}=5)',
    1016: 'did not receive income from other retirement in 2022 ({}=5)',
    1017: 'DK, NA, or RF whether received income from other retirement in 2022 ({}=8 or 9)',
    1018: 'did not receive income from IRAs in 2022 ({}=5)',
    1019: 'did not receive income from rent in 2022',
    1020: 'Inap.: did not receive income from dividends in 2022',
    1021: 'Inap.: did not receive income from interest in 2022',
    1022: 'Inap.: did not receive income from trust funds or royalties in 2022',
    1023: 'Inap.: did not receive income from VA pension in 2022',
    1024: 'Inap.: did not receive income from other retirement pay or pensions in 2022',
    1025: 'Inap.: did not receive income from annuities in 2022',
    1026: 'Inap.: did not receive income from IRAs in 2022',
    1027: 'Inap.: did not receive income from other sources for retirement in 2022',
    1028: 'Inap.: did not receive income from retirement pay or pensions in 2022',
    1029: 'Inap.: did not receive income from other retirement in 2022',
    1030: 'no other FU member with transfer income in 2022',
}

_UNIVERSES = {
    0: (0,0,(0,1)),
    1: (0,0,(2,3)),
    2: (0,0,(4,3)),
    3: (0,0,(5,3)),
    4: (0,0,(0,6)),
    5: (0,0,(7,8)),
    6: (0,0,(9,)),
    7: (0,0,(0,10)),
    8: (0,0,(11,)),
    9: (0,0,(0,12,13)),
    10: (0,0,(0,14)),
    11: (0,0,(0,15)),
    12: (0,0,(16,)),
    13: (0,0,(0,17)),
    14: (0,0,(18,)),
    15: (0,0,(0,19)),
    16: (0,0,(20,)),
    17: (0,0,(21,)),
    18: (0,0,(22,)),
    19: (0,0,(23,)),
    20: (0,0,(24,)),
    21: (0,0,(25,26,27)),
    22: (0,0,(25,26,27,28)),
    23: (0,0,(25,26,27,29)),
    24: (0,0,(25,26,27,29,30)),
    25: (0,0,(25,26,27,28,31)),
    26: (0,0,(32,33,26,27,28)),
    27: (0,0,(32,33,26,27,28,34)),
    28: (0,0,(32,33,26,27,28,34,35)),
    29: (0,0,(32,33,26,27,28,34,35,36)),
    30: (0,0,(32,33,26,27,28,37)),
    31: (0,0,(32,33,26,27,28,37,38)),
    32: (0,0,(32,33,39,28,40)),
    33: (0,0,(32,33,26,27,28,40,41)),
    34: (0,0,(32,33,26,27,28,40,42)),
    35: (0,0,(32,33,26,27,28,40,43)),
    36: (0,0,(32,33,26,27,28,40)),
    37: (0,0,(32,33,26,27,28,40,44)),
    38: (0,0,(32,33,26,27,28,40,44,41)),
    39: (0,0,(32,33,26,27,28,40,44,42)),
    40: (0,0,(32,33,26,27,28,40,44,43)),
    41: (0,0,(32,33,26,27,28,45)),
    42: (0,0,(25,26,27,46)),
    43: (0,0,(25,26,27,46,38)),
    44: (0,0,(25,26,47)),
    45: (0,0,(48,47)),
    46: (0,0,(49,33,26,27)),
    47: (0,0,(49,33,26,27,28)),
    48: (0,0,(49,33,26,27,29)),
    49: (0,0,(49,33,26,27,29,30)),
    50: (0,0,(49,33,26,27,28,31)),
    51: (0,0,(50,51,33,26,27,28)),
    52: (0,0,(50,51,33,26,27,28,34)),
    53: (0,0,(50,51,33,26,27,28,34,35)),
    54: (0,0,(50,51,33,26,27,28,34,35,36)),
    55: (0,0,(50,51,33,26,27,28,37)),
    56: (0,0,(50,51,33,26,27,28,37,38)),
    57: (0,0,(50,52,33,26,27,28,37)),
    58: (0,0,(50,51,33,26,27,28,40)),
    59: (0,0,(50,51,33,26,27,28,40,41)),
    60: (0,0,(50,51,33,26,27,28,40,42)),
    61: (0,0,(50,51,33,26,27,28,40,43)),
    62: (0,0,(50,51,33,26,27,28,40,44)),
    63: (0,0,(50,51,33,26,27,28,40,44,41)),
    64: (0,0,(50,51,33,26,27,28,40,44,42)),
    65: (0,0,(50,51,33,26,27,28,40,44,43)),
    66: (0,0,(50,52,33,26,27,28,45)),
    67: (0,0,(50,51,33,26,27,28,45)),
    68: (0,0,(49,33,26,27,46)),
    69: (0,0,(49,33,26,27,46,38)),
    70: (0,0,(49,33,26,53)),
    71: (0,0,(49,54,53)),
    72: (0,0,(55,56)),
    73: (0,0,(55,57)),
    74: (0,0,(55,58)),
    75: (0,0,(55,)),
    76: (0,0,(0,59)),
    77: (0,0,(60,61)),
    78: (0,0,(62,)),
    79: (0,0,(0,63)),
    80: (0,0,(64,65)),
    81: (0,0,(0,12,63)),
    82: (0,0,(66,)),
    83: (0,0,(0,67,68)),
    84: (0,0,(0,69,63)),
    85: (0,0,(66,63)),
    86: (0,0,(64,70)),
    87: (0,0,(64,71)),
    88: (0,0,(0,72)),
    89: (0,0,(60,73)),
    90: (0,0,(60,74)),
    91: (0,0,(60,75)),
    92: (0,0,(76,77)),
    93: (0,0,(76,77,28)),
    94: (0,0,(76,77,28,34)),
    95: (0,0,(78,79,77,80)),
    96: (0,0,(81,77)),
    97: (0,0,(81,77,28)),
    98: (0,0,(81,77,28,82)),
    99: (0,0,(78,83,77,82)),
    100: (0,0,(84,85)),
    101: (0,0,(84,85,86)),
    102: (0,0,(84,85,80)),
    103: (0,0,(49,79,77)),
    104: (0,0,(49,79,77,28)),
    105: (0,0,(49,79,77,28,34)),
    106: (0,0,(78,52,79,77,80)),
    107: (0,0,(49,83,77)),
    108: (0,0,(49,83,77,28)),
    109: (0,0,(49,83,77,28,82)),
    110: (0,0,(78,52,83,77,82)),
    111: (0,0,(49,87,85)),
    112: (0,0,(49,87,85,80)),
    113: (0,0,(78,88,89)),
    114: (0,0,(90,)),
    115: (0,0,(91,92)),
    116: (0,0,(93,)),
    117: (0,0,(91,94)),
    118: (0,0,(0,)),
    119: (0,0,(95,)),
    120: (0,0,(96,)),
    121: (0,0,(97,)),
    122: (0,0,(0,98)),
    123: (0,0,(99,61)),
    124: (Decimal('0.00'),Decimal('0.00'),(100,101)),
    125: (0,0,(100,)),
    126: (Decimal('0.00'),Decimal('0.00'),(102,)),
    127: (0,0,(102,)),
    128: (Decimal('0.00'),Decimal('0.00'),(103,)),
    129: (0,0,(103,)),
    130: (Decimal('0.00'),Decimal('0.00'),(104,)),
    131: (0,0,(104,)),
    132: (Decimal('0.00'),Decimal('0.00'),(105,)),
    133: (0,0,(105,)),
    134: (0,0,(106,107)),
    135: (0,0,(108,109)),
    136: (Decimal('0.00'),Decimal('0.00'),(110,)),
    137: (0,0,(110,)),
    138: (Decimal('0.00'),Decimal('0.00'),(111,)),
    139: (0,0,(111,)),
    140: (0,0,(112,113)),
    141: (Decimal('0.00'),Decimal('0.00'),(114,)),
    142: (0,0,(114,)),
    143: (0,0,(115,116)),
    144: (Decimal('0.00'),Decimal('0.00'),(117,)),
    145: (0,0,(117,)),
    146: (0,0,(118,119)),
    147: (0,0,(120,)),
    148: (0,0,(121,122)),
    149: (Decimal('0.00'),Decimal('0.00'),(121,122,123)),
    150: (0,0,(121,122,123)),
    151: (Decimal('0.00'),Decimal('0.00'),(121,122,124)),
    152: (0,0,(121,122,124)),
    153: (0,0,(121,122,125)),
    154: (0,0,(121,122,126)),
    155: (0,0,(121,122,127)),
    156: (0,0,(121,128,107)),
    157: (Decimal('0.00'),Decimal('0.00'),(121,122,129)),
    158: (0,0,(130,122,129)),
    159: (0,0,(121,131,132)),
    160: (0,0,(133,134)),
    161: (0,0,(133,134,135)),
    162: (0,0,(133,134,135,136)),
    163: (0,0,(133,134,135,136,137)),
    164: (0,0,(133,134,135,136,138)),
    165: (0,0,(133,134,139)),
    166: (0,0,(133,134,139,140)),
    167: (0,0,(133,134,139,140,141)),
    168: (0,0,(133,134,139,140,142)),
    169: (Decimal('0.00'),Decimal('0.00'),(133,134,143,144,145)),
    170: (0,0,(0,146,147)),
    171: (0,0,(121,148,146,147)),
    172: (0,0,(149,)),
    173: (0,0,(150,)),
    174: (Decimal('0.00'),Decimal('0.00'),(151,)),
    175: (0,0,(151,)),
    176: (0,0,(106,152)),
    177: (0,0,(121,153)),
    178: (0,0,(154,155)),
    179: (0,0,(121,153,156)),
    180: (0,0,(121,128,152)),
    181: (0,0,(157,)),
    182: (Decimal('0.00'),Decimal('0.00'),(158,)),
    183: (0,0,(158,)),
    184: (0,0,(106,159)),
    185: (0,0,(121,160)),
    186: (0,0,(154,161)),
    187: (0,0,(121,160,162)),
    188: (0,0,(121,128,159)),
    189: (0,0,(163,)),
    190: (Decimal('0.00'),Decimal('0.00'),(164,)),
    191: (0,0,(164,)),
    192: (0,0,(106,165)),
    193: (0,0,(121,166)),
    194: (0,0,(154,167)),
    195: (0,0,(121,166,168)),
    196: (0,0,(121,128,165)),
    197: (0,0,(169,101)),
    198: (0,0,(169,)),
    199: (Decimal('0.00'),Decimal('0.00'),(170,)),
    200: (0,0,(170,)),
    201: (Decimal('0.00'),Decimal('0.00'),(171,)),
    202: (0,0,(171,)),
    203: (Decimal('0.00'),Decimal('0.00'),(172,)),
    204: (0,0,(172,)),
    205: (0,0,(173,109)),
    206: (Decimal('0.00'),Decimal('0.00'),(173,)),
    207: (0,0,(173,)),
    208: (Decimal('0.00'),Decimal('0.00'),(174,)),
    209: (0,0,(174,)),
    210: (Decimal('0.00'),Decimal('0.00'),(175,)),
    211: (0,0,(175,)),
    212: (0,0,(176,)),
    213: (0,0,(121,177)),
    214: (Decimal('0.00'),Decimal('0.00'),(121,177,178)),
    215: (0,0,(121,177,178)),
    216: (Decimal('0.00'),Decimal('0.00'),(121,177,179)),
    217: (0,0,(121,177,179)),
    218: (0,0,(121,177,180)),
    219: (0,0,(121,177,181)),
    220: (Decimal('0.00'),Decimal('0.00'),(121,177,182)),
    221: (0,0,(130,177,182)),
    222: (0,0,(183,)),
    223: (0,0,(183,184)),
    224: (0,0,(183,184,185)),
    225: (0,0,(183,184,186)),
    226: (0,0,(187,)),
    227: (0,0,(188,189)),
    228: (0,0,(188,189,190)),
    229: (0,0,(188,189,191)),
    230: (0,0,(192,)),
    231: (0,0,(192,193)),
    232: (0,0,(192,193,194)),
    233: (0,0,(192,195)),
    234: (0,0,(192,195,196)),
    235: (0,0,(192,195,197)),
    236: (0,0,(198,199,195,197,200)),
    237: (0,0,(201,199,195,197,200)),
    238: (0,0,(198,199,195,197,202)),
    239: (0,0,(201,199,195,197,202)),
    240: (0,0,(192,195,203)),
    241: (0,0,(198,199,195,204,203)),
    242: (0,0,(201,199,195,204,203)),
    243: (0,0,(205,199,195,203,206)),
    244: (0,0,(207,199,195,203,206)),
    245: (0,0,(192,195,208)),
    246: (0,0,(192,195,208,209)),
    247: (0,0,(192,195,208,210)),
    248: (0,0,(211,199,195,208,212)),
    249: (0,0,(213,199,195,208,212)),
    250: (0,0,(192,195,214)),
    251: (0,0,(192,195,214,215)),
    252: (0,0,(192,195,214,215,216)),
    253: (0,0,(192,195,214,215,217)),
    254: (0,0,(218,199,195,214,215,219)),
    255: (0,0,(213,199,195,214,215,219)),
    256: (0,0,(220,199,195,221)),
    257: (0,0,(201,199,195,221)),
    258: (0,0,(222,199,195,221)),
    259: (0,0,(192,223)),
    260: (0,0,(198,199,223,204)),
    261: (0,0,(201,199,223,204)),
    262: (0,0,(224,)),
    263: (0,0,(224,225)),
    264: (0,0,(0,226,225,227)),
    265: (0,0,(224,225,227)),
    266: (0,0,(78,226,225,227,228)),
    267: (0,0,(224,225,227,229)),
    268: (0,0,(224,225,230)),
    269: (0,0,(231,226,225,230,232)),
    270: (0,0,(233,226,225,230,232)),
    271: (0,0,(234,226,225,230,232)),
    272: (0,0,(235,226,225,230,232)),
    273: (0,0,(236,226,225,230,232)),
    274: (0,0,(224,225,230,237)),
    275: (0,0,(224,225,230,238)),
    276: (0,0,(231,226,225,230,238,232)),
    277: (0,0,(233,226,225,230,238,232)),
    278: (0,0,(234,226,225,230,238,232)),
    279: (0,0,(235,226,225,230,238,232)),
    280: (0,0,(236,226,225,230,238,232)),
    281: (0,0,(224,225,230,239)),
    282: (0,0,(224,225,230,240)),
    283: (0,0,(241,226,225,230,240)),
    284: (0,0,(242,226,225,230,240)),
    285: (0,0,(243,226,225,230,240)),
    286: (0,0,(224,225,244)),
    287: (0,0,(224,225,244,245)),
    288: (0,0,(224,225,246,246)),
    289: (0,0,(0,226,225,227,246)),
    290: (0,0,(224,225,227,246)),
    291: (0,0,(78,226,225,227,228,246)),
    292: (0,0,(224,225,227,229,246)),
    293: (0,0,(224,225,230,246)),
    294: (0,0,(231,226,225,230,232,246)),
    295: (0,0,(233,226,225,230,232,246)),
    296: (0,0,(234,226,225,230,232,246)),
    297: (0,0,(235,226,225,230,232,246)),
    298: (0,0,(236,226,225,230,232,246)),
    299: (0,0,(224,225,230,237,246)),
    300: (0,0,(224,225,230,238,246)),
    301: (0,0,(231,226,225,230,238,232,246)),
    302: (0,0,(233,226,225,230,238,232,246)),
    303: (0,0,(234,226,225,230,238,232,246)),
    304: (0,0,(235,226,225,230,238,232,246)),
    305: (0,0,(236,226,225,230,238,232,246)),
    306: (0,0,(224,225,230,239,246)),
    307: (0,0,(224,225,230,240,246)),
    308: (0,0,(241,226,225,230,240,246)),
    309: (0,0,(242,226,225,230,240,246)),
    310: (0,0,(243,226,225,230,240,246)),
    311: (0,0,(224,225,244,246)),
    312: (0,0,(224,225,244,245,246)),
    313: (0,0,(121,199)),
    314: (0,0,(121,199,193)),
    315: (0,0,(121,199,193,194)),
    316: (0,0,(121,199,195)),
    317: (0,0,(121,199,195,196)),
    318: (0,0,(121,199,195,197)),
    319: (0,0,(121,247,199,195,197,200)),
    320: (0,0,(121,248,199,195,197,200)),
    321: (0,0,(121,247,199,195,197,202)),
    322: (0,0,(121,248,199,195,197,202)),
    323: (0,0,(121,199,195,203)),
    324: (0,0,(121,247,199,195,204,203)),
    325: (0,0,(121,248,199,195,204,203)),
    326: (0,0,(121,249,199,195,203,206)),
    327: (0,0,(121,250,199,195,203,206)),
    328: (0,0,(121,199,195,208)),
    329: (0,0,(121,199,195,208,209)),
    330: (0,0,(121,199,195,208,210)),
    331: (0,0,(121,251,199,195,208,212)),
    332: (0,0,(121,252,199,195,208,212)),
    333: (0,0,(121,199,195,214)),
    334: (0,0,(121,199,195,214,215)),
    335: (0,0,(121,199,195,214,215,216)),
    336: (0,0,(121,199,195,214,215,217)),
    337: (0,0,(121,253,199,195,214,215,219)),
    338: (0,0,(121,252,199,195,214,215,219)),
    339: (0,0,(121,254,199,195,221)),
    340: (0,0,(121,248,199,195,221)),
    341: (0,0,(121,255,199,195,221)),
    342: (0,0,(121,199,223)),
    343: (0,0,(121,247,199,223,204)),
    344: (0,0,(121,248,199,223,204)),
    345: (0,0,(121,226)),
    346: (0,0,(121,226,225)),
    347: (0,0,(121,148,226,225,227)),
    348: (0,0,(121,226,225,227)),
    349: (0,0,(121,256,226,225,227,228)),
    350: (0,0,(121,226,225,227,229)),
    351: (0,0,(121,226,225,230)),
    352: (0,0,(121,257,226,225,230,232)),
    353: (0,0,(121,258,226,225,230,232)),
    354: (0,0,(121,259,226,225,230,232)),
    355: (0,0,(121,260,226,225,230,232)),
    356: (0,0,(121,261,226,225,230,232)),
    357: (0,0,(121,226,225,230,237)),
    358: (0,0,(121,226,225,230,238)),
    359: (0,0,(121,257,226,225,230,238,232)),
    360: (0,0,(121,258,226,225,230,238,232)),
    361: (0,0,(121,259,226,225,230,238,232)),
    362: (0,0,(121,260,226,225,230,238,232)),
    363: (0,0,(121,261,226,225,230,238,232)),
    364: (0,0,(121,226,225,230,239)),
    365: (0,0,(121,226,225,230,240)),
    366: (0,0,(121,262,226,225,230,240)),
    367: (0,0,(121,263,226,225,230,240)),
    368: (0,0,(121,264,226,225,230,240)),
    369: (0,0,(121,226,225,244)),
    370: (0,0,(121,226,225,244,245)),
    371: (0,0,(121,226,225,246,246)),
    372: (0,0,(121,148,226,225,227,246)),
    373: (0,0,(121,226,225,227,246)),
    374: (0,0,(121,256,226,225,227,228,246)),
    375: (0,0,(121,226,225,227,229,246)),
    376: (0,0,(121,226,225,230,246)),
    377: (0,0,(121,257,226,225,230,232,246)),
    378: (0,0,(121,258,226,225,230,232,246)),
    379: (0,0,(121,259,226,225,230,232,246)),
    380: (0,0,(121,260,226,225,230,232,246)),
    381: (0,0,(121,261,226,225,230,232,246)),
    382: (0,0,(121,226,225,230,237,246)),
    383: (0,0,(121,226,225,230,238,246)),
    384: (0,0,(121,257,226,225,230,238,232,246)),
    385: (0,0,(121,258,226,225,230,238,232,246)),
    386: (0,0,(121,259,226,225,230,238,232,246)),
    387: (0,0,(121,260,226,225,230,238,232,246)),
    388: (0,0,(121,261,226,225,230,238,232,246)),
    389: (0,0,(121,226,225,230,239,246)),
    390: (0,0,(121,226,225,230,240,246)),
    391: (0,0,(121,262,226,225,230,240,246)),
    392: (0,0,(121,263,226,225,230,240,246)),
    393: (0,0,(121,264,226,225,230,240,246)),
    394: (0,0,(121,226,225,244,246)),
    395: (0,0,(121,226,225,244,245,246)),
    396: (0,0,(121,146,147)),
    397: (0,0,(265,101)),
    398: (0,0,(265,)),
    399: (Decimal('0.00'),Decimal('0.00'),(266,)),
    400: (0,0,(266,)),
    401: (Decimal('0.00'),Decimal('0.00'),(267,)),
    402: (0,0,(267,)),
    403: (Decimal('0.00'),Decimal('0.00'),(268,)),
    404: (0,0,(268,)),
    405: (0,0,(269,109)),
    406: (Decimal('0.00'),Decimal('0.00'),(269,)),
    407: (0,0,(269,)),
    408: (Decimal('0.00'),Decimal('0.00'),(270,)),
    409: (0,0,(270,)),
    410: (Decimal('0.00'),Decimal('0.00'),(271,)),
    411: (0,0,(271,)),
    412: (0,0,(272,)),
    413: (0,0,(121,273)),
    414: (Decimal('0.00'),Decimal('0.00'),(121,273,274)),
    415: (0,0,(121,273,274)),
    416: (Decimal('0.00'),Decimal('0.00'),(121,273,275)),
    417: (0,0,(121,273,275)),
    418: (0,0,(121,273,276)),
    419: (0,0,(121,273,277)),
    420: (Decimal('0.00'),Decimal('0.00'),(121,273,278)),
    421: (0,0,(130,273,278)),
    422: (0,0,(279,280)),
    423: (0,0,(281,)),
    424: (0,0,(282,)),
    425: (0,0,(283,)),
    426: (0,0,(284,)),
    427: (0,0,(285,)),
    428: (0,0,(286,)),
    429: (0,0,(287,)),
    430: (0,0,(288,)),
    431: (0,0,(289,)),
    432: (0,0,(290,)),
    433: (0,0,(121,291)),
    434: (0,0,(121,291,280,101)),
    435: (0,0,(121,291,280)),
    436: (0,0,(121,291,292)),
    437: (0,0,(121,291,293)),
    438: (0,0,(121,291,294)),
    439: (0,0,(121,291,295)),
    440: (0,0,(121,291,296)),
    441: (0,0,(297,298,299)),
    442: (0,0,(300,301,302)),
    443: (0,0,(183,184,185,303)),
    444: (0,0,(183,184,186,303)),
    445: (0,0,(188,189,190,304)),
    446: (0,0,(188,189,305,191)),
    447: (0,0,(188,189,306,304)),
    448: (0,0,(224,199)),
    449: (0,0,(224,199,193,307)),
    450: (0,0,(224,199,193,194,307)),
    451: (0,0,(224,199,308,307)),
    452: (0,0,(224,199,308,307,309)),
    453: (0,0,(224,199,308,307,197)),
    454: (0,0,(198,226,199,308,307,197,200)),
    455: (0,0,(201,226,199,308,307,197,200)),
    456: (0,0,(224,199,308,307,197,200)),
    457: (0,0,(198,226,199,308,307,197,202)),
    458: (0,0,(201,226,199,308,307,197,202)),
    459: (0,0,(224,199,308,307,310,214)),
    460: (0,0,(198,226,199,308,307,310,214,204)),
    461: (0,0,(201,226,199,308,307,310,214,204)),
    462: (0,0,(224,199,308,307,310,214,204)),
    463: (0,0,(205,206,226,199,308,307,310,214)),
    464: (0,0,(207,206,226,199,308,307,310,214)),
    465: (0,0,(224,199,308,307,208,214)),
    466: (0,0,(224,199,308,307,208,214,311,312)),
    467: (0,0,(224,199,308,307,208,214,313,312)),
    468: (0,0,(224,199,308,307,208,214,314,312)),
    469: (0,0,(224,199,308,208,307,214)),
    470: (0,0,(224,199,308,307,208,214,215)),
    471: (0,0,(224,199,308,307,208,214,215,315,316)),
    472: (0,0,(224,199,308,307,208,214,215,317,316)),
    473: (0,0,(224,199,308,307,208,214,215,318,316)),
    474: (0,0,(220,226,199,308,307,221)),
    475: (0,0,(319,226,199,308,307,221)),
    476: (0,0,(222,226,199,308,307,221)),
    477: (0,0,(224,199,223)),
    478: (0,0,(198,226,199,223,204)),
    479: (0,0,(201,226,199,223,204)),
    480: (0,0,(78,226,225,227,228,320)),
    481: (0,0,(224,225,227,229,320)),
    482: (0,0,(321,226,225,230,232)),
    483: (0,0,(322,226,225,230,232)),
    484: (0,0,(323,226,225,230,232)),
    485: (0,0,(324,226,225,230,232)),
    486: (0,0,(321,226,225,230,238,232)),
    487: (0,0,(322,226,225,230,238,232)),
    488: (0,0,(323,226,225,230,238,232)),
    489: (0,0,(324,226,225,230,238,232)),
    490: (0,0,(224,225,325,326)),
    491: (0,0,(224,225,325)),
    492: (0,0,(224,225,325,245,327,328)),
    493: (0,0,(224,225,325,245,329,328)),
    494: (0,0,(224,225,330)),
    495: (0,0,(224,225,246)),
    496: (0,0,(0,226,225,246,227)),
    497: (0,0,(224,225,246,227)),
    498: (0,0,(78,226,225,246,227,228,331)),
    499: (0,0,(224,225,246,227,229,331)),
    500: (0,0,(224,225,246,230)),
    501: (0,0,(231,226,225,246,230,232)),
    502: (0,0,(321,226,225,246,230,232)),
    503: (0,0,(322,226,225,246,230,232)),
    504: (0,0,(323,226,225,246,230,232)),
    505: (0,0,(324,226,225,246,230,232)),
    506: (0,0,(224,225,246,230,237)),
    507: (0,0,(224,225,246,230,238)),
    508: (0,0,(231,226,225,246,230,238,232)),
    509: (0,0,(321,226,225,246,230,238,232)),
    510: (0,0,(322,226,225,246,230,238,232)),
    511: (0,0,(323,226,225,246,230,238,232)),
    512: (0,0,(324,226,225,246,230,238,232)),
    513: (0,0,(224,225,246,230,239)),
    514: (0,0,(224,225,246,230,240)),
    515: (0,0,(241,226,225,246,230,240)),
    516: (0,0,(242,226,225,246,230,240)),
    517: (0,0,(243,226,225,246,230,240)),
    518: (0,0,(224,225,246,325,326)),
    519: (0,0,(224,225,246,325)),
    520: (0,0,(224,225,246,325,245,327,332)),
    521: (0,0,(224,225,246,325,245,329,332)),
    522: (0,0,(224,225,246,330)),
    523: (0,0,(121,226,199)),
    524: (0,0,(121,226,199,193,307)),
    525: (0,0,(121,226,199,193,194,307)),
    526: (0,0,(121,226,199,308,307)),
    527: (0,0,(121,226,199,308,307,309)),
    528: (0,0,(121,226,199,308,307,197)),
    529: (0,0,(121,247,226,199,308,307,197,200)),
    530: (0,0,(121,248,226,199,308,307,197,200)),
    531: (0,0,(121,226,199,308,307,197,200)),
    532: (0,0,(121,247,226,199,308,307,197,202)),
    533: (0,0,(121,248,226,199,308,307,197,202)),
    534: (0,0,(121,226,199,308,307,310,214)),
    535: (0,0,(121,247,226,199,308,307,310,214,204)),
    536: (0,0,(121,248,226,199,308,307,310,214,204)),
    537: (0,0,(121,226,199,308,307,310,214,204)),
    538: (0,0,(121,249,206,226,199,308,307,310,214)),
    539: (0,0,(121,250,206,226,199,308,307,310,214)),
    540: (0,0,(121,226,199,308,307,208,214)),
    541: (0,0,(121,226,199,308,307,208,214,311,312)),
    542: (0,0,(121,226,199,308,307,208,214,313,312)),
    543: (0,0,(121,226,199,308,307,208,214,314,312)),
    544: (0,0,(121,226,199,308,208,307,214)),
    545: (0,0,(121,226,199,308,307,208,214,215)),
    546: (0,0,(121,226,199,308,307,208,214,215,315,316)),
    547: (0,0,(121,226,199,308,307,208,214,215,317,316)),
    548: (0,0,(121,226,199,308,307,208,214,215,318,316)),
    549: (0,0,(121,254,226,199,308,307,221)),
    550: (0,0,(121,333,226,199,308,307,221)),
    551: (0,0,(121,255,226,199,308,307,221)),
    552: (0,0,(121,226,199,223)),
    553: (0,0,(121,247,226,199,223,204)),
    554: (0,0,(121,248,226,199,223,204)),
    555: (0,0,(121,256,226,225,227,228,334)),
    556: (0,0,(121,226,225,227,229,334)),
    557: (0,0,(121,335,226,225,230,232)),
    558: (0,0,(121,336,226,225,230,232)),
    559: (0,0,(121,337,226,225,230,232)),
    560: (0,0,(121,338,226,225,230,232)),
    561: (0,0,(121,335,226,225,230,238,232)),
    562: (0,0,(121,336,226,225,230,238,232)),
    563: (0,0,(121,337,226,225,230,238,232)),
    564: (0,0,(121,338,226,225,230,238,232)),
    565: (0,0,(121,226,225,325,326)),
    566: (0,0,(121,226,225,325)),
    567: (0,0,(121,226,225,325,245,327,339)),
    568: (0,0,(121,226,225,325,245,329,339)),
    569: (0,0,(121,226,225,330)),
    570: (0,0,(121,226,225,246)),
    571: (0,0,(121,148,226,225,246,227)),
    572: (0,0,(121,226,225,246,227)),
    573: (0,0,(121,256,226,225,246,227,228,340)),
    574: (0,0,(121,226,225,246,227,229,341)),
    575: (0,0,(121,226,225,246,230)),
    576: (0,0,(121,257,226,225,246,230,232)),
    577: (0,0,(121,335,226,225,246,230,232)),
    578: (0,0,(121,336,226,225,246,230,232)),
    579: (0,0,(121,337,226,225,246,230,232)),
    580: (0,0,(121,338,226,225,246,230,232)),
    581: (0,0,(121,226,225,246,230,237)),
    582: (0,0,(121,226,225,246,230,238)),
    583: (0,0,(121,257,226,225,246,230,238,232)),
    584: (0,0,(121,335,226,225,246,230,238,232)),
    585: (0,0,(121,336,226,225,246,230,238,232)),
    586: (0,0,(121,337,226,225,246,230,238,232)),
    587: (0,0,(121,338,226,225,246,230,238,232)),
    588: (0,0,(121,226,225,246,230,239)),
    589: (0,0,(121,226,225,246,230,240)),
    590: (0,0,(121,262,226,225,246,230,240)),
    591: (0,0,(121,263,226,225,246,230,240)),
    592: (0,0,(121,264,226,225,246,230,240)),
    593: (0,0,(121,226,225,246,325,326)),
    594: (0,0,(121,226,225,246,325)),
    595: (0,0,(121,226,225,246,325,245,327,342)),
    596: (0,0,(121,226,225,246,325,245,329,342)),
    597: (0,0,(121,226,225,246,330)),
    598: (0,0,(279,343)),
    599: (0,0,(344,)),
    600: (0,0,(345,)),
    601: (0,0,(346,)),
    602: (0,0,(347,)),
    603: (0,0,(348,)),
    604: (0,0,(349,)),
    605: (0,0,(350,)),
    606: (0,0,(351,)),
    607: (0,0,(352,)),
    608: (0,0,(353,)),
    609: (0,0,(121,354)),
    610: (0,0,(279,355,354,343)),
    611: (0,0,(121,354,343)),
    612: (0,0,(121,354,356)),
    613: (0,0,(121,354,357)),
    614: (0,0,(121,354,358)),
    615: (0,0,(121,354,359)),
    616: (0,0,(121,354,360)),
    617: (0,0,(361,)),
    618: (0,0,(362,)),
    619: (0,0,(279,355,343)),
    620: (0,0,(121,363)),
    621: (0,0,(121,364)),
    622: (0,0,(121,365)),
    623: (0,0,(121,366)),
    624: (0,0,(367,368)),
    625: (0,0,(367,369,370)),
    626: (0,0,(367,369,371)),
    627: (0,0,(279,372)),
    628: (0,0,(373,)),
    629: (0,0,(374,)),
    630: (0,0,(375,)),
    631: (0,0,(376,)),
    632: (0,0,(377,)),
    633: (0,0,(378,)),
    634: (0,0,(379,)),
    635: (0,0,(380,)),
    636: (0,0,(381,)),
    637: (0,0,(382,)),
    638: (0,0,(121,383)),
    639: (0,0,(279,355,383,372)),
    640: (0,0,(121,383,372)),
    641: (0,0,(121,383,384)),
    642: (0,0,(121,383,385)),
    643: (0,0,(121,383,386)),
    644: (0,0,(121,383,387)),
    645: (0,0,(121,383,388)),
    646: (0,0,(183,184,185,389)),
    647: (0,0,(183,184,186,389)),
    648: (0,0,(188,189,190,390)),
    649: (0,0,(188,189,391,191)),
    650: (0,0,(188,189,306,390)),
    651: (0,0,(224,199,193,392)),
    652: (0,0,(224,199,193,194,392)),
    653: (0,0,(224,199,308,392)),
    654: (0,0,(224,199,308,392,309)),
    655: (0,0,(224,199,308,392,197)),
    656: (0,0,(198,226,199,308,392,197,200)),
    657: (0,0,(201,226,199,308,392,197,200)),
    658: (0,0,(224,199,308,392,197,200)),
    659: (0,0,(198,226,199,308,392,197,202)),
    660: (0,0,(201,226,199,308,392,197,202)),
    661: (0,0,(224,199,308,392,310,393)),
    662: (0,0,(198,226,199,308,392,310,393,204)),
    663: (0,0,(201,226,199,308,392,310,393,204)),
    664: (0,0,(224,199,308,392,310,393,204)),
    665: (0,0,(224,199,308,392,310,393,394)),
    666: (0,0,(205,206,226,199,308,392,310,393)),
    667: (0,0,(207,206,226,199,308,392,310,393)),
    668: (0,0,(224,199,308,392,208,393)),
    669: (0,0,(224,199,308,392,208,393,311,312)),
    670: (0,0,(224,199,308,392,208,393,313,312)),
    671: (0,0,(224,199,308,392,208,393,314,312)),
    672: (0,0,(224,199,308,208,392,393)),
    673: (0,0,(224,199,308,392,208,393,215)),
    674: (0,0,(224,199,308,392,208,393,215,315,316)),
    675: (0,0,(224,199,308,392,208,393,215,317,316)),
    676: (0,0,(224,199,308,392,208,393,215,318,316)),
    677: (0,0,(220,226,199,308,392,221)),
    678: (0,0,(319,226,199,308,392,221)),
    679: (0,0,(222,226,199,308,392,221)),
    680: (0,0,(0,226,225,395,396)),
    681: (0,0,(224,225,395,396)),
    682: (0,0,(78,226,225,395,396,228,397)),
    683: (0,0,(224,225,395,396,229,397)),
    684: (0,0,(224,225,325,245,327,398)),
    685: (0,0,(224,225,325,245,329,398)),
    686: (0,0,(0,226,225,246,395,396)),
    687: (0,0,(224,225,246,395,396)),
    688: (0,0,(78,226,225,246,395,396,228,399)),
    689: (0,0,(224,225,246,395,396,229,400)),
    690: (0,0,(224,225,246,325,245,327,401)),
    691: (0,0,(224,225,246,325,245,329,401)),
    692: (0,0,(121,226,199,193,392)),
    693: (0,0,(121,226,199,193,194,392)),
    694: (0,0,(121,226,199,308,392)),
    695: (0,0,(121,226,199,308,392,309)),
    696: (0,0,(121,226,199,308,392,197)),
    697: (0,0,(121,247,226,199,308,392,197,200)),
    698: (0,0,(121,248,226,199,308,392,197,200)),
    699: (0,0,(121,226,199,308,392,197,200)),
    700: (0,0,(121,247,226,199,308,392,197,202)),
    701: (0,0,(121,248,226,199,308,392,197,202)),
    702: (0,0,(121,226,199,308,392,310,393)),
    703: (0,0,(121,247,226,199,308,392,310,393,204)),
    704: (0,0,(121,248,226,199,308,392,310,393,204)),
    705: (0,0,(121,226,199,308,392,310,393,204)),
    706: (0,0,(121,226,199,308,392,310,393,394)),
    707: (0,0,(121,249,206,226,199,308,392,310,393)),
    708: (0,0,(121,250,206,226,199,308,392,310,393)),
    709: (0,0,(121,226,199,308,392,208,393)),
    710: (0,0,(121,226,199,308,392,208,393,311,312)),
    711: (0,0,(121,226,199,308,392,208,393,313,312)),
    712: (0,0,(121,226,199,308,392,208,393,314,312)),
    713: (0,0,(121,226,199,308,208,392,393)),
    714: (0,0,(121,226,199,308,392,208,393,215)),
    715: (0,0,(121,226,199,308,392,208,393,215,315,316)),
    716: (0,0,(121,226,199,308,392,208,393,215,317,316)),
    717: (0,0,(121,226,199,308,392,208,393,215,318,316)),
    718: (0,0,(121,226,199,308,392,221)),
    719: (0,0,(121,254,226,199,308,392,221)),
    720: (0,0,(121,333,226,199,308,392,221)),
    721: (0,0,(121,255,226,199,308,392,221)),
    722: (0,0,(121,148,226,225,395,396)),
    723: (0,0,(121,226,225,395,396)),
    724: (0,0,(121,256,226,225,395,396,228,402)),
    725: (0,0,(121,226,225,395,396,229,402)),
    726: (0,0,(121,148,226,225,246,395,396)),
    727: (0,0,(121,226,225,246,395,396)),
    728: (0,0,(121,256,226,225,246,395,396,228,403)),
    729: (0,0,(121,226,225,246,395,396,229,403)),
    730: (0,0,(121,226,225,246,325,245,329,404)),
    731: (0,0,(405,)),
    732: (0,0,(406,)),
    733: (0,0,(279,355,372)),
    734: (0,0,(121,407)),
    735: (0,0,(121,408)),
    736: (0,0,(121,409)),
    737: (0,0,(121,410)),
    738: (0,0,(279,411)),
    739: (0,0,(412,)),
    740: (0,0,(413,)),
    741: (0,0,(414,)),
    742: (0,0,(415,)),
    743: (0,0,(416,)),
    744: (0,0,(417,)),
    745: (0,0,(418,)),
    746: (0,0,(419,)),
    747: (0,0,(420,)),
    748: (0,0,(421,)),
    749: (0,0,(422,423)),
    750: (0,0,(279,424,423,411)),
    751: (0,0,(422,423,425)),
    752: (0,0,(422,423,426)),
    753: (0,0,(422,423,427)),
    754: (0,0,(422,428)),
    755: (0,0,(422,428,429)),
    756: (0,0,(430,298,431,432,433)),
    757: (0,0,(434,431,432,433,435)),
    758: (0,0,(436,437,438,439,440)),
    759: (0,0,(441,438,439,442,443)),
    760: (0,0,(444,)),
    761: (0,0,(445,446)),
    762: (0,0,(445,446,447,448)),
    763: (0,0,(445,446,449,448)),
    764: (0,0,(450,)),
    765: (0,0,(451,452)),
    766: (0,0,(451,452,453,454)),
    767: (0,0,(451,452,453,455,456,457)),
    768: (0,0,(451,452,458,454)),
    769: (0,0,(224,199,193,459)),
    770: (0,0,(224,199,193,194,459)),
    771: (0,0,(224,199,308,459)),
    772: (0,0,(224,199,308,459,309)),
    773: (0,0,(224,199,308,459,197)),
    774: (0,0,(198,226,199,308,459,197,200)),
    775: (0,0,(201,226,199,308,459,197,200)),
    776: (0,0,(224,199,308,459,197,200)),
    777: (0,0,(198,226,199,308,459,197,202)),
    778: (0,0,(201,226,199,308,459,197,202)),
    779: (0,0,(224,199,308,459,310,460)),
    780: (0,0,(198,226,199,308,459,310,460,204)),
    781: (0,0,(201,226,199,308,459,310,460,204)),
    782: (0,0,(224,199,308,459,310,460,204)),
    783: (0,0,(224,199,308,459,310,460,394)),
    784: (0,0,(205,206,226,199,308,459,310,460)),
    785: (0,0,(207,206,226,199,308,459,310,460)),
    786: (0,0,(224,199,308,459,208,460)),
    787: (0,0,(224,199,308,459,208,460,311,312)),
    788: (0,0,(224,199,308,459,208,460,313,312)),
    789: (0,0,(224,199,308,459,208,460,314,312)),
    790: (0,0,(224,199,308,208,459,460)),
    791: (0,0,(224,199,308,459,208,460,215)),
    792: (0,0,(224,199,308,459,208,460,215,315,316)),
    793: (0,0,(224,199,308,459,208,460,215,317,316)),
    794: (0,0,(224,199,308,459,208,460,215,318,316)),
    795: (0,0,(220,226,199,308,459,221)),
    796: (0,0,(319,226,199,308,459,221)),
    797: (0,0,(222,226,199,308,459,221)),
    798: (0,0,(0,226,225,395,461)),
    799: (0,0,(224,225,395,461)),
    800: (0,0,(78,226,225,395,461,228,462)),
    801: (0,0,(224,225,395,461,229,462)),
    802: (0,0,(224,225,325,245,327,463)),
    803: (0,0,(224,225,325,245,329,463)),
    804: (0,0,(0,226,225,246,395,461)),
    805: (0,0,(224,225,246,395,461)),
    806: (0,0,(78,226,225,246,395,461,228,464)),
    807: (0,0,(224,225,246,395,461,229,465)),
    808: (0,0,(224,225,246,325,245,327,466)),
    809: (0,0,(224,225,246,325,245,329,466)),
    810: (0,0,(467,226,199)),
    811: (0,0,(467,226,199,193,459)),
    812: (0,0,(467,226,199,193,194,459)),
    813: (0,0,(467,226,199,308,459)),
    814: (0,0,(467,226,199,308,459,309)),
    815: (0,0,(467,226,199,308,459,197)),
    816: (0,0,(467,247,226,199,308,459,197,200)),
    817: (0,0,(467,248,226,199,308,459,197,200)),
    818: (0,0,(467,226,199,308,459,197,200)),
    819: (0,0,(467,247,226,199,308,459,197,202)),
    820: (0,0,(467,248,226,199,308,459,197,202)),
    821: (0,0,(467,226,199,308,459,310,460)),
    822: (0,0,(467,247,226,199,308,459,310,460,204)),
    823: (0,0,(467,248,226,199,308,459,310,460,204)),
    824: (0,0,(467,226,199,308,459,310,460,204)),
    825: (0,0,(467,226,199,308,459,310,460,394)),
    826: (0,0,(467,249,206,226,199,308,459,310,460)),
    827: (0,0,(467,250,206,226,199,308,459,310,460)),
    828: (0,0,(467,226,199,308,459,208,460)),
    829: (0,0,(467,226,199,308,459,208,460,311,312)),
    830: (0,0,(467,226,199,308,459,208,460,313,312)),
    831: (0,0,(467,226,199,308,459,208,460,314,312)),
    832: (0,0,(467,226,199,308,208,459,460)),
    833: (0,0,(467,226,199,308,459,208,460,215)),
    834: (0,0,(467,226,199,308,459,208,460,215,315,316)),
    835: (0,0,(467,226,199,308,459,208,460,215,317,316)),
    836: (0,0,(467,226,199,308,459,208,460,215,318,316)),
    837: (0,0,(467,226,199,308,459,221)),
    838: (0,0,(467,254,226,199,308,459,221)),
    839: (0,0,(467,333,226,199,308,459,221)),
    840: (0,0,(467,255,226,199,308,459,221)),
    841: (0,0,(467,226,199,223)),
    842: (0,0,(467,247,226,199,223,204)),
    843: (0,0,(467,248,226,199,223,204)),
    844: (0,0,(467,226)),
    845: (0,0,(467,226,225)),
    846: (0,0,(467,148,226,225,395,461)),
    847: (0,0,(467,226,225,395,461)),
    848: (0,0,(467,256,226,225,395,461,228,468)),
    849: (0,0,(467,226,225,395,461,229,468)),
    850: (0,0,(467,226,225,230)),
    851: (0,0,(467,257,226,225,230,232)),
    852: (0,0,(467,335,226,225,230,232)),
    853: (0,0,(467,336,226,225,230,232)),
    854: (0,0,(467,337,226,225,230,232)),
    855: (0,0,(467,338,226,225,230,232)),
    856: (0,0,(467,226,225,230,237)),
    857: (0,0,(467,226,225,230,238)),
    858: (0,0,(467,257,226,225,230,238,232)),
    859: (0,0,(467,335,226,225,230,238,232)),
    860: (0,0,(467,336,226,225,230,238,232)),
    861: (0,0,(467,337,226,225,230,238,232)),
    862: (0,0,(467,338,226,225,230,238,232)),
    863: (0,0,(467,226,225,230,239)),
    864: (0,0,(467,226,225,230,240)),
    865: (0,0,(467,262,226,225,230,240)),
    866: (0,0,(467,263,226,225,230,240)),
    867: (0,0,(467,264,226,225,230,240)),
    868: (0,0,(467,226,225,325,326)),
    869: (0,0,(467,226,225,325)),
    870: (0,0,(467,226,225,325,245,327,339)),
    871: (0,0,(467,226,225,325,245,329,339)),
    872: (0,0,(467,226,225,330)),
    873: (0,0,(467,226,225,246)),
    874: (0,0,(467,148,226,225,246,395,461)),
    875: (0,0,(467,226,225,246,395,461)),
    876: (0,0,(467,256,226,225,246,395,461,228,469)),
    877: (0,0,(467,226,225,246,395,461,229,469)),
    878: (0,0,(467,226,225,246,230)),
    879: (0,0,(467,257,226,225,246,230,232)),
    880: (0,0,(467,335,226,225,246,230,232)),
    881: (0,0,(467,336,226,225,246,230,232)),
    882: (0,0,(467,337,226,225,246,230,232)),
    883: (0,0,(467,338,226,225,246,230,232)),
    884: (0,0,(467,226,225,246,230,237)),
    885: (0,0,(467,226,225,246,230,238)),
    886: (0,0,(467,257,226,225,246,230,238,232)),
    887: (0,0,(467,335,226,225,246,230,238,232)),
    888: (0,0,(467,336,226,225,246,230,238,232)),
    889: (0,0,(467,337,226,225,246,230,238,232)),
    890: (0,0,(467,338,226,225,246,230,238,232)),
    891: (0,0,(467,226,225,246,230,239)),
    892: (0,0,(467,226,225,246,230,240)),
    893: (0,0,(467,262,226,225,246,230,240)),
    894: (0,0,(467,263,226,225,246,230,240)),
    895: (0,0,(467,264,226,225,246,230,240)),
    896: (0,0,(467,226,225,246,325,326)),
    897: (0,0,(467,226,225,246,325)),
    898: (0,0,(467,226,225,246,325,245,327,470)),
    899: (0,0,(467,226,225,246,325,245,329,471)),
    900: (0,0,(467,226,225,246,325,245,329,342)),
    901: (0,0,(467,226,225,246,330)),
    902: (0,0,(279,472)),
    903: (0,0,(473,)),
    904: (0,0,(474,)),
    905: (0,0,(475,)),
    906: (0,0,(467,148,146,147)),
    907: (0,0,(279,476,472)),
    908: (0,0,(467,477)),
    909: (0,0,(467,478)),
    910: (0,0,(467,479)),
    911: (0,0,(480,)),
    912: (0,0,(481,)),
    913: (0,0,(482,)),
    914: (0,0,(483,)),
    915: (0,0,(467,484)),
    916: (0,0,(279,485,486)),
    917: (0,0,(487,486,488)),
    918: (0,0,(489,490)),
    919: (0,0,(489,490,491)),
    920: (0,0,(492,493)),
    921: (0,0,(492,493,494)),
    922: (0,0,(495,496)),
    923: (0,0,(495,496,497)),
    924: (0,0,(498,)),
    925: (0,0,(499,)),
    926: (0,0,(500,)),
    927: (0,0,(501,)),
    928: (0,0,(502,503)),
    929: (0,0,(504,505)),
    930: (0,0,(506,507)),
    931: (0,0,(508,509)),
    932: (0,0,(510,511,512)),
    933: (0,0,(279,513,511,512,485,514)),
    934: (0,0,(510,511,512,515,516)),
    935: (0,0,(510,511,517,515,518)),
    936: (0,0,(510,511,517)),
    937: (0,0,(510,511,517,519,520)),
    938: (0,0,(510,511,521)),
    939: (0,0,(510,511,521,522,496)),
    940: (0,0,(510,511,521,523,524)),
    941: (0,0,(430,525,526,527,432,433)),
    942: (0,0,(528,526,529,432,433,435)),
    943: (0,0,(436,530,531,532,533,534)),
    944: (0,0,(535,531,532,533,534,443)),
    945: (0,0,(536,537)),
    946: (0,0,(445,538,539)),
    947: (0,0,(445,538,539,447,448)),
    948: (0,0,(445,538,539,449,448)),
    949: (0,0,(540,541)),
    950: (0,0,(451,542,541)),
    951: (0,0,(451,542,541,453,454)),
    952: (0,0,(451,542,541,453,454,456,457)),
    953: (0,0,(451,542,541,458,454)),
    954: (0,0,(543,544,545)),
    955: (0,0,(543,544,545,546,547,548)),
    956: (0,0,(543,544,545,546,549,548)),
    957: (0,0,(543,544,545,546,549,548,550,551)),
    958: (0,0,(543,544,545,546,549,548,552,553)),
    959: (0,0,(198,554,544,545,546,549,548,552,553,555,556)),
    960: (0,0,(201,554,544,545,546,549,548,552,553,555,556)),
    961: (0,0,(543,544,545,546,549,548,552,553,555,556)),
    962: (0,0,(198,554,544,545,546,549,548,552,553,557,558)),
    963: (0,0,(201,554,544,545,546,549,548,552,553,557,558)),
    964: (0,0,(543,544,545,546,549,548,559,560)),
    965: (0,0,(198,554,544,545,546,549,548,559,560,561,562)),
    966: (0,0,(201,554,544,545,546,549,548,559,560,561,562)),
    967: (0,0,(543,544,545,546,549,548,559,560,561,562)),
    968: (0,0,(543,544,545,546,549,548,559,560,394)),
    969: (0,0,(543,544,545,563,564,565,566)),
    970: (0,0,(543,544,545,563,564,565,566,567,568,569)),
    971: (0,0,(543,544,545,563,564,565,566,570,571,572)),
    972: (0,0,(543,544,545,563,564,565)),
    973: (0,0,(220,221,554,544,545,546,563,564)),
    974: (0,0,(319,221,554,544,545,546,563,564)),
    975: (0,0,(543,544,545,546)),
    976: (0,0,(543,544,545,546,573,574)),
    977: (0,0,(198,554,544,545,546,573,575,561,562)),
    978: (0,0,(201,554,544,545,546,573,575,561,562)),
    979: (0,0,(576,)),
    980: (0,0,(576,577,578)),
    981: (0,0,(0,546,577,578,579,580)),
    982: (0,0,(576,577,578,581,580)),
    983: (0,0,(582,546,577,578,581,580,583,584,585)),
    984: (0,0,(576,577,578,581,580,586,587,585)),
    985: (0,0,(576,577,578,581,580,586,588,585)),
    986: (0,0,(576,577,578,589,580)),
    987: (0,0,(231,546,577,578,589,580,590)),
    988: (0,0,(321,546,577,578,589,580,590)),
    989: (0,0,(322,546,577,578,589,580,590)),
    990: (0,0,(323,546,577,578,589,580,590)),
    991: (0,0,(324,546,577,578,589,580,590)),
    992: (0,0,(576,577,578,589,580,591,592)),
    993: (0,0,(576,577,578,589,580,593,592)),
    994: (0,0,(231,546,577,578,589,580,593,592,594)),
    995: (0,0,(322,546,577,578,589,580,593,592,594)),
    996: (0,0,(323,546,577,578,589,580,593,592,594)),
    997: (0,0,(324,546,577,578,589,580,593,592,594)),
    998: (0,0,(576,577,578,589,580,595,592)),
    999: (0,0,(576,577,578,589,580,596,592)),
    1000: (0,0,(241,546,577,578,589,580,596,592)),
    1001: (0,0,(241,546,577,578,589,580,596,592,597)),
    1002: (0,0,(242,546,577,578,589,580,596,592,597)),
    1003: (0,0,(598,546,577,578,599,600,601,592)),
    1004: (0,0,(576,577,578,599,600)),
    1005: (0,0,(576,577,578,599,600,602,603,604,605)),
    1006: (0,0,(576,577,578,599,600,606,604,605)),
    1007: (0,0,(576,577,578,600)),
    1008: (0,0,(576,577,578,607)),
    1009: (0,0,(0,546,577,578,607,579,580)),
    1010: (0,0,(576,577,578,607,579,580)),
    1011: (0,0,(582,546,577,578,607,581,580,583,584,585)),
    1012: (0,0,(576,577,578,607,581,580,608,609,584,585)),
    1013: (0,0,(576,577,578,607,610,611)),
    1014: (0,0,(231,546,577,578,607,610,611,590)),
    1015: (0,0,(321,546,577,578,607,610,611,590)),
    1016: (0,0,(322,546,577,578,607,610,611,590)),
    1017: (0,0,(323,546,577,578,607,610,611,590)),
    1018: (0,0,(324,546,577,578,607,610,611,590)),
    1019: (0,0,(576,577,578,607,589,611,591,592)),
    1020: (0,0,(576,577,578,607,589,611,612,592)),
    1021: (0,0,(231,546,577,578,607,589,611,612,592,590)),
    1022: (0,0,(321,546,577,578,607,589,611,612,592,590)),
    1023: (0,0,(322,546,577,578,607,589,611,612,592,590)),
    1024: (0,0,(323,546,577,578,607,589,611,612,592,590)),
    1025: (0,0,(324,546,577,578,607,589,611,612,592,590)),
    1026: (0,0,(576,577,578,607,589,611,613,592)),
    1027: (0,0,(576,577,578,607,589,611,601,592)),
    1028: (0,0,(241,546,577,578,607,589,611,596,592)),
    1029: (0,0,(242,546,577,607,589,611,596,592)),
    1030: (0,0,(598,546,577,578,607,599,600,601,592)),
    1031: (0,0,(576,577,578,607,599,600)),
    1032: (0,0,(576,577,578,607,599,600,602,603,604,605)),
    1033: (0,0,(614,546,577,578,607,599,600,602,615,604,605)),
    1034: (0,0,(576,577,578,607,599,600,602,615,604,605)),
    1035: (0,0,(614,546,577,578,607,600)),
    1036: (0,0,(614,546,577,578,607)),
    1037: (0,0,(616,554,544,545,617,618)),
    1038: (0,0,(616,554,544,545,617,618,547,548)),
    1039: (0,0,(616,554,544,545,617,618,619,548)),
    1040: (0,0,(616,554,544,545,617,618,619,548,620,621)),
    1041: (0,0,(616,554,544,545,617,618,622,548)),
    1042: (0,0,(616,554,544,545,617,618,622,548,550,623)),
    1043: (0,0,(616,554,544,545,617,618,622,548,552,624)),
    1044: (0,0,(198,625,554,544,545,617,618,622,548,552,624,555,626)),
    1045: (0,0,(201,625,554,544,545,617,618,622,548,552,624,555,626)),
    1046: (0,0,(616,554,544,545,617,618,622,548,552,624,555,626)),
    1047: (0,0,(198,625,554,544,545,617,618,622,548,552,624,555,626,557,627)),
    1048: (0,0,(201,625,554,544,545,617,618,622,548,552,624,555,626,557,627)),
    1049: (0,0,(616,554,544,545,617,618,622,548,559,628)),
    1050: (0,0,(198,625,554,544,545,617,618,622,548,559,628,561,562)),
    1051: (0,0,(201,625,554,544,545,617,618,622,548,559,628,561,562)),
    1052: (0,0,(616,554,544,545,617,618,622,548,559,628,561,562)),
    1053: (0,0,(616,554,544,545,617,618,622,548,559,628,394)),
    1054: (0,0,(616,554,544,545,563,564,565,566)),
    1055: (0,0,(629,625,554,544,545,563,564,565,566,630,568,569)),
    1056: (0,0,(629,625,554,544,545,563,564,565,566,631,571,572)),
    1057: (0,0,(616,554,544,545,563,564)),
    1058: (0,0,(220,221,625,554,544,545,563,564)),
    1059: (0,0,(319,221,625,554,544,545,563,564)),
    1060: (0,0,(616,554,544,545,617,632)),
    1061: (0,0,(616,554,544,545,617,632,573,633)),
    1062: (0,0,(616,554,544,545,617,632,573,633,561,634)),
    1063: (0,0,(198,625,554,544,545,617,632,573,633,561,634)),
    1064: (0,0,(201,625,554,544,545,617,632,573,633,561,634)),
    1065: (0,0,(616,635)),
    1066: (0,0,(616,635,577,636)),
    1067: (0,0,(0,625,635,577,636,637,638)),
    1068: (0,0,(616,635,577,636,637,638)),
    1069: (0,0,(78,625,635,577,636,637,638,583,639,640,641)),
    1070: (0,0,(616,635,577,636,637,638,642,639,640,641)),
    1071: (0,0,(616,635,577,636,610,643)),
    1072: (0,0,(231,625,635,577,636,610,643,644)),
    1073: (0,0,(321,625,635,577,636,610,643,644)),
    1074: (0,0,(322,625,635,577,636,610,643,644)),
    1075: (0,0,(323,625,635,577,636,610,643,644)),
    1076: (0,0,(324,625,635,577,636,610,643,644)),
    1077: (0,0,(616,635,577,636,610,643,591,592)),
    1078: (0,0,(616,635,577,636,610,643,645,592)),
    1079: (0,0,(616,617,577,636,610,643,645,592)),
    1080: (0,0,(231,625,617,577,636,610,643,645,592,594)),
    1081: (0,0,(321,625,617,577,636,610,643,645,592,594)),
    1082: (0,0,(322,625,617,577,636,610,643,645,592,594)),
    1083: (0,0,(323,625,617,577,636,610,643,645,592,594)),
    1084: (0,0,(324,625,617,577,636,610,643,645,592,594)),
    1085: (0,0,(616,617,577,636,610,643,613,592)),
    1086: (0,0,(616,617,577,636,610,643,646,592)),
    1087: (0,0,(241,625,617,577,636,610,643,646,592)),
    1088: (0,0,(242,625,617,577,636,610,643,646,592)),
    1089: (0,0,(616,617,577,636,647,643)),
    1090: (0,0,(616,617,577,636,647,643,648,649)),
    1091: (0,0,(616,617,577,636,647,643,650,649)),
    1092: (0,0,(616,617,577,636,643)),
    1093: (0,0,(616,617,577,636,607)),
    1094: (0,0,(0,625,617,577,636,607,579,580)),
    1095: (0,0,(616,617,577,636,607,579,580)),
    1096: (0,0,(616,617,577,636,607,579,580,651,641)),
    1097: (0,0,(614,625,617,577,636,607,579,580,652,641)),
    1098: (0,0,(616,617,577,636,607,579,580,652,641)),
    1099: (0,0,(616,617,577,636,607,653,611)),
    1100: (0,0,(231,625,617,577,636,607,653,611,590)),
    1101: (0,0,(321,625,617,577,636,607,653,611,590)),
    1102: (0,0,(322,625,617,577,636,607,653,611,590)),
    1103: (0,0,(323,625,617,577,636,607,653,611,590)),
    1104: (0,0,(324,625,617,577,636,607,653,611,590)),
    1105: (0,0,(616,617,577,636,607,653,611,591,592)),
    1106: (0,0,(616,617,577,636,607,653,611,612,592)),
    1107: (0,0,(231,625,617,577,636,607,653,611,612,592,590)),
    1108: (0,0,(321,625,617,577,636,607,653,611,612,592,590)),
    1109: (0,0,(322,625,617,577,636,607,653,611,612,592,590)),
    1110: (0,0,(323,625,617,577,636,607,653,611,612,592,590)),
    1111: (0,0,(324,625,617,577,636,607,653,611,612,592,590)),
    1112: (0,0,(616,617,577,636,607,653,611,654,592)),
    1113: (0,0,(616,617,577,636,607,653,611,646,592)),
    1114: (0,0,(241,625,617,577,636,607,653,611,646,592)),
    1115: (0,0,(242,625,617,577,636,607,653,611,646,592)),
    1116: (0,0,(598,625,617,577,636,607,653,611,646,592)),
    1117: (0,0,(614,326,625,617,577,636,607,655,611)),
    1118: (0,0,(616,617,577,636,607,655,611,656,605)),
    1119: (0,0,(616,617,577,636,607,655,611,657,605)),
    1120: (0,0,(279,658)),
    1121: (0,0,(659,)),
    1122: (0,0,(660,)),
    1123: (0,0,(661,)),
    1124: (0,0,(616,148,146,147)),
    1125: (0,0,(279,625,658)),
    1126: (0,0,(616,662)),
    1127: (0,0,(616,663)),
    1128: (0,0,(616,664)),
    1129: (0,0,(665,)),
    1130: (0,0,(666,)),
    1131: (0,0,(667,)),
    1132: (0,0,(668,)),
    1133: (0,0,(616,669)),
    1134: (0,0,(279,670,671)),
    1135: (0,0,(672,671,673)),
    1136: (0,0,(674,675)),
    1137: (0,0,(674,675,676)),
    1138: (0,0,(677,678)),
    1139: (0,0,(677,678,679)),
    1140: (0,0,(680,681)),
    1141: (0,0,(680,681,682)),
    1142: (0,0,(683,684)),
    1143: (0,0,(685,686)),
    1144: (0,0,(687,688)),
    1145: (0,0,(689,690)),
    1146: (0,0,(691,692)),
    1147: (0,0,(693,694)),
    1148: (0,0,(695,696,697)),
    1149: (0,0,(279,698,696,697,670,699)),
    1150: (0,0,(695,696,697,700,701)),
    1151: (0,0,(695,696,702,700,703)),
    1152: (0,0,(695,696,702)),
    1153: (0,0,(695,696,702,704,705)),
    1154: (0,0,(695,696,706)),
    1155: (0,0,(695,696,706,707,681)),
    1156: (0,0,(695,696,706,708,709)),
    1157: (0,0,(695,696,706,710,688)),
    1158: (0,0,(695,696,706,711,694)),
    1159: (0,0,(695,696,706,712,713)),
    1160: (0,0,(714,715,716)),
    1161: (0,0,(717,718,716)),
    1162: (0,0,(445,538,719)),
    1163: (0,0,(445,538,719,447,448)),
    1164: (0,0,(445,538,719,449,448)),
    1165: (0,0,(540,720)),
    1166: (0,0,(451,542,720)),
    1167: (0,0,(451,542,720,453,454)),
    1168: (0,0,(451,542,720,453,454,456,457)),
    1169: (0,0,(451,542,720,458,454)),
    1170: (0,0,(721,544,545)),
    1171: (0,0,(721,544,545,546,547,548)),
    1172: (0,0,(721,544,545,546,549,548)),
    1173: (0,0,(721,544,545,546,549,548,552,624)),
    1174: (0,0,(198,722,544,545,546,549,548,552,624,555,626)),
    1175: (0,0,(201,722,544,545,546,549,548,552,624,555,626)),
    1176: (0,0,(721,544,545,546,549,548,552,624,555,626)),
    1177: (0,0,(198,722,544,545,546,549,548,552,624,557,723)),
    1178: (0,0,(201,722,544,545,546,549,548,552,624,557,723)),
    1179: (0,0,(721,544,545,546,549,548,559,560)),
    1180: (0,0,(198,722,544,545,546,549,548,559,560,561,724)),
    1181: (0,0,(201,725,544,545,546,549,548,559,560,561,724)),
    1182: (0,0,(201,726,722,544,545,546,549,548,559,560,561,724)),
    1183: (0,0,(721,544,545,546,549,548,559,560,561,724)),
    1184: (0,0,(721,544,545,546,549,548,559,560,394)),
    1185: (0,0,(721,544,545,563,564,565,566)),
    1186: (0,0,(721,544,545,563,564,565,566,567,568,569)),
    1187: (0,0,(721,544,545,563,564,565,566,570,571,572)),
    1188: (0,0,(721,544,545,563,564,565)),
    1189: (0,0,(220,221,722,544,545,546,563,564)),
    1190: (0,0,(319,221,722,544,545,546,563,564)),
    1191: (0,0,(721,544,545,546)),
    1192: (0,0,(721,544,545,546,573,727)),
    1193: (0,0,(198,722,544,545,546,573,727,561,724)),
    1194: (0,0,(201,722,544,545,546,573,727,561,724)),
    1195: (0,0,(201,728,722,544,545,546,573,727,561,724)),
    1196: (0,0,(576,729,730)),
    1197: (0,0,(576,577,731)),
    1198: (0,0,(0,546,577,731,579,732)),
    1199: (0,0,(576,577,731,581,732)),
    1200: (0,0,(582,546,577,731,581,732,583,584,641)),
    1201: (0,0,(576,577,731,581,732,586,587,641)),
    1202: (0,0,(576,577,731,581,732,586,588,641)),
    1203: (0,0,(576,577,731,589,732)),
    1204: (0,0,(231,546,577,731,589,732,644)),
    1205: (0,0,(321,546,577,731,589,732,644)),
    1206: (0,0,(322,546,577,731,589,732,644)),
    1207: (0,0,(323,546,577,731,589,732,644)),
    1208: (0,0,(324,546,577,731,589,732,644)),
    1209: (0,0,(576,577,731,589,732,733,734)),
    1210: (0,0,(576,577,731,589,732,735,734)),
    1211: (0,0,(231,546,577,731,589,732,735,734,736)),
    1212: (0,0,(321,226,225,230,238,737)),
    1213: (0,0,(322,546,577,731,589,732,735,734,736)),
    1214: (0,0,(323,546,577,731,589,732,735,734,736)),
    1215: (0,0,(324,546,577,731,589,732,735,734,736)),
    1216: (0,0,(576,577,731,589,732,595,734)),
    1217: (0,0,(576,577,731,589,732,601,734)),
    1218: (0,0,(241,546,577,731,589,732,601,734)),
    1219: (0,0,(241,546,577,731,589,732,601,734,738)),
    1220: (0,0,(242,546,577,731,589,732,601,734,738)),
    1221: (0,0,(598,546,577,731,599,600,601,734)),
    1222: (0,0,(576,577,731,599,600)),
    1223: (0,0,(576,577,731,599,600,602,603,604,605)),
    1224: (0,0,(576,577,731,599,600,606,604,605)),
    1225: (0,0,(576,577,731,600)),
    1226: (0,0,(576,577,731,607)),
    1227: (0,0,(0,546,577,731,607,579,732)),
    1228: (0,0,(576,577,731,607,579,732)),
    1229: (0,0,(582,546,577,731,607,581,732,583,584,641)),
    1230: (0,0,(576,577,731,607,581,732,608,609,584,641)),
    1231: (0,0,(576,577,731,607,610,611)),
    1232: (0,0,(231,546,577,731,607,610,611,644)),
    1233: (0,0,(321,546,577,731,607,610,611,644)),
    1234: (0,0,(322,546,577,731,607,610,611,644)),
    1235: (0,0,(323,546,577,731,607,610,611,644)),
    1236: (0,0,(324,546,577,731,607,610,611,644)),
    1237: (0,0,(576,577,731,607,589,611,733,734)),
    1238: (0,0,(576,577,731,607,589,611,739,734)),
    1239: (0,0,(231,546,577,731,607,589,611,739,734,644)),
    1240: (0,0,(321,546,577,731,607,589,611,739,734,644)),
    1241: (0,0,(322,546,577,731,607,589,611,739,734,644)),
    1242: (0,0,(323,546,577,731,607,589,611,739,734,644)),
    1243: (0,0,(324,546,577,731,607,589,611,739,734,644)),
    1244: (0,0,(576,577,731,607,589,611,740,734)),
    1245: (0,0,(576,577,731,607,589,611,601,734)),
    1246: (0,0,(241,546,577,731,607,589,611,601,734)),
    1247: (0,0,(242,546,577,607,589,611,601,734)),
    1248: (0,0,(598,546,577,731,607,599,600,601,734)),
    1249: (0,0,(576,577,731,607,599,600)),
    1250: (0,0,(576,577,731,607,599,600,602,603,604,605)),
    1251: (0,0,(614,546,577,731,607,599,600,602,615,604,605)),
    1252: (0,0,(576,577,731,607,599,600,602,615,604,605)),
    1253: (0,0,(695,722,544,545,617,618)),
    1254: (0,0,(695,722,544,545,617,618,547,548)),
    1255: (0,0,(695,722,544,545,617,618,619,548)),
    1256: (0,0,(695,722,544,545,617,618,622,548)),
    1257: (0,0,(695,722,544,545,617,618,622,548,552,624)),
    1258: (0,0,(198,698,722,544,545,617,618,622,548,552,624,555,626)),
    1259: (0,0,(201,698,722,544,545,617,618,622,548,552,624,555,626)),
    1260: (0,0,(695,722,544,545,617,618,622,548,552,624,555,626)),
    1261: (0,0,(198,698,722,544,545,617,618,622,548,552,624,555,626,557,723)),
    1262: (0,0,(201,698,722,544,545,617,618,622,548,552,624,555,626,557,723)),
    1263: (0,0,(695,722,544,545,617,618,622,548,559,628)),
    1264: (0,0,(198,698,722,544,545,617,618,622,548,559,628,561,724)),
    1265: (0,0,(201,698,722,544,545,617,618,622,548,559,628,561,724)),
    1266: (0,0,(695,722,544,545,617,618,622,548,559,628,561,724)),
    1267: (0,0,(201,726,698,722,544,545,617,618,622,548,559,628,561,724)),
    1268: (0,0,(695,722,544,545,617,618,622,548,559,628,394)),
    1269: (0,0,(695,722,544,545,563,564,565,566)),
    1270: (0,0,(629,698,722,544,545,563,564,565,566,741,568,569)),
    1271: (0,0,(629,698,722,544,545,563,564,565,566,631,571,572)),
    1272: (0,0,(695,722,544,545,563,564)),
    1273: (0,0,(220,221,698,722,544,545,563,564)),
    1274: (0,0,(319,221,698,722,544,545,563,564)),
    1275: (0,0,(695,722,544,545,617,632)),
    1276: (0,0,(695,722,544,545,617,632,573,742)),
    1277: (0,0,(695,722,544,545,617,632,573,742,561,724)),
    1278: (0,0,(198,698,722,544,545,617,632,743,744,561,724)),
    1279: (0,0,(201,698,722,544,545,617,632,743,744,561,724)),
    1280: (0,0,(201,728,698,722,544,545,617,632,573,744,561,724)),
    1281: (0,0,(695,635)),
    1282: (0,0,(695,546,729,730)),
    1283: (0,0,(695,635,577,745)),
    1284: (0,0,(0,698,635,577,745,637,638)),
    1285: (0,0,(695,635,577,745,637,638)),
    1286: (0,0,(78,698,635,577,745,637,638,583,639,640,641)),
    1287: (0,0,(695,635,577,745,637,638,642,639,640,641)),
    1288: (0,0,(695,635,577,745,610,643)),
    1289: (0,0,(231,698,635,577,745,610,643,644)),
    1290: (0,0,(321,698,635,577,745,610,643,644)),
    1291: (0,0,(322,698,635,577,745,610,643,644)),
    1292: (0,0,(323,698,635,577,745,610,643,644)),
    1293: (0,0,(324,698,635,577,745,610,643,644)),
    1294: (0,0,(695,635,577,745,610,643,733,734)),
    1295: (0,0,(695,635,577,745,610,643,746,734)),
    1296: (0,0,(695,617,577,745,610,643,746,734)),
    1297: (0,0,(231,698,617,577,745,610,643,746,734,736)),
    1298: (0,0,(321,698,617,577,745,610,643,746,734,736)),
    1299: (0,0,(322,698,617,577,745,610,643,746,734,736)),
    1300: (0,0,(323,698,617,577,745,610,643,746,734,736)),
    1301: (0,0,(324,698,617,577,745,610,643,746,734,736)),
    1302: (0,0,(695,617,577,745,610,643,740,734)),
    1303: (0,0,(695,617,577,745,610,643,747,734)),
    1304: (0,0,(241,698,617,577,745,610,643,747,734)),
    1305: (0,0,(242,698,617,577,745,610,643,747,734)),
    1306: (0,0,(695,617,577,745,647,643)),
    1307: (0,0,(695,617,577,745,647,643,648,748)),
    1308: (0,0,(695,617,577,745,647,643,650,748)),
    1309: (0,0,(695,617,577,745,643)),
    1310: (0,0,(695,617,577,745,607)),
    1311: (0,0,(0,698,617,577,745,607,579,732)),
    1312: (0,0,(695,617,577,745,607,579,732)),
    1313: (0,0,(695,617,577,745,607,579,732,651,641)),
    1314: (0,0,(614,698,617,577,745,607,579,732,652,641)),
    1315: (0,0,(695,617,577,745,607,579,732,652,641)),
    1316: (0,0,(695,617,577,745,607,653,611)),
    1317: (0,0,(231,698,617,577,745,607,653,611,644)),
    1318: (0,0,(321,698,617,577,745,607,653,611,644)),
    1319: (0,0,(322,698,617,577,745,607,653,611,644)),
    1320: (0,0,(323,698,617,577,745,607,653,611,644)),
    1321: (0,0,(324,698,617,577,745,607,653,611,644)),
    1322: (0,0,(695,617,577,745,607,653,611,733,734)),
    1323: (0,0,(695,617,577,745,607,653,611,739,734)),
    1324: (0,0,(231,698,617,577,745,607,653,611,739,734,644)),
    1325: (0,0,(321,698,617,577,745,607,653,611,739,734,644)),
    1326: (0,0,(322,698,617,577,745,607,653,611,739,734,644)),
    1327: (0,0,(323,698,617,577,745,607,653,611,739,734,644)),
    1328: (0,0,(324,698,617,577,745,607,653,611,739,734,644)),
    1329: (0,0,(695,617,577,745,607,653,611,749,734)),
    1330: (0,0,(695,617,577,745,607,653,611,747,734)),
    1331: (0,0,(241,698,617,577,745,607,653,611,747,734)),
    1332: (0,0,(242,698,617,577,745,607,653,611,747,734)),
    1333: (0,0,(598,698,617,577,745,607,653,611,747,734)),
    1334: (0,0,(614,326,698,617,577,745,607,655,611)),
    1335: (0,0,(695,617,577,745,607,655,611,656,605)),
    1336: (0,0,(695,617,577,745,607,655,611,657,605)),
    1337: (0,0,(279,750)),
    1338: (0,0,(751,)),
    1339: (0,0,(752,)),
    1340: (0,0,(753,)),
    1341: (0,0,(695,148,146,147)),
    1342: (0,0,(279,698,750)),
    1343: (0,0,(695,754)),
    1344: (0,0,(695,755)),
    1345: (0,0,(695,756)),
    1346: (0,0,(757,)),
    1347: (0,0,(758,)),
    1348: (0,0,(759,)),
    1349: (0,0,(760,)),
    1350: (0,0,(761,)),
    1351: (0,0,(695,762)),
    1352: (0,0,(695,763)),
    1353: (0,0,(695,764)),
    1354: (0,0,(695,765)),
    1355: (0,0,(279,766,767)),
    1356: (0,0,(768,767,769)),
    1357: (0,0,(770,771)),
    1358: (0,0,(772,773)),
    1359: (0,0,(774,775)),
    1360: (0,0,(776,)),
    1361: (0,0,(777,778)),
    1362: (0,0,(779,780)),
    1363: (0,0,(781,782)),
    1364: (0,0,(783,784)),
    1365: (0,0,(785,)),
    1366: (0,0,(279,786,766,787)),
    1367: (0,0,(785,766,787,788)),
    1368: (0,0,(785,789,790)),
    1369: (0,0,(785,789,791)),
    1370: (0,0,(785,792,793)),
    1371: (0,0,(785,794,775)),
    1372: (0,0,(785,795)),
    1373: (0,0,(785,796,797)),
    1374: (0,0,(785,798,780)),
    1375: (0,0,(785,799,784)),
    1376: (0,0,(785,800,801)),
    1377: (0,0,(714,802,803)),
    1378: (0,0,(717,531,804,718,805)),
    1379: (Decimal('0.0'),Decimal('0.0'),(201,722,544,545,546,549,548,552,624,555,626)),
    1380: (Decimal('0.0'),Decimal('0.0'),(201,722,544,545,546,549,548,552,624,557,723)),
    1381: (Decimal('0.0'),Decimal('0.0'),(201,725,544,545,546,549,548,559,560,561,724)),
    1382: (Decimal('0.0'),Decimal('0.0'),(201,726,722,544,545,546,549,548,559,560,561,724)),
    1383: (Decimal('0.0'),Decimal('0.0'),(319,221,722,544,545,546,563,564)),
    1384: (Decimal('0.0'),Decimal('0.0'),(201,722,544,545,546,573,727,561,724)),
    1385: (Decimal('0.0'),Decimal('0.0'),(201,728,722,544,545,546,573,727,561,724)),
    1386: (0,0,(576,577,731,589,732,591,734)),
    1387: (0,0,(576,577,731,589,732,593,734)),
    1388: (0,0,(231,546,577,731,589,732,593,734,736)),
    1389: (0,0,(322,546,577,731,589,732,593,734,736)),
    1390: (0,0,(323,546,577,731,589,732,593,734,736)),
    1391: (0,0,(324,546,577,731,589,732,593,734,736)),
    1392: (0,0,(576,577,731,589,732,596,734)),
    1393: (0,0,(241,546,577,731,589,732,596,734)),
    1394: (0,0,(241,546,577,731,589,732,596,734,738)),
    1395: (Decimal('0.0'),Decimal('0.0'),(242,546,577,731,589,732,596,734,738)),
    1396: (0,0,(576,577,731,607,589,611,591,734)),
    1397: (0,0,(576,577,731,607,589,611,612,734)),
    1398: (0,0,(231,546,577,731,607,589,611,612,734,644)),
    1399: (0,0,(321,546,577,731,607,589,611,612,734,644)),
    1400: (0,0,(322,546,577,731,607,589,611,612,734,644)),
    1401: (0,0,(323,546,577,731,607,589,611,612,734,644)),
    1402: (0,0,(324,546,577,731,607,589,611,612,734,644)),
    1403: (0,0,(576,577,731,607,589,611,613,734)),
    1404: (0,0,(241,546,577,731,607,589,611,596,734)),
    1405: (Decimal('0.0'),Decimal('0.0'),(242,546,577,607,589,611,596,734)),
    1406: (0,0,(785,722,544,545,617,618)),
    1407: (0,0,(785,722,544,545,617,618,547,548)),
    1408: (0,0,(785,722,544,545,617,618,619,548)),
    1409: (0,0,(785,722,544,545,617,618,622,548)),
    1410: (0,0,(785,722,544,545,617,618,622,548,552,624)),
    1411: (0,0,(198,786,722,544,545,617,618,622,548,552,624,555,626)),
    1412: (Decimal('0.0'),Decimal('0.0'),(201,786,722,544,545,617,618,622,548,552,624,555,626)),
    1413: (0,0,(785,722,544,545,617,618,622,548,552,624,555,626)),
    1414: (0,0,(198,786,722,544,545,617,618,622,548,552,624,555,626,557,723)),
    1415: (Decimal('0.0'),Decimal('0.0'),(201,786,722,544,545,617,618,622,548,552,624,555,626,557,723)),
    1416: (0,0,(785,722,544,545,617,618,622,548,559,628)),
    1417: (0,0,(198,786,722,544,545,617,618,622,548,559,628,561,724)),
    1418: (Decimal('0.0'),Decimal('0.0'),(201,786,722,544,545,617,618,622,548,559,628,561,724)),
    1419: (Decimal('0.0'),Decimal('0.0'),(201,726,786,722,544,545,617,618,622,548,559,628,561,724)),
    1420: (0,0,(785,722,544,545,617,618,622,548,559,628,561,724)),
    1421: (0,0,(785,722,544,545,617,618,622,548,559,628,394)),
    1422: (0,0,(785,722,544,545,563,564,565,566)),
    1423: (0,0,(629,786,722,544,545,563,564,565,566,630,568,569)),
    1424: (0,0,(629,786,722,544,545,563,564,565,566,631,571,572)),
    1425: (0,0,(785,722,544,545,563,564)),
    1426: (0,0,(220,221,786,722,544,545,563,564)),
    1427: (Decimal('0.0'),Decimal('0.0'),(319,221,786,722,544,545,563,564)),
    1428: (0,0,(785,722,544,545,617,632)),
    1429: (0,0,(785,722,544,545,617,632,573,744)),
    1430: (0,0,(785,722,544,545,617,632,573,744,561,724)),
    1431: (0,0,(198,786,722,544,545,617,632,573,742,561,724)),
    1432: (Decimal('0.0'),Decimal('0.0'),(201,786,722,544,545,617,632,573,742,561,724)),
    1433: (Decimal('0.0'),Decimal('0.0'),(201,728,786,722,544,545,617,632,743,744,561,724)),
    1434: (0,0,(785,635)),
    1435: (0,0,(785,546,729,730)),
    1436: (0,0,(785,635,577,745)),
    1437: (0,0,(0,786,635,577,745,637,638)),
    1438: (0,0,(785,635,577,745,637,638)),
    1439: (0,0,(78,786,635,577,745,637,638,583,639,640,641)),
    1440: (0,0,(785,635,577,745,637,638,642,639,640,641)),
    1441: (0,0,(785,635,577,745,610,643)),
    1442: (0,0,(231,786,635,577,745,610,643,644)),
    1443: (0,0,(321,786,635,577,745,610,643,644)),
    1444: (0,0,(322,786,635,577,745,610,643,644)),
    1445: (0,0,(323,786,635,577,745,610,643,644)),
    1446: (0,0,(324,786,635,577,745,610,643,644)),
    1447: (0,0,(785,635,577,745,610,643,591,734)),
    1448: (0,0,(785,635,577,745,610,643,645,734)),
    1449: (0,0,(785,617,577,745,610,643,645,734)),
    1450: (0,0,(231,786,617,577,745,610,643,645,734,736)),
    1451: (0,0,(321,786,617,577,745,610,643,645,734,736)),
    1452: (0,0,(322,786,617,577,745,610,643,645,734,736)),
    1453: (0,0,(323,786,617,577,745,610,643,645,734,736)),
    1454: (0,0,(324,786,617,577,745,610,643,645,734,736)),
    1455: (0,0,(785,617,577,745,610,643,613,734)),
    1456: (0,0,(785,617,577,745,610,643,646,734)),
    1457: (0,0,(241,786,617,577,745,610,643,646,734)),
    1458: (Decimal('0.0'),Decimal('0.0'),(242,786,617,577,745,610,643,646,734)),
    1459: (0,0,(785,617,577,745,647,643)),
    1460: (0,0,(785,617,577,745,647,643,648,748)),
    1461: (0,0,(785,617,577,745,647,643,650,748)),
    1462: (0,0,(785,617,577,745,643)),
    1463: (0,0,(785,617,577,745,607)),
    1464: (0,0,(0,786,617,577,745,607,579,732)),
    1465: (0,0,(785,617,577,745,607,579,732)),
    1466: (0,0,(785,617,577,745,607,579,732,651,641)),
    1467: (0,0,(614,786,617,577,745,607,579,732,652,641)),
    1468: (0,0,(785,617,577,745,607,579,732,652,641)),
    1469: (0,0,(785,617,577,745,607,653,611)),
    1470: (0,0,(231,786,617,577,745,607,653,611,644)),
    1471: (0,0,(321,786,617,577,745,607,653,611,644)),
    1472: (0,0,(322,786,617,577,745,607,653,611,644)),
    1473: (0,0,(323,786,617,577,745,607,653,611,644)),
    1474: (0,0,(324,786,617,577,745,607,653,611,644)),
    1475: (0,0,(785,617,577,745,607,653,611,591,734)),
    1476: (0,0,(785,617,577,745,607,653,611,612,734)),
    1477: (0,0,(231,786,617,577,745,607,653,611,612,734,644)),
    1478: (0,0,(321,786,617,577,745,607,653,611,612,734,644)),
    1479: (0,0,(322,786,617,577,745,607,653,611,612,734,644)),
    1480: (0,0,(323,786,617,577,745,607,653,611,612,734,644)),
    1481: (0,0,(324,786,617,577,745,607,653,611,612,734,644)),
    1482: (0,0,(785,617,577,745,607,653,611,654,734)),
    1483: (0,0,(785,617,577,745,607,653,611,646,734)),
    1484: (0,0,(241,786,617,577,745,607,653,611,646,734)),
    1485: (Decimal('0.0'),Decimal('0.0'),(242,786,617,577,745,607,653,611,646,734)),
    1486: (0,0,(598,786,617,577,745,607,653,611,646,734)),
    1487: (0,0,(614,326,786,617,577,745,607,655,611)),
    1488: (0,0,(785,617,577,745,607,655,611,656,605)),
    1489: (0,0,(785,617,577,745,607,655,611,657,605)),
    1490: (0,0,(0,146,806)),
    1491: (0,0,(279,807)),
    1492: (0,0,(808,)),
    1493: (0,0,(809,)),
    1494: (0,0,(810,)),
    1495: (0,0,(0,146,806,786)),
    1496: (0,0,(279,807,786)),
    1497: (0,0,(808,786)),
    1498: (0,0,(809,786)),
    1499: (0,0,(810,786)),
    1500: (0,0,(811,)),
    1501: (0,0,(812,)),
    1502: (0,0,(813,)),
    1503: (0,0,(814,)),
    1504: (0,0,(815,)),
    1505: (0,0,(811,786)),
    1506: (0,0,(816,786)),
    1507: (0,0,(813,786)),
    1508: (0,0,(814,786)),
    1509: (0,0,(817,786)),
    1510: (0,0,(367,818,370)),
    1511: (0,0,(367,818,371)),
    1512: (0,0,(279,819,820)),
    1513: (0,0,(821,820,822)),
    1514: (0,0,(823,824)),
    1515: (0,0,(825,826)),
    1516: (0,0,(827,828)),
    1517: (0,0,(829,)),
    1518: (0,0,(830,)),
    1519: (0,0,(831,832)),
    1520: (0,0,(833,834)),
    1521: (0,0,(835,836)),
    1522: (0,0,(837,838)),
    1523: (0,0,(279,786,819,839)),
    1524: (0,0,(785,819,839,788)),
    1525: (0,0,(785,840,841)),
    1526: (0,0,(785,840,842)),
    1527: (0,0,(785,843,844)),
    1528: (0,0,(785,845,828)),
    1529: (0,0,(785,846)),
    1530: (0,0,(785,847,848)),
    1531: (0,0,(785,849,834)),
    1532: (0,0,(785,850,851)),
    1533: (0,0,(785,852,838)),
    1534: (0,0,(714,853,803)),
    1535: (0,0,(854,544,545)),
    1536: (0,0,(854,544,545,546,547,548)),
    1537: (0,0,(854,544,545,546,549,548)),
    1538: (0,0,(854,544,545,546,549,548,552,624)),
    1539: (0,0,(198,855,544,545,546,549,548,552,624,555,626)),
    1540: (Decimal('0.0'),Decimal('0.0'),(201,855,544,545,546,549,548,552,624,555,626)),
    1541: (0,0,(854,544,545,546,549,548,552,624,555,626)),
    1542: (0,0,(198,855,544,545,546,549,548,552,624,557,723)),
    1543: (Decimal('0.0'),Decimal('0.0'),(201,855,544,545,546,549,548,552,624,557,723)),
    1544: (0,0,(854,544,545,546,549,548,559,560)),
    1545: (0,0,(198,855,544,545,546,549,548,559,560,561,724)),
    1546: (Decimal('0.0'),Decimal('0.0'),(201,856,544,545,546,549,548,559,560,561,724)),
    1547: (Decimal('0.0'),Decimal('0.0'),(201,726,855,544,545,546,549,548,559,560,561,724)),
    1548: (0,0,(854,544,545,546,549,548,559,560,561,724)),
    1549: (0,0,(854,544,545,546,549,548,559,560,394)),
    1550: (0,0,(857,544,545,563,564,565,566,567,568,569)),
    1551: (0,0,(857,544,545,563,564,565,566)),
    1552: (0,0,(858,544,545,563,564,565)),
    1553: (0,0,(220,221,855,544,545,546,563,564)),
    1554: (Decimal('0.0'),Decimal('0.0'),(319,221,855,544,545,546,563,564)),
    1555: (0,0,(854,544,545,546)),
    1556: (0,0,(854,544,545,546,573,727)),
    1557: (0,0,(198,855,544,545,546,573,727,561,724)),
    1558: (Decimal('0.0'),Decimal('0.0'),(201,855,544,545,546,573,727,561,724)),
    1559: (Decimal('0.0'),Decimal('0.0'),(201,728,855,544,545,546,743,727,561,724)),
    1560: (0,0,(859,546,577,731,589,732,644)),
    1561: (0,0,(859,546,577,731,589,732,593,734,644)),
    1562: (0,0,(321,226,225,230,238,860)),
    1563: (0,0,(322,546,577,731,589,732,593,734,644)),
    1564: (0,0,(323,546,577,731,589,732,593,734,644)),
    1565: (0,0,(324,546,577,731,589,732,593,734,644)),
    1566: (0,0,(859,546,577,731,607,610,611,644)),
    1567: (0,0,(859,546,577,731,607,589,611,612,734,644)),
    1568: (0,0,(785,861,544,545,617,618)),
    1569: (0,0,(785,861,544,545,617,618,547,548)),
    1570: (0,0,(785,861,544,545,617,618,619,548)),
    1571: (0,0,(785,861,544,545,617,618,622,548)),
    1572: (0,0,(785,861,544,545,617,618,622,548,552,624)),
    1573: (0,0,(198,786,861,544,545,617,618,622,548,552,624,555,626)),
    1574: (Decimal('0.0'),Decimal('0.0'),(201,786,861,544,545,617,618,622,548,552,624,555,626)),
    1575: (0,0,(785,861,544,545,617,618,622,548,552,624,555,626)),
    1576: (0,0,(198,786,861,544,545,617,618,622,548,552,624,555,626,557,723)),
    1577: (Decimal('0.0'),Decimal('0.0'),(201,786,861,544,545,617,618,622,548,552,624,555,626,557,723)),
    1578: (0,0,(785,861,544,545,617,618,622,548,559,628)),
    1579: (0,0,(198,786,861,544,545,617,618,622,548,559,628,561,724)),
    1580: (Decimal('0.0'),Decimal('0.0'),(201,786,861,544,545,617,618,622,548,559,628,561,724)),
    1581: (Decimal('0.0'),Decimal('0.0'),(201,726,786,861,544,545,617,618,622,548,559,628,561,724)),
    1582: (0,0,(785,861,544,545,617,618,622,548,559,628,561,724)),
    1583: (0,0,(785,861,544,545,617,618,622,548,559,628,394)),
    1584: (0,0,(785,862,544,545,563,564,565,566)),
    1585: (0,0,(629,786,863,544,545,563,564,565,566,741,568,569)),
    1586: (0,0,(785,863,544,545,563,564,565,566)),
    1587: (0,0,(629,786,862,544,545,563,564,565,566,631,571,572)),
    1588: (0,0,(785,863,544,545,563,564)),
    1589: (0,0,(220,221,786,863,544,545,563,564)),
    1590: (Decimal('0.0'),Decimal('0.0'),(319,221,786,863,544,545,563,564)),
    1591: (0,0,(785,861,544,545,617,632)),
    1592: (0,0,(785,861,544,545,617,632,573,742)),
    1593: (0,0,(785,861,544,545,617,632,573,742,561,724)),
    1594: (0,0,(198,786,861,544,545,617,632,573,744,561,724)),
    1595: (Decimal('0.0'),Decimal('0.0'),(201,786,861,544,545,617,632,573,744,561,724)),
    1596: (Decimal('0.0'),Decimal('0.0'),(201,728,786,861,544,545,617,632,573,744,561,724)),
    1597: (0,0,(859,786,635,577,745,610,643,644)),
    1598: (0,0,(859,786,617,577,745,610,643,645,734,644)),
    1599: (0,0,(321,786,617,577,745,610,643,645,734,644)),
    1600: (0,0,(322,786,617,577,745,610,643,645,734,644)),
    1601: (0,0,(323,786,617,577,745,610,643,645,734,644)),
    1602: (0,0,(324,786,617,577,745,610,643,645,734,644)),
    1603: (0,0,(859,786,617,577,745,607,653,611,644)),
    1604: (0,0,(859,786,617,577,745,607,653,611,612,734,644)),
    1605: (0,0,(279,864)),
    1606: (0,0,(865,)),
    1607: (0,0,(866,)),
    1608: (0,0,(867,)),
    1609: (0,0,(279,864,786)),
    1610: (0,0,(865,786)),
    1611: (0,0,(866,786)),
    1612: (0,0,(867,786)),
    1613: (0,0,(868,)),
    1614: (0,0,(869,)),
    1615: (0,0,(870,)),
    1616: (0,0,(871,)),
    1617: (0,0,(872,)),
    1618: (0,0,(868,786)),
    1619: (0,0,(873,786)),
    1620: (0,0,(870,786)),
    1621: (0,0,(871,786)),
    1622: (0,0,(874,786)),
    1623: (0,0,(367,875,370)),
    1624: (0,0,(367,875,371)),
    1625: (0,0,(279,876,877)),
    1626: (0,0,(878,877,879)),
    1627: (0,0,(880,881)),
    1628: (0,0,(882,883)),
    1629: (0,0,(884,885)),
    1630: (0,0,(886,)),
    1631: (0,0,(887,888)),
    1632: (0,0,(889,890)),
    1633: (0,0,(891,892)),
    1634: (0,0,(893,894)),
    1635: (0,0,(279,786,876,895)),
    1636: (0,0,(785,876,895,788)),
    1637: (0,0,(785,896,897)),
    1638: (0,0,(785,896,898)),
    1639: (0,0,(785,899,900)),
    1640: (0,0,(785,901,885)),
    1641: (0,0,(785,902)),
    1642: (0,0,(785,903,904)),
    1643: (0,0,(785,905,890)),
    1644: (0,0,(785,906,907)),
    1645: (0,0,(785,908,894)),
    1646: (0,0,(717,909,910,718,805)),
    1647: (0,0,(911,)),
    1648: (0,0,(911,547,548)),
    1649: (0,0,(911,547,548,912,913)),
    1650: (0,0,(911,549,548)),
    1651: (0,0,(911,549,548,552,624)),
    1652: (0,0,(198,914,549,548,552,624,555,626)),
    1653: (Decimal('0.0'),Decimal('0.0'),(201,914,549,548,552,624,555,626)),
    1654: (0,0,(911,549,548,552,624,555,626)),
    1655: (0,0,(198,914,549,548,552,624,557,723)),
    1656: (Decimal('0.0'),Decimal('0.0'),(201,914,549,548,552,624,557,723)),
    1657: (0,0,(911,549,548,559,560)),
    1658: (0,0,(198,914,549,548,559,560,561,724)),
    1659: (Decimal('0.0'),Decimal('0.0'),(201,914,549,548,559,560,561,724)),
    1660: (Decimal('0.0'),Decimal('0.0'),(201,726,914,549,548,559,560,561,724)),
    1661: (0,0,(911,549,548,565,915,916)),
    1662: (0,0,(917,914,549,548,565,915,916,918,919)),
    1663: (Decimal('0.0'),Decimal('0.0'),(201,914,549,548,565,915,916,918,919)),
    1664: (0,0,(576,920)),
    1665: (0,0,(576,920,743,727)),
    1666: (0,0,(921,546,920,573,727,561,724)),
    1667: (Decimal('0.0'),Decimal('0.0'),(922,923,546,920,743,727,561,724)),
    1668: (Decimal('0.0'),Decimal('0.0'),(922,924,925,926,920,573,727,561,724)),
    1669: (0,0,(0,546,729,730,579,732)),
    1670: (0,0,(576,729,730,579,732)),
    1671: (0,0,(576,577,731,589,732,591,927)),
    1672: (0,0,(785,914)),
    1673: (0,0,(785,914,547,548)),
    1674: (0,0,(785,914,547,548,912,913)),
    1675: (0,0,(785,914,549,548)),
    1676: (0,0,(785,914,549,548,552,624)),
    1677: (0,0,(198,786,914,549,548,552,624,555,626)),
    1678: (Decimal('0.0'),Decimal('0.0'),(201,786,914,549,548,552,624,555,626)),
    1679: (0,0,(785,914,549,548,552,624,555,626)),
    1680: (0,0,(198,786,914,549,548,552,624,557,723)),
    1681: (Decimal('0.0'),Decimal('0.0'),(201,786,914,549,548,552,624,557,723)),
    1682: (0,0,(785,914,549,548,559,560)),
    1683: (0,0,(198,786,914,549,548,559,560,561,724)),
    1684: (Decimal('0.0'),Decimal('0.0'),(201,786,914,549,548,559,560,561,724)),
    1685: (Decimal('0.0'),Decimal('0.0'),(201,726,786,914,549,548,559,560,561,724)),
    1686: (0,0,(785,914,549,548,565,915,916)),
    1687: (0,0,(917,786,914,549,548,565,915,916,918,919)),
    1688: (Decimal('0.0'),Decimal('0.0'),(201,786,914,549,548,565,915,916,918,919)),
    1689: (0,0,(785,546,920)),
    1690: (0,0,(785,546,920,573,928)),
    1691: (0,0,(921,786,546,920,573,727,561,724)),
    1692: (Decimal('0.0'),Decimal('0.0'),(922,923,786,546,920,573,727,561,724)),
    1693: (Decimal('0.0'),Decimal('0.0'),(922,924,925,786,546,920,743,727,561,724)),
    1694: (0,0,(785,546)),
    1695: (0,0,(785,546,577,745)),
    1696: (0,0,(0,786,546,729,730,579,732)),
    1697: (0,0,(785,546,729,730,579,732)),
    1698: (0,0,(582,786,546,577,731,581,732,583,584,641)),
    1699: (0,0,(785,546,577,745,637,638,642,639,640,641)),
    1700: (0,0,(785,546,577,745,610,643)),
    1701: (0,0,(859,786,546,577,745,610,643,644)),
    1702: (0,0,(321,786,546,577,745,610,643,644)),
    1703: (0,0,(322,786,546,577,745,610,643,644)),
    1704: (0,0,(323,786,546,577,745,610,643,644)),
    1705: (0,0,(324,786,546,577,745,610,643,644)),
    1706: (0,0,(785,546,577,745,610,643,591,734)),
    1707: (0,0,(785,546,577,745,610,643,645,734)),
    1708: (0,0,(859,786,546,577,745,610,643,645,734,644)),
    1709: (0,0,(321,786,546,577,745,610,643,645,734,644)),
    1710: (0,0,(322,786,546,577,745,610,643,645,734,644)),
    1711: (0,0,(323,786,546,577,745,610,643,645,734,644)),
    1712: (0,0,(324,786,546,577,745,610,643,645,734,644)),
    1713: (0,0,(785,546,577,745,610,643,613,734)),
    1714: (0,0,(785,546,577,745,610,643,646,734)),
    1715: (0,0,(241,786,546,577,745,610,643,646,734)),
    1716: (Decimal('0.0'),Decimal('0.0'),(242,786,546,577,745,610,643,646,734)),
    1717: (0,0,(785,546,577,745,647,643)),
    1718: (0,0,(785,546,577,745,647,643,648,748)),
    1719: (0,0,(785,546,577,745,647,643,650,748)),
    1720: (0,0,(785,546,577,745,643)),
    1721: (0,0,(785,546,577,745,607)),
    1722: (0,0,(0,786,546,577,745,607,579,732)),
    1723: (0,0,(785,546,577,745,607,579,732)),
    1724: (0,0,(785,546,577,745,607,579,732,651,641)),
    1725: (0,0,(614,786,546,577,745,607,579,732,652,641)),
    1726: (0,0,(785,546,577,745,607,579,732,652,641)),
    1727: (0,0,(785,546,577,745,607,653,611)),
    1728: (0,0,(859,786,546,577,745,607,653,611,644)),
    1729: (0,0,(321,786,546,577,745,607,653,611,644)),
    1730: (0,0,(322,786,546,577,745,607,653,611,644)),
    1731: (0,0,(323,786,546,577,745,607,653,611,644)),
    1732: (0,0,(324,786,546,577,745,607,653,611,644)),
    1733: (0,0,(785,546,577,745,607,653,611,591,734)),
    1734: (0,0,(785,546,577,745,607,653,611,612,734)),
    1735: (0,0,(859,786,546,577,745,607,653,611,612,734,644)),
    1736: (0,0,(321,786,546,577,745,607,653,611,612,734,644)),
    1737: (0,0,(322,786,546,577,745,607,653,611,612,734,644)),
    1738: (0,0,(323,786,546,577,745,607,653,611,612,734,644)),
    1739: (0,0,(324,786,546,577,745,607,653,611,612,734,644)),
    1740: (0,0,(785,546,577,745,607,653,611,654,734)),
    1741: (0,0,(785,546,577,745,607,653,611,646,734)),
    1742: (0,0,(241,786,546,577,745,607,653,611,646,734)),
    1743: (Decimal('0.0'),Decimal('0.0'),(242,786,546,577,745,607,653,611,646,734)),
    1744: (0,0,(598,786,546,577,745,607,653,611,646,734)),
    1745: (0,0,(614,326,786,546,577,745,607,655,611)),
    1746: (0,0,(785,546,577,745,607,655,611,656,605)),
    1747: (0,0,(785,546,577,745,607,655,611,657,605)),
    1748: (0,0,(279,929)),
    1749: (0,0,(930,)),
    1750: (0,0,(931,)),
    1751: (0,0,(932,)),
    1752: (0,0,(279,929,786)),
    1753: (0,0,(930,786)),
    1754: (0,0,(931,786)),
    1755: (0,0,(932,786)),
    1756: (0,0,(933,)),
    1757: (0,0,(934,)),
    1758: (0,0,(935,)),
    1759: (0,0,(936,)),
    1760: (0,0,(937,)),
    1761: (0,0,(933,786)),
    1762: (0,0,(938,786)),
    1763: (0,0,(935,786)),
    1764: (0,0,(936,786)),
    1765: (0,0,(939,786)),
    1766: (0,0,(367,940,370)),
    1767: (0,0,(367,940,371)),
    1768: (0,0,(279,941,942)),
    1769: (0,0,(943,942,944)),
    1770: (0,0,(945,946)),
    1771: (0,0,(947,948)),
    1772: (0,0,(949,950)),
    1773: (0,0,(951,)),
    1774: (0,0,(952,953)),
    1775: (0,0,(954,955)),
    1776: (0,0,(956,957)),
    1777: (0,0,(958,959)),
    1778: (0,0,(279,786,941,960)),
    1779: (0,0,(785,941,960,788)),
    1780: (0,0,(785,961,962)),
    1781: (0,0,(785,961,963)),
    1782: (0,0,(785,964,965)),
    1783: (0,0,(785,966,950)),
    1784: (0,0,(785,967)),
    1785: (0,0,(785,968,969)),
    1786: (0,0,(785,970,955)),
    1787: (0,0,(785,971,972)),
    1788: (0,0,(785,973,959)),
    1789: (0,0,(279,974)),
    1790: (0,0,(975,)),
    1791: (0,0,(976,)),
    1792: (0,0,(977,)),
    1793: (0,0,(279,974,786)),
    1794: (0,0,(975,786)),
    1795: (0,0,(976,786)),
    1796: (0,0,(977,786)),
    1797: (0,0,(978,)),
    1798: (0,0,(979,)),
    1799: (0,0,(980,)),
    1800: (0,0,(981,)),
    1801: (0,0,(982,)),
    1802: (0,0,(978,786)),
    1803: (0,0,(983,786)),
    1804: (0,0,(980,786)),
    1805: (0,0,(981,786)),
    1806: (0,0,(984,786)),
    1807: (0,0,(367,985,370)),
    1808: (0,0,(367,985,371)),
    1809: (0,0,(279,986,987)),
    1810: (0,0,(988,987,989)),
    1811: (0,0,(990,991)),
    1812: (0,0,(992,993)),
    1813: (0,0,(994,995)),
    1814: (0,0,(996,)),
    1815: (0,0,(997,998)),
    1816: (0,0,(999,1000)),
    1817: (0,0,(1001,1002)),
    1818: (0,0,(1003,1004)),
    1819: (0,0,(279,786,986,1005)),
    1820: (0,0,(785,986,1005,788)),
    1821: (0,0,(785,1006,1007)),
    1822: (0,0,(785,1006,1008)),
    1823: (0,0,(785,1009,1010)),
    1824: (0,0,(785,1011,995)),
    1825: (0,0,(785,1012)),
    1826: (0,0,(785,1013,1014)),
    1827: (0,0,(785,1015,1000)),
    1828: (0,0,(785,1016,1017)),
    1829: (0,0,(785,1018,1004)),
    1830: (0,0,(279,1019)),
    1831: (0,0,(1020,)),
    1832: (0,0,(1021,)),
    1833: (0,0,(1022,)),
    1834: (0,0,(279,1019,786)),
    1835: (0,0,(1020,786)),
    1836: (0,0,(1021,786)),
    1837: (0,0,(1022,786)),
    1838: (0,0,(1023,)),
    1839: (0,0,(1024,)),
    1840: (0,0,(1025,)),
    1841: (0,0,(1026,)),
    1842: (0,0,(1027,)),
    1843: (0,0,(1023,786)),
    1844: (0,0,(1028,786)),
    1845: (0,0,(1025,786)),
    1846: (0,0,(1026,786)),
    1847: (0,0,(1029,786)),
    1848: (0,0,(367,1030,370)),
    1849: (0,0,(367,1030,371)),
}

_ANSWERS = {
    0: (Code(1, 9999, 'Interview number', 'reported'), ),
    1: (Code(0, 0, 'None', 'reported'), Code(1, 99998, 'Actual amount', 'reported'), Code(99999, 99999, '$99,999 or more', 'top_code'), ),
    2: (None, Code(1, 99998, 'Actual amount', 'reported'), Code(99999, 99999, '$99,999 or more', 'top_code'), ),
    3: (None, Code(1, 1, 'Yes', 'yes'), Code(5, 5, 'No', 'no'), Code(9, 9, 'NA; DK', 'missing'), ),
    4: (Code(0, 0, '$0', 'reported'), Code(1, 1, '$1 - 499', 'reported'), Code(2, 2, '$500 - 999', 'reported'), Code(3, 3, '$1000 - 1999', 'reported'), Code(4, 4, '$2000 - 2999', 'reported'), Code(5, 5, '$3000 - 3999', 'reported'), Code(6, 6, '$4000 - 4999', 'reported'), Code(7, 7, '$5000 - 7499', 'reported'), Code(8, 8, '$7500 - 9999', 'reported'), Code(9, 9, '$10,000 or more', 'top_code'), ),
    7: (Code(0, 0, 'None', 'reported'), Code(1, 9998, 'Actual amount', 'reported'), Code(9999, 9999, '$9,999 or more', 'top_code'), ),
    9: (None, Code(1, 9998, 'Actual amount', 'reported'), Code(9999, 9999, '$9,999 or more', 'top_code'), ),
    12: (None, Code(1, 1, 'Head age 65 or older', 'reported'), Code(5, 5, 'Head under 65', 'reported'), ),
    16: (Code(0, 0, 'None; "No" to K15c', 'reported'), Code(1, 99998, 'Actual amount', 'reported'), Code(99999, 99999, '$99,999 or more', 'top_code'), ),
    18: (Code(-99998, -1, 'Actual net loss', 'reported'), Code(-99999, -99999, 'Loss of $99,999 or more', 'bottom_code'), Code(0, 0, 'No portion of income', 'reported'), Code(1, 999998, 'Actual net gain', 'reported'), Code(999999, 999999, '$999,999 or more', 'top_code'), ),
    19: (Code(0, 0, 'None; "No" to K23a', 'reported'), Code(1, 1, 'One month', 'reported'), Code(2, 2, 'Two months', 'reported'), Code(3, 3, 'Three months', 'reported'), Code(4, 4, 'Four months', 'reported'), Code(5, 5, 'Five months', 'reported'), Code(6, 6, 'Six months', 'reported'), Code(7, 7, 'Seven months', 'reported'), Code(8, 8, 'Eight months', 'reported'), Code(9, 9, 'Nine months', 'reported'), Code(10, 10, 'Ten months', 'reported'), Code(11, 11, 'Eleven months', 'reported'), Code(12, 12, 'Twelve months', 'reported'), Code(99, 99, 'NA; DK', 'missing'), ),
    20: (Code(-99998, -1, 'Actual net loss', 'reported'), Code(-99999, -99999, 'Loss of $99,999 or more', 'bottom_code'), Code(0, 0, 'None; "No" to K23a', 'reported'), Code(1, 999998, 'Actual net profit', 'reported'), Code(999999, 999999, '$999,999 or more', 'top_code'), ),
    21: (None, Code(1, 1, 'One month', 'reported'), Code(2, 2, 'Two months', 'reported'), Code(3, 3, 'Three months', 'reported'), Code(4, 4, 'Four months', 'reported'), Code(5, 5, 'Five months', 'reported'), Code(6, 6, 'Six months', 'reported'), Code(7, 7, 'Seven months', 'reported'), Code(8, 8, 'Eight months', 'reported'), Code(9, 9, 'Nine months', 'reported'), Code(10, 10, 'Ten months', 'reported'), Code(11, 11, 'Eleven months', 'reported'), Code(12, 12, 'Twelve months', 'reported'), Code(99, 99, 'NA; DK', 'missing'), ),
    22: (None, Code(1, 999998, 'Actual amount', 'reported'), Code(999999, 999999, '$999,999 or more', 'top_code'), ),
    23: (Code(-99998, -1, 'Actual net loss', 'reported'), Code(-99999, -99999, 'Loss of $99,999 or more', 'bottom_code'), None, Code(1, 999998, 'Actual net profit', 'reported'), Code(999999, 999999, '$999,999 or more', 'top_code'), ),
    24: (Code(0, 0, 'None; "No" to K26b', 'reported'), Code(1, 99998, 'Actual amount', 'reported'), Code(99999, 99999, '$99,999 or more', 'top_code'), ),
    25: (Code(0, 0, 'None; "No" to K29', 'reported'), Code(1, 99998, 'Actual amount', 'reported'), Code(99999, 99999, '$99,999 or more', 'top_code'), ),
    26: (None, Code(1, 1, 'Disability', 'reported'), Code(2, 2, 'Retirement', 'reported'), Code(3, 3, "Survivor's benefits", 'reported'), Code(4, 4, 'Any combination of the above', 'reported'), Code(7, 7, 'Other', 'other'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA', 'not_ascertained'), ),
    27: (Code(0, 0, 'None; "No" to K38', 'reported'), Code(1, 99998, 'Actual amount', 'reported'), Code(99999, 99999, '$99,999 or more', 'top_code'), ),
    28: (None, Code(1, 1, 'One pension', 'reported'), Code(2, 2, 'Two pensions', 'reported'), Code(3, 3, 'Three pensions', 'reported'), Code(4, 4, 'Four pensions', 'reported'), Code(5, 5, 'Five pensions', 'reported'), Code(6, 6, 'Six pensions', 'reported'), Code(7, 7, 'Seven pensions', 'reported'), Code(8, 8, 'Eight pensions or more', 'top_code'), Code(9, 9, 'NA; DK', 'missing'), ),
    29: (None, Code(1, 1, 'Yes', 'yes'), Code(5, 5, 'No', 'no'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA', 'not_ascertained'), ),
    30: (None, Code(1, 1, 'One year or less', 'bottom_code'), Code(2, 96, 'Actual number of years', 'reported'), Code(97, 97, 'Ninety-seven years or more', 'top_code'), Code(98, 98, 'DK', 'dont_know'), Code(99, 99, 'NA', 'not_ascertained'), ),
    31: (None, Code(1, 96, 'Actual percent', 'reported'), Code(97, 97, 'Ninety-seven percent or more', 'top_code'), Code(98, 98, 'DK', 'dont_know'), Code(99, 99, 'NA; varies', 'unverified', ('not ascertained', 'varies')), ),
    32: (None, Code(1, 1, 'Percent of pay', 'reported'), Code(2, 2, 'Dollars per week', 'reported'), Code(3, 3, 'Dollars per month', 'reported'), Code(4, 4, 'Dollars per year', 'reported'), Code(7, 7, 'Other', 'other'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA', 'not_ascertained'), ),
    33: (None, Code(1, 1, 'Definite benefit formula', 'formula'), Code(3, 3, 'Both', 'both'), Code(5, 5, 'Money accumulated in account', 'account'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA', 'not_ascertained'), ),
    34: (None, Code(45, 96, 'Actual age', 'reported'), Code(97, 97, 'Ninety-seven years old or more', 'top_code'), Code(98, 98, 'DK', 'dont_know'), Code(99, 99, 'NA', 'not_ascertained'), ),
    35: (None, Code(1, 999996, 'Actual amount', 'reported'), Code(999997, 999997, '$999,997 or more', 'top_code'), Code(999998, 999998, 'DK', 'dont_know'), Code(999999, 999999, 'NA', 'not_ascertained'), ),
    36: (None, Code(1, 1, 'Age', 'reported'), Code(2, 2, 'Years', 'reported'), Code(3, 3, 'Combination of age and years; specific age and specific years', 'reported'), Code(4, 4, 'Combination of age or years', 'reported'), Code(5, 5, 'Combination of age and years; age plus years equals some constant', 'reported'), Code(7, 7, 'Other', 'other'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA', 'not_ascertained'), ),
    37: (None, Code(1, 96, 'Actual number of years', 'reported'), Code(97, 97, 'Ninety-seven years or more', 'top_code'), Code(98, 98, 'DK', 'dont_know'), Code(99, 99, 'NA', 'not_ascertained'), ),
    38: (None, Code(1, 1, 'Health or medical reasons determine eligibility for benefits', 'reported'), Code(2, 2, 'Need only mentioned, no mention of health or medical', 'reported'), Code(9, 9, 'NA; DK', 'missing'), ),
    39: (None, Code(45, 94, 'Actual age', 'reported'), Code(95, 95, 'Ninety-five years of age or older', 'top_code'), Code(96, 96, "Never; won't stay long enough to receive benefits", 'never_receives'), Code(98, 98, 'DK', 'dont_know'), Code(99, 99, 'NA', 'not_ascertained'), ),
    40: (None, Code(1, 1, 'Yes', 'yes'), Code(5, 5, 'No; DK', 'unverified', ('no', 'do not know')), Code(9, 9, 'NA', 'not_ascertained'), ),
    41: (None, Code(1, 99996, 'Actual amount', 'reported'), Code(99997, 99997, '$99,997 or more', 'top_code'), Code(99998, 99998, 'DK', 'dont_know'), Code(99999, 99999, 'NA', 'not_ascertained'), ),
    42: (None, Code(1, 96, 'Actual percent', 'reported'), Code(97, 97, 'Ninety-seven percent or more', 'top_code'), Code(98, 98, 'DK', 'dont_know'), Code(99, 99, 'NA', 'not_ascertained'), ),
    43: (Code(1, 1, 'Yes', 'yes'), Code(5, 5, 'No', 'no'), Code(9, 9, 'NA; DK', 'missing'), ),
    45: (Code(0, 0, 'None; "No" to F28b', 'reported'), Code(1, 99998, 'Actual amount', 'reported'), Code(99999, 99999, '$99,999 or more', 'top_code'), ),
    47: (Code(0, 0, 'None; "No" to G28b', 'reported'), Code(1, 1, 'One month', 'reported'), Code(2, 2, 'Two months', 'reported'), Code(3, 3, 'Three months', 'reported'), Code(4, 4, 'Four months', 'reported'), Code(5, 5, 'Five months', 'reported'), Code(6, 6, 'Six months', 'reported'), Code(7, 7, 'Seven months', 'reported'), Code(8, 8, 'Eight months', 'reported'), Code(9, 9, 'Nine months', 'reported'), Code(10, 10, 'Ten months', 'reported'), Code(11, 11, 'Eleven months', 'reported'), Code(12, 12, 'Twelve months', 'reported'), Code(99, 99, 'NA; DK', 'missing'), ),
    51: (Code(-99998, -1, 'Actual net loss', 'reported'), Code(-99999, -99999, 'Loss of $99,999 or more', 'bottom_code'), Code(0, 0, 'None', 'reported'), Code(1, 999998, 'Actual net gain', 'reported'), Code(999999, 999999, '$999,999 or more', 'top_code'), ),
    52: (Code(-99998, -1, 'Actual net loss', 'reported'), Code(-99999, -99999, 'Negative asset income of $99,999 or more', 'bottom_code'), None, Code(1, 999998, 'Actual net profit', 'reported'), Code(999999, 999999, '$999,999 or more', 'top_code'), ),
    53: (Code(0, 0, 'None; "No" to G25a', 'reported'), Code(1, 1, 'One month', 'reported'), Code(2, 2, 'Two months', 'reported'), Code(3, 3, 'Three months', 'reported'), Code(4, 4, 'Four months', 'reported'), Code(5, 5, 'Five months', 'reported'), Code(6, 6, 'Six months', 'reported'), Code(7, 7, 'Seven months', 'reported'), Code(8, 8, 'Eight months', 'reported'), Code(9, 9, 'Nine months', 'reported'), Code(10, 10, 'Ten months', 'reported'), Code(11, 11, 'Eleven months', 'reported'), Code(12, 12, 'Twelve months', 'reported'), Code(99, 99, 'NA; DK', 'missing'), ),
    54: (Code(-99998, -1, 'Actual net loss', 'reported'), Code(-99999, -99999, 'Loss of $99,999 or more', 'bottom_code'), None, Code(1, 999998, 'Actual net gain', 'reported'), Code(999999, 999999, '$999,999 or more', 'top_code'), ),
    55: (Code(0, 0, 'None; "No" to G25b', 'reported'), Code(1, 1, 'One month', 'reported'), Code(2, 2, 'Two months', 'reported'), Code(3, 3, 'Three months', 'reported'), Code(4, 4, 'Four months', 'reported'), Code(5, 5, 'Five months', 'reported'), Code(6, 6, 'Six months', 'reported'), Code(7, 7, 'Seven months', 'reported'), Code(8, 8, 'Eight months', 'reported'), Code(9, 9, 'Nine months', 'reported'), Code(10, 10, 'Ten months', 'reported'), Code(11, 11, 'Eleven months', 'reported'), Code(12, 12, 'Twelve months', 'reported'), Code(99, 99, 'NA; DK', 'missing'), ),
    56: (Code(0, 0, 'None; "No" to G31', 'reported'), Code(1, 1, 'One month', 'reported'), Code(2, 2, 'Two months', 'reported'), Code(3, 3, 'Three months', 'reported'), Code(4, 4, 'Four months', 'reported'), Code(5, 5, 'Five months', 'reported'), Code(6, 6, 'Six months', 'reported'), Code(7, 7, 'Seven months', 'reported'), Code(8, 8, 'Eight months', 'reported'), Code(9, 9, 'Nine months', 'reported'), Code(10, 10, 'Ten months', 'reported'), Code(11, 11, 'Eleven months', 'reported'), Code(12, 12, 'Twelve months', 'reported'), Code(99, 99, 'NA; DK', 'missing'), ),
    57: (None, Code(1, 1, 'Disability', 'reported'), Code(2, 2, 'Retirement', 'reported'), Code(3, 3, "Survivor's benefits; dependent of deceased recipient", 'reported'), Code(4, 4, 'Any combination of codes 1-3 and 5-7', 'reported'), Code(5, 5, 'Dependent of disabled recipient', 'reported'), Code(6, 6, 'Dependent of retired recipient', 'reported'), Code(7, 7, 'Other', 'other'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA', 'not_ascertained'), ),
    58: (Code(0, 0, 'None; "No" to G37', 'reported'), Code(1, 1, 'One month', 'reported'), Code(2, 2, 'Two months', 'reported'), Code(3, 3, 'Three months', 'reported'), Code(4, 4, 'Four months', 'reported'), Code(5, 5, 'Five months', 'reported'), Code(6, 6, 'Six months', 'reported'), Code(7, 7, 'Seven months', 'reported'), Code(8, 8, 'Eight months', 'reported'), Code(9, 9, 'Nine months', 'reported'), Code(10, 10, 'Ten months', 'reported'), Code(11, 11, 'Eleven months', 'reported'), Code(12, 12, 'Twelve months', 'reported'), Code(99, 99, 'NA; DK', 'missing'), ),
    59: (Code(0, 0, 'None; "No" to G40', 'reported'), Code(1, 1, 'One month', 'reported'), Code(2, 2, 'Two months', 'reported'), Code(3, 3, 'Three months', 'reported'), Code(4, 4, 'Four months', 'reported'), Code(5, 5, 'Five months', 'reported'), Code(6, 6, 'Six months', 'reported'), Code(7, 7, 'Seven months', 'reported'), Code(8, 8, 'Eight months', 'reported'), Code(9, 9, 'Nine months', 'reported'), Code(10, 10, 'Ten months', 'reported'), Code(11, 11, 'Eleven months', 'reported'), Code(12, 12, 'Twelve months', 'reported'), Code(99, 99, 'NA; DK', 'missing'), ),
    60: (Code(-9998, -1, 'Actual net loss', 'reported'), Code(-9999, -9999, 'Loss of $9,999 or more', 'bottom_code'), None, Code(1, 99998, 'Actual net gain', 'reported'), Code(99999, 99999, '$99,999 or more', 'top_code'), ),
    61: (None, Code(1, 1, 'Actual percent of pay was reported', 'reported'), Code(2, 2, 'Response was given in terms of dollars per week; percent was calculated using current pay at B13 (V16666) or B16 (V16669)', 'reported'), Code(3, 3, 'Response was given in terms of dollars per month; percent was calculated using current pay at B13 (V16666) or B16 (V16669)', 'reported'), Code(4, 4, 'Response was given in terms of dollars per year; percent was calculated using current pay at B13 (V16666) or B16 (V16669)', 'reported'), Code(5, 5, 'Response was given in terms of dollars as in codes 2-4 above and percent was calculated using current pay at B13 (V16666) or B16 (V16669), but R volunteered that during the last five years, Head had contributed for fewer years than he/she had worked on the current main job (Years of no contribution were set to zero percent in calculating the percentage amount for the preceding variable)', 'reported'), Code(7, 7, 'Response was given in terms of dollars, but current pay is neither salaried nor hourly (V16666=0000 and V16669=0000); percent was calculated from 1988 earnings on the current main job', 'reported'), Code(8, 8, 'DK amount or percent of pay (V16811=98)', 'dont_know'), Code(9, 9, 'NA amount or percent of pay (V16811=99)', 'not_ascertained'), ),
    62: (None, Code(1, 1, 'Actual percent of pay (including zero percent) was reported', 'reported'), Code(2, 2, 'Response was given in terms of dollars per week; percent was calculated using current pay at B13 (V16666) or B16 (V16669)', 'reported'), Code(3, 3, 'Response was given in terms of dollars per month; percent was calculated using current pay at B13 (V16666) or B16 (V16669)', 'reported'), Code(4, 4, 'Response was given in terms of dollars per year; percent was calculated using current pay at B13 (V16666) or B16 (V16669)', 'reported'), Code(5, 5, 'Response was given in terms of dollars as in codes 2-4 above and percent was calculated using current pay at B13 (V16666) or B16 (V16669), but R volunteered that during the last five years, Head had contributed for fewer years than he/she had worked on the current main job (Years of no contribution were set to zero percent in calculating the percentage amount for the preceding variable)', 'reported'), Code(7, 7, 'Response was given in terms of dollars, but current pay is neither salaried nor hourly (V16666=0000 and V16669=0000); percent was calculated from 1988 earnings on the current main job', 'reported'), Code(8, 8, 'DK amount or percent of pay (V16814=98)', 'dont_know'), Code(9, 9, 'NA amount or percent of pay (V16814=99)', 'not_ascertained'), ),
    63: (None, Code(1, 1, 'Actual percent of pay was reported', 'reported'), Code(2, 2, 'Response was given in terms of dollars per week; percent was calculated using current pay at B13 (V16666) or B16 (V16669)', 'reported'), Code(3, 3, 'Response was given in terms of dollars per month; percent was calculated using current pay at B13 (V16666) or B16 (V16669)', 'reported'), Code(4, 4, 'Response was given in terms of dollars per year; percent was calculated using current pay at B13 (V16666) or B16 (V16669)', 'reported'), Code(5, 5, 'Response was given in terms of dollars as in codes 2-4 above and percent was calculated using current pay at B13 (V16666) or B16 (V16669), but R volunteered that during the last five years, Head had contributed for fewer years than he/she had worked on the current main job (Years of no contribution were set to zero percent in calculating the percentage amount for the preceding variable)', 'reported'), Code(7, 7, 'Response was given in terms of dollars, but current pay is neither salaried nor hourly (V16666=0000 and V16669=0000); percent was calculated from 1988 earnings on the current main job', 'reported'), Code(8, 8, 'DK amount or percent of pay (V16818=98)', 'dont_know'), Code(9, 9, 'NA amount or percent of pay (V16818=99)', 'not_ascertained'), ),
    64: (None, Code(1, 1, 'Actual percent of pay (including zero percent) was reported', 'reported'), Code(2, 2, 'Response was given in terms of dollars per week; percent was calculated using current pay at B13 (V16666) or B16 (V16669)', 'reported'), Code(3, 3, 'Response was given in terms of dollars per month; percent was calculated using current pay at B13 (V16666) or B16 (V16669)', 'reported'), Code(4, 4, 'Response was given in terms of dollars per year; percent was calculated using current pay at B13 (V16666) or B16 (V16669)', 'reported'), Code(5, 5, 'Response was given in terms of dollars as in codes 2-4 above and percent was calculated using current pay at B13 (V16666) or B16 (V16669), but R volunteered that during the last five years, Head had contributed for fewer years than he/she had worked on the current main job (Years of no contribution were set to zero percent in calculating the percentage amount for the preceding variable)', 'reported'), Code(7, 7, 'Response was given in terms of dollars, but current pay is neither salaried nor hourly (V16666=0000 and V16669=0000); percent was calculated from 1988 earnings on the current main job', 'reported'), Code(8, 8, 'DK amount or percent of pay (V16821=98)', 'dont_know'), Code(9, 9, 'NA amount or percent of pay (V16821=99)', 'not_ascertained'), ),
    65: (None, Code(1, 1, 'Actual percent of pay was reported', 'reported'), Code(7, 7, 'Response was given in terms of dollars; percent was calculated from 1988 earnings', 'reported'), Code(8, 8, 'DK amount or percent of pay (V16971=98)', 'dont_know'), Code(9, 9, 'NA amount or percent of pay (V16971=99)', 'not_ascertained'), ),
    66: (None, Code(1, 1, 'Actual percent of pay was reported', 'reported'), Code(2, 2, 'Response was given in terms of dollars per week; percent was calculated using current pay at D13 (V16985) or D16 (V16988)', 'reported'), Code(3, 3, 'Response was given in terms of dollars per month; percent was calculated using current pay at D13 (V16985) or D16 (V16988)', 'reported'), Code(4, 4, 'Response was given in terms of dollars per year; percent was calculated using current pay at D13 (V16985) or D16 (V16988)', 'reported'), Code(5, 5, 'Response was given in terms of dollars as in codes 2-4 above and percent was calculated using current pay at D13 (V16985) or D16 (V16988), but R volunteered that during the last five years, Wife/"Wife" had contributed for fewer years than she had worked on the current main job (Years of no contribution were set to zero percent in calculating the percentage amount for the preceding variable)', 'reported'), Code(7, 7, 'Response was given in terms of dollars, but current pay is neither salaried nor hourly (V16985=0000 and V16988=0000); percent was calculated from 1988 earnings on the current main job', 'reported'), Code(8, 8, 'DK amount or percent of pay (V17130=98)', 'dont_know'), Code(9, 9, 'NA amount or percent of pay (V17130=99)', 'not_ascertained'), ),
    67: (None, Code(1, 1, 'Actual percent of pay (including zero percent) was reported', 'reported'), Code(2, 2, 'Response was given in terms of dollars per week; percent was calculated using current pay at D13 (V16985) or D16 (V16988)', 'reported'), Code(3, 3, 'Response was given in terms of dollars per month; percent was calculated using current pay at D13 (V16985) or D16 (V16988)', 'reported'), Code(4, 4, 'Response was given in terms of dollars per year; percent was calculated using current pay at D13 (V16985) or D16 (V16988)', 'reported'), Code(5, 5, 'Response was given in terms of dollars as in codes 2-4 above and percent was calculated using current pay at D13 (V16985) or D16 (V16988), but R volunteered that during the last five years, Wife/"Wife" had contributed for fewer years than she had worked on the current main job (Years of no contribution were set to zero percent in calculating the percentage amount for the preceding variable)', 'reported'), Code(7, 7, 'Response was given in terms of dollars, but current pay is neither salaried nor hourly (V16985=0000 and V16988=0000); percent was calculated from 1988 earnings on the current main job', 'reported'), Code(8, 8, 'DK amount or percent of pay (V17133=98)', 'dont_know'), Code(9, 9, 'NA amount or percent of pay (V17133=99)', 'not_ascertained'), ),
    68: (None, Code(1, 1, 'Actual percent of pay was reported', 'reported'), Code(2, 2, 'Response was given in terms of dollars per week; percent was calculated using current pay at D13 (V16985) or D16 (V16988)', 'reported'), Code(3, 3, 'Response was given in terms of dollars per month; percent was calculated using current pay at D13 (V16985) or D16 (V16988)', 'reported'), Code(4, 4, 'Response was given in terms of dollars per year; percent was calculated using current pay at D13 (V16985) or D16 (V16988)', 'reported'), Code(5, 5, 'Response was given in terms of dollars as in codes 2-4 above and percent was calculated using current pay at D13 (V16985) or D16 (V16988), but R volunteered that during the last five years, Wife/"Wife" had contributed for fewer years than she had worked on the current main job (Years of no contribution were set to zero percent in calculating the percentage amount for the preceding variable)', 'reported'), Code(7, 7, 'Response was given in terms of dollars, but current pay is neither salaried nor hourly (V16985=0000 and V16988=0000); percent was calculated from 1988 earnings on the current main job', 'reported'), Code(8, 8, 'DK amount or percent of pay (V17137=98)', 'dont_know'), Code(9, 9, 'NA amount or percent of pay (V17137=99)', 'not_ascertained'), ),
    69: (None, Code(1, 1, 'Actual percent of pay (including zero percent) was reported', 'reported'), Code(2, 2, 'Response was given in terms of dollars per week; percent was calculated using current pay at D13 (V16985) or D16 (V16988)', 'reported'), Code(3, 3, 'Response was given in terms of dollars per month; percent was calculated using current pay at D13 (V16985) or D16 (V16988)', 'reported'), Code(4, 4, 'Response was given in terms of dollars per year; percent was calculated using current pay at D13 (V16985) or D16 (V16988)', 'reported'), Code(5, 5, 'Response was given in terms of dollars as in codes 2-4 above and percent was calculated using current pay at D13 (V16985) or D16 (V16988), but R volunteered that during the last five years, Wife/"Wife" had contributed for fewer years than she had worked on the current main job (Years of no contribution were set to zero percent in calculating the percentage amount for the preceding variable)', 'reported'), Code(7, 7, 'Response was given in terms of dollars, but current pay is neither salaried nor hourly (V16985=0000 and V16988=0000); percent was calculated from 1988 earnings on the current main job', 'reported'), Code(8, 8, 'DK amount or percent of pay (V17140=98)', 'dont_know'), Code(9, 9, 'NA amount or percent of pay (V17140=99)', 'not_ascertained'), ),
    70: (None, Code(1, 1, 'Actual percent of pay was reported', 'reported'), Code(7, 7, 'Response was given in terms of dollars; percent was calculated from 1988 earnings', 'reported'), Code(8, 8, 'DK amount or percent of pay (V17290=98)', 'dont_know'), Code(9, 9, 'NA amount or percent of pay (V17290=99)', 'not_ascertained'), ),
    71: (None, Code(1, 996, 'Actual percent', 'reported'), Code(997, 997, '997 percent or more', 'top_code'), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA', 'not_ascertained'), ),
    72: (Code(1, 1, 'Yes', 'yes'), Code(5, 5, 'No', 'no'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA', 'not_ascertained'), ),
    73: (None, Code(1, 999999, 'Actual amount', 'reported'), ),
    74: (None, Code(1, 1, 'Less than $5,000', 'reported'), Code(2, 2, '$5,000 or more but less than $10,000', 'reported'), Code(3, 3, '$10,000 or more but less than $50,000', 'reported'), Code(4, 4, '$50,000 or more', 'reported'), Code(5, 5, 'Less than $10,000 but NA/DK whether $5,000 or more', 'reported'), Code(6, 6, '$10,000 or more but NA/DK whether $50,000 or more', 'reported'), Code(7, 7, 'DK whether invested in private annuities; NA value of private annuities and no further information from bracket questions', 'dont_know'), Code(8, 8, 'NA whether invested in private annuities', 'not_ascertained'), Code(9, 9, 'Refused or DK value of private annuities and no further information from bracket questions', 'dk_or_refused'), ),
    75: (None, Code(1, 9999999, 'Actual amount', 'reported'), ),
    76: (None, Code(1, 1, 'Less than $5,000', 'reported'), Code(2, 2, '$5,000 or more but less than $10,000', 'reported'), Code(3, 3, '$10,000 or more but less than $50,000', 'reported'), Code(4, 4, '$50,000 or more but less than $100,000', 'reported'), Code(5, 5, '$100,000 or more', 'reported'), Code(6, 6, 'Less than $10,000 but NA/DK whether $5,000 or more', 'reported'), Code(7, 7, '$10,000 or more but NA/DK whether $50,000 or more', 'reported'), Code(8, 8, '$50,000 or more but NA/DK whether $100,000 or more', 'reported'), Code(96, 96, 'DK whether cashed in pensions or annuities', 'dont_know'), Code(97, 97, 'NA whether cashed in pensions or annuities', 'not_ascertained'), Code(98, 98, 'Refused or DK value of cashed pensions or annuities and no further information from bracket questions', 'dk_or_refused'), Code(99, 99, 'NA value of cashed pensions or annuities and no further information from bracket questions', 'not_ascertained'), ),
    77: (Code(1, 99999, 'Interview number', 'reported'), ),
    81: (None, Code(1, 99997, 'Actual amount', 'reported'), Code(99998, 99998, '$99,998 or more', 'top_code'), Code(99999, 99999, 'NA; DK', 'missing'), ),
    82: (None, Code(1, 1, 'Hour', 'reported'), Code(2, 2, 'Day', 'reported'), Code(3, 3, 'Week', 'reported'), Code(4, 4, 'Two weeks', 'reported'), Code(5, 5, 'Month', 'reported'), Code(6, 6, 'Year', 'reported'), Code(7, 7, 'Other', 'other'), Code(9, 9, 'NA; DK', 'missing'), ),
    83: (None, Code(1, 1, 'Was received this month', 'reported'), Code(9, 9, 'NA; DK', 'missing'), ),
    84: (Code(0, 0, 'Actual value', 'reported'), Code(1, 1, 'Imputed value', 'reported'), ),
    86: (Code(1, 1, 'Yes', 'yes'), Code(5, 5, 'No', 'no'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), ),
    87: (Code(Decimal('-99998.00'), Decimal('-99998.00'), 'Loss of $99,998 or more', 'bottom_code'), Code(Decimal('-99997.00'), Decimal('-0.01'), 'Actual amount of net loss', 'reported'), Code(Decimal('0.01'), Decimal('999996.99'), 'Actual amount of net profit', 'reported'), Code(Decimal('999997.00'), Decimal('999997.00'), 'Net profit of $999,997 or more', 'top_code'), Code(Decimal('-99999.00'), Decimal('-99999.00'), 'Loss, NA/DK how much', 'loss_of_unknown_size'), Code(Decimal('999998.00'), Decimal('999998.00'), 'DK', 'dont_know'), Code(Decimal('999999.00'), Decimal('999999.00'), 'NA; refused', 'na_or_refused'), None, ),
    88: (Code(1, 1, 'Month', 'reported'), Code(2, 2, '3 months', 'reported'), Code(3, 3, '6 months', 'reported'), Code(4, 4, 'Year', 'reported'), Code(7, 7, 'Other', 'other'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    89: (Code(1, 1, 'Yes', 'yes'), Code(5, 5, 'No', 'no'), Code(0, 0, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), ),
    90: (Code(Decimal('0.01'), Decimal('999996.99'), 'Actual amount', 'reported'), Code(Decimal('999997.00'), Decimal('999997.00'), '$999,997 or more', 'top_code'), Code(Decimal('999998.00'), Decimal('999998.00'), 'DK', 'dont_know'), Code(Decimal('999999.00'), Decimal('999999.00'), 'NA; refused', 'na_or_refused'), None, ),
    91: (Code(Decimal('0.10'), Decimal('999996.90'), 'Actual amount', 'reported'), Code(Decimal('999997.00'), Decimal('999997.00'), '$999,997 or more', 'top_code'), Code(Decimal('999998.00'), Decimal('999998.00'), 'DK', 'dont_know'), Code(Decimal('999999.00'), Decimal('999999.00'), 'NA; refused', 'na_or_refused'), None, ),
    92: (Code(1, 1, 'Was received this month', 'reported'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    93: (Code(1, 1, "Serviceman's", 'reported'), Code(2, 2, 'Service disability', 'reported'), Code(3, 3, 'GI Bill', 'reported'), Code(4, 4, 'Other', 'other'), Code(5, 5, 'No', 'no'), Code(0, 0, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), ),
    94: (Code(1, 1, "Serviceman's", 'reported'), Code(2, 2, 'Service disability', 'reported'), Code(3, 3, 'GI Bill', 'reported'), Code(4, 4, 'Other', 'other'), Code(5, 5, 'Wild code', 'unverified', ('as recorded', 'invalid response')), None, ),
    95: (Code(Decimal('0.01'), Decimal('99996.99'), 'Actual amount', 'reported'), Code(Decimal('99997.00'), Decimal('99997.00'), '$99,997 or more', 'top_code'), Code(Decimal('99998.00'), Decimal('99998.00'), 'DK', 'dont_know'), Code(Decimal('99999.00'), Decimal('99999.00'), 'NA; refused', 'na_or_refused'), None, ),
    96: (Code(1, 1, 'Month', 'reported'), Code(4, 4, 'Year', 'reported'), Code(5, 5, 'Other', 'other'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    97: (Code(1, 1, 'Yes', 'yes'), Code(5, 5, 'No', 'no'), ),
    98: (Code(1, 1, 'One pension', 'reported'), Code(2, 2, 'Two pensions', 'reported'), Code(3, 3, 'Three pensions', 'reported'), Code(4, 4, 'Four pensions', 'reported'), Code(5, 5, 'Five pensions', 'reported'), Code(6, 6, 'Six pensions', 'reported'), Code(7, 7, 'Seven pensions or more', 'top_code'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    99: (Code(1, 1, 'Yes', 'yes'), Code(5, 5, 'No', 'no'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    100: (Code(1, 1, 'Month', 'reported'), Code(2, 2, '3 months', 'reported'), Code(3, 3, '6 months', 'reported'), Code(4, 4, 'Year', 'reported'), Code(5, 5, 'Other', 'other'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    101: (Code(1, 999996, 'Actual amount', 'reported'), Code(999997, 999997, '$999,997 or more', 'top_code'), Code(999998, 999998, 'DK', 'dont_know'), Code(999999, 999999, 'NA; refused', 'na_or_refused'), None, ),
    102: (Code(1, 99996, 'Actual amount', 'reported'), Code(99997, 99997, '$99,997 or more', 'top_code'), Code(99998, 99998, 'DK', 'dont_know'), Code(99999, 99999, 'NA; refused', 'na_or_refused'), None, ),
    103: (Code(1, 1, 'Week', 'reported'), Code(2, 2, 'Two weeks', 'reported'), Code(3, 3, 'Month', 'reported'), Code(4, 4, 'Year', 'reported'), Code(5, 5, 'Other', 'other'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    104: (Code(1, 9999996, 'Actual amount', 'reported'), Code(9999997, 9999997, '$9,999,997 or more', 'top_code'), Code(9999998, 9999998, 'DK', 'dont_know'), Code(9999999, 9999999, 'NA; refused', 'na_or_refused'), None, ),
    105: (Code(Decimal('0.01'), Decimal('100.00'), 'Actual percent', 'reported'), Code(Decimal('998.00'), Decimal('998.00'), 'DK', 'dont_know'), Code(Decimal('999.00'), Decimal('999.00'), 'NA; refused', 'na_or_refused'), None, ),
    106: (Code(-999999, -999999, 'Loss of $999,999 or more', 'bottom_code'), Code(-999998, -1, 'Actual loss', 'reported'), Code(1, 9999998, 'Actual amount', 'reported'), Code(9999999, 9999999, 'Latino sample family', 'not_calculated'), None, ),
    107: (Code(-99999, -99999, 'Loss of $99,999 or more', 'bottom_code'), Code(-99998, -1, 'Actual loss', 'reported'), Code(1, 9999998, 'Actual amount', 'reported'), Code(9999999, 9999999, 'Latino sample family', 'not_calculated'), None, ),
    108: (Code(1, 999998, 'Actual amount', 'reported'), Code(999999, 999999, 'Latino sample family', 'not_calculated'), None, ),
    110: (Code(1, 1, 'Self', 'reported'), Code(2, 2, 'Someone else', 'reported'), Code(3, 3, 'Both', 'reported'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    112: (Code(3, 3, 'Week', 'reported'), Code(4, 4, 'Two weeks', 'reported'), Code(5, 5, 'Month', 'reported'), Code(6, 6, 'Year', 'reported'), Code(7, 7, 'Other', 'other'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    114: (Code(1, 1, 'Was received this month', 'reported'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    116: (Code(-99998, -99998, 'Loss of $99,998 or more', 'bottom_code'), Code(-99997, -1, 'Actual amount of net loss', 'reported'), Code(1, 999996, 'Actual amount of net profit', 'reported'), Code(999997, 999997, 'Net profit of $999,997 or more', 'top_code'), Code(-99999, -99999, 'Loss, NA/DK how much', 'loss_of_unknown_size'), Code(999998, 999998, 'DK', 'dont_know'), Code(999999, 999999, 'NA; refused', 'na_or_refused'), None, ),
    117: (Code(1, 1, "Serviceman's", 'reported'), Code(2, 2, 'Service disability', 'reported'), Code(3, 3, 'GI Bill', 'reported'), Code(4, 4, 'Other', 'other'), Code(5, 5, 'No', 'no'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), ),
    118: (Code(1, 1, "Serviceman's", 'reported'), Code(2, 2, 'Service disability', 'reported'), Code(3, 3, 'GI Bill', 'reported'), Code(4, 4, 'Other', 'other'), Code(5, 5, 'No', 'no'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    119: (Code(5, 5, 'Month', 'reported'), Code(6, 6, 'Year', 'reported'), Code(7, 7, 'Other', 'other'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    120: (Code(5, 5, 'Month Month', 'reported'), Code(6, 6, 'Year', 'reported'), Code(7, 7, 'Other', 'other'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    121: (Code(1, 999999996, 'Actual amount', 'reported'), Code(999999997, 999999997, '$999,999,997 or more', 'top_code'), Code(999999998, 999999998, 'DK', 'dont_know'), Code(999999999, 999999999, 'NA; refused', 'na_or_refused'), None, ),
    122: (Code(1, 1, 'One year or less', 'bottom_code'), Code(2, 30, 'Actual number of years', 'reported'), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    123: (Code(1, 50, 'Actual number of years', 'reported'), Code(99, 99, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    124: (Code(1, 50000, 'Actual amount', 'reported'), Code(9999998, 9999998, 'DK', 'dont_know'), Code(9999999, 9999999, 'NA; refused', 'na_or_refused'), None, ),
    125: (Code(1, 100, 'Actual percentage', 'reported'), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    126: (Code(1, 1, 'Defined benefit formula', 'formula'), Code(3, 3, 'Both', 'both'), Code(5, 5, 'Money accumulated in account', 'account'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    127: (Code(25, 80, 'Actual age', 'reported'), Code(1, 1, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    128: (Code(1, 1, 'Age', 'reported'), Code(2, 2, 'Years', 'reported'), Code(3, 3, 'Combination', 'reported'), Code(7, 7, 'Other', 'other'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    129: (Code(30, 80, 'Actual age', 'reported'), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    130: (Code(1, 90, 'Actual number of years', 'reported'), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    131: (Code(20, 80, 'Actual age', 'reported'), Code(1, 1, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    132: (Code(5, 75, 'Actual age', 'reported'), Code(98, 98, 'DK', 'dont_know'), Code(99, 99, 'NA; refused', 'na_or_refused'), None, ),
    133: (Code(1, 30, 'Actual number of years', 'reported'), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    134: (Code(1, 90, 'Actual age', 'reported'), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    135: (Code(1, 35, 'Actual number of years', 'reported'), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    136: (Code(20, 80, 'Actual age', 'reported'), Code(997, 997, "Never, won't stay long enough to receive benefits", 'never_receives'), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    137: (Code(1, 1, 'Type A', 'formula'), Code(2, 2, 'Type B', 'account'), Code(3, 3, 'Both types', 'both'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    138: (Code(1, 99999996, 'Actual amount', 'reported'), Code(99999997, 99999997, '$99,999,997 or more', 'top_code'), Code(99999998, 99999998, 'DK', 'dont_know'), Code(99999999, 99999999, 'NA; refused', 'na_or_refused'), None, ),
    139: (Code(1, 1, 'Withdrew the money', 'withdrawn'), Code(2, 2, 'Rolled over into IRA', 'rollover'), Code(3, 3, 'Left to accumulate', 'left_to_accumulate'), Code(4, 4, 'Converted to annuity', 'annuitized'), Code(7, 7, 'Other', 'other'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    140: (Code(20, 80, 'Actual age', 'reported'), Code(98, 98, 'DK', 'dont_know'), Code(99, 99, 'NA; refused', 'na_or_refused'), None, ),
    141: (Code(1, 1, 'Expect future benefits', 'future_benefits'), Code(2, 2, 'Receiving benefits now', 'receiving_now'), Code(3, 3, 'Received cash settlement', 'cash_settlement'), Code(4, 4, 'Rolled over into IRA', 'rollover'), Code(5, 5, 'Lost benefits', 'lost_benefits'), Code(7, 7, 'Other', 'other'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    142: (Code(1, 1, 'Expect future benefits', 'future_benefits'), Code(2, 2, 'Receiving benefits now', 'receiving_now'), Code(3, 3, 'Received cash settlement', 'cash_settlement'), Code(4, 4, 'Rolled over into IRA', 'rollover'), Code(5, 5, 'Lost benefits', 'lost_benefits'), Code(7, 7, 'Other', 'other'), None, ),
    143: (Code(1, 1, 'January', 'reported'), Code(2, 2, 'February', 'reported'), Code(3, 3, 'March', 'reported'), Code(4, 4, 'April', 'reported'), Code(5, 5, 'May', 'reported'), Code(6, 6, 'June', 'reported'), Code(7, 7, 'July', 'reported'), Code(8, 8, 'August', 'reported'), Code(9, 9, 'September', 'reported'), Code(10, 10, 'October', 'reported'), Code(11, 11, 'November', 'reported'), Code(12, 12, 'December', 'reported'), Code(98, 98, 'DK', 'dont_know'), Code(99, 99, 'NA; refused', 'na_or_refused'), None, ),
    144: (Code(1950, 1999, 'Actual year', 'reported'), Code(9998, 9998, 'DK', 'dont_know'), Code(9999, 9999, 'NA; refused', 'na_or_refused'), None, ),
    145: (Code(1, 1, 'Bought durables', 'reported'), Code(2, 2, 'Spent it', 'reported'), Code(3, 3, 'Saved/invested', 'reported'), Code(4, 4, 'Paid off debt', 'reported'), Code(5, 5, 'Rolled into IRA', 'rollover'), Code(7, 7, 'Other', 'other'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    146: (Code(1, 1, 'Bought durables', 'reported'), Code(2, 2, 'Spent it', 'reported'), Code(3, 3, 'Saved/invested', 'reported'), Code(4, 4, 'Paid off debt', 'reported'), Code(5, 5, 'Rolled into IRA', 'rollover'), Code(7, 7, 'Other', 'other'), None, ),
    147: (Code(20, 96, 'Actual age', 'reported'), Code(97, 97, 'Already receiving all benefits', 'already_receiving'), Code(98, 98, 'DK', 'dont_know'), Code(99, 99, 'NA; refused', 'na_or_refused'), None, ),
    148: (Code(1, 1, 'Transferred to new employer', 'transferred'), Code(2, 2, 'Rolled over into IRA', 'rollover'), Code(3, 3, 'Left to accumulate', 'left_to_accumulate'), Code(4, 4, 'Converted to annuity', 'annuitized'), Code(7, 7, 'Other', 'other'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    149: (Code(20, 96, 'Actual age', 'reported'), Code(97, 97, 'No age requirement', 'no_age_requirement'), Code(98, 98, 'DK', 'dont_know'), Code(99, 99, 'NA; refused', 'na_or_refused'), None, ),
    150: (Code(1, 1, 'January', 'reported'), Code(2, 2, 'February', 'reported'), Code(3, 3, 'March', 'reported'), Code(4, 4, 'April', 'reported'), Code(5, 5, 'May', 'reported'), Code(6, 6, 'June', 'reported'), Code(7, 7, 'July', 'reported'), Code(8, 8, 'August', 'reported'), Code(9, 9, 'September', 'reported'), Code(10, 10, 'October', 'reported'), Code(11, 11, 'November', 'reported'), Code(12, 12, 'December', 'reported'), Code(21, 21, 'Winter', 'winter'), Code(22, 22, 'Spring', 'spring'), Code(23, 23, 'Summer', 'summer'), Code(24, 24, 'Fall; Autumn', 'fall'), Code(98, 98, 'DK', 'dont_know'), Code(99, 99, 'NA; refused', 'na_or_refused'), None, ),
    151: (Code(1, 99, 'Actual number of years', 'reported'), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    152: (Code(20, 80, 'Actual age', 'reported'), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    153: (Code(1, 65, 'Actual number of years', 'reported'), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    154: (Code(1, 90, 'Actual age', 'reported'), Code(99, 99, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    155: (Code(1, 40, 'Actual number of years', 'reported'), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    156: (Code(20, 85, 'Actual age', 'reported'), Code(997, 997, "Never, won't stay long enough to receive benefits", 'never_receives'), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    157: (Code(-999999, -999999, 'Loss of $999,999 or more', 'bottom_code'), Code(-999998, -1, 'Actual loss', 'reported'), Code(1, 9999998, 'Actual amount', 'reported'), Code(9999999, 9999999, '$9,999,999 or more', 'top_code'), None, ),
    159: (Code(1, 1, 'Yes', 'yes'), Code(5, 5, 'No', 'no'), Code(0, 0, 'Wild code (should be 5, No)', 'unverified', ('as recorded', '5, No')), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), ),
    160: (Code(1, 1, 'One year or less', 'bottom_code'), Code(2, 30, 'Actual number of years', 'reported'), Code(40, 40, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    161: (Code(1, 50, 'Actual number of years', 'reported'), Code(65, 65, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    162: (Code(25, 80, 'Actual age', 'reported'), Code(1, 23, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    163: (Code(30, 80, 'Actual age', 'reported'), Code(21, 21, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    164: (Code(20, 80, 'Actual age', 'reported'), Code(1, 1, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(99, 99, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    165: (Code(1, 90, 'Actual number of years', 'reported'), Code(99, 99, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    166: (Code(1, 30, 'Actual number of years', 'reported'), Code(35, 35, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(62, 62, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    167: (Code(1, 35, 'Actual years', 'reported'), Code(38, 99, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    168: (Code(20, 80, 'Actual age', 'reported'), Code(997, 997, "Never, won't stay long enough to receive benefits", 'never_receives'), Code(99, 99, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    169: (Code(1950, 2001, 'Actual year', 'reported'), Code(9998, 9998, 'DK', 'dont_know'), Code(9999, 9999, 'NA; refused', 'na_or_refused'), None, ),
    170: (Code(25, 80, 'Actual age', 'reported'), Code(1, 1, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(24, 24, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    171: (Code(3, 3, 'Week', 'reported'), Code(4, 4, 'Two weeks', 'reported'), Code(5, 5, 'Month', 'reported'), Code(6, 6, 'Year', 'reported'), Code(7, 7, 'Other', 'other'), Code(2, 2, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    172: (Code(1, 40, 'Actual years', 'reported'), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    174: (Code(1, 99996, 'Actual amount', 'reported'), Code(99997, 99997, '$99,997 or more', 'top_code'), Code(999998, 999998, 'DK', 'dont_know'), Code(999999, 999999, 'NA; refused', 'na_or_refused'), None, ),
    175: (Code(1, 40, 'Actual number of years', 'reported'), Code(65, 65, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(100, 100, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    176: (Code(1, 25, 'Actual percentage', 'reported'), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    177: (Code(1, 25, 'Actual percentage', 'reported'), Code(40, 40, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    178: (Code(31, 99, 'Actual age', 'reported'), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    179: (Code(1, 50, 'Actual number of years', 'reported'), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    180: (Code(1, 50, 'Actual years', 'reported'), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    181: (Code(18, 120, 'Actual age', 'reported'), Code(997, 997, "Never, won't stay long enough to receive benefits", 'never_receives'), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    182: (Code(20, 95, 'Actual age', 'reported'), Code(98, 98, 'DK', 'dont_know'), Code(99, 99, 'NA; refused', 'na_or_refused'), None, ),
    183: (Code(1, 1, 'January', 'reported'), Code(2, 2, 'February', 'reported'), Code(3, 3, 'March', 'reported'), Code(4, 4, 'April', 'reported'), Code(5, 5, 'May', 'reported'), Code(6, 6, 'June', 'reported'), Code(7, 7, 'July', 'reported'), Code(8, 8, 'August', 'reported'), Code(9, 9, 'September', 'reported'), Code(10, 10, 'October', 'reported'), Code(11, 11, 'November', 'reported'), Code(12, 12, 'December', 'reported'), Code(21, 21, 'Winter', 'winter'), Code(22, 22, 'Spring', 'spring'), Code(23, 23, 'Summer', 'summer'), Code(24, 24, 'Fall', 'fall'), Code(98, 98, 'DK', 'dont_know'), Code(99, 99, 'NA; refused', 'na_or_refused'), None, ),
    184: (Code(1950, 2003, 'Actual year', 'reported'), Code(9998, 9998, 'DK', 'dont_know'), Code(9999, 9999, 'NA; refused', 'na_or_refused'), None, ),
    185: (Code(1, 40, 'Actual number of years', 'reported'), Code(65, 65, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    186: (Code(1, 25, 'Actual percentage', 'reported'), Code(50, 50, 'Wild code (should be NA)', 'unverified', ('as recorded', 'NA')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    188: (Code(5, 5, 'Month', 'reported'), Code(6, 6, 'Year', 'reported'), Code(7, 7, 'Other', 'other'), Code(1, 1, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    189: (Code(1, 1, 'One year or less', 'bottom_code'), Code(2, 50, 'Actual number of years', 'reported'), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    190: (Code(1, 25, 'Actual percentage', 'reported'), Code(30, 30, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    191: (Code(1, 25, 'Actual percentage', 'reported'), Code(28, 28, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(50, 50, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(80, 80, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    192: (Code(31, 99, 'Actual age', 'reported'), Code(100, 100, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    193: (Code(1, 50, 'Actual number of years', 'reported'), Code(75, 75, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    194: (Code(1950, 2005, 'Actual year', 'reported'), Code(9998, 9998, 'DK', 'dont_know'), Code(9999, 9999, 'NA; refused', 'na_or_refused'), None, ),
    195: (Code(1, 25, 'Actual percentage', 'reported'), Code(50, 50, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    196: (Code(1, 25, 'Actual percentage', 'reported'), Code(30, 30, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(50, 50, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    197: (Code(1, 50, 'Actual number of years', 'reported'), Code(60, 60, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    198: (Code(-99999, -99999, 'Loss of $99,999 or more', 'bottom_code'), Code(-99998, -1, 'Actual amount of loss', 'reported'), Code(1, 999998, 'Actual amount of profit', 'reported'), Code(999999, 999999, '$999,999 or more', 'top_code'), None, ),
    199: (Code(1, 999998, 'Actual amount', 'reported'), Code(999999, 999999, '$999,999 or more', 'top_code'), None, ),
    200: (Code(-99999, -99999, 'Loss of $99,999 or more', 'bottom_code'), Code(-99998, -1, 'Actual amount of asset loss', 'reported'), Code(1, 999998, 'Actual amount of asset income', 'reported'), Code(999999, 999999, '$999,999 or more of asset income', 'top_code'), None, ),
    202: (Code(5, 5, 'Month', 'reported'), Code(6, 6, 'Year', 'reported'), Code(7, 7, 'Other', 'other'), Code(3, 3, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    203: (Code(1, 1, 'One year or less', 'bottom_code'), Code(2, 50, 'Actual number of years', 'reported'), Code(98, 98, 'Wild code (should be 998)', 'unverified', ('as recorded', '998')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    204: (Code(1, 40, 'Actual number of years', 'reported'), Code(98, 98, 'Wild code (should be 998)', 'unverified', ('as recorded', '998')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    205: (Code(1, 500000, 'Actual amount', 'reported'), Code(9999998, 9999998, 'DK', 'dont_know'), Code(9999999, 9999999, 'NA; refused', 'na_or_refused'), None, ),
    206: (Code(1, 25, 'Actual percentage', 'reported'), Code(30, 30, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(40, 40, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    207: (Code(1, 25, 'Actual percentage', 'reported'), Code(30, 100, 'Wild codes', 'unverified', ('as recorded', 'invalid response')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    208: (Code(1, 50, 'Actual number of years', 'reported'), Code(55, 90, 'Wild codes', 'unverified', ('as recorded', 'invalid response')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    209: (Code(1, 50, 'Actual number of years', 'reported'), Code(98, 98, 'Wild code (should be 998)', 'unverified', ('as recorded', '998')), Code(99, 99, 'Wild code (should be 999)', 'unverified', ('as recorded', '999')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    210: (Code(1, 50, 'Actual years', 'reported'), Code(85, 85, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    211: (Code(1950, 2007, 'Actual year', 'reported'), Code(9998, 9998, 'DK', 'dont_know'), Code(9999, 9999, 'NA; refused', 'na_or_refused'), None, ),
    212: (Code(1, 1, 'One year or less', 'bottom_code'), Code(2, 30, 'Actual number of years', 'reported'), Code(98, 98, 'Wild code (should be 998)', 'unverified', ('as recorded', '998')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    213: (Code(1, 25, 'Actual percentage', 'reported'), Code(30, 40, 'Wild codes', 'unverified', ('as recorded', 'invalid response')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    214: (Code(1, 50, 'Actual number of years', 'reported'), Code(55, 55, 'Wild code', 'unverified', ('as recorded', 'invalid response')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    215: (Code(1, 50, 'Actual number of years', 'reported'), Code(98, 98, 'Wild code (should be 998)', 'unverified', ('as recorded', '998')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    216: (Code(1, 50, 'Actual years', 'reported'), Code(98, 98, 'Wild code (should be 998)', 'unverified', ('as recorded', '998')), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    217: (Code(-99999, -99999, 'Loss of $99,999 or more', 'bottom_code'), Code(-99998, -1, 'Actual amount of loss', 'reported'), Code(1, 999998, 'Actual amount of income', 'reported'), Code(999999, 999999, '$999,999 or more', 'top_code'), None, ),
    219: (Code(1, 1, 'One year or less', 'bottom_code'), Code(2, 10, 'Actual number of years', 'reported'), Code(98, 98, 'DK', 'dont_know'), Code(99, 99, 'NA; refused', 'na_or_refused'), None, ),
    220: (Code(1, 40, 'Actual number of years', 'reported'), Code(98, 98, 'DK', 'dont_know'), Code(99, 99, 'NA; refused', 'na_or_refused'), None, ),
    221: (Code(1, 50, 'Actual number of years', 'reported'), Code(98, 98, 'DK', 'dont_know'), Code(99, 99, 'NA; refused', 'na_or_refused'), None, ),
    222: (Code(1950, 2009, 'Actual year', 'reported'), Code(9998, 9998, 'DK', 'dont_know'), Code(9999, 9999, 'NA; refused', 'na_or_refused'), None, ),
    223: (Code(1, 49, 'Actual percentage', 'reported'), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    224: (Code(1950, 2008, 'Actual year', 'reported'), Code(9998, 9998, 'DK', 'dont_know'), Code(9999, 9999, 'NA; refused', 'na_or_refused'), None, ),
    226: (Code(1, 1, "Received servicemen's, widow's, or survivor's pension", 'reported'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    227: (Code(1, 1, 'Received service disability', 'reported'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    228: (Code(1, 1, 'Received GI bill', 'reported'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    229: (Code(1, 1, "Received other income from Veteran's Administration", 'reported'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    230: (Code(1, 1, 'One year or less', 'bottom_code'), Code(2, 25, 'Actual number of years', 'reported'), Code(98, 98, 'DK', 'dont_know'), Code(99, 99, 'NA; refused', 'na_or_refused'), None, ),
    231: (Code(1, 50, 'Actual percentage', 'reported'), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    232: (Code(1, 1, 'Defined benefit plan', 'formula'), Code(5, 5, 'Defined contribution plan / Money accumulated in account', 'account'), Code(7, 7, 'Both', 'both'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    233: (Code(31, 100, 'Actual age', 'reported'), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    234: (Code(31, 100, 'Earliest age at which eligible to receive "full"/"normal" benefits', 'reported'), Code(997, 997, 'IF VOL.: Any time; any age; no age requirement', 'no_age_requirement'), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    235: (Code(1, 11, 'Earliest number of months at which eligible to receive "full"/"normal" benefits', 'reported'), Code(98, 98, 'DK', 'dont_know'), Code(99, 99, 'NA; refused', 'na_or_refused'), None, ),
    236: (Code(31, 100, 'Earliest age at which eligible to receive some benefits', 'reported'), Code(997, 997, 'IF VOL.: Any time; any age; no age requirement', 'no_age_requirement'), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    237: (Code(1, 11, 'Earliest number of months at which eligible to receive some benefits', 'reported'), Code(98, 98, 'DK', 'dont_know'), Code(99, 99, 'NA; refused', 'na_or_refused'), None, ),
    238: (Code(1, 1, 'Defined benefit plan', 'formula'), Code(5, 5, 'Defined contribution plan/Money accumulated in account', 'account'), Code(7, 7, 'Both', 'both'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    239: (Code(1950, 2011, 'Actual year', 'reported'), Code(9998, 9998, 'DK', 'dont_know'), Code(9999, 9999, 'NA; refused', 'na_or_refused'), None, ),
    240: (Code(1, 1, 'Defined benefit formula', 'formula'), Code(5, 5, 'Defined contribution plan/Money accumulated in account', 'account'), Code(7, 7, 'Both', 'both'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    241: (Code(-999997, -1, 'Actual loss', 'reported'), Code(1, 9999997, 'Actual amount', 'reported'), None, ),
    242: (Code(-99997, -1, 'Actual amount of loss', 'reported'), Code(1, 999997, 'Actual amount of profit', 'reported'), None, ),
    243: (Code(1, 999997, 'Actual amount', 'reported'), None, ),
    244: (Code(-99997, -1, 'Actual amount of loss', 'reported'), Code(1, 999997, 'Actual amount of income', 'reported'), None, ),
    246: (Code(1, 200, 'Actual percentage', 'reported'), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    247: (Code(18, 95, 'Actual age', 'reported'), Code(997, 997, "Never, won't stay long enough", 'never_receives'), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    248: (Code(1, 5, 'Actual number', 'reported'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    249: (Code(1950, 2013, 'Actual year', 'reported'), Code(9998, 9998, 'DK', 'dont_know'), Code(9999, 9999, 'NA; refused', 'na_or_refused'), None, ),
    250: (Code(1, 9999997, 'Actual amount', 'reported'), Code(9999998, 9999998, 'DK', 'dont_know'), Code(9999999, 9999999, 'NA; refused', 'na_or_refused'), None, ),
    251: (Code(18, 95, 'Actual age', 'reported'), Code(997, 997, "Never, won't stay long enough to receive benefits", 'never_receives'), Code(998, 998, 'DK', 'dont_know'), Code(999, 999, 'NA; refused', 'na_or_refused'), None, ),
    252: (Code(1, 5, 'Actual number of pension or retirement plans through a former employer', 'reported'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    253: (Code(-99998, -99998, 'Loss of $99,998 or more', 'bottom_code'), Code(-99997, -1, 'Actual amount of net loss', 'reported'), Code(1, 999996, 'Actual amount of net profit', 'reported'), Code(999997, 999997, 'Net profit of $999,997 or more', 'top_code'), Code(-99999, -99999, 'Loss, NA/DK/RF how much', 'loss_of_unknown_size'), Code(999998, 999998, 'DK', 'dont_know'), Code(999999, 999999, 'NA; refused', 'na_or_refused'), None, ),
    254: (Code(1, 1, "Received servicemen's, widow's, or survivor's pension", 'reported'), Code(5, 5, "Did not receive servicemen's, widow's, or survivor's pension", 'reported'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    255: (Code(1, 1, 'Received service disability', 'reported'), Code(5, 5, 'Did not receive service disability', 'reported'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    256: (Code(1, 1, 'Received GI bill', 'reported'), Code(5, 5, 'Did not receive GI bill', 'reported'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    257: (Code(1, 1, "Received other income from Veteran's Administration", 'reported'), Code(5, 5, "Did not receive other income from Veteran's Administration", 'reported'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    258: (Code(Decimal('1.0'), Decimal('25.0'), 'Actual percentage', 'reported'), Code(Decimal('98.0'), Decimal('98.0'), 'DK', 'dont_know'), Code(Decimal('99.0'), Decimal('99.0'), 'NA; refused', 'na_or_refused'), None, ),
    259: (Code(Decimal('1.0'), Decimal('50.0'), 'Actual percentage', 'reported'), Code(Decimal('98.0'), Decimal('98.0'), 'DK', 'dont_know'), Code(Decimal('99.0'), Decimal('99.0'), 'NA; refused', 'na_or_refused'), None, ),
    260: (Code(Decimal('1.0'), Decimal('200.0'), 'Actual percentage', 'reported'), Code(Decimal('998.0'), Decimal('998.0'), 'DK', 'dont_know'), Code(Decimal('999.0'), Decimal('999.0'), 'NA; refused', 'na_or_refused'), None, ),
    261: (Code(Decimal('1.0'), Decimal('100.0'), 'Actual percentage', 'reported'), Code(Decimal('998.0'), Decimal('998.0'), 'DK', 'dont_know'), Code(Decimal('999.0'), Decimal('999.0'), 'NA; refused', 'na_or_refused'), None, ),
    262: (Code(1950, 2015, 'Actual year', 'reported'), Code(9998, 9998, 'DK', 'dont_know'), Code(9999, 9999, 'NA; refused', 'na_or_refused'), None, ),
    264: (Code(1, 1, 'Received other income from Veterans Administration', 'reported'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    265: (Code(1, 1, 'Received other income from Veterans Administration', 'reported'), Code(5, 5, 'Did not receive other income from Veterans Administration', 'reported'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    266: (Code(1, 1, 'Withdrew the money', 'withdrawn'), Code(2, 2, 'Rolled over into I.R.A.', 'rollover'), Code(3, 3, 'Left to accumulate', 'left_to_accumulate'), Code(4, 4, 'Converted to annuity', 'annuitized'), Code(7, 7, 'Other', 'other'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    267: (Code(1, 1, 'Expect future benefits', 'future_benefits'), Code(2, 2, 'Receiving benefits now', 'receiving_now'), Code(3, 3, 'Received cash settlement', 'cash_settlement'), Code(4, 4, 'Rolled over into I.R.A.', 'rollover'), Code(5, 5, 'Lost benefits', 'lost_benefits'), Code(7, 7, 'Other', 'other'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    268: (Code(1, 1, 'Expect future benefits', 'future_benefits'), Code(2, 2, 'Receiving benefits now', 'receiving_now'), Code(3, 3, 'Received cash settlement', 'cash_settlement'), Code(4, 4, 'Rolled over into I.R.A.', 'rollover'), Code(5, 5, 'Lost benefits', 'lost_benefits'), Code(7, 7, 'Other', 'other'), None, ),
    269: (Code(1950, 2017, 'Actual year', 'reported'), Code(9998, 9998, 'DK', 'dont_know'), Code(9999, 9999, 'NA; refused', 'na_or_refused'), None, ),
    270: (Code(1, 1, 'Withdrew the money', 'withdrawn'), Code(2, 2, 'Rolled over into I.R.A', 'rollover'), Code(3, 3, 'Left to accumulate', 'left_to_accumulate'), Code(4, 4, 'Converted to annuity', 'annuitized'), Code(7, 7, 'Other', 'other'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    272: (Code(1, 1, 'Plan based on formula/Defined benefit plan', 'formula'), Code(5, 5, 'Money accumulated in account/Defined contribution plan', 'account'), Code(7, 7, 'Both', 'both'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    273: (Code(1950, 2019, 'Actual year', 'reported'), Code(9998, 9998, 'DK', 'dont_know'), Code(9999, 9999, 'NA; refused', 'na_or_refused'), None, ),
    274: (Code(1, 1, 'Plan based on formula/Defined benefit plan', 'formula'), Code(5, 5, 'Money accumulated in accountDefined contribution plan', 'account'), Code(7, 7, 'Both', 'both'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    276: (Code(1950, 2021, 'Actual year', 'reported'), Code(9998, 9998, 'DK', 'dont_know'), Code(9999, 9999, 'NA; refused', 'na_or_refused'), None, ),
    277: (Code(1, 1, 'Plan based on formula/Defined benefit plan', 'formula'), Code(5, 5, 'Money accumulated in account Defined contribution plan', 'account'), Code(7, 7, 'Both', 'both'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    278: (Code(1, 7, 'Actual number', 'reported'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
    279: (Code(1950, 2023, 'Actual year', 'reported'), Code(9998, 9998, 'DK', 'dont_know'), Code(9999, 9999, 'NA; refused', 'na_or_refused'), None, ),
    280: (Code(1, 7, 'Actual number of pension or retirement plans through a former employer', 'reported'), Code(8, 8, 'DK', 'dont_know'), Code(9, 9, 'NA; refused', 'na_or_refused'), None, ),
}

REGISTRY: dict[int, Wave] = {
    1975: Wave(
        wave=1975,
        setup='family/1975/FAM1975.sps',
        setup_sha256='a120da243300e5684f946f98acc25414f62579ec8c9c675267bbcce48c88f6e3',
        codebook='family/1975/FAM1975_codebook.pdf',
        codebook_sha256='d8c6ced40aba2f7274e1e7be75d7fafa310f52b8e0710db092349c7a6622b096',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            'The SSI amount covers head and wife together. Other family members have a separate annual total.',
            'The bracket setup label says HD. The linked amount covers head and wife. Keep both scopes open and do not allocate.',
            'H15 and H20 ask about SSI inside other payments. Neither identifies all receipt.',
        ),
        absent=(
            'head_ssi',
            'head_ssi_receipt',
            'head_ssi_reported',
            'head_ssi_period',
            'head_ssi_months',
            'head_ssi_recipient',
            'wife_ssi',
            'wife_ssi_receipt',
            'wife_ssi_reported',
            'wife_ssi_period',
            'wife_ssi_months',
            'wife_ssi_recipient',
            'ofum_ssi_reported',
            'ofum_ssi_period',
            'ofum_ssi_months',
            'ofum_ssi_recipient',
        ),
        items=_fields(r"""
V3802 2 5 2 0 0 0 - 0
V3884 193 197 22 1 1 1 - 0
V3902 257 261 26 2 2 2 0 0
V4069 539 539 76 3 3 3 1 1
V4071 541 541 76 4 4 3 2 2
V4073 543 543 76 5 5 3 3 3
V4166 665 665 107 6 6 4 - 0
"""),
    ),
    1976: Wave(
        wave=1976,
        setup='family/1976/FAM1976.sps',
        setup_sha256='f1884fe637284802ee2c4d0d147ed5f42a048e5f9d30a9c8c05bc53142d61771',
        codebook='family/1976/FAM1976_codebook.pdf',
        codebook_sha256='f5d9c26f8a3901a873c586909c214c71ae203c83bd2676950d4a62426c2c93f1',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            'The SSI amount covers head and wife together. Other family members have a separate annual total.',
            'The bracket setup label says HD. The linked amount covers head and wife. Keep both scopes open and do not allocate.',
            'V4400 says HD in the setup but head and wife in the codebook. Use the joint key to retain the wider possible scope. Head alone remains an alternative.',
        ),
        absent=(
            'head_ssi',
            'head_ssi_receipt',
            'head_ssi_reported',
            'head_ssi_period',
            'head_ssi_months',
            'head_ssi_recipient',
            'wife_ssi',
            'wife_ssi_receipt',
            'wife_ssi_reported',
            'wife_ssi_period',
            'wife_ssi_months',
            'wife_ssi_recipient',
            'ofum_ssi_receipt',
            'ofum_ssi_reported',
            'ofum_ssi_period',
            'ofum_ssi_months',
            'ofum_ssi_recipient',
        ),
        items=_fields(r"""
V4302 2 5 2 7 7 0 - 0
V4400 270 274 24 8 8 1 - 0
V4416 337 341 27 9 9 2 0 0
V4615 685 685 94 10 10 3 2 4
V5042 1381 1381 230 6 11 4 - 0
"""),
    ),
    1977: Wave(
        wave=1977,
        setup='family/1977/FAM1977.sps',
        setup_sha256='2367ae4b09af04ae0b69ef4cd65a1b47303f7526e24a16483ff1edd21fabbe53',
        codebook='family/1977/FAM1977_codebook.pdf',
        codebook_sha256='3c7dd76563e7862a48c24c9b29e4a5d2513b5838baa2bc9f8dc81cc07ca3ead2',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            'The SSI amount covers head and wife together. Other family members have a separate annual total.',
        ),
        absent=(
            'head_ssi',
            'head_ssi_receipt',
            'head_ssi_reported',
            'head_ssi_period',
            'head_ssi_months',
            'head_ssi_recipient',
            'wife_ssi',
            'wife_ssi_receipt',
            'wife_ssi_reported',
            'wife_ssi_period',
            'wife_ssi_months',
            'wife_ssi_recipient',
            'ofum_ssi_receipt',
            'ofum_ssi_reported',
            'ofum_ssi_period',
            'ofum_ssi_months',
            'ofum_ssi_recipient',
        ),
        items=_fields(r"""
V5202 2 5 2 11 12 0 - 0
V5312 305 308 27 12 13 7 - 0
V5329 374 378 30 13 14 1 - 0
"""),
    ),
    1978: Wave(
        wave=1978,
        setup='family/1978/FAM1978.sps',
        setup_sha256='2a0eaa0fab5a17dc02a3c344b65599d3169d0a95bab1a2d6b9129454c4886239',
        codebook='family/1978/FAM1978_codebook.pdf',
        codebook_sha256='883d83daa855759ad573ec60982453fcae62e9d86ddaaaa9a298df1ee376f7b9',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            'The SSI amount covers head and wife together. Other family members have a separate annual total.',
        ),
        absent=(
            'head_ssi',
            'head_ssi_receipt',
            'head_ssi_reported',
            'head_ssi_period',
            'head_ssi_months',
            'head_ssi_recipient',
            'wife_ssi',
            'wife_ssi_receipt',
            'wife_ssi_reported',
            'wife_ssi_period',
            'wife_ssi_months',
            'wife_ssi_recipient',
            'ofum_ssi_receipt',
            'ofum_ssi_reported',
            'ofum_ssi_period',
            'ofum_ssi_months',
            'ofum_ssi_recipient',
        ),
        items=_fields(r"""
V5702 2 5 2 14 15 0 - 0
V5804 262 265 26 15 16 7 - 0
V5822 330 333 30 16 17 9 4 0
"""),
    ),
    1979: Wave(
        wave=1979,
        setup='family/1979/FAM1979.sps',
        setup_sha256='3c1041d482cde534562f251f7cf6a9a7369980fdf5e4b691fa7413c5fa7e58ed',
        codebook='family/1979/FAM1979_codebook.pdf',
        codebook_sha256='744450c06acf1ebe666e3c3925ee232321f8805929aaf034202fafa567221ce8',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            'The SSI amount covers head and wife together. Other family members have a separate annual total.',
        ),
        absent=(
            'head_ssi',
            'head_ssi_receipt',
            'head_ssi_reported',
            'head_ssi_period',
            'head_ssi_months',
            'head_ssi_recipient',
            'wife_ssi',
            'wife_ssi_receipt',
            'wife_ssi_reported',
            'wife_ssi_period',
            'wife_ssi_months',
            'wife_ssi_recipient',
            'ofum_ssi_receipt',
            'ofum_ssi_reported',
            'ofum_ssi_period',
            'ofum_ssi_months',
            'ofum_ssi_recipient',
        ),
        items=_fields(r"""
V6302 2 5 2 17 18 0 - 0
V6415 313 316 29 18 19 7 - 0
V6433 385 389 33 19 20 2 4 0
"""),
    ),
    1980: Wave(
        wave=1980,
        setup='family/1980/FAM1980.sps',
        setup_sha256='acba02dc6d341d2cc4a8cd0a8b1365edf9f1d2c90dba32b4ddc83667b6750d67',
        codebook='family/1980/FAM1980_codebook.pdf',
        codebook_sha256='607fd6f432f6c0b2f8f9ae1664a0e8804e36b42c0bedb5a82192e06688bbcc1a',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            'The SSI amount covers head and wife together. Other family members have a separate annual total.',
            'K14 records receipt in the inapplicable branch only. Do not treat the other codes as receipt.',
        ),
        absent=(
            'head_ssi',
            'head_ssi_receipt',
            'head_ssi_reported',
            'head_ssi_period',
            'head_ssi_months',
            'head_ssi_recipient',
            'wife_ssi',
            'wife_ssi_receipt',
            'wife_ssi_reported',
            'wife_ssi_period',
            'wife_ssi_months',
            'wife_ssi_recipient',
            'ofum_ssi_receipt',
            'ofum_ssi_reported',
            'ofum_ssi_period',
            'ofum_ssi_months',
            'ofum_ssi_recipient',
        ),
        items=_fields(r"""
V6902 2 5 2 20 21 0 - 0
V7005 270 273 26 21 22 7 - 0
V7037 378 382 34 22 23 2 4 0
V7279 843 843 122 23 24 12 5 0
"""),
    ),
    1981: Wave(
        wave=1981,
        setup='family/1981/FAM1981.sps',
        setup_sha256='a914dd7d130fca11745d2f099f5181d3e347d4a1206706a4524982f1bc5d4509',
        codebook='family/1981/FAM1981_codebook.pdf',
        codebook_sha256='ae9f3a0b46bad1c610b0ff51c3e26a361dbfb3eb900245699aba47a31cd72a37',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            'The SSI amount covers head and wife together. Other family members have a separate annual total.',
        ),
        absent=(
            'head_ssi',
            'head_ssi_receipt',
            'head_ssi_reported',
            'head_ssi_period',
            'head_ssi_months',
            'head_ssi_recipient',
            'wife_ssi',
            'wife_ssi_receipt',
            'wife_ssi_reported',
            'wife_ssi_period',
            'wife_ssi_months',
            'wife_ssi_recipient',
            'ofum_ssi_receipt',
            'ofum_ssi_reported',
            'ofum_ssi_period',
            'ofum_ssi_months',
            'ofum_ssi_recipient',
        ),
        items=_fields(r"""
V7502 2 5 2 24 25 0 - 0
V7597 259 262 24 25 26 7 - 0
V7629 367 371 32 26 27 2 0 0
"""),
    ),
    1982: Wave(
        wave=1982,
        setup='family/1982/FAM1982.sps',
        setup_sha256='e99097b4fad8dbd1fc99740ee6632db2cfb678dd3dbd7142f62f50bb4b1ff05a',
        codebook='family/1982/FAM1982_codebook.pdf',
        codebook_sha256='d784d53e8d175bda85954c46ccf2af2241f54289c4775e827682b14826e587bc',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            'The SSI amount covers head and wife together. Other family members have a separate annual total.',
        ),
        absent=(
            'head_ssi',
            'head_ssi_receipt',
            'head_ssi_reported',
            'head_ssi_period',
            'head_ssi_months',
            'head_ssi_recipient',
            'wife_ssi',
            'wife_ssi_receipt',
            'wife_ssi_reported',
            'wife_ssi_period',
            'wife_ssi_months',
            'wife_ssi_recipient',
            'ofum_ssi_receipt',
            'ofum_ssi_reported',
            'ofum_ssi_period',
            'ofum_ssi_months',
            'ofum_ssi_recipient',
        ),
        items=_fields(r"""
V8202 2 5 2 27 28 0 - 0
V8290 237 240 23 28 29 7 - 0
V8322 340 344 31 29 30 2 0 0
"""),
    ),
    1983: Wave(
        wave=1983,
        setup='family/1983/FAM1983.sps',
        setup_sha256='685e7c076eb68a79a5a7c5e4f6a6bbe94fa7769ba5c5883775978b7b2ece0f3e',
        codebook='family/1983/FAM1983_codebook.pdf',
        codebook_sha256='b38d4acfb0af7f9b40f44c8a04846dff1eefd0821cb6e0edcbc5952150d3f3d3',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            'The SSI amount covers head and wife together. Other family members have a separate annual total.',
        ),
        absent=(
            'head_ssi',
            'head_ssi_receipt',
            'head_ssi_reported',
            'head_ssi_period',
            'head_ssi_months',
            'head_ssi_recipient',
            'wife_ssi',
            'wife_ssi_receipt',
            'wife_ssi_reported',
            'wife_ssi_period',
            'wife_ssi_months',
            'wife_ssi_recipient',
            'ofum_ssi_receipt',
            'ofum_ssi_reported',
            'ofum_ssi_period',
            'ofum_ssi_months',
            'ofum_ssi_recipient',
        ),
        items=_fields(r"""
V8802 2 5 2 30 31 0 - 0
V8898 269 273 28 31 32 16 - 0
V8930 380 384 37 32 33 2 6 0
"""),
    ),
    1984: Wave(
        wave=1984,
        setup='family/1984/FAM1984.sps',
        setup_sha256='ad90da0506c5c556ef8b527e1d6c75a057b30bd05ba5e09588df514053630368',
        codebook='family/1984/FAM1984_codebook.pdf',
        codebook_sha256='02f94cc7409b4eb36249dd06871f79d7bc5f4353ae90ab4c98ff90d9531ac941',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            'Head dividends, interest, trusts and royalties share one field. The wife other asset field includes several sources. The business asset portion belongs to the couple. Income and month fields refer to the preceding calendar year.',
            'At formula code 5 (V10500, V10505, V10714 and V10719), the codebook says the matching age and years values were calculated from the person\'s current age and the years worked for the current employer.',
            'C and F record the two current plans. Type 1 denotes formula, 3 both and 5 account. Detail including C45 and F42 has an age gate. C46 and F43 ask about leaving today. They do not establish in-service access.',
            'Contribution fields give percentages. Companion response types distinguish percentages from dollar responses. K142 and K143 combine previous jobs. K38 negatives appear in K39, with months at K40. Head and wife share a Social Security field.',
            'The SSI amount covers head and wife together. Other family members have a separate annual total.',
        ),
        absent=(
            'family_rmd_identifier',
            'head_access_before_retirement',
            'head_second_balance',
            'head_previous_slot_type',
            'head_previous_slot_amount',
            'head_previous_slot_disposition',
            'head_iras',
            'head_royalties',
            'head_business_asset',
            'head_dividends',
            'head_interest',
            'head_trusts',
            'head_retirement_pensions',
            'head_annuities',
            'wife_access_before_retirement',
            'wife_second_balance',
            'wife_previous_slot_type',
            'wife_previous_slot_amount',
            'wife_previous_slot_disposition',
            'wife_iras',
            'wife_royalties',
            'wife_business_asset',
            'wife_dividends',
            'wife_interest',
            'wife_trusts',
            'wife_retirement_pensions',
            'wife_annuities',
            'head_ss',
            'wife_ss',
            'head_retirement_annuities_receipt',
            'wife_retirement_annuities',
            'family_annuity_addition',
            'family_pension_annuity_cashout',
            'head_ssi',
            'head_ssi_receipt',
            'head_ssi_reported',
            'head_ssi_period',
            'head_ssi_months',
            'head_ssi_recipient',
            'wife_ssi',
            'wife_ssi_receipt',
            'wife_ssi_reported',
            'wife_ssi_period',
            'wife_ssi_months',
            'wife_ssi_recipient',
            'ofum_ssi_receipt',
            'ofum_ssi_reported',
            'ofum_ssi_period',
            'ofum_ssi_months',
            'ofum_ssi_recipient',
        ),
        items=_fields(r"""
V10002 2 5 2 33 34 0 - 0
V10266 419 424 116 34 35 18 - 0
V10269 435 436 117 35 36 19 - 0
V10270 437 442 117 36 37 20 - 0
V10271 443 444 117 37 38 21 7 0
V10272 445 450 118 38 39 22 8 0
V10275 458 463 119 39 40 23 9 5
V10284 487 488 121 40 41 21 10 0
V10285 489 493 122 41 42 24 - 0
V10287 499 500 122 42 43 21 11 0
V10288 501 505 123 43 44 25 - 0
V10289 506 506 123 44 45 26 12 0
V10290 507 508 123 45 46 21 13 0
V10291 509 513 124 46 47 2 14 0
V10292 514 515 124 47 48 21 15 0
V10293 516 520 124 48 49 27 - 0
V10294 521 521 125 49 50 28 16 0
V10384 671 675 145 50 51 2 17 0
V10386 681 685 146 51 52 2 6 0
V10388 691 695 146 52 53 2 18 0
V10389 696 700 147 53 54 2 19 0
V10390 701 705 147 54 55 2 20 0
V10480 913 913 172 55 56 29 21 6
V10481 914 915 173 56 57 30 22 7
V10482 916 916 173 57 58 29 23 7
V10483 917 918 173 58 59 30 24 8
V10484 919 919 174 59 60 29 22 7
V10485 920 921 174 60 61 30 25 9
V10486 922 922 175 61 62 29 26 10
V10487 923 923 175 62 63 29 27 11
V10488 924 925 175 63 64 31 28 12
V10489 926 926 176 64 65 32 28 12
V10490 927 927 176 65 66 29 28 12
V10491 928 929 177 66 67 31 29 13
V10492 930 930 177 67 68 32 29 13
V10493 931 931 178 68 69 33 26 10
V10494 932 932 178 69 70 29 30 14
V10495 933 934 179 70 71 31 31 15
V10496 935 935 179 71 72 32 31 15
V10497 936 937 180 72 73 34 31 15
V10498 938 943 180 73 74 35 30 14
V10499 944 949 181 74 75 35 30 14
V10500 950 950 181 75 76 36 32 14
V10501 951 952 182 76 77 34 33 16
V10502 953 954 182 77 78 37 34 16
V10503 955 955 183 78 79 38 35 16
V10504 956 956 183 79 80 29 36 14
V10505 957 957 184 80 81 36 37 17
V10506 958 959 184 81 82 34 38 18
V10507 960 961 185 82 83 37 39 18
V10508 962 962 185 83 84 38 40 18
V10509 963 964 186 84 85 39 26 10
V10510 965 965 186 85 86 40 26 10
V10511 966 970 186 86 87 41 41 19
V10512 971 972 187 87 88 42 41 19
V10513 973 978 187 88 89 35 41 19
V10515 980 980 188 89 90 3 21 6
V10516 981 981 188 90 91 29 42 20
V10517 982 983 189 91 92 31 43 21
V10518 984 984 189 92 93 32 43 21
V10595 1125 1125 220 93 94 29 44 22
V10653 1231 1231 244 94 95 29 45 23
V10694 1296 1296 259 95 96 29 46 24
V10695 1297 1298 259 96 97 30 47 25
V10696 1299 1299 259 97 98 29 48 25
V10697 1300 1301 260 98 99 30 49 26
V10698 1302 1302 260 99 100 29 47 25
V10699 1303 1304 261 100 101 30 50 27
V10700 1305 1305 261 101 102 29 51 28
V10701 1306 1306 261 102 103 29 52 29
V10702 1307 1308 262 103 104 31 53 30
V10703 1309 1309 262 104 105 32 53 30
V10704 1310 1310 263 105 106 29 53 30
V10705 1311 1312 263 106 107 31 54 31
V10706 1313 1313 264 107 108 32 54 31
V10707 1314 1314 264 108 109 33 51 28
V10708 1315 1315 265 109 110 29 55 32
V10709 1316 1317 265 110 111 31 56 33
V10710 1318 1318 265 111 112 32 56 33
V10711 1319 1320 266 112 113 34 56 33
V10712 1321 1326 266 113 114 35 57 32
V10713 1327 1332 267 114 115 35 57 32
V10714 1333 1333 267 115 116 36 58 32
V10715 1334 1335 268 116 117 34 59 34
V10716 1336 1337 268 117 118 37 60 34
V10717 1338 1338 269 118 119 38 61 34
V10718 1339 1339 269 119 120 29 58 32
V10719 1340 1340 270 120 121 36 62 35
V10720 1341 1342 270 121 122 34 63 36
V10721 1343 1344 271 122 123 37 64 36
V10722 1345 1345 271 123 124 38 65 36
V10723 1346 1347 272 124 125 39 51 28
V10724 1348 1348 272 125 126 40 51 28
V10725 1349 1353 272 126 127 41 66 37
V10726 1354 1355 273 127 128 42 67 37
V10727 1356 1361 273 128 129 35 66 37
V10729 1363 1363 274 129 130 3 46 24
V10730 1364 1364 274 130 131 29 68 38
V10731 1365 1366 275 131 132 31 69 39
V10732 1367 1367 275 132 133 32 69 39
V10798 1485 1485 305 133 134 29 70 40
V10851 1574 1574 327 134 135 29 71 41
V10927 1709 1709 349 135 136 43 - 0
V10928 1710 1714 349 136 137 41 72 42
V10929 1715 1716 349 137 138 42 73 42
V10930 1717 1722 350 138 139 35 74 42
V10931 1723 1724 350 139 140 37 75 42
"""),
    ),
    1985: Wave(
        wave=1985,
        setup='family/1985/FAM1985.sps',
        setup_sha256='07b156f52c91dbcc66944b983f601553d9ddb94bb343248434d55e3d01eb7c2f',
        codebook='family/1985/FAM1985_codebook.pdf',
        codebook_sha256='ef9cdf2eafccf167b5ab0495cab085877dce4787ccb9a2c01fdf4a868d13909a',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            'The SSI amount covers head and wife together. Other family members have a separate annual total.',
        ),
        absent=(
            'head_ssi',
            'head_ssi_receipt',
            'head_ssi_reported',
            'head_ssi_period',
            'head_ssi_months',
            'head_ssi_recipient',
            'wife_ssi',
            'wife_ssi_receipt',
            'wife_ssi_reported',
            'wife_ssi_period',
            'wife_ssi_months',
            'wife_ssi_recipient',
            'ofum_ssi_receipt',
            'ofum_ssi_reported',
            'ofum_ssi_period',
            'ofum_ssi_months',
            'ofum_ssi_recipient',
        ),
        items=_fields(r"""
V11102 2 5 2 140 141 0 - 0
V11429 555 556 115 141 142 21 76 0
V11430 557 561 115 142 143 45 - 0
V11566 823 827 149 143 144 2 77 43
"""),
    ),
    1986: Wave(
        wave=1986,
        setup='family/1986/FAM1986.sps',
        setup_sha256='a8d57b14f4efc36170cc2577174ab336b026a01e61f0639f8e3b8d1f82d930da',
        codebook='family/1986/FAM1986_codebook.pdf',
        codebook_sha256='6483a31953e3f969b8757c97779ff6f2c45734b54a2806e8fd506db72c220112',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            'SSI has separate adult annual amounts and month totals and an annual other-member total.',
            'V12849 labels wife months 86 but G62 names 1985. Keep label year and question year open.',
        ),
        absent=(
            'head_ssi_receipt',
            'head_ssi_reported',
            'head_ssi_period',
            'head_ssi_recipient',
            'wife_ssi_receipt',
            'wife_ssi_reported',
            'wife_ssi_period',
            'wife_ssi_recipient',
            'ofum_ssi_receipt',
            'ofum_ssi_reported',
            'ofum_ssi_period',
            'ofum_ssi_months',
            'ofum_ssi_recipient',
        ),
        items=_fields(r"""
V12502 2 5 2 144 145 0 - 0
V12828 554 555 117 145 146 47 - 0
V12829 556 560 117 146 147 2 78 44
V12849 626 627 123 147 148 21 79 45
V12850 628 632 124 148 149 2 79 45
V12973 851 855 153 149 150 2 77 46
"""),
    ),
    1987: Wave(
        wave=1987,
        setup='family/1987/FAM1987.sps',
        setup_sha256='3f1816e8bd169ba55ddb2c42cc5488d00adb8913f17687d7885cec8fe5f812bd',
        codebook='family/1987/FAM1987_codebook.pdf',
        codebook_sha256='86065d5cb127766a27037735ee428d1cec5afeeac554bfc9cc2cabfebd300056',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            'SSI has separate adult annual amounts and month totals and an annual other-member total.',
        ),
        absent=(
            'head_ssi_receipt',
            'head_ssi_reported',
            'head_ssi_period',
            'head_ssi_recipient',
            'wife_ssi_receipt',
            'wife_ssi_reported',
            'wife_ssi_period',
            'wife_ssi_recipient',
            'ofum_ssi_receipt',
            'ofum_ssi_reported',
            'ofum_ssi_period',
            'ofum_ssi_months',
            'ofum_ssi_recipient',
        ),
        items=_fields(r"""
V13702 2 5 2 150 151 0 - 0
V13930 447 448 76 151 152 47 - 0
V13931 449 453 77 152 153 2 78 47
V13951 519 520 83 147 154 21 79 48
V13952 521 525 84 153 155 2 79 48
V14075 745 749 114 154 156 2 77 49
"""),
    ),
    1988: Wave(
        wave=1988,
        setup='family/1988/FAM1988.sps',
        setup_sha256='a2971802f1e81107e27cf7c426986f387db8bed9481026a4cf876bcd9bad6f69',
        codebook='family/1988/FAM1988_codebook.pdf',
        codebook_sha256='4e2a75c05ee4b2ca9d44a31063096567f45c97285127a124d2d98a913f772c8f',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            'SSI has separate adult annual amounts and month totals and an annual other-member total.',
        ),
        absent=(
            'head_ssi_receipt',
            'head_ssi_reported',
            'head_ssi_period',
            'head_ssi_recipient',
            'wife_ssi_receipt',
            'wife_ssi_reported',
            'wife_ssi_period',
            'wife_ssi_recipient',
            'ofum_ssi_receipt',
            'ofum_ssi_reported',
            'ofum_ssi_period',
            'ofum_ssi_months',
            'ofum_ssi_recipient',
        ),
        items=_fields(r"""
V14802 2 5 2 155 157 0 - 0
V14945 334 335 45 156 158 47 - 0
V14946 336 340 45 157 159 2 78 50
V14966 406 407 52 158 160 21 79 51
V14967 408 412 52 159 161 2 79 51
V15090 633 637 83 160 162 2 77 52
"""),
    ),
    1989: Wave(
        wave=1989,
        setup='family/1989/FAM1989.sps',
        setup_sha256='bf034bb3e45dc8ff5ec6a25c34d81f7888e922686e66362f2fa57bfd7c452058',
        codebook='family/1989/FAM1989_codebook.pdf',
        codebook_sha256='1dff0473a8df0b7564f1716fd01ef67d276920105d17a986f6f167de5e1a049a',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            'Head dividends, interest, trusts and royalties share one field. The wife other asset field includes several sources. The business asset portion belongs to the couple. Income and month fields refer to the preceding calendar year.',
            'Private annuity additions and pension or annuity cash-outs cover the period since January 1984. The couple replacement question includes Social Security.',
            'B108–117 and D108–117 distinguish current coverage and contributions from prior jobs and a second savings plan. Contributions summarize five years. C100 and E100 combine plans. Both adults have separate Social Security and combined retirement income fields.',
            'V16426 cites V16422–V16425 and V16423–V16424. Keep the wider and narrower scopes open for farm and roomer or boarder income.',
            'SSI has separate adult annual amounts and month totals and an annual other-member total.',
        ),
        absent=(
            'family_rmd_identifier',
            'head_access_before_retirement',
            'head_second_balance',
            'head_previous_slot_type',
            'head_previous_slot_amount',
            'head_previous_slot_disposition',
            'head_iras',
            'head_royalties',
            'head_current_type',
            'head_current_amount',
            'head_vesting',
            'head_exit_access_amount',
            'head_employer_contributes',
            'head_expected_age',
            'head_expected_annual',
            'head_business_asset',
            'head_dividends',
            'head_interest',
            'head_trusts',
            'head_retirement_pensions',
            'head_annuities',
            'wife_access_before_retirement',
            'wife_second_balance',
            'wife_previous_slot_type',
            'wife_previous_slot_amount',
            'wife_previous_slot_disposition',
            'wife_iras',
            'wife_royalties',
            'wife_current_type',
            'wife_current_amount',
            'wife_vesting',
            'wife_exit_access_amount',
            'wife_employer_contributes',
            'wife_expected_age',
            'wife_expected_annual',
            'wife_business_asset',
            'wife_dividends',
            'wife_interest',
            'wife_trusts',
            'wife_retirement_pensions',
            'wife_annuities',
            'family_ira_addition',
            'family_ira_cashout',
            'family_pension_cashout',
            'family_annuity_cashout',
            'head_ssi_receipt',
            'head_ssi_reported',
            'head_ssi_period',
            'head_ssi_recipient',
            'wife_ssi_receipt',
            'wife_ssi_reported',
            'wife_ssi_period',
            'wife_ssi_recipient',
            'ofum_ssi_receipt',
            'ofum_ssi_reported',
            'ofum_ssi_period',
            'ofum_ssi_months',
            'ofum_ssi_recipient',
        ),
        items=_fields(r"""
V16302 2 5 2 161 163 0 - 0
V16423 249 254 38 162 164 51 - 0
V16426 265 270 39 163 165 52 80 53
V16427 271 272 40 164 166 53 - 0
V16428 273 278 40 165 167 54 78 54
V16429 279 280 40 166 168 55 - 0
V16430 281 286 41 167 169 22 78 55
V16433 295 300 42 168 170 54 81 56
V16445 335 336 45 169 171 47 - 0
V16446 337 341 45 170 172 2 78 57
V16448 347 348 46 171 173 56 - 0
V16449 349 353 46 172 174 2 78 58
V16450 354 354 47 173 175 57 82 58
V16451 355 356 47 174 176 58 - 0
V16452 357 361 48 175 177 2 78 59
V16453 362 363 48 176 178 59 - 0
V16454 364 368 48 177 179 2 78 60
V16455 369 369 49 178 180 28 78 60
V16466 407 408 52 179 181 21 79 56
V16467 409 413 53 180 182 2 79 56
V16469 419 420 53 181 183 21 83 56
V16470 421 425 54 182 184 2 84 61
V16471 426 426 54 183 185 57 85 61
V16472 427 428 54 184 186 21 79 56
V16473 429 433 55 185 187 2 86 62
V16474 434 435 55 186 188 21 79 56
V16475 436 440 55 187 189 2 87 63
V16587 620 624 82 188 190 60 88 64
V16590 631 635 83 189 191 2 77 65
V16592 641 645 83 190 192 2 89 65
V16593 646 650 83 191 193 2 90 65
V16594 651 655 84 192 194 2 91 65
V16809 1077 1077 146 193 195 29 92 66
V16810 1078 1078 147 194 196 29 93 67
V16811 1079 1080 147 195 197 42 94 68
V16812 1081 1081 147 196 198 61 94 68
V16813 1082 1082 148 197 199 29 92 66
V16814 1083 1084 148 198 200 42 95 69
V16815 1085 1085 149 199 201 62 95 69
V16816 1086 1086 149 200 202 29 96 70
V16817 1087 1087 150 201 203 29 97 71
V16818 1088 1089 150 202 204 42 98 72
V16819 1090 1090 150 203 205 63 98 72
V16820 1091 1091 151 204 206 29 96 70
V16821 1092 1093 151 205 207 42 99 73
V16822 1094 1094 152 206 208 64 99 73
V16970 1322 1322 203 207 209 29 100 74
V16971 1323 1324 204 208 210 42 101 75
V16972 1325 1325 204 209 211 65 102 75
V17128 1580 1580 255 210 212 29 103 76
V17129 1581 1581 255 211 213 29 104 77
V17130 1582 1583 255 212 214 42 105 78
V17131 1584 1584 256 213 215 66 105 78
V17132 1585 1585 256 214 216 29 103 76
V17133 1586 1587 257 215 217 42 106 79
V17134 1588 1588 257 216 218 67 106 79
V17135 1589 1589 258 217 219 29 107 80
V17136 1590 1590 258 218 220 29 108 81
V17137 1591 1592 259 219 221 42 109 82
V17138 1593 1593 259 220 222 68 109 82
V17139 1594 1594 260 221 223 29 107 80
V17140 1595 1596 260 222 224 42 110 83
V17141 1597 1597 261 223 225 69 110 83
V17289 1825 1825 314 224 226 29 111 84
V17290 1826 1827 314 225 227 42 112 85
V17291 1828 1828 314 226 228 70 112 85
V17338 1943 1945 332 227 229 71 113 86
V17339 1946 1946 332 228 230 72 - 0
V17340 1947 1952 332 229 231 73 114 87
V17341 1953 1953 332 230 232 74 115 88
V17342 1954 1954 333 231 233 72 - 0
V17343 1955 1961 333 232 234 75 116 89
V17344 1962 1963 333 233 235 76 117 90
"""),
    ),
    1990: Wave(
        wave=1990,
        setup='family/1990/FAM1990.sps',
        setup_sha256='8eb30ab1a766c3b60e0e84aab24f197992c2cd0947c33acfb6d34684fc28fe67',
        codebook='family/1990/FAM1990_codebook.pdf',
        codebook_sha256='4e6e0d3c22eedc50137b3d8a8b33e949064681b5bf42275d51da4b349734b32f',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            'SSI has separate adult annual amounts and month totals and an annual other-member total.',
        ),
        absent=(
            'head_ssi_receipt',
            'head_ssi_reported',
            'head_ssi_period',
            'head_ssi_recipient',
            'wife_ssi_receipt',
            'wife_ssi_reported',
            'wife_ssi_period',
            'wife_ssi_recipient',
            'ofum_ssi_receipt',
            'ofum_ssi_reported',
            'ofum_ssi_period',
            'ofum_ssi_months',
            'ofum_ssi_recipient',
        ),
        items=_fields(r"""
V17702 2 6 2 234 236 77 - 0
V17861 380 381 48 235 237 47 - 0
V17862 382 386 49 236 238 2 78 91
V17882 452 453 55 237 239 21 79 92
V17883 454 458 56 238 240 2 79 92
V18006 679 683 86 239 241 2 77 93
"""),
    ),
    1991: Wave(
        wave=1991,
        setup='family/1991/FAM1991.sps',
        setup_sha256='dec4e504682dc08014a82307e3dd78d2833cc0f16ae8a3eaee1693f2fdf11e32',
        codebook='family/1991/FAM1991_codebook.pdf',
        codebook_sha256='cb25d86256acb143cbc7b6f400702dc6a20787af9476dfbe9fc277ccecca424c',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            'SSI has separate adult annual amounts and month totals and an annual other-member total.',
        ),
        absent=(
            'head_ssi_receipt',
            'head_ssi_reported',
            'head_ssi_period',
            'head_ssi_recipient',
            'wife_ssi_receipt',
            'wife_ssi_reported',
            'wife_ssi_period',
            'wife_ssi_recipient',
            'ofum_ssi_receipt',
            'ofum_ssi_reported',
            'ofum_ssi_period',
            'ofum_ssi_months',
            'ofum_ssi_recipient',
        ),
        items=_fields(r"""
V19002 2 5 2 240 242 0 - 0
V19161 380 381 48 241 243 47 - 0
V19162 382 386 49 242 244 2 78 94
V19182 452 453 55 243 245 21 79 95
V19183 454 458 56 244 246 2 79 95
V19306 678 682 86 245 247 2 77 96
"""),
    ),
    1992: Wave(
        wave=1992,
        setup='family/1992/FAM1992.sps',
        setup_sha256='0c512da1ad8bc7ffb764b07376edf5200a5a166287ca4c4070a4b371010c9bb5',
        codebook='family/1992/FAM1992_codebook.pdf',
        codebook_sha256='249b4c1a9a333792df66511c4fc63ae2ac51a28bb764f38aff4bc04a6d389d52',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            'SSI has separate adult annual amounts and month totals and an annual other-member total.',
        ),
        absent=(
            'head_ssi_receipt',
            'head_ssi_reported',
            'head_ssi_period',
            'head_ssi_recipient',
            'wife_ssi_receipt',
            'wife_ssi_reported',
            'wife_ssi_period',
            'wife_ssi_recipient',
            'ofum_ssi_receipt',
            'ofum_ssi_reported',
            'ofum_ssi_period',
            'ofum_ssi_months',
            'ofum_ssi_recipient',
        ),
        items=_fields(r"""
V20302 2 5 2 246 248 0 - 0
V20461 381 382 48 247 249 47 - 0
V20462 383 387 49 248 250 2 78 97
V20482 453 454 55 249 251 21 79 98
V20483 455 459 56 250 252 2 79 98
V20606 685 689 86 251 253 2 77 99
"""),
    ),
    1993: Wave(
        wave=1993,
        setup='family/1993/FAM1993.sps',
        setup_sha256='acf13fda9d02d5a2cfdcf4a180a3bffbb4dcd2a64770b6312d0933cf7b111a08',
        codebook='family/1993/fam1993_codebook.pdf',
        codebook_sha256='a4659bad3b0d2a4ec0040f9ad63994060d1d98c5924327853dfc7899ac172411',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            'Keep generated annual SSI separate from each G report and its period. Receipt prompts appear in question text. Other members have a generated annual amount.',
        ),
        absent=(
            'head_ssi_receipt',
            'head_ssi_recipient',
            'wife_ssi_receipt',
            'wife_ssi_recipient',
            'ofum_ssi_receipt',
            'ofum_ssi_reported',
            'ofum_ssi_period',
            'ofum_ssi_months',
            'ofum_ssi_recipient',
        ),
        items=_fields(r"""
V21602 2 6 2 252 254 77 - 0
V21980 775 779 79 253 255 81 118 0
V21981 780 780 80 254 256 82 119 0
V21982 781 781 80 255 257 83 120 0
V21983 782 782 80 256 258 83 120 0
V21984 783 783 80 257 259 83 120 0
V21985 784 784 80 258 260 83 120 0
V21986 785 785 81 259 261 83 120 0
V21987 786 786 81 260 262 83 120 0
V21988 787 787 81 261 263 83 120 0
V21989 788 788 81 262 264 83 120 0
V21990 789 789 81 263 265 83 120 0
V21991 790 790 82 264 266 83 120 0
V21992 791 791 82 265 267 83 120 0
V21993 792 792 82 266 268 83 120 0
V21994 793 797 82 267 269 2 118 0
V21995 798 798 82 268 270 84 - 0
V22222 1137 1141 127 269 271 81 121 0
V22223 1142 1142 128 270 272 82 121 0
V22224 1143 1143 128 271 273 83 120 0
V22225 1144 1144 128 272 274 83 120 0
V22226 1145 1145 128 273 275 83 120 0
V22227 1146 1146 129 274 276 83 120 0
V22228 1147 1147 129 275 277 83 120 0
V22229 1148 1148 129 276 278 83 120 0
V22230 1149 1149 129 277 279 83 120 0
V22231 1150 1150 129 278 280 83 120 0
V22232 1151 1151 130 279 281 83 120 0
V22233 1152 1152 130 280 282 83 120 0
V22234 1153 1153 130 281 283 83 120 0
V22235 1154 1154 130 282 284 83 120 0
V22236 1155 1159 130 283 285 2 122 0
V22237 1160 1160 131 284 286 84 - 0
V22376 1390 1394 158 285 287 2 123 0
V22377 1395 1395 158 286 288 84 - 0
"""),
    ),
    1994: Wave(
        wave=1994,
        setup='family/1994/FAM1994ER.sps',
        setup_sha256='c5ae483c602e0cb1ce5cb280c4704d9ee49bd09ba5fd2ff1747c571abd693c43',
        codebook='family/1994/FAM1994ER_codebook_public.pdf',
        codebook_sha256='ecf8667f3b6d2a5ac7e312ecd9761a00ae7c1d2db6bee2f8af049e495ff1cf56',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            'Private annuity additions and pension or annuity cash-outs cover the period since January 1989. The couple replacement question includes Social Security.',
            'G40–42 distinguish retirement pay or pensions, annuities including IRAs and other retirement. G61 combines pensions and annuities. No separate wife rent field identified. G59 other assets might include or exclude rent. G31 and the generated Social Security field cover the family. ER4152 code 999999 means the source did not calculate the amount.',
            'The setup carries reported adult SSI and monthly indicators without generated annual amounts.',
        ),
        absent=(
            'family_rmd_identifier',
            'head_access_before_retirement',
            'head_second_balance',
            'head_previous_slot_type',
            'head_previous_slot_amount',
            'head_previous_slot_disposition',
            'head_iras',
            'head_royalties',
            'head_current_type',
            'head_current_amount',
            'head_vesting',
            'head_exit_access_amount',
            'head_employer_contributes',
            'head_expected_age',
            'head_expected_annual',
            'head_coverage',
            'head_tax_deferred',
            'head_employee_contributes',
            'head_ss',
            'head_retirement_pensions',
            'head_annuities',
            'wife_access_before_retirement',
            'wife_second_balance',
            'wife_previous_slot_type',
            'wife_previous_slot_amount',
            'wife_previous_slot_disposition',
            'wife_iras',
            'wife_royalties',
            'wife_current_type',
            'wife_current_amount',
            'wife_vesting',
            'wife_exit_access_amount',
            'wife_employer_contributes',
            'wife_expected_age',
            'wife_expected_annual',
            'wife_coverage',
            'wife_tax_deferred',
            'wife_employee_contributes',
            'wife_ss',
            'wife_retirement_pensions',
            'wife_annuities',
            'family_ira_addition',
            'family_ira_cashout',
            'family_pension_cashout',
            'family_annuity_cashout',
            'wife_rent_reported',
            'wife_retirement_pensions_reported',
            'wife_annuities_reported',
            'head_iras_reported',
            'ofum_ss',
            'ofum_asset',
            'head_ssi',
            'head_ssi_recipient',
            'wife_ssi',
            'wife_ssi_recipient',
            'ofum_ssi',
            'ofum_ssi_receipt',
            'ofum_ssi_reported',
            'ofum_ssi_period',
            'ofum_ssi_months',
            'ofum_ssi_recipient',
        ),
        items=_fields(r"""
ER2002 2 6 2 287 289 77 - 0
ER3202 2431 2431 365 288 290 86 - 0
ER3203 2432 2440 365 289 291 87 124 0
ER3204 2441 2441 365 290 292 88 125 0
ER3217 2454 2454 368 291 293 89 - 0
ER3218 2455 2463 368 292 294 90 126 0
ER3219 2464 2464 369 293 295 88 127 0
ER3232 2477 2477 371 294 296 89 - 0
ER3233 2478 2486 372 295 297 90 128 0
ER3234 2487 2487 372 296 298 88 129 0
ER3247 2500 2500 375 297 299 89 - 0
ER3248 2501 2509 375 298 300 91 130 0
ER3249 2510 2510 375 299 301 88 131 0
ER3277 2546 2546 382 300 302 89 - 0
ER3278 2547 2555 382 301 303 90 132 0
ER3279 2556 2556 382 302 304 88 133 0
ER3280 2557 2557 383 303 305 92 134 0
ER3281 2558 2558 383 304 306 92 134 0
ER3282 2559 2559 383 305 307 92 134 0
ER3283 2560 2560 383 306 308 92 134 0
ER3284 2561 2561 384 307 309 92 134 0
ER3285 2562 2562 384 308 310 92 134 0
ER3286 2563 2563 384 309 311 92 134 0
ER3287 2564 2564 384 310 312 92 134 0
ER3288 2565 2565 384 311 313 92 134 0
ER3289 2566 2566 385 312 314 92 134 0
ER3290 2567 2567 385 313 315 92 134 0
ER3291 2568 2568 385 314 316 92 134 0
ER3307 2592 2592 389 315 317 86 - 0
ER3308 2593 2593 389 316 318 93 - 0
ER3309 2594 2594 389 317 319 94 135 0
ER3310 2595 2602 389 318 320 95 136 0
ER3311 2603 2603 390 319 321 96 137 0
ER3324 2616 2616 393 320 322 86 - 0
ER3325 2617 2625 393 321 323 90 138 0
ER3326 2626 2626 393 322 324 96 139 0
ER3327 2627 2627 393 323 325 92 140 0
ER3328 2628 2628 394 324 326 92 140 0
ER3329 2629 2629 394 325 327 92 140 0
ER3330 2630 2630 394 326 328 92 140 0
ER3331 2631 2631 394 327 329 92 140 0
ER3332 2632 2632 395 328 330 92 140 0
ER3333 2633 2633 395 329 331 92 140 0
ER3334 2634 2634 395 330 332 92 140 0
ER3335 2635 2635 395 331 333 92 140 0
ER3336 2636 2636 396 332 334 92 140 0
ER3337 2637 2637 396 333 335 92 140 0
ER3338 2638 2638 396 334 336 92 140 0
ER3339 2639 2639 396 335 337 97 - 0
ER3340 2640 2648 396 336 338 90 141 0
ER3341 2649 2649 397 337 339 96 142 0
ER3342 2650 2650 397 338 340 92 143 0
ER3343 2651 2651 397 339 341 92 143 0
ER3344 2652 2652 397 340 342 92 143 0
ER3345 2653 2653 398 341 343 92 143 0
ER3346 2654 2654 398 342 344 92 143 0
ER3347 2655 2655 398 343 345 92 143 0
ER3348 2656 2656 398 344 346 92 143 0
ER3349 2657 2657 399 345 347 92 143 0
ER3350 2658 2658 399 346 348 92 143 0
ER3351 2659 2659 399 347 349 92 143 0
ER3352 2660 2660 399 348 350 92 143 0
ER3353 2661 2661 400 349 351 92 143 0
ER3354 2662 2662 400 350 352 97 - 0
ER3355 2663 2671 400 351 353 90 144 0
ER3356 2672 2672 400 352 354 96 145 0
ER3357 2673 2673 401 353 355 92 146 0
ER3358 2674 2674 401 354 356 92 146 0
ER3359 2675 2675 401 355 357 92 146 0
ER3360 2676 2676 401 356 358 92 146 0
ER3361 2677 2677 402 357 359 92 146 0
ER3362 2678 2678 402 358 360 92 146 0
ER3363 2679 2679 402 359 361 92 146 0
ER3364 2680 2680 402 360 362 92 146 0
ER3365 2681 2681 403 361 363 92 146 0
ER3366 2682 2682 403 362 364 92 146 0
ER3367 2683 2683 403 363 365 92 146 0
ER3368 2684 2684 403 364 366 92 146 0
ER3369 2685 2685 404 365 367 98 147 0
ER3523 2896 2896 440 366 368 99 148 0
ER3524 2897 2905 440 367 369 90 149 0
ER3525 2906 2906 440 368 370 100 150 0
ER3538 2919 2919 444 369 371 99 148 0
ER3539 2920 2928 444 370 372 90 151 0
ER3540 2929 2929 444 371 373 100 152 0
ER3553 2942 2942 447 372 374 99 148 0
ER3554 2943 2948 448 373 375 101 153 0
ER3555 2949 2949 448 374 376 88 153 0
ER3568 2962 2962 451 375 377 99 148 0
ER3569 2963 2968 451 376 378 101 154 0
ER3570 2969 2969 452 377 379 100 154 0
ER3583 2982 2982 455 378 380 99 148 0
ER3584 2983 2987 455 379 381 102 155 0
ER3585 2988 2988 455 380 382 103 155 0
ER3586 2989 2989 456 381 383 92 156 0
ER3587 2990 2990 456 382 384 92 156 0
ER3588 2991 2991 456 383 385 92 156 0
ER3589 2992 2992 456 384 386 92 156 0
ER3590 2993 2993 456 385 387 92 156 0
ER3591 2994 2994 457 386 388 92 156 0
ER3592 2995 2995 457 387 389 92 156 0
ER3593 2996 2996 457 388 390 92 156 0
ER3594 2997 2997 457 389 391 92 156 0
ER3595 2998 2998 458 390 392 92 156 0
ER3596 2999 2999 458 391 393 92 156 0
ER3597 3000 3000 458 392 394 92 156 0
ER3643 3064 3064 470 393 395 99 148 0
ER3644 3065 3072 470 394 396 95 157 0
ER3645 3073 3073 470 395 397 103 158 0
ER3646 3074 3074 470 396 398 92 159 0
ER3647 3075 3075 471 397 399 92 159 0
ER3648 3076 3076 471 398 400 92 159 0
ER3649 3077 3077 471 399 401 92 159 0
ER3650 3078 3078 471 400 402 92 159 0
ER3651 3079 3079 472 401 403 92 159 0
ER3652 3080 3080 472 402 404 92 159 0
ER3653 3081 3081 472 403 405 92 159 0
ER3654 3082 3082 472 404 406 92 159 0
ER3655 3083 3083 473 405 407 92 159 0
ER3656 3084 3084 473 406 408 92 159 0
ER3657 3085 3085 473 407 409 92 159 0
ER3757 3284 3284 510 228 410 99 160 0
ER3758 3285 3291 510 408 411 104 161 0
ER3759 3292 3292 511 409 412 99 162 0
ER3760 3293 3293 511 410 413 99 163 0
ER3761 3294 3294 511 411 414 99 164 0
ER3762 3295 3295 511 231 415 99 160 0
ER3763 3296 3302 512 412 416 104 165 0
ER3764 3303 3303 512 413 417 99 166 0
ER3765 3304 3304 512 414 418 99 167 0
ER3766 3305 3305 513 415 419 99 168 0
ER3767 3306 3306 513 416 420 99 167 0
ER3852 3493 3498 536 417 421 105 169 0
ER4120 4126 4132 653 418 422 106 170 0
ER4142 4213 4219 660 419 423 107 171 0
ER4152 4270 4275 663 420 424 108 172 0
"""),
    ),
    1995: Wave(
        wave=1995,
        setup='family/1995/FAM1995ER.sps',
        setup_sha256='5487bb3e0f782124d0b872ab43d09ee424c15b801868605121e3719483dce3a1',
        codebook='family/1995/FAM1995ER_codebook_public.pdf',
        codebook_sha256='c4a161e935244487d26d7a581ff68b1c7f844c8032fe756eda82c035f51cb985',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            'The setup carries reported adult SSI and monthly indicators without generated annual amounts. The recipient item distinguishes self, others and both.',
        ),
        absent=(
            'head_ssi',
            'wife_ssi',
            'ofum_ssi',
            'ofum_ssi_receipt',
            'ofum_ssi_reported',
            'ofum_ssi_period',
            'ofum_ssi_months',
            'ofum_ssi_recipient',
        ),
        items=_fields(r"""
ER5002 2 6 2 421 425 77 - 0
ER6277 2679 2679 376 300 426 86 - 0
ER6278 2680 2680 376 422 427 110 173 0
ER6279 2681 2689 376 301 303 90 174 0
ER6280 2690 2690 376 302 304 88 175 0
ER6281 2691 2691 377 303 428 92 176 0
ER6282 2692 2692 377 304 429 92 176 0
ER6283 2693 2693 377 305 430 92 176 0
ER6284 2694 2694 377 306 431 92 176 0
ER6285 2695 2695 378 307 432 92 176 0
ER6286 2696 2696 378 308 433 92 176 0
ER6287 2697 2697 378 309 434 92 176 0
ER6288 2698 2698 378 310 435 92 176 0
ER6289 2699 2699 378 311 436 92 176 0
ER6290 2700 2700 379 312 437 92 176 0
ER6291 2701 2701 379 313 438 92 176 0
ER6292 2702 2702 379 314 439 92 176 0
ER6584 3116 3116 449 378 440 99 177 0
ER6585 3117 3117 450 423 441 110 178 0
ER6586 3118 3122 450 379 442 102 179 0
ER6587 3123 3123 450 380 443 103 179 0
ER6588 3124 3124 450 381 444 92 180 0
ER6589 3125 3125 451 382 445 92 180 0
ER6590 3126 3126 451 383 446 92 180 0
ER6591 3127 3127 451 384 447 92 180 0
ER6592 3128 3128 451 385 448 92 180 0
ER6593 3129 3129 451 386 449 92 180 0
ER6594 3130 3130 452 387 450 92 180 0
ER6595 3131 3131 452 388 451 92 180 0
ER6596 3132 3132 452 389 452 92 180 0
ER6597 3133 3133 452 390 453 92 180 0
ER6598 3134 3134 453 391 454 92 180 0
ER6599 3135 3135 453 392 455 92 180 0
"""),
    ),
    1996: Wave(
        wave=1996,
        setup='family/1996/FAM1996ER.sps',
        setup_sha256='9aa5ad480b2f80b300af58d457c15e5f8c2c027dcb1a78ed1aecc9821c665067',
        codebook='family/1996/FAM1996ER_codebook_public.pdf',
        codebook_sha256='aa52222228e4ecc3d7309c39c61929a7603951615c6a80b3ba3423e7f3ba8300',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            'The setup carries reported adult SSI and monthly indicators without generated annual amounts. The recipient item distinguishes self, others and both.',
        ),
        absent=(
            'head_ssi',
            'wife_ssi',
            'ofum_ssi',
            'ofum_ssi_receipt',
            'ofum_ssi_reported',
            'ofum_ssi_period',
            'ofum_ssi_months',
            'ofum_ssi_recipient',
        ),
        items=_fields(r"""
ER7002 2 5 2 424 456 0 - 0
ER8394 2968 2968 443 300 457 86 - 0
ER8395 2969 2969 443 422 427 110 181 0
ER8396 2970 2978 444 301 303 90 182 0
ER8397 2979 2979 444 302 304 112 183 0
ER8398 2980 2980 444 303 458 92 184 0
ER8399 2981 2981 444 304 459 92 184 0
ER8400 2982 2982 445 305 460 92 184 0
ER8401 2983 2983 445 306 461 92 184 0
ER8402 2984 2984 445 307 462 92 184 0
ER8403 2985 2985 445 308 463 92 184 0
ER8404 2986 2986 445 309 464 92 184 0
ER8405 2987 2987 446 310 465 92 184 0
ER8406 2988 2988 446 311 466 92 184 0
ER8407 2989 2989 446 312 467 92 184 0
ER8408 2990 2990 446 313 468 92 184 0
ER8409 2991 2991 446 314 469 92 184 0
ER8701 3405 3405 517 378 470 99 185 0
ER8702 3406 3406 517 423 441 110 186 0
ER8703 3407 3411 517 379 471 102 187 0
ER8704 3412 3412 517 380 472 112 187 0
ER8705 3413 3413 518 381 473 92 188 0
ER8706 3414 3414 518 382 474 92 188 0
ER8707 3415 3415 518 383 475 92 188 0
ER8708 3416 3416 518 384 476 92 188 0
ER8709 3417 3417 519 385 477 92 188 0
ER8710 3418 3418 519 386 478 92 188 0
ER8711 3419 3419 519 387 479 92 188 0
ER8712 3420 3420 519 388 480 92 188 0
ER8713 3421 3421 519 389 481 92 188 0
ER8714 3422 3422 520 390 482 92 188 0
ER8715 3423 3423 520 391 483 92 188 0
ER8716 3424 3424 520 392 484 92 188 0
"""),
    ),
    1997: Wave(
        wave=1997,
        setup='family/1997/FAM1997ER.sps',
        setup_sha256='a40333ad1795c7f19d194797137e340732b093d4a4c0108589dd1512b66f4b99',
        codebook='family/1997/FAM1997ER_codebook_public.pdf',
        codebook_sha256='9716779d9b1102fb5be611e620525759a6cb8676714ba9722a34da8c7287bb3d',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            'The setup carries reported adult SSI and monthly indicators without generated annual amounts. The recipient item distinguishes self, others and both.',
        ),
        absent=(
            'head_ssi',
            'wife_ssi',
            'ofum_ssi',
            'ofum_ssi_receipt',
            'ofum_ssi_reported',
            'ofum_ssi_period',
            'ofum_ssi_months',
            'ofum_ssi_recipient',
        ),
        items=_fields(r"""
ER10002 2 6 2 425 485 77 - 0
ER11287 2620 2620 359 300 486 89 - 0
ER11288 2621 2621 359 422 427 110 189 0
ER11289 2622 2630 359 301 303 90 190 0
ER11290 2631 2631 359 302 304 112 191 0
ER11291 2632 2632 360 303 487 114 192 0
ER11292 2633 2633 360 304 488 114 192 0
ER11293 2634 2634 360 305 489 114 192 0
ER11294 2635 2635 360 306 490 114 192 0
ER11295 2636 2636 360 307 491 114 192 0
ER11296 2637 2637 361 308 492 114 192 0
ER11297 2638 2638 361 309 493 114 192 0
ER11298 2639 2639 361 310 494 114 192 0
ER11299 2640 2640 361 311 495 114 192 0
ER11300 2641 2641 361 312 496 114 192 0
ER11301 2642 2642 362 313 497 114 192 0
ER11302 2643 2643 362 314 498 114 192 0
ER11583 3043 3043 423 378 499 99 193 0
ER11584 3044 3044 424 423 441 110 194 0
ER11585 3045 3049 424 379 500 102 195 0
ER11586 3050 3050 424 380 501 112 195 0
ER11587 3051 3051 424 381 502 114 196 0
ER11588 3052 3052 425 382 503 114 196 0
ER11589 3053 3053 425 383 504 114 196 0
ER11590 3054 3054 425 384 505 114 196 0
ER11591 3055 3055 425 385 506 114 196 0
ER11592 3056 3056 425 386 507 114 196 0
ER11593 3057 3057 426 387 508 114 196 0
ER11594 3058 3058 426 388 509 114 196 0
ER11595 3059 3059 426 389 510 114 196 0
ER11596 3060 3060 426 390 511 114 196 0
ER11597 3061 3061 426 391 512 114 196 0
ER11598 3062 3062 427 392 513 114 196 0
"""),
    ),
    1999: Wave(
        wave=1999,
        setup='family/1999/FAM1999ER.sps',
        setup_sha256='7afad10e0da6969cd434a588f7d336923451d7a2fa8a71959c6edf376b023a9b',
        codebook='family/1999/FAM1999ER_codebook.pdf',
        codebook_sha256='5accefc4c1b50b3447b1a674ac2750de94568c538873f9bab34c2049c80c6107',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            'G reports for 1998 retain their source periods. The business asset components are generated annual amounts.',
            'Head annuities include IRAs. Wife pensions and annuities share one amount. Head VA receipt can include disability or GI Bill payments.',
            'G37 records up to three mentions, not separate amounts.',
            "Whether wife's other assets include rent remains open. Keep other asset income distinct from rent.",
            'W48 and W49 combine pension, annuity and IRA cash-outs since January 1994.',
            'W43 and W44 combine annuity and IRA additions since January 1994.',
            'P52 records multiple status mentions. Receiving now is one of its answers. Keep P47–49 and P63–65 separate even if a person answers both. Do not infer access or vesting from an eligibility age.',
            'P45 covers earlier inclusion in a former employer plan. Current plan types use 1 formula, 3 both and 5 account. Previous plan types use 1 A (formula), 2 B (account) and 3 both.',
            'The exit amount asks what one could take on leaving this employer. It does not establish in-service withdrawal rights.',
            'W threshold answers refer to the associated flow interval. Keep them separate from amounts. P48 code 1 means withdrawal. P64 code 1 means transfer to a new employer.',
        ),
        absent=(
            'head_rent',
            'head_dividends',
            'head_interest',
            'head_trusts',
            'head_va_pension',
            'head_retirement_pensions',
            'head_annuities',
            'head_iras',
            'head_other_retirement',
            'head_retirement_annuities',
            'wife_rent',
            'wife_dividends',
            'wife_interest',
            'wife_trusts',
            'wife_va_pension',
            'wife_retirement_pensions',
            'wife_annuities',
            'wife_iras',
            'wife_other_retirement',
            'wife_retirement_annuities',
            'head_iras_reported',
            'wife_iras_reported',
            'wife_retirement_pensions_reported',
            'wife_annuities_reported',
            'wife_other_retirement_reported',
            'wife_va_pension_reported',
            'ofum_retirement_annuities',
            'ofum_va_pension',
            'ofum_asset',
            'wife_rent_reported',
            'wife_rent_receipt',
            'wife_rent_period',
            'family_revised_interest_reported',
            'family_revised_dividends_reported',
            'family_ira_addition',
            'family_annuity_addition',
            'family_pension_cashout',
            'family_annuity_cashout',
            'family_ira_cashout',
            'head_royalties',
            'wife_royalties',
            'ofum_retirement_pensions',
            'ofum_annuities',
            'ofum_iras',
            'head_access_before_retirement',
            'head_second_balance',
            'wife_access_before_retirement',
            'wife_second_balance',
            'family_rmd_identifier',
        ),
        items=_fields(r"""
ER13002 2 6 3 426 514 77 - 0
ER14478 3005 3005 460 288 515 89 - 0
ER14479 3006 3011 460 289 291 116 197 0
ER14480 3012 3012 460 290 292 112 198 0
ER14493 3025 3025 463 291 516 89 - 0
ER14494 3026 3034 463 292 294 90 199 0
ER14495 3035 3035 463 293 295 112 200 0
ER14508 3048 3048 466 294 517 89 - 0
ER14509 3049 3057 466 295 297 90 201 0
ER14510 3058 3058 467 296 298 112 202 0
ER14523 3071 3071 469 297 518 89 - 0
ER14524 3072 3080 470 298 300 90 203 0
ER14525 3081 3081 470 299 301 112 204 0
ER14585 3165 3165 483 316 519 117 - 0
ER14586 3166 3166 483 317 520 118 205 0
ER14587 3167 3167 484 427 521 118 205 0
ER14588 3168 3175 484 318 320 95 206 0
ER14589 3176 3176 484 319 321 119 207 0
ER14602 3189 3189 487 428 522 89 - 0
ER14603 3190 3198 487 429 323 90 208 0
ER14604 3199 3199 488 430 324 119 209 0
ER14617 3212 3212 491 335 523 97 - 0
ER14618 3213 3221 491 336 338 90 210 0
ER14619 3222 3222 491 337 339 120 211 0
ER14632 3235 3235 494 350 524 97 - 0
ER14633 3236 3241 494 351 353 101 212 0
ER14634 3242 3242 495 352 354 119 212 0
ER14789 3454 3454 530 366 525 99 213 0
ER14790 3455 3463 530 367 369 90 214 0
ER14791 3464 3464 531 368 370 119 215 0
ER14804 3477 3477 533 369 526 99 213 0
ER14805 3478 3486 534 370 372 90 216 0
ER14806 3487 3487 534 371 373 119 217 0
ER14819 3500 3500 537 431 527 99 213 0
ER14820 3501 3506 537 373 375 101 218 0
ER14821 3507 3507 537 374 376 119 218 0
ER14834 3520 3520 541 375 528 99 213 0
ER14835 3521 3526 541 376 378 101 219 0
ER14836 3527 3527 541 377 379 119 219 0
ER14910 3623 3623 558 432 529 99 213 0
ER14911 3624 3631 558 433 530 95 220 0
ER14912 3632 3632 559 434 531 119 221 0
ER15035 3884 3884 594 435 532 86 - 0
ER15036 3885 3893 594 436 533 121 222 0
ER15037 3894 3894 595 437 534 99 223 0
ER15038 3895 3895 595 438 535 99 224 0
ER15039 3896 3896 595 439 536 99 225 0
ER15040 3897 3897 596 440 537 86 - 0
ER15041 3898 3906 596 441 538 121 226 0
ER15042 3907 3907 596 442 539 99 227 0
ER15043 3908 3908 596 443 540 99 228 0
ER15044 3909 3909 597 444 541 99 229 0
ER15045 3910 3910 597 445 542 99 228 0
ER15156 4167 4167 628 446 543 99 230 0
ER15162 4185 4185 630 447 544 99 231 0
ER15163 4186 4188 630 448 545 122 232 0
ER15164 4189 4189 630 449 546 99 233 0
ER15165 4190 4192 631 450 547 123 234 0
ER15166 4193 4193 631 451 548 99 233 0
ER15167 4194 4194 631 452 549 99 235 0
ER15168 4195 4201 631 453 550 124 236 0
ER15169 4202 4202 632 454 551 112 236 0
ER15170 4203 4205 632 455 552 125 237 0
ER15171 4206 4206 632 456 553 99 237 0
ER15172 4207 4213 633 457 554 124 238 0
ER15173 4214 4214 633 458 555 112 238 0
ER15174 4215 4217 633 459 556 125 239 0
ER15175 4218 4218 634 460 557 126 233 0
ER15176 4219 4219 634 461 558 99 240 0
ER15177 4220 4226 634 462 559 104 241 0
ER15178 4227 4227 635 463 560 112 241 0
ER15179 4228 4230 635 464 561 125 242 0
ER15180 4231 4233 635 465 562 127 242 0
ER15181 4234 4242 636 466 563 121 240 0
ER15183 4244 4252 636 467 564 121 243 0
ER15184 4253 4253 637 468 565 112 243 0
ER15185 4254 4256 637 469 566 125 244 0
ER15187 4258 4258 637 470 567 128 245 0
ER15188 4259 4261 638 471 568 129 246 0
ER15189 4262 4264 638 472 569 130 247 0
ER15190 4265 4267 638 473 570 131 248 0
ER15191 4268 4270 639 474 571 130 249 0
ER15192 4271 4271 639 475 572 99 250 0
ER15193 4272 4272 639 476 573 128 251 0
ER15194 4273 4274 640 477 574 132 252 0
ER15195 4275 4277 640 478 575 133 253 0
ER15196 4278 4280 640 479 576 134 254 0
ER15197 4281 4283 640 480 577 135 255 0
ER15198 4284 4286 641 481 578 136 233 0
ER15199 4287 4287 641 482 579 99 233 0
ER15200 4288 4294 641 483 580 104 256 0
ER15201 4295 4295 642 484 581 112 256 0
ER15202 4296 4298 642 485 582 125 257 0
ER15203 4299 4307 642 486 583 121 258 0
ER15214 4330 4330 645 487 584 99 230 0
ER15215 4331 4331 646 488 585 99 259 0
ER15216 4332 4338 646 489 586 104 260 0
ER15217 4339 4339 646 490 587 112 260 0
ER15218 4340 4342 646 491 588 125 261 0
ER15219 4343 4343 647 492 589 99 262 0
ER15220 4344 4344 647 493 590 137 263 0
ER15221 4345 4352 647 494 591 138 264 0
ER15222 4353 4353 648 495 592 139 265 0
ER15223 4354 4361 648 496 593 138 266 0
ER15224 4362 4363 648 497 594 140 267 0
ER15225 4364 4370 649 498 595 104 267 0
ER15226 4371 4371 649 499 596 119 267 0
ER15227 4372 4372 649 500 597 141 268 0
ER15228 4373 4373 650 501 598 142 269 0
ER15229 4374 4374 650 502 599 142 270 0
ER15230 4375 4375 650 503 600 142 271 0
ER15231 4376 4376 651 504 601 142 272 0
ER15232 4377 4377 651 505 602 142 273 0
ER15233 4378 4379 652 506 603 143 274 0
ER15234 4380 4383 652 507 604 144 274 0
ER15235 4384 4390 652 508 605 104 274 0
ER15236 4391 4391 653 509 606 119 274 0
ER15239 4394 4400 654 510 607 104 275 0
ER15240 4401 4401 654 511 608 145 275 0
ER15241 4402 4402 654 512 609 146 276 0
ER15242 4403 4403 655 513 610 146 277 0
ER15243 4404 4404 655 514 611 146 278 0
ER15244 4405 4405 655 515 612 146 279 0
ER15245 4406 4406 656 516 613 146 280 0
ER15246 4407 4413 656 517 614 104 281 0
ER15248 4416 4417 657 518 615 147 282 0
ER15249 4418 4423 657 519 616 101 283 0
ER15250 4424 4424 657 520 617 119 283 0
ER15251 4425 4427 658 521 618 125 284 0
ER15252 4428 4435 658 522 619 138 285 0
ER15253 4436 4442 658 523 620 104 286 0
ER15254 4443 4443 658 524 621 148 286 0
ER15255 4444 4451 659 525 622 138 287 0
ER15256 4452 4453 659 526 623 140 287 0
ER15257 4454 4460 659 527 624 104 287 0
ER15258 4461 4461 660 528 625 119 287 0
ER15259 4462 4463 660 529 626 149 286 0
ER15260 4464 4464 660 530 627 99 263 0
ER15261 4465 4465 660 531 628 137 288 0
ER15262 4466 4473 661 532 629 138 289 0
ER15263 4474 4474 661 533 630 139 290 0
ER15264 4475 4482 661 534 631 138 291 0
ER15265 4483 4484 662 535 632 140 292 0
ER15266 4485 4491 662 536 633 104 292 0
ER15267 4492 4492 662 537 634 119 292 0
ER15268 4493 4493 663 538 635 141 293 0
ER15269 4494 4494 663 539 636 142 294 0
ER15270 4495 4495 663 540 637 142 295 0
ER15271 4496 4496 664 541 638 142 296 0
ER15272 4497 4497 664 542 639 142 297 0
ER15273 4498 4498 665 543 640 142 298 0
ER15274 4499 4500 665 544 641 150 299 0
ER15275 4501 4504 666 545 642 144 299 0
ER15276 4505 4511 666 546 643 104 299 0
ER15277 4512 4512 666 547 644 119 299 0
ER15280 4515 4521 667 548 645 104 300 0
ER15281 4522 4522 667 549 646 145 300 0
ER15282 4523 4523 668 550 647 146 301 0
ER15283 4524 4524 668 551 648 146 302 0
ER15284 4525 4525 669 552 649 146 303 0
ER15285 4526 4526 669 553 650 146 304 0
ER15286 4527 4527 669 554 651 146 305 0
ER15287 4528 4534 670 555 652 104 306 0
ER15289 4537 4538 670 556 653 147 307 0
ER15290 4539 4544 671 557 654 101 308 0
ER15291 4545 4545 671 558 655 119 308 0
ER15292 4546 4548 671 559 656 125 309 0
ER15293 4549 4556 672 560 657 138 310 0
ER15294 4557 4563 672 561 658 104 311 0
ER15295 4564 4564 672 562 659 148 311 0
ER15296 4565 4572 673 563 660 138 312 0
ER15297 4573 4574 673 564 661 140 312 0
ER15298 4575 4581 673 565 662 104 312 0
ER15299 4582 4582 673 566 663 119 312 0
ER15300 4583 4584 674 567 664 149 311 0
ER15302 4586 4586 674 568 665 99 313 0
ER15308 4604 4604 676 569 666 99 314 0
ER15309 4605 4607 676 570 667 122 315 0
ER15310 4608 4608 677 571 668 99 316 0
ER15311 4609 4611 677 572 669 151 317 0
ER15312 4612 4612 677 573 670 99 316 0
ER15313 4613 4613 677 574 671 99 318 0
ER15314 4614 4620 678 575 672 124 319 0
ER15315 4621 4621 678 576 673 112 319 0
ER15316 4622 4624 678 577 674 125 320 0
ER15317 4625 4625 679 578 675 99 320 0
ER15318 4626 4632 679 579 676 124 321 0
ER15319 4633 4633 679 580 677 112 321 0
ER15320 4634 4636 680 581 678 125 322 0
ER15321 4637 4637 680 582 679 126 316 0
ER15322 4638 4638 680 583 680 99 323 0
ER15323 4639 4645 681 584 681 104 324 0
ER15324 4646 4646 681 585 682 112 324 0
ER15325 4647 4649 681 586 683 125 325 0
ER15326 4650 4652 682 587 684 127 325 0
ER15327 4653 4661 682 588 685 121 323 0
ER15329 4663 4671 683 589 686 121 326 0
ER15330 4672 4672 683 590 687 112 326 0
ER15331 4673 4675 683 591 688 125 327 0
ER15333 4677 4677 684 592 689 128 328 0
ER15334 4678 4680 684 593 690 129 329 0
ER15335 4681 4683 684 594 691 130 330 0
ER15336 4684 4686 685 595 692 152 331 0
ER15337 4687 4689 685 596 693 130 332 0
ER15338 4690 4690 685 597 694 99 333 0
ER15339 4691 4691 686 598 695 128 334 0
ER15340 4692 4693 686 599 696 132 335 0
ER15341 4694 4696 686 600 697 153 336 0
ER15342 4697 4699 687 601 698 154 337 0
ER15343 4700 4702 687 602 699 155 338 0
ER15344 4703 4705 687 603 700 156 316 0
ER15345 4706 4706 687 604 701 99 316 0
ER15346 4707 4713 688 605 702 104 339 0
ER15347 4714 4714 688 606 703 112 339 0
ER15348 4715 4717 688 607 704 125 340 0
ER15349 4718 4726 689 608 705 121 341 0
ER15360 4749 4749 692 609 706 99 313 0
ER15361 4750 4750 692 610 707 99 342 0
ER15362 4751 4757 692 611 708 104 343 0
ER15363 4758 4758 693 612 709 112 343 0
ER15364 4759 4761 693 613 710 125 344 0
ER15365 4762 4762 693 614 711 99 345 0
ER15366 4763 4763 694 615 712 137 346 0
ER15367 4764 4771 694 616 713 138 347 0
ER15368 4772 4772 694 617 714 139 348 0
ER15369 4773 4780 695 618 715 138 349 0
ER15370 4781 4782 695 619 716 140 350 0
ER15371 4783 4789 695 620 717 104 350 0
ER15372 4790 4790 695 621 718 119 350 0
ER15373 4791 4791 696 622 719 141 351 0
ER15374 4792 4792 696 623 720 142 352 0
ER15375 4793 4793 697 624 721 142 353 0
ER15376 4794 4794 697 625 722 142 354 0
ER15377 4795 4795 697 626 723 142 355 0
ER15378 4796 4796 698 627 724 142 356 0
ER15379 4797 4798 698 628 725 150 357 0
ER15380 4799 4802 699 629 726 144 357 0
ER15381 4803 4809 699 630 727 104 357 0
ER15382 4810 4810 699 631 728 119 357 0
ER15385 4813 4819 700 632 729 104 358 0
ER15386 4820 4820 700 633 730 145 358 0
ER15387 4821 4821 701 634 731 146 359 0
ER15388 4822 4822 701 635 732 146 360 0
ER15389 4823 4823 702 636 733 146 361 0
ER15390 4824 4824 702 637 734 146 362 0
ER15391 4825 4825 702 638 735 146 363 0
ER15392 4826 4832 703 639 736 104 364 0
ER15394 4835 4836 703 640 737 147 365 0
ER15395 4837 4842 703 641 738 101 366 0
ER15396 4843 4843 704 642 739 119 366 0
ER15397 4844 4846 704 643 740 125 367 0
ER15398 4847 4854 704 644 741 138 368 0
ER15399 4855 4861 705 645 742 104 369 0
ER15400 4862 4862 705 646 743 148 369 0
ER15401 4863 4870 705 647 744 138 370 0
ER15402 4871 4872 706 648 745 140 370 0
ER15403 4873 4879 706 649 746 104 370 0
ER15404 4880 4880 706 650 747 119 370 0
ER15405 4881 4882 706 651 748 149 369 0
ER15406 4883 4883 707 652 749 99 346 0
ER15407 4884 4884 707 653 750 137 371 0
ER15408 4885 4892 707 654 751 138 372 0
ER15409 4893 4893 708 655 752 139 373 0
ER15410 4894 4901 708 656 753 138 374 0
ER15411 4902 4903 708 657 754 140 375 0
ER15412 4904 4910 709 658 717 104 375 0
ER15413 4911 4911 709 659 718 119 375 0
ER15414 4912 4912 709 660 755 141 376 0
ER15415 4913 4913 710 661 756 142 377 0
ER15416 4914 4914 710 662 757 142 378 0
ER15417 4915 4915 711 663 758 142 379 0
ER15418 4916 4916 711 664 759 142 380 0
ER15419 4917 4917 711 665 760 142 381 0
ER15420 4918 4919 712 666 761 150 382 0
ER15421 4920 4923 713 667 762 144 382 0
ER15422 4924 4930 713 668 763 104 382 0
ER15423 4931 4931 713 669 764 119 382 0
ER15426 4934 4940 714 670 765 104 383 0
ER15427 4941 4941 714 671 766 145 383 0
ER15428 4942 4942 715 672 767 146 384 0
ER15429 4943 4943 715 673 768 146 385 0
ER15430 4944 4944 715 674 769 146 386 0
ER15431 4945 4945 716 675 770 146 387 0
ER15432 4946 4946 716 676 771 146 388 0
ER15433 4947 4953 717 677 772 104 389 0
ER15435 4956 4957 717 678 773 147 390 0
ER15436 4958 4963 717 679 774 101 391 0
ER15437 4964 4964 718 680 775 119 391 0
ER15438 4965 4967 718 681 776 125 392 0
ER15439 4968 4975 718 682 777 138 393 0
ER15440 4976 4982 719 683 778 104 394 0
ER15441 4983 4983 719 684 779 148 394 0
ER15442 4984 4991 719 685 780 138 395 0
ER15443 4992 4993 720 686 781 140 395 0
ER15444 4994 5000 720 687 782 104 395 0
ER15445 5001 5001 720 688 783 119 395 0
ER15446 5002 5003 721 689 784 149 394 0
ER16491 6845 6851 1058 690 785 157 170 0
ER16512 6925 6931 1063 691 786 157 396 0
"""),
    ),
    2001: Wave(
        wave=2001,
        setup='family/2001/FAM2001ER.sps',
        setup_sha256='c6dc0e81131ece42ebeb70a67ee58082b939049815bd359724e745780d0afc12',
        codebook='family/2001/FAM2001ER_codebook.pdf',
        codebook_sha256='13ae45ce24125c2ac30c15e62f1efeddc7842dc924b3415fe5aaa058666029a0',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            'G reports for 2000 retain their source periods. The business asset components are generated annual amounts.',
            'Head annuities include IRAs. Wife pensions and annuities share one amount. Head VA receipt can include disability or GI Bill payments.',
            'G37 records up to three mentions, not separate amounts.',
            "Whether wife's other assets include rent remains open. Keep other asset income distinct from rent.",
            'W48 and W49 combine pension, annuity and IRA cash-outs since January 1999.',
            'W43 and W44 combine private annuity and IRA additions. W43 (p. 630) leaves two alternatives open, since January 1999 (question) or last five years (introduction).',
            'P52 records multiple status mentions. Receiving now is one of its answers. Keep P47–49 and P63–65 separate even if a person answers both. Do not infer access or vesting from an eligibility age.',
            'P45 covers earlier inclusion in a former employer plan. Current plan types use 1 formula, 3 both and 5 account. Previous plan types use 1 A (formula), 2 B (account) and 3 both.',
            'The exit amount asks what one could take on leaving this employer. It does not establish in-service withdrawal rights.',
            'W threshold answers refer to the associated flow interval. Keep them separate from amounts. P48 code 1 means withdrawal. P64 code 1 means transfer to a new employer.',
        ),
        absent=(
            'head_rent',
            'head_dividends',
            'head_interest',
            'head_trusts',
            'head_va_pension',
            'head_retirement_pensions',
            'head_annuities',
            'head_iras',
            'head_other_retirement',
            'head_retirement_annuities',
            'wife_rent',
            'wife_dividends',
            'wife_interest',
            'wife_trusts',
            'wife_va_pension',
            'wife_retirement_pensions',
            'wife_annuities',
            'wife_iras',
            'wife_other_retirement',
            'wife_retirement_annuities',
            'head_iras_reported',
            'wife_iras_reported',
            'wife_retirement_pensions_reported',
            'wife_annuities_reported',
            'wife_other_retirement_reported',
            'wife_va_pension_reported',
            'ofum_retirement_annuities',
            'ofum_va_pension',
            'ofum_asset',
            'wife_rent_reported',
            'wife_rent_receipt',
            'wife_rent_period',
            'family_revised_interest_reported',
            'family_revised_dividends_reported',
            'family_ira_addition',
            'family_annuity_addition',
            'family_pension_cashout',
            'family_annuity_cashout',
            'family_ira_cashout',
            'head_royalties',
            'wife_royalties',
            'ofum_retirement_pensions',
            'ofum_annuities',
            'ofum_iras',
            'head_access_before_retirement',
            'head_second_balance',
            'wife_access_before_retirement',
            'wife_second_balance',
            'family_rmd_identifier',
        ),
        items=_fields(r"""
ER17002 2 5 3 692 787 0 - 0
ER18633 3176 3176 487 288 788 159 - 0
ER18634 3177 3182 488 289 291 116 397 0
ER18635 3183 3183 488 290 292 112 398 0
ER18649 3197 3197 491 291 789 159 - 0
ER18650 3198 3206 491 292 294 90 399 0
ER18651 3207 3207 491 293 295 112 400 0
ER18665 3221 3221 494 294 790 159 - 0
ER18666 3222 3230 494 295 297 90 401 0
ER18667 3231 3231 495 296 298 112 402 0
ER18681 3245 3245 497 297 791 159 - 0
ER18682 3246 3254 498 298 300 90 403 0
ER18683 3255 3255 498 299 301 112 404 0
ER18747 3343 3343 512 316 792 117 - 0
ER18748 3344 3344 512 317 793 118 405 0
ER18749 3345 3345 512 427 794 118 405 0
ER18750 3346 3353 513 318 320 95 406 0
ER18751 3354 3354 513 319 321 119 407 0
ER18765 3368 3368 516 428 795 159 - 0
ER18766 3369 3377 516 429 323 90 408 0
ER18767 3378 3378 516 430 324 119 409 0
ER18781 3392 3392 519 335 796 86 - 0
ER18782 3393 3401 520 336 338 90 410 0
ER18783 3402 3402 520 337 339 120 411 0
ER18797 3416 3416 523 350 797 86 - 0
ER18798 3417 3422 523 351 353 101 412 0
ER18799 3423 3423 524 352 354 119 412 0
ER18965 3646 3646 561 366 798 99 413 0
ER18966 3647 3655 562 367 369 90 414 0
ER18967 3656 3656 562 368 370 119 415 0
ER18981 3670 3670 565 369 799 99 413 0
ER18982 3671 3679 565 370 372 90 416 0
ER18983 3680 3680 565 371 373 119 417 0
ER18997 3694 3694 569 431 800 99 413 0
ER18998 3695 3700 569 373 375 101 418 0
ER18999 3701 3701 569 374 376 119 418 0
ER19013 3715 3715 573 375 801 99 413 0
ER19014 3716 3721 573 376 378 101 419 0
ER19015 3722 3722 573 377 379 119 419 0
ER19094 3824 3824 591 432 802 99 413 0
ER19095 3825 3832 591 433 803 95 420 0
ER19096 3833 3833 591 434 804 119 421 0
ER19231 4097 4097 630 693 805 86 - 0
ER19232 4098 4106 630 694 533 121 222 0
ER19233 4107 4107 630 437 534 99 223 0
ER19234 4108 4108 631 438 535 99 224 0
ER19235 4109 4109 631 439 536 99 225 0
ER19236 4110 4110 631 695 806 86 - 0
ER19237 4111 4119 632 696 538 121 226 0
ER19238 4120 4120 632 442 539 99 227 0
ER19239 4121 4121 632 443 540 99 228 0
ER19240 4122 4122 632 444 541 99 229 0
ER19241 4123 4123 633 445 542 99 228 0
ER19327 4346 4346 655 446 543 99 230 0
ER19330 4353 4353 656 447 544 99 231 0
ER19331 4354 4356 656 448 545 160 232 0
ER19332 4357 4357 657 449 546 99 233 0
ER19333 4358 4360 657 450 547 161 234 0
ER19334 4361 4361 657 451 548 99 233 0
ER19335 4362 4362 658 452 549 99 235 0
ER19336 4363 4369 658 453 550 124 236 0
ER19337 4370 4370 658 454 551 112 236 0
ER19338 4371 4373 658 455 552 125 237 0
ER19339 4374 4374 659 456 553 99 237 0
ER19340 4375 4381 659 457 554 124 238 0
ER19341 4382 4382 659 458 555 112 238 0
ER19342 4383 4385 660 459 556 125 239 0
ER19343 4386 4386 660 460 557 126 233 0
ER19344 4387 4387 660 461 558 99 240 0
ER19345 4388 4394 661 462 559 104 241 0
ER19346 4395 4395 661 463 560 112 241 0
ER19347 4396 4398 661 464 561 125 242 0
ER19348 4399 4401 662 465 562 162 242 0
ER19349 4402 4410 662 466 563 121 240 0
ER19351 4412 4420 663 467 564 121 243 0
ER19352 4421 4421 663 468 565 112 243 0
ER19353 4422 4424 663 469 566 125 244 0
ER19355 4426 4426 664 470 567 128 245 0
ER19356 4427 4429 664 471 568 163 246 0
ER19357 4430 4432 664 472 569 130 247 0
ER19358 4433 4435 665 473 570 164 248 0
ER19359 4436 4438 665 474 571 165 249 0
ER19360 4439 4439 665 475 572 99 250 0
ER19361 4440 4440 666 476 573 128 251 0
ER19362 4441 4442 666 477 574 132 252 0
ER19363 4443 4445 666 478 575 166 253 0
ER19364 4446 4448 667 479 576 154 254 0
ER19365 4449 4451 667 480 577 167 255 0
ER19366 4452 4454 667 481 578 168 233 0
ER19367 4455 4455 668 482 579 99 233 0
ER19368 4456 4462 668 483 580 104 256 0
ER19369 4463 4463 668 484 581 112 256 0
ER19370 4464 4466 668 485 582 125 257 0
ER19371 4467 4475 669 486 583 121 258 0
ER19382 4498 4498 672 487 584 99 230 0
ER19383 4499 4499 672 488 585 99 259 0
ER19384 4500 4506 672 489 586 104 260 0
ER19385 4507 4507 673 490 587 112 260 0
ER19386 4508 4510 673 491 588 125 261 0
ER19387 4511 4511 673 492 589 99 262 0
ER19388 4512 4512 674 493 590 137 263 0
ER19389 4513 4520 674 494 591 138 264 0
ER19390 4521 4521 674 495 592 139 265 0
ER19391 4522 4529 675 496 593 138 266 0
ER19392 4530 4531 675 497 594 140 267 0
ER19393 4532 4538 675 498 595 104 267 0
ER19394 4539 4539 675 499 596 119 267 0
ER19395 4540 4540 676 500 597 141 268 0
ER19396 4541 4541 676 501 598 142 269 0
ER19397 4542 4542 677 502 599 142 270 0
ER19398 4543 4543 677 503 600 142 271 0
ER19399 4544 4544 677 504 601 142 272 0
ER19400 4545 4545 678 505 602 142 273 0
ER19401 4546 4547 678 506 603 143 274 0
ER19402 4548 4551 679 507 604 169 274 0
ER19403 4552 4558 679 508 605 104 274 0
ER19404 4559 4559 679 509 606 119 274 0
ER19407 4562 4568 680 510 607 104 275 0
ER19408 4569 4569 680 511 608 145 275 0
ER19409 4570 4570 681 512 609 146 276 0
ER19410 4571 4571 681 513 610 146 277 0
ER19411 4572 4572 681 514 611 146 278 0
ER19412 4573 4573 682 515 612 146 279 0
ER19413 4574 4574 682 516 613 146 280 0
ER19414 4575 4581 682 517 614 104 281 0
ER19416 4584 4585 683 518 615 147 282 0
ER19417 4586 4591 683 519 616 101 283 0
ER19418 4592 4592 683 520 617 119 283 0
ER19419 4593 4595 684 521 618 125 284 0
ER19420 4596 4603 684 522 619 138 285 0
ER19421 4604 4610 684 523 620 104 286 0
ER19422 4611 4611 685 524 621 148 286 0
ER19423 4612 4619 685 525 622 138 287 0
ER19424 4620 4621 685 526 623 140 287 0
ER19425 4622 4628 686 527 624 104 287 0
ER19426 4629 4629 686 528 625 119 287 0
ER19427 4630 4631 686 529 626 149 286 0
ER19428 4632 4632 686 530 627 99 263 0
ER19429 4633 4633 687 531 628 137 288 0
ER19430 4634 4641 687 532 629 138 289 0
ER19431 4642 4642 687 533 630 139 290 0
ER19432 4643 4650 688 534 631 138 291 0
ER19433 4651 4652 688 535 632 140 292 0
ER19434 4653 4659 688 536 633 104 292 0
ER19435 4660 4660 689 537 634 119 292 0
ER19436 4661 4661 689 538 635 141 293 0
ER19437 4662 4662 689 539 636 142 294 0
ER19438 4663 4663 690 540 637 142 295 0
ER19439 4664 4664 690 541 638 142 296 0
ER19440 4665 4665 691 542 807 142 297 0
ER19441 4666 4666 691 543 640 142 298 0
ER19442 4667 4668 691 544 641 150 299 0
ER19443 4669 4672 692 545 642 169 299 0
ER19444 4673 4679 692 546 643 104 299 0
ER19445 4680 4680 693 547 644 119 299 0
ER19448 4683 4689 694 548 645 104 300 0
ER19449 4690 4690 694 549 646 145 300 0
ER19450 4691 4691 694 550 647 146 301 0
ER19451 4692 4692 695 551 648 146 302 0
ER19452 4693 4693 695 552 649 146 303 0
ER19453 4694 4694 695 553 650 146 304 0
ER19454 4695 4695 696 554 651 146 305 0
ER19455 4696 4702 696 555 652 104 306 0
ER19457 4705 4706 697 556 653 147 307 0
ER19458 4707 4712 697 557 654 101 308 0
ER19459 4713 4713 697 558 655 119 308 0
ER19460 4714 4716 698 559 656 125 309 0
ER19461 4717 4724 698 560 657 138 310 0
ER19462 4725 4731 698 561 658 104 311 0
ER19463 4732 4732 699 562 659 148 311 0
ER19464 4733 4740 699 563 660 138 312 0
ER19465 4741 4742 699 564 661 140 312 0
ER19466 4743 4749 700 565 662 104 312 0
ER19467 4750 4750 700 566 663 119 312 0
ER19468 4751 4752 700 567 664 149 311 0
ER19470 4754 4754 701 568 665 99 313 0
ER19473 4761 4761 701 569 666 99 314 0
ER19474 4762 4764 702 570 667 122 315 0
ER19475 4765 4765 702 571 668 99 316 0
ER19476 4766 4768 702 572 669 151 317 0
ER19477 4769 4769 703 573 670 99 316 0
ER19478 4770 4770 703 574 671 99 318 0
ER19479 4771 4777 703 575 672 124 319 0
ER19480 4778 4778 703 576 673 112 319 0
ER19481 4779 4781 704 577 674 125 320 0
ER19482 4782 4782 704 578 675 99 320 0
ER19483 4783 4789 704 579 676 124 321 0
ER19484 4790 4790 705 580 677 112 321 0
ER19485 4791 4793 705 581 678 125 322 0
ER19486 4794 4794 705 582 679 126 316 0
ER19487 4795 4795 706 583 680 99 323 0
ER19488 4796 4802 706 584 681 104 324 0
ER19489 4803 4803 706 585 682 112 324 0
ER19490 4804 4806 707 586 683 125 325 0
ER19491 4807 4809 707 587 684 170 325 0
ER19492 4810 4818 707 588 685 121 323 0
ER19494 4820 4828 708 589 686 121 326 0
ER19495 4829 4829 708 590 687 171 326 0
ER19496 4830 4832 709 591 688 125 327 0
ER19498 4834 4834 709 592 689 128 328 0
ER19499 4835 4837 709 593 690 129 329 0
ER19500 4838 4840 710 594 691 130 330 0
ER19501 4841 4843 710 595 692 152 331 0
ER19502 4844 4846 710 596 693 130 332 0
ER19503 4847 4847 711 597 694 99 333 0
ER19504 4848 4848 711 598 695 128 334 0
ER19505 4849 4850 711 599 696 132 335 0
ER19506 4851 4853 712 600 697 153 336 0
ER19507 4854 4856 712 601 698 134 337 0
ER19508 4857 4859 712 602 699 172 338 0
ER19509 4860 4862 712 603 700 156 316 0
ER19510 4863 4863 713 604 701 99 316 0
ER19511 4864 4870 713 605 702 104 339 0
ER19512 4871 4871 713 606 703 112 339 0
ER19513 4872 4874 714 607 704 125 340 0
ER19514 4875 4883 714 608 705 121 341 0
ER19525 4906 4906 717 609 706 99 313 0
ER19526 4907 4907 717 610 707 99 342 0
ER19527 4908 4914 718 611 708 104 343 0
ER19528 4915 4915 718 612 709 112 343 0
ER19529 4916 4918 718 613 710 125 344 0
ER19530 4919 4919 719 614 711 99 345 0
ER19531 4920 4920 719 615 712 137 346 0
ER19532 4921 4928 719 616 713 138 347 0
ER19533 4929 4929 719 617 714 139 348 0
ER19534 4930 4937 720 618 715 138 349 0
ER19535 4938 4939 720 619 716 140 350 0
ER19536 4940 4946 720 620 717 104 350 0
ER19537 4947 4947 721 621 718 119 350 0
ER19538 4948 4948 721 622 719 141 351 0
ER19539 4949 4949 721 623 720 142 352 0
ER19540 4950 4950 722 624 721 142 353 0
ER19541 4951 4951 722 625 722 142 354 0
ER19542 4952 4952 723 626 723 142 355 0
ER19543 4953 4953 723 627 724 142 356 0
ER19544 4954 4955 723 628 725 150 357 0
ER19545 4956 4959 724 629 726 169 357 0
ER19546 4960 4966 724 630 727 104 357 0
ER19547 4967 4967 725 631 728 119 357 0
ER19550 4970 4976 725 632 729 104 358 0
ER19551 4977 4977 726 633 730 145 358 0
ER19552 4978 4978 726 634 731 146 359 0
ER19553 4979 4979 726 635 732 146 360 0
ER19554 4980 4980 727 636 733 146 361 0
ER19555 4981 4981 727 637 734 146 362 0
ER19556 4982 4982 727 638 735 146 363 0
ER19557 4983 4989 728 639 736 104 364 0
ER19559 4992 4993 728 640 737 147 365 0
ER19560 4994 4999 729 641 738 101 366 0
ER19561 5000 5000 729 642 739 119 366 0
ER19562 5001 5003 729 643 740 125 367 0
ER19563 5004 5011 730 644 741 138 368 0
ER19564 5012 5018 730 645 742 104 369 0
ER19565 5019 5019 730 646 743 148 369 0
ER19566 5020 5027 731 647 744 138 370 0
ER19567 5028 5029 731 648 745 140 370 0
ER19568 5030 5036 731 649 746 104 370 0
ER19569 5037 5037 731 650 747 119 370 0
ER19570 5038 5039 732 651 748 149 369 0
ER19571 5040 5040 732 652 749 99 346 0
ER19572 5041 5041 732 653 750 137 371 0
ER19573 5042 5049 733 654 751 138 372 0
ER19574 5050 5050 733 655 752 139 373 0
ER19575 5051 5058 733 656 753 138 374 0
ER19576 5059 5060 734 657 754 140 375 0
ER19577 5061 5067 734 658 717 104 375 0
ER19578 5068 5068 734 659 718 119 375 0
ER19579 5069 5069 735 660 755 141 376 0
ER19580 5070 5070 735 661 756 142 377 0
ER19581 5071 5071 735 662 757 142 378 0
ER19582 5072 5072 736 663 758 142 379 0
ER19583 5073 5073 736 664 759 142 380 0
ER19584 5074 5074 737 665 760 142 381 0
ER19585 5075 5076 737 666 761 150 382 0
ER19586 5077 5080 738 667 762 169 382 0
ER19587 5081 5087 738 668 763 104 382 0
ER19588 5088 5088 738 669 764 119 382 0
ER19591 5091 5097 739 670 765 104 383 0
ER19592 5098 5098 739 671 766 145 383 0
ER19593 5099 5099 740 672 767 146 384 0
ER19594 5100 5100 740 673 768 146 385 0
ER19595 5101 5101 741 674 769 146 386 0
ER19596 5102 5102 741 675 770 146 387 0
ER19597 5103 5103 741 676 771 146 388 0
ER19598 5104 5110 742 677 772 104 389 0
ER19600 5113 5114 742 678 773 147 390 0
ER19601 5115 5120 743 679 774 101 391 0
ER19602 5121 5121 743 680 775 119 391 0
ER19603 5122 5124 743 681 776 125 392 0
ER19604 5125 5132 744 682 777 138 393 0
ER19605 5133 5139 744 683 778 104 394 0
ER19606 5140 5140 744 684 779 148 394 0
ER19607 5141 5148 745 685 780 138 395 0
ER19608 5149 5150 745 686 781 140 395 0
ER19609 5151 5157 745 687 782 104 395 0
ER19610 5158 5158 746 688 783 119 395 0
ER19611 5159 5160 746 689 784 149 394 0
ER20423 6610 6616 1013 697 808 157 170 0
ER20445 6697 6703 1019 698 809 157 171 0
"""),
    ),
    2003: Wave(
        wave=2003,
        setup='family/2003/FAM2003ER.sps',
        setup_sha256='09f96449a9410a2478c0c24c042b5510ea0a75e7c97d83102a60d1faab747ac3',
        codebook='family/2003/FAM2003ER_codebook.pdf',
        codebook_sha256='5a69ee0e605aec1305a23931330da97d75dd21c32d183b8d67c3b6597f23a201',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            'G reports for 2002 retain their source periods. The business asset components are generated annual amounts.',
            'Head annuities include IRAs. Wife pensions and annuities share one amount. Head VA receipt can include disability or GI Bill payments.',
            'G37 records a single response.',
            'G59 separates wife rent and names royalties with trusts. Rent, dividends and interest may include a spouse share.',
            'W48 and W49 combine pension, annuity and IRA cash-outs since January 2001.',
            'W43 and W44 combine annuity and IRA additions since January 2001.',
            'P52 records multiple status mentions. Receiving now is one of its answers. Keep P47–49 and P63–65 separate even if a person answers both. Do not infer access or vesting from an eligibility age.',
            'P45 covers earlier inclusion in a former employer plan. Current plan types use 1 formula, 3 both and 5 account. Previous plan types use 1 A (formula), 2 B (account) and 3 both.',
            'The exit amount asks what one could take on leaving this employer. It does not establish in-service withdrawal rights.',
            'W threshold answers refer to the associated flow interval. Keep them separate from amounts. P48 code 1 means withdrawal. P64 code 1 means transfer to a new employer.',
        ),
        absent=(
            'head_rent',
            'head_dividends',
            'head_interest',
            'head_trusts',
            'head_va_pension',
            'head_retirement_pensions',
            'head_annuities',
            'head_iras',
            'head_other_retirement',
            'head_retirement_annuities',
            'wife_rent',
            'wife_dividends',
            'wife_interest',
            'wife_trusts',
            'wife_va_pension',
            'wife_retirement_pensions',
            'wife_annuities',
            'wife_iras',
            'wife_other_retirement',
            'wife_retirement_annuities',
            'head_iras_reported',
            'wife_iras_reported',
            'wife_retirement_pensions_reported',
            'wife_annuities_reported',
            'wife_other_retirement_reported',
            'wife_va_pension_reported',
            'ofum_retirement_annuities',
            'ofum_va_pension',
            'ofum_asset',
            'family_ira_addition',
            'family_annuity_addition',
            'family_pension_cashout',
            'family_annuity_cashout',
            'family_ira_cashout',
            'head_royalties',
            'wife_royalties',
            'ofum_retirement_pensions',
            'ofum_annuities',
            'ofum_iras',
            'head_access_before_retirement',
            'head_second_balance',
            'wife_access_before_retirement',
            'wife_second_balance',
            'family_rmd_identifier',
        ),
        items=_fields(r"""
ER21002 2 6 3 699 810 77 - 0
ER22002 2026 2026 307 700 811 159 - 0
ER22003 2027 2032 308 289 291 116 422 0
ER22004 2033 2033 308 290 292 112 423 0
ER22019 2048 2048 311 701 812 159 - 0
ER22020 2049 2054 311 292 294 101 424 0
ER22021 2055 2055 311 293 295 112 424 0
ER22036 2070 2070 315 702 813 159 - 0
ER22037 2071 2076 315 295 814 101 425 0
ER22038 2077 2077 315 296 298 112 425 0
ER22053 2092 2092 318 297 815 159 - 0
ER22054 2093 2098 318 703 816 101 426 0
ER22055 2099 2099 319 299 301 112 427 0
ER22119 2178 2178 333 704 817 93 - 0
ER22120 2179 2184 334 318 320 174 428 0
ER22121 2185 2185 334 319 321 119 429 0
ER22135 2199 2199 337 705 818 159 - 0
ER22136 2200 2205 337 429 819 101 430 0
ER22137 2206 2206 337 430 820 119 430 0
ER22151 2220 2220 340 706 821 89 - 0
ER22152 2221 2226 341 336 338 101 431 0
ER22153 2227 2227 341 337 339 120 431 0
ER22167 2241 2241 344 707 822 89 - 0
ER22168 2242 2247 344 351 353 101 432 0
ER22169 2248 2248 345 352 354 119 432 0
ER22335 2465 2465 383 708 823 99 433 0
ER22336 2466 2471 383 709 824 116 434 0
ER22337 2472 2472 383 710 825 112 435 0
ER22352 2487 2487 387 711 826 99 433 0
ER22353 2488 2493 387 367 827 101 436 0
ER22354 2494 2494 387 368 828 119 436 0
ER22369 2509 2509 391 712 829 99 433 0
ER22370 2510 2515 391 370 830 101 437 0
ER22371 2516 2516 391 371 831 119 437 0
ER22386 2531 2531 394 713 832 99 433 0
ER22387 2532 2537 395 373 833 101 438 0
ER22388 2538 2538 395 374 834 119 438 0
ER22467 2637 2637 414 714 835 99 433 0
ER22468 2638 2643 415 433 836 174 439 0
ER22469 2644 2644 415 434 837 119 440 0
ER22574 2842 2847 446 715 838 101 441 0
ER22575 2848 2848 446 716 839 112 441 0
ER22601 2890 2895 454 717 840 101 442 0
ER22602 2896 2896 454 718 841 112 442 0
ER22626 2936 2936 461 693 842 86 - 0
ER22627 2937 2945 461 719 533 121 222 0
ER22628 2946 2946 461 437 534 99 223 0
ER22629 2947 2947 462 438 535 99 443 0
ER22630 2948 2948 462 439 536 99 444 0
ER22631 2949 2949 462 695 843 86 - 0
ER22632 2950 2958 462 720 538 121 226 0
ER22633 2959 2959 463 442 539 99 227 0
ER22634 2960 2960 463 443 540 99 445 0
ER22635 2961 2961 463 444 541 99 446 0
ER22636 2962 2962 464 445 542 99 447 0
ER22722 3185 3185 487 446 844 99 448 0
ER22725 3192 3192 488 447 544 99 449 0
ER22726 3193 3195 489 448 545 133 450 0
ER22727 3196 3196 489 449 546 99 451 0
ER22728 3197 3199 489 450 547 175 452 0
ER22729 3200 3200 490 451 548 99 451 0
ER22730 3201 3201 490 452 549 99 453 0
ER22731 3202 3208 490 453 550 124 454 0
ER22732 3209 3209 490 454 551 112 454 0
ER22733 3210 3212 491 455 552 176 455 0
ER22734 3213 3213 491 456 553 99 456 0
ER22735 3214 3220 491 457 554 124 457 0
ER22736 3221 3221 492 458 555 112 457 0
ER22737 3222 3224 492 459 556 176 458 0
ER22738 3225 3225 493 460 557 126 451 0
ER22739 3226 3226 493 461 558 99 459 0
ER22740 3227 3233 493 462 559 104 460 0
ER22741 3234 3234 494 463 560 112 460 0
ER22742 3235 3237 494 464 561 177 461 0
ER22743 3238 3240 495 465 562 178 462 0
ER22744 3241 3249 495 466 563 121 459 0
ER22746 3251 3259 496 467 564 121 463 0
ER22747 3260 3260 496 468 565 112 463 0
ER22748 3261 3263 497 469 566 125 464 0
ER22750 3265 3265 497 470 567 128 465 0
ER22751 3266 3268 498 471 568 178 466 0
ER22752 3269 3271 498 472 569 179 467 0
ER22753 3272 3274 498 473 570 178 468 0
ER22754 3275 3277 499 474 571 179 468 0
ER22755 3278 3278 499 475 572 99 469 0
ER22756 3279 3279 500 476 573 128 470 0
ER22757 3280 3282 500 477 574 178 471 0
ER22758 3283 3285 500 478 575 179 472 0
ER22759 3286 3288 501 479 576 178 473 0
ER22760 3289 3291 501 480 577 180 473 0
ER22761 3292 3294 502 481 578 181 451 0
ER22762 3295 3295 502 482 579 99 451 0
ER22763 3296 3302 502 483 580 104 474 0
ER22764 3303 3303 503 484 581 112 474 0
ER22765 3304 3306 503 485 582 125 475 0
ER22766 3307 3315 503 486 583 121 476 0
ER22777 3338 3338 507 487 584 99 448 0
ER22778 3339 3339 507 488 585 99 477 0
ER22779 3340 3346 508 489 586 104 478 0
ER22780 3347 3347 508 490 587 112 478 0
ER22781 3348 3350 508 491 588 125 479 0
ER22782 3351 3351 509 492 589 99 262 0
ER22783 3352 3352 509 493 590 137 263 0
ER22784 3353 3360 509 494 591 138 264 0
ER22785 3361 3361 509 495 592 139 265 0
ER22786 3362 3369 510 496 593 138 480 0
ER22787 3370 3371 510 497 845 182 481 0
ER22788 3372 3378 510 498 595 104 481 0
ER22789 3379 3379 511 499 596 119 481 0
ER22790 3380 3380 511 500 846 141 268 0
ER22791 3381 3381 511 501 598 142 269 0
ER22792 3382 3382 512 502 599 142 482 0
ER22793 3383 3383 512 503 600 142 483 0
ER22794 3384 3384 513 504 601 142 484 0
ER22795 3385 3385 513 505 602 142 485 0
ER22796 3386 3387 513 506 603 183 274 0
ER22797 3388 3391 514 507 604 184 274 0
ER22798 3392 3398 514 508 605 104 274 0
ER22799 3399 3399 515 509 606 119 274 0
ER22802 3402 3408 515 510 607 104 275 0
ER22803 3409 3409 516 511 847 145 275 0
ER22804 3410 3410 516 512 609 146 276 0
ER22805 3411 3411 516 513 610 146 486 0
ER22806 3412 3412 517 514 611 146 487 0
ER22807 3413 3413 517 515 612 146 488 0
ER22808 3414 3414 517 516 613 146 489 0
ER22809 3415 3421 518 517 614 104 281 0
ER22811 3424 3425 518 518 848 147 282 0
ER22812 3426 3431 519 519 616 101 283 0
ER22813 3432 3432 519 520 617 119 283 0
ER22814 3433 3435 519 521 618 125 284 0
ER22815 3436 3443 520 522 619 138 285 0
ER22816 3444 3450 520 523 849 104 490 0
ER22817 3451 3451 520 524 621 148 491 0
ER22818 3452 3459 521 525 622 138 492 0
ER22819 3460 3461 521 526 623 140 493 0
ER22820 3462 3468 521 527 624 104 493 0
ER22821 3469 3469 521 528 625 119 493 0
ER22822 3470 3471 522 529 626 149 494 0
ER22823 3472 3472 522 530 627 99 494 0
ER22824 3473 3473 522 531 628 137 495 0
ER22825 3474 3481 523 532 629 138 496 0
ER22826 3482 3482 523 533 630 139 497 0
ER22827 3483 3490 523 534 631 138 498 0
ER22828 3491 3492 524 535 632 140 499 0
ER22829 3493 3499 524 536 850 104 499 0
ER22830 3500 3500 524 537 851 119 499 0
ER22831 3501 3501 525 538 852 141 500 0
ER22832 3502 3502 525 539 636 142 501 0
ER22833 3503 3503 525 540 637 142 502 0
ER22834 3504 3504 526 541 638 142 503 0
ER22835 3505 3505 526 542 807 142 504 0
ER22836 3506 3506 527 543 640 142 505 0
ER22837 3507 3508 527 544 641 150 506 0
ER22838 3509 3512 528 545 642 184 506 0
ER22839 3513 3519 528 546 643 104 506 0
ER22840 3520 3520 528 547 644 119 506 0
ER22843 3523 3529 529 548 645 104 507 0
ER22844 3530 3530 529 549 853 145 507 0
ER22845 3531 3531 530 550 647 146 508 0
ER22846 3532 3532 530 551 648 146 509 0
ER22847 3533 3533 531 552 649 146 510 0
ER22848 3534 3534 531 553 650 146 511 0
ER22849 3535 3535 531 554 651 146 512 0
ER22850 3536 3542 532 555 652 104 513 0
ER22852 3545 3546 532 556 854 147 514 0
ER22853 3547 3552 533 557 654 101 515 0
ER22854 3553 3553 533 558 655 119 515 0
ER22855 3554 3556 533 559 656 125 516 0
ER22856 3557 3564 534 560 657 138 517 0
ER22857 3565 3571 534 561 855 104 518 0
ER22858 3572 3572 534 562 659 148 519 0
ER22859 3573 3580 535 563 660 138 520 0
ER22860 3581 3582 535 564 661 182 521 0
ER22861 3583 3589 535 565 856 104 521 0
ER22862 3590 3590 536 566 663 119 521 0
ER22863 3591 3592 536 567 664 149 522 0
ER22864 3593 3593 536 721 627 99 522 0
ER22866 3595 3595 537 568 857 99 523 0
ER22869 3602 3602 538 569 666 99 524 0
ER22870 3603 3605 538 570 667 122 525 0
ER22871 3606 3606 538 571 668 99 526 0
ER22872 3607 3609 539 572 669 185 527 0
ER22873 3610 3610 539 573 670 99 526 0
ER22874 3611 3611 539 574 671 99 528 0
ER22875 3612 3618 540 575 672 124 529 0
ER22876 3619 3619 540 576 673 112 529 0
ER22877 3620 3622 540 577 674 176 530 0
ER22878 3623 3623 541 578 675 99 531 0
ER22879 3624 3630 541 579 676 124 532 0
ER22880 3631 3631 541 580 677 112 532 0
ER22881 3632 3634 542 581 678 176 533 0
ER22882 3635 3635 542 582 679 126 526 0
ER22883 3636 3636 542 583 680 99 534 0
ER22884 3637 3643 543 584 681 104 535 0
ER22885 3644 3644 543 585 682 112 535 0
ER22886 3645 3647 544 586 683 186 536 0
ER22887 3648 3650 544 587 684 178 537 0
ER22888 3651 3659 544 588 685 121 534 0
ER22890 3661 3669 545 589 686 121 538 0
ER22891 3670 3670 546 590 687 112 538 0
ER22892 3671 3673 546 591 688 125 539 0
ER22894 3675 3675 547 592 689 128 540 0
ER22895 3676 3678 547 593 690 178 541 0
ER22896 3679 3681 548 594 691 179 542 0
ER22897 3682 3684 548 595 692 178 543 0
ER22898 3685 3687 548 596 693 179 543 0
ER22899 3688 3688 549 597 694 99 544 0
ER22900 3689 3689 549 598 695 128 545 0
ER22901 3690 3692 550 599 696 178 546 0
ER22902 3693 3695 550 600 697 179 547 0
ER22903 3696 3698 550 601 698 178 548 0
ER22904 3699 3701 551 602 699 180 548 0
ER22905 3702 3704 551 603 700 181 526 0
ER22906 3705 3705 552 604 701 99 526 0
ER22907 3706 3712 552 605 702 104 549 0
ER22908 3713 3713 552 606 703 112 549 0
ER22909 3714 3716 553 607 704 125 550 0
ER22910 3717 3725 553 608 705 121 551 0
ER22921 3748 3748 557 609 706 99 523 0
ER22922 3749 3749 557 610 707 99 552 0
ER22923 3750 3756 557 611 708 104 553 0
ER22924 3757 3757 558 612 709 112 553 0
ER22925 3758 3760 558 613 710 125 554 0
ER22926 3761 3761 558 614 711 99 345 0
ER22927 3762 3762 559 615 712 137 346 0
ER22928 3763 3770 559 616 713 138 347 0
ER22929 3771 3771 559 617 714 139 348 0
ER22930 3772 3779 560 618 715 138 555 0
ER22931 3780 3781 560 619 858 182 556 0
ER22932 3782 3788 560 620 859 104 556 0
ER22933 3789 3789 561 621 860 119 556 0
ER22934 3790 3790 561 622 861 141 351 0
ER22935 3791 3791 561 623 720 142 352 0
ER22936 3792 3792 562 624 721 142 557 0
ER22937 3793 3793 562 625 722 142 558 0
ER22938 3794 3794 563 626 723 142 559 0
ER22939 3795 3795 563 627 724 142 560 0
ER22940 3796 3797 563 628 725 150 357 0
ER22941 3798 3801 564 629 726 184 357 0
ER22942 3802 3808 564 630 727 104 357 0
ER22943 3809 3809 565 631 728 119 357 0
ER22946 3812 3818 565 632 729 104 358 0
ER22947 3819 3819 566 633 862 145 358 0
ER22948 3820 3820 566 634 731 146 359 0
ER22949 3821 3821 566 635 732 146 561 0
ER22950 3822 3822 567 636 733 146 562 0
ER22951 3823 3823 567 637 734 146 563 0
ER22952 3824 3824 567 638 735 146 564 0
ER22953 3825 3831 568 639 736 104 364 0
ER22955 3834 3835 568 640 737 147 365 0
ER22956 3836 3841 569 641 738 101 366 0
ER22957 3842 3842 569 642 739 119 366 0
ER22958 3843 3845 569 643 740 125 367 0
ER22959 3846 3853 570 644 741 138 368 0
ER22960 3854 3860 570 645 742 104 565 0
ER22961 3861 3861 570 646 743 148 566 0
ER22962 3862 3869 571 647 744 138 567 0
ER22963 3870 3871 571 648 863 182 568 0
ER22964 3872 3878 571 649 864 104 568 0
ER22965 3879 3879 571 650 747 119 568 0
ER22966 3880 3881 572 651 748 149 569 0
ER22967 3882 3882 572 652 749 99 569 0
ER22968 3883 3883 572 653 750 137 570 0
ER22969 3884 3891 573 654 751 138 571 0
ER22970 3892 3892 573 655 752 139 572 0
ER22971 3893 3900 573 656 753 138 573 0
ER22972 3901 3902 574 657 865 140 574 0
ER22973 3903 3909 574 658 866 104 574 0
ER22974 3910 3910 574 659 718 119 574 0
ER22975 3911 3911 575 660 867 141 575 0
ER22976 3912 3912 575 661 756 142 576 0
ER22977 3913 3913 576 662 757 142 577 0
ER22978 3914 3914 576 663 758 142 578 0
ER22979 3915 3915 576 664 759 142 579 0
ER22980 3916 3916 577 665 760 142 580 0
ER22981 3917 3918 577 666 761 150 581 0
ER22982 3919 3922 578 667 762 184 581 0
ER22983 3923 3929 578 668 763 104 581 0
ER22984 3930 3930 578 669 764 119 581 0
ER22987 3933 3939 579 670 765 104 582 0
ER22988 3940 3940 580 671 868 145 582 0
ER22989 3941 3941 580 672 767 146 583 0
ER22990 3942 3942 580 673 768 146 584 0
ER22991 3943 3943 581 674 769 146 585 0
ER22992 3944 3944 581 675 770 146 586 0
ER22993 3945 3945 581 676 771 146 587 0
ER22994 3946 3952 582 677 772 104 588 0
ER22996 3955 3956 582 678 869 147 589 0
ER22997 3957 3962 583 679 774 101 590 0
ER22998 3963 3963 583 680 775 119 590 0
ER22999 3964 3966 583 681 776 125 591 0
ER23000 3967 3974 584 682 777 138 592 0
ER23001 3975 3981 584 683 778 104 593 0
ER23002 3982 3982 584 684 779 148 594 0
ER23003 3983 3990 585 685 780 138 595 0
ER23004 3991 3992 585 686 870 182 596 0
ER23005 3993 3999 585 687 782 104 596 0
ER23006 4000 4000 586 688 783 119 596 0
ER23007 4001 4002 586 689 784 149 597 0
ER23008 4003 4003 586 722 749 99 597 0
ER24110 6005 6011 974 723 871 157 170 0
ER24112 6018 6024 975 724 872 157 171 0
"""),
    ),
    2005: Wave(
        wave=2005,
        setup='family/2005/FAM2005ER.sps',
        setup_sha256='9a3440f8c3ba8af3ab2a40bde19b3a7382e20b82b0d91bd7b4ccf5e36ee7ec0d',
        codebook='family/2005/FAM2005ER_codebook.pdf',
        codebook_sha256='eec8de3c04ac88ffce0495622f0cbe0ac621780b201ce6bd0b4b54344a3a6243',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            "G reports for 2004 retain their original periods alongside generated annual income. Rent, interest and dividends can include the spouse's share. Trust income includes royalties.",
            'R25 and R29 record family pension and VA receipt in 2003, with reported amounts and time units.',
            'G37 uses a single response for VA receipt and type.',
            'Head annuities include IRAs. Wife and other family members have combined pension and annuity amounts. VA income can include disability or GI Bill payments.',
            'W43 and W44 combine private annuity and IRA additions since January 2003. W48 and W49 combine pension, annuity and IRA cash-outs for the same interval.',
            'P52 records multiple status mentions. Receiving now is one of its answers. Keep P47–49 and P63–65 separate even if a person answers both. Do not infer access or vesting from an eligibility age.',
            'P45 covers earlier inclusion in a former employer plan. Current plan types use 1 formula, 3 both and 5 account. Previous plan types use 1 A (formula), 2 B (account) and 3 both.',
            'The exit amount asks what one could take on leaving this employer. It does not establish in-service withdrawal rights.',
            'W threshold answers refer to the associated flow interval. Keep them separate from amounts. P48 code 1 means withdrawal. P64 code 1 means transfer to a new employer.',
        ),
        absent=(
            'head_iras',
            'head_iras_receipt',
            'head_iras_reported',
            'head_iras_period',
            'wife_iras',
            'wife_iras_receipt',
            'wife_iras_reported',
            'wife_iras_period',
            'wife_retirement_pensions',
            'wife_retirement_pensions_receipt',
            'wife_retirement_pensions_reported',
            'wife_retirement_pensions_period',
            'wife_annuities',
            'wife_annuities_receipt',
            'wife_annuities_reported',
            'wife_annuities_period',
            'wife_other_retirement',
            'wife_other_retirement_receipt',
            'wife_other_retirement_reported',
            'wife_other_retirement_period',
            'wife_va_pension',
            'wife_va_pension_receipt',
            'wife_va_pension_reported',
            'wife_va_pension_period',
            'family_ira_addition',
            'family_annuity_addition',
            'family_pension_cashout',
            'family_annuity_cashout',
            'family_ira_cashout',
            'head_royalties',
            'wife_royalties',
            'ofum_retirement_pensions',
            'ofum_annuities',
            'ofum_iras',
            'head_access_before_retirement',
            'head_second_balance',
            'wife_access_before_retirement',
            'wife_second_balance',
            'family_rmd_identifier',
        ),
        items=_fields(r"""
ER25002 2 6 3 725 873 77 - 0
ER25983 2015 2015 297 700 874 89 - 0
ER25984 2016 2021 298 289 291 116 598 0
ER25985 2022 2022 298 290 292 112 599 0
ER26000 2037 2037 301 701 875 89 - 0
ER26001 2038 2043 301 292 294 101 600 0
ER26002 2044 2044 301 293 295 112 600 0
ER26017 2059 2059 305 702 876 89 - 0
ER26018 2060 2065 305 295 814 101 601 0
ER26019 2066 2066 305 296 298 112 601 0
ER26034 2081 2081 308 297 877 89 - 0
ER26035 2082 2087 308 703 816 101 602 0
ER26036 2088 2088 309 299 301 112 603 0
ER26100 2167 2167 323 704 878 93 - 0
ER26101 2168 2173 323 318 320 101 604 0
ER26102 2174 2174 323 319 321 119 605 0
ER26116 2188 2188 326 705 879 89 - 0
ER26117 2189 2194 326 429 819 101 606 0
ER26118 2195 2195 327 430 820 119 606 0
ER26132 2209 2209 330 706 880 89 - 0
ER26133 2210 2215 330 336 881 101 607 0
ER26134 2216 2216 331 337 882 120 607 0
ER26148 2230 2230 334 707 883 89 - 0
ER26149 2231 2236 334 351 353 101 608 0
ER26150 2237 2237 334 352 354 119 608 0
ER26316 2454 2454 373 726 884 99 609 0
ER26317 2455 2460 374 709 824 116 610 0
ER26318 2461 2461 374 710 825 112 611 0
ER26333 2476 2476 377 727 885 99 609 0
ER26334 2477 2482 378 367 827 101 612 0
ER26335 2483 2483 378 368 828 119 612 0
ER26350 2498 2498 381 728 886 99 609 0
ER26351 2499 2504 381 370 830 101 613 0
ER26352 2505 2505 382 371 831 119 613 0
ER26367 2520 2520 385 729 887 99 609 0
ER26368 2521 2526 385 373 833 101 614 0
ER26369 2527 2527 386 374 834 119 614 0
ER26448 2626 2626 406 714 888 99 609 0
ER26449 2627 2632 406 433 836 101 615 0
ER26450 2633 2633 407 434 889 188 616 0
ER26555 2831 2836 438 715 838 101 441 0
ER26556 2837 2837 438 716 839 112 441 0
ER26582 2879 2884 446 717 840 101 442 0
ER26583 2885 2885 446 718 841 112 442 0
ER26607 2925 2925 453 693 890 86 - 0
ER26608 2926 2934 453 730 533 121 222 0
ER26609 2935 2935 453 437 534 99 223 0
ER26610 2936 2936 454 438 535 99 443 0
ER26611 2937 2937 454 439 536 99 444 0
ER26612 2938 2938 454 695 891 86 - 0
ER26613 2939 2947 454 731 538 121 226 0
ER26614 2948 2948 455 442 539 99 227 0
ER26615 2949 2949 455 443 540 99 445 0
ER26616 2950 2950 455 444 541 99 446 0
ER26617 2951 2951 456 445 542 99 447 0
ER26703 3174 3174 479 446 844 99 448 0
ER26706 3181 3181 480 447 544 99 449 0
ER26707 3182 3184 480 448 545 189 450 0
ER26708 3185 3185 481 449 546 99 451 0
ER26709 3186 3188 481 450 547 155 452 0
ER26710 3189 3189 481 451 548 99 451 0
ER26711 3190 3190 482 452 549 99 453 0
ER26712 3191 3197 482 453 550 124 454 0
ER26713 3198 3198 482 454 551 112 454 0
ER26714 3199 3201 483 455 552 176 455 0
ER26715 3202 3202 483 456 553 99 456 0
ER26716 3203 3209 483 457 554 124 457 0
ER26717 3210 3210 484 458 555 112 457 0
ER26718 3211 3213 484 459 556 190 458 0
ER26719 3214 3214 484 460 557 126 451 0
ER26720 3215 3215 485 461 558 99 459 0
ER26721 3216 3222 485 462 559 104 460 0
ER26722 3223 3223 485 463 560 112 460 0
ER26723 3224 3226 486 464 561 191 461 0
ER26724 3227 3229 486 465 562 192 462 0
ER26725 3230 3238 487 466 563 121 459 0
ER26727 3240 3248 488 467 564 121 463 0
ER26728 3249 3249 488 468 565 112 463 0
ER26729 3250 3252 488 469 566 125 464 0
ER26731 3254 3254 489 470 567 128 465 0
ER26732 3255 3257 489 471 568 178 466 0
ER26733 3258 3260 490 472 569 193 467 0
ER26734 3261 3263 490 473 570 178 468 0
ER26735 3264 3266 491 474 571 179 468 0
ER26736 3267 3267 491 475 572 99 469 0
ER26737 3268 3268 492 476 573 128 470 0
ER26738 3269 3271 492 477 574 178 471 0
ER26739 3272 3274 492 478 575 179 472 0
ER26740 3275 3277 493 479 576 178 473 0
ER26741 3278 3280 493 480 577 180 473 0
ER26742 3281 3283 494 481 578 181 451 0
ER26743 3284 3284 494 482 579 99 451 0
ER26744 3285 3291 494 483 580 104 474 0
ER26745 3292 3292 495 484 581 112 474 0
ER26746 3293 3295 495 485 582 125 475 0
ER26747 3296 3304 495 486 583 121 476 0
ER26758 3327 3327 499 487 584 99 448 0
ER26759 3328 3328 499 488 585 99 477 0
ER26760 3329 3335 500 489 586 104 478 0
ER26761 3336 3336 500 490 587 112 478 0
ER26762 3337 3339 500 491 588 125 479 0
ER26763 3340 3340 501 492 589 99 262 0
ER26764 3341 3341 501 493 590 137 263 0
ER26765 3342 3349 501 494 591 138 264 0
ER26766 3350 3350 501 495 592 139 265 0
ER26767 3351 3358 502 496 593 138 480 0
ER26768 3359 3360 502 497 845 182 481 0
ER26769 3361 3367 502 498 595 104 481 0
ER26770 3368 3368 503 499 596 119 481 0
ER26771 3369 3369 503 500 846 141 268 0
ER26772 3370 3370 503 501 598 142 269 0
ER26773 3371 3371 504 502 599 142 482 0
ER26774 3372 3372 504 503 600 142 483 0
ER26775 3373 3373 505 504 601 142 484 0
ER26776 3374 3374 505 505 602 142 485 0
ER26777 3375 3376 505 506 603 183 274 0
ER26778 3377 3380 506 507 604 194 274 0
ER26779 3381 3387 506 508 605 104 274 0
ER26780 3388 3388 507 509 606 119 274 0
ER26783 3391 3397 507 510 607 104 275 0
ER26784 3398 3398 508 511 847 145 275 0
ER26785 3399 3399 508 512 609 146 276 0
ER26786 3400 3400 508 513 610 146 486 0
ER26787 3401 3401 509 514 611 146 487 0
ER26788 3402 3402 509 515 612 146 488 0
ER26789 3403 3403 509 516 613 146 489 0
ER26790 3404 3410 510 517 614 104 281 0
ER26792 3413 3414 510 518 848 147 282 0
ER26793 3415 3420 511 519 616 101 283 0
ER26794 3421 3421 511 520 617 119 283 0
ER26795 3422 3424 511 521 618 125 284 0
ER26796 3425 3432 512 522 619 138 285 0
ER26797 3433 3439 512 523 849 104 490 0
ER26798 3440 3440 512 524 621 148 491 0
ER26799 3441 3448 513 525 622 138 492 0
ER26800 3449 3450 513 526 623 140 493 0
ER26801 3451 3457 513 527 624 104 493 0
ER26802 3458 3458 513 528 625 119 493 0
ER26803 3459 3460 514 529 626 149 494 0
ER26804 3461 3461 514 530 627 99 494 0
ER26805 3462 3462 514 531 628 137 495 0
ER26806 3463 3470 515 532 629 138 496 0
ER26807 3471 3471 515 533 630 139 497 0
ER26808 3472 3479 515 534 631 138 498 0
ER26809 3480 3481 516 535 632 140 499 0
ER26810 3482 3488 516 536 850 104 499 0
ER26811 3489 3489 516 537 851 119 499 0
ER26812 3490 3490 517 538 852 141 500 0
ER26813 3491 3491 517 539 636 142 501 0
ER26814 3492 3492 517 540 637 142 502 0
ER26815 3493 3493 518 541 638 142 503 0
ER26816 3494 3494 518 542 807 142 504 0
ER26817 3495 3495 519 543 640 142 505 0
ER26818 3496 3497 519 544 641 150 506 0
ER26819 3498 3501 520 545 642 194 506 0
ER26820 3502 3508 520 546 643 104 506 0
ER26821 3509 3509 520 547 644 119 506 0
ER26824 3512 3518 521 548 645 104 507 0
ER26825 3519 3519 521 549 853 145 507 0
ER26826 3520 3520 522 550 647 146 508 0
ER26827 3521 3521 522 551 648 146 509 0
ER26828 3522 3522 523 552 649 146 510 0
ER26829 3523 3523 523 553 650 146 511 0
ER26830 3524 3524 523 554 651 146 512 0
ER26831 3525 3531 524 555 652 104 513 0
ER26833 3534 3535 524 556 854 147 514 0
ER26834 3536 3541 525 557 654 101 515 0
ER26835 3542 3542 525 558 655 119 515 0
ER26836 3543 3545 525 559 656 125 516 0
ER26837 3546 3553 526 560 657 138 517 0
ER26838 3554 3560 526 561 855 104 518 0
ER26839 3561 3561 526 562 659 148 519 0
ER26840 3562 3569 527 563 660 138 520 0
ER26841 3570 3571 527 564 661 182 521 0
ER26842 3572 3578 527 565 856 104 521 0
ER26843 3579 3579 528 566 663 119 521 0
ER26844 3580 3581 528 567 664 149 522 0
ER26845 3582 3582 528 721 627 99 522 0
ER26847 3584 3584 529 568 857 99 523 0
ER26850 3591 3591 530 569 666 99 524 0
ER26851 3592 3594 530 570 667 133 525 0
ER26852 3595 3595 530 571 668 99 526 0
ER26853 3596 3598 531 572 669 155 527 0
ER26854 3599 3599 531 573 670 99 526 0
ER26855 3600 3600 531 574 671 99 528 0
ER26856 3601 3607 532 575 672 124 529 0
ER26857 3608 3608 532 576 673 112 529 0
ER26858 3609 3611 532 577 674 195 530 0
ER26859 3612 3612 533 578 675 99 531 0
ER26860 3613 3619 533 579 676 124 532 0
ER26861 3620 3620 533 580 677 112 532 0
ER26862 3621 3623 534 581 678 176 533 0
ER26863 3624 3624 534 582 679 126 526 0
ER26864 3625 3625 534 583 680 99 534 0
ER26865 3626 3632 535 584 681 104 535 0
ER26866 3633 3633 535 585 682 112 535 0
ER26867 3634 3636 536 586 683 196 536 0
ER26868 3637 3639 536 587 684 178 537 0
ER26869 3640 3648 536 588 685 121 534 0
ER26871 3650 3658 537 589 686 121 538 0
ER26872 3659 3659 538 590 687 112 538 0
ER26873 3660 3662 538 591 688 125 539 0
ER26875 3664 3664 539 592 689 128 540 0
ER26876 3665 3667 539 593 690 178 541 0
ER26877 3668 3670 540 594 691 179 542 0
ER26878 3671 3673 540 595 692 178 543 0
ER26879 3674 3676 540 596 693 197 543 0
ER26880 3677 3677 541 597 694 99 544 0
ER26881 3678 3678 541 598 695 128 545 0
ER26882 3679 3681 542 599 696 178 546 0
ER26883 3682 3684 542 600 697 179 547 0
ER26884 3685 3687 542 601 698 178 548 0
ER26885 3688 3690 543 602 699 180 548 0
ER26886 3691 3693 543 603 700 181 526 0
ER26887 3694 3694 544 604 701 99 526 0
ER26888 3695 3701 544 605 702 104 549 0
ER26889 3702 3702 544 606 703 112 549 0
ER26890 3703 3705 545 607 704 125 550 0
ER26891 3706 3714 545 608 705 121 551 0
ER26902 3737 3737 549 609 706 99 523 0
ER26903 3738 3738 549 610 707 99 552 0
ER26904 3739 3745 549 611 708 104 553 0
ER26905 3746 3746 550 612 709 112 553 0
ER26906 3747 3749 550 613 710 125 554 0
ER26907 3750 3750 550 614 711 99 345 0
ER26908 3751 3751 551 615 712 137 346 0
ER26909 3752 3759 551 616 713 138 347 0
ER26910 3760 3760 551 617 714 139 348 0
ER26911 3761 3768 552 618 715 138 555 0
ER26912 3769 3770 552 619 858 182 556 0
ER26913 3771 3777 552 620 859 104 556 0
ER26914 3778 3778 553 621 860 119 556 0
ER26915 3779 3779 553 622 861 141 351 0
ER26916 3780 3780 553 623 720 142 352 0
ER26917 3781 3781 554 624 721 142 557 0
ER26918 3782 3782 554 625 722 142 558 0
ER26919 3783 3783 555 626 723 142 559 0
ER26920 3784 3784 555 627 724 142 560 0
ER26921 3785 3786 555 628 725 150 357 0
ER26922 3787 3790 556 629 726 194 357 0
ER26923 3791 3797 556 630 727 104 357 0
ER26924 3798 3798 557 631 728 119 357 0
ER26927 3801 3807 557 632 729 104 358 0
ER26928 3808 3808 558 633 862 145 358 0
ER26929 3809 3809 558 634 731 146 359 0
ER26930 3810 3810 558 635 732 146 561 0
ER26931 3811 3811 559 636 733 146 562 0
ER26932 3812 3812 559 637 734 146 563 0
ER26933 3813 3813 559 638 735 146 564 0
ER26934 3814 3820 560 639 736 104 364 0
ER26936 3823 3824 560 640 737 147 365 0
ER26937 3825 3830 561 641 738 101 366 0
ER26938 3831 3831 561 642 739 119 366 0
ER26939 3832 3834 561 643 740 125 367 0
ER26940 3835 3842 562 644 741 138 368 0
ER26941 3843 3849 562 645 742 104 565 0
ER26942 3850 3850 562 646 743 148 566 0
ER26943 3851 3858 563 647 744 138 567 0
ER26944 3859 3860 563 648 863 182 568 0
ER26945 3861 3867 563 649 864 104 568 0
ER26946 3868 3868 563 650 747 119 568 0
ER26947 3869 3870 564 651 748 149 569 0
ER26948 3871 3871 564 652 749 99 569 0
ER26949 3872 3872 564 653 750 137 570 0
ER26950 3873 3880 565 654 751 138 571 0
ER26951 3881 3881 565 655 752 139 572 0
ER26952 3882 3889 565 656 753 138 573 0
ER26953 3890 3891 566 657 865 140 574 0
ER26954 3892 3898 566 658 866 104 574 0
ER26955 3899 3899 566 659 718 119 574 0
ER26956 3900 3900 567 660 867 141 575 0
ER26957 3901 3901 567 661 756 142 576 0
ER26958 3902 3902 568 662 757 142 577 0
ER26959 3903 3903 568 663 758 142 578 0
ER26960 3904 3904 568 664 759 142 579 0
ER26961 3905 3905 569 665 760 142 580 0
ER26962 3906 3907 569 666 761 150 581 0
ER26963 3908 3911 570 667 762 194 581 0
ER26964 3912 3918 570 668 763 104 581 0
ER26965 3919 3919 570 669 764 119 581 0
ER26968 3922 3928 571 670 765 104 582 0
ER26969 3929 3929 572 671 868 145 582 0
ER26970 3930 3930 572 672 767 146 583 0
ER26971 3931 3931 572 673 768 146 584 0
ER26972 3932 3932 573 674 769 146 585 0
ER26973 3933 3933 573 675 770 146 586 0
ER26974 3934 3934 573 676 771 146 587 0
ER26975 3935 3941 574 677 772 104 588 0
ER26977 3944 3945 574 678 869 147 589 0
ER26978 3946 3951 575 679 774 101 590 0
ER26979 3952 3952 575 680 775 119 590 0
ER26980 3953 3955 575 681 776 125 591 0
ER26981 3956 3963 576 682 777 138 592 0
ER26982 3964 3970 576 683 778 104 593 0
ER26983 3971 3971 576 684 779 148 594 0
ER26984 3972 3979 577 685 780 138 595 0
ER26985 3980 3981 577 686 870 182 596 0
ER26986 3982 3988 577 687 782 104 596 0
ER26987 3989 3989 578 688 783 119 596 0
ER26988 3990 3991 578 689 784 149 597 0
ER26989 3992 3992 578 722 749 99 597 0
ER27744 5446 5446 865 732 892 86 - 0
ER27745 5447 5453 866 733 893 104 617 100
ER27746 5454 5454 866 734 894 119 617 100
ER27759 5467 5467 869 735 895 86 - 0
ER27760 5468 5474 869 736 896 104 618 101
ER27761 5475 5475 870 737 897 119 618 101
ER27911 5751 5757 906 738 898 157 170 0
ER27932 5833 5838 912 739 899 198 598 0
ER27934 5840 5845 912 740 900 199 600 0
ER27936 5847 5852 913 741 901 199 601 0
ER27938 5854 5859 913 742 902 199 602 0
ER27941 5868 5874 914 743 903 157 171 0
ER27945 5884 5889 915 744 904 198 619 0
ER27947 5891 5896 916 745 905 199 620 0
ER27949 5898 5903 916 746 906 199 621 0
ER27951 5905 5910 917 747 907 199 622 0
ER27960 5940 5945 919 748 908 199 604 0
ER27962 5947 5952 919 749 909 199 606 0
ER27964 5954 5959 919 750 910 199 607 0
ER27966 5961 5966 920 751 911 199 608 0
ER27988 6038 6043 924 752 912 199 623 0
ER28007 6114 6119 928 753 913 200 624 0
ER28016 6149 6154 931 754 914 199 625 0
ER28018 6156 6161 931 755 915 199 626 0
"""),
    ),
    2007: Wave(
        wave=2007,
        setup='family/2007/FAM2007ER.sps',
        setup_sha256='4c8bd5b1d7bdce8a9d596e191f2791004ceb3413bf0b88c68cadccd33277977d',
        codebook='family/2007/FAM2007ER_codebook.pdf',
        codebook_sha256='d92bc05151cf1b77513e4520578402305d356a669c7998f10f91ad48ac66c89e',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            "G reports for 2006 retain their original periods alongside generated annual income. Rent, interest and dividends can include the spouse's share. Trust income includes royalties.",
            'R25 and R29 record family pension and VA receipt in 2005, with reported amounts and time units.',
            'G37 uses a single response for VA receipt and type.',
            'Head annuities include IRAs. Wife and other family members have combined pension and annuity amounts. VA income can include disability or GI Bill payments.',
            'W43 and W44 combine private annuity and IRA additions since January 2005. W48 and W49 combine pension, annuity and IRA cash-outs for the same interval.',
            'P52 records multiple status mentions. Receiving now is one of its answers. Keep P47–49 and P63–65 separate even if a person answers both. Do not infer access or vesting from an eligibility age.',
            'P45 covers earlier inclusion in a former employer plan. Current plan types use 1 formula, 3 both and 5 account. Previous plan types use 1 A (formula), 2 B (account) and 3 both.',
            'The exit amount asks what one could take on leaving this employer. It does not establish in-service withdrawal rights.',
            'W threshold answers refer to the associated flow interval. Keep them separate from amounts. P48 code 1 means withdrawal. P64 code 1 means transfer to a new employer.',
        ),
        absent=(
            'head_iras',
            'head_iras_receipt',
            'head_iras_reported',
            'head_iras_period',
            'wife_iras',
            'wife_iras_receipt',
            'wife_iras_reported',
            'wife_iras_period',
            'wife_retirement_pensions',
            'wife_retirement_pensions_receipt',
            'wife_retirement_pensions_reported',
            'wife_retirement_pensions_period',
            'wife_annuities',
            'wife_annuities_receipt',
            'wife_annuities_reported',
            'wife_annuities_period',
            'wife_other_retirement',
            'wife_other_retirement_receipt',
            'wife_other_retirement_reported',
            'wife_other_retirement_period',
            'wife_va_pension',
            'wife_va_pension_receipt',
            'wife_va_pension_reported',
            'wife_va_pension_period',
            'family_ira_addition',
            'family_annuity_addition',
            'family_pension_cashout',
            'family_annuity_cashout',
            'family_ira_cashout',
            'head_royalties',
            'wife_royalties',
            'ofum_retirement_pensions',
            'ofum_annuities',
            'ofum_iras',
            'head_access_before_retirement',
            'head_second_balance',
            'wife_access_before_retirement',
            'wife_second_balance',
            'family_rmd_identifier',
        ),
        items=_fields(r"""
ER36002 2 6 3 756 916 77 - 0
ER37001 2051 2051 301 700 917 89 - 0
ER37002 2052 2057 302 289 291 116 627 0
ER37003 2058 2058 302 290 292 112 628 0
ER37018 2073 2073 305 701 918 89 - 0
ER37019 2074 2079 305 292 294 101 629 0
ER37020 2080 2080 305 293 295 112 629 0
ER37035 2095 2095 309 702 919 89 - 0
ER37036 2096 2101 309 295 814 101 630 0
ER37037 2102 2102 309 296 298 112 630 0
ER37052 2117 2117 312 297 920 89 - 0
ER37053 2118 2123 312 703 816 101 631 0
ER37054 2124 2124 313 299 301 112 632 0
ER37118 2203 2203 327 704 921 117 - 0
ER37119 2204 2209 327 318 320 101 633 0
ER37120 2210 2210 327 319 321 119 634 0
ER37134 2224 2224 330 705 922 89 - 0
ER37135 2225 2230 330 429 819 101 635 0
ER37136 2231 2231 331 430 820 202 635 0
ER37150 2245 2245 334 706 923 86 - 0
ER37151 2246 2251 334 336 881 101 636 0
ER37152 2252 2252 335 337 882 120 636 0
ER37166 2266 2266 338 707 924 86 - 0
ER37167 2267 2272 338 351 353 101 637 0
ER37168 2273 2273 338 352 354 119 637 0
ER37334 2490 2490 377 726 925 99 638 0
ER37335 2491 2496 377 709 824 116 639 0
ER37336 2497 2497 378 710 825 112 640 0
ER37351 2512 2512 381 727 926 99 638 0
ER37352 2513 2518 381 367 827 101 641 0
ER37353 2519 2519 382 368 828 119 641 0
ER37368 2534 2534 385 728 927 99 638 0
ER37369 2535 2540 385 370 830 101 642 0
ER37370 2541 2541 385 371 831 119 642 0
ER37385 2556 2556 389 729 928 99 638 0
ER37386 2557 2562 389 373 833 101 643 0
ER37387 2563 2563 389 374 834 119 643 0
ER37466 2662 2662 410 714 929 99 638 0
ER37467 2663 2668 410 433 836 101 644 0
ER37468 2669 2669 410 434 889 119 645 0
ER37573 2868 2873 441 715 838 101 441 0
ER37574 2874 2874 442 716 839 112 441 0
ER37600 2916 2921 449 717 840 101 442 0
ER37601 2922 2922 449 718 841 112 442 0
ER37625 2962 2962 456 693 930 86 - 0
ER37626 2963 2971 457 757 533 121 222 0
ER37627 2972 2972 457 437 534 99 223 0
ER37628 2973 2973 457 438 535 99 646 0
ER37629 2974 2974 457 439 536 99 647 0
ER37630 2975 2975 458 695 931 86 - 0
ER37631 2976 2984 458 758 538 121 226 0
ER37632 2985 2985 458 442 539 99 227 0
ER37633 2986 2986 458 443 540 99 648 0
ER37634 2987 2987 459 444 541 99 649 0
ER37635 2988 2988 459 445 542 99 650 0
ER37739 3230 3230 489 446 844 99 448 0
ER37742 3237 3237 490 447 544 99 651 0
ER37743 3238 3240 490 448 545 203 652 0
ER37744 3241 3241 490 449 546 99 653 0
ER37745 3242 3244 491 450 547 204 654 0
ER37746 3245 3245 491 451 548 99 653 0
ER37747 3246 3246 491 452 549 99 655 0
ER37748 3247 3253 492 453 550 124 656 0
ER37749 3254 3254 492 454 551 112 656 0
ER37750 3255 3257 492 455 552 176 657 0
ER37751 3258 3258 493 456 553 99 658 0
ER37752 3259 3265 493 457 554 205 659 0
ER37753 3266 3266 493 458 555 112 659 0
ER37754 3267 3269 494 459 556 206 660 0
ER37755 3270 3270 494 460 557 126 653 0
ER37756 3271 3271 494 461 558 99 661 0
ER37757 3272 3278 495 462 559 104 662 0
ER37758 3279 3279 495 463 560 112 662 0
ER37759 3280 3282 496 464 561 207 663 0
ER37760 3283 3285 496 465 562 178 664 0
ER37761 3286 3294 496 466 563 121 665 0
ER37767 3300 3308 499 467 564 121 666 0
ER37768 3309 3309 499 468 565 112 666 0
ER37769 3310 3312 499 469 566 125 667 0
ER37771 3314 3314 500 470 567 128 668 0
ER37772 3315 3317 501 471 568 178 669 0
ER37773 3318 3320 501 472 569 179 670 0
ER37774 3321 3323 501 473 570 178 671 0
ER37775 3324 3326 502 474 571 208 671 0
ER37776 3327 3327 502 475 572 99 672 0
ER37777 3328 3328 503 476 573 128 673 0
ER37778 3329 3331 503 477 574 178 674 0
ER37779 3332 3334 503 478 575 209 675 0
ER37780 3335 3337 504 479 576 178 676 0
ER37781 3338 3340 504 480 577 210 676 0
ER37782 3341 3343 505 481 578 181 653 0
ER37783 3344 3344 505 482 579 99 653 0
ER37784 3345 3351 505 483 580 104 677 0
ER37785 3352 3352 506 484 581 112 677 0
ER37786 3353 3355 506 485 582 125 678 0
ER37787 3356 3364 506 486 583 121 679 0
ER37802 3391 3391 511 487 584 99 448 0
ER37803 3392 3392 512 488 585 99 477 0
ER37804 3393 3399 512 489 586 104 478 0
ER37805 3400 3400 512 490 587 112 478 0
ER37806 3401 3403 513 491 588 125 479 0
ER37807 3404 3404 513 492 589 99 262 0
ER37808 3405 3405 513 493 590 137 263 0
ER37809 3406 3413 513 494 591 138 680 0
ER37814 3418 3418 515 495 592 139 681 0
ER37815 3419 3426 515 496 593 138 682 0
ER37820 3431 3432 517 497 845 182 683 0
ER37821 3433 3439 517 498 595 104 683 0
ER37822 3440 3440 518 499 596 119 683 0
ER37827 3445 3445 519 500 846 141 268 0
ER37828 3446 3446 520 501 598 142 269 0
ER37829 3447 3447 520 502 599 142 482 0
ER37830 3448 3448 520 503 600 142 483 0
ER37831 3449 3449 521 504 601 142 484 0
ER37832 3450 3450 521 505 602 142 485 0
ER37833 3451 3452 522 506 603 183 274 0
ER37834 3453 3456 522 507 604 211 274 0
ER37835 3457 3463 523 508 605 104 274 0
ER37836 3464 3464 523 509 606 119 274 0
ER37843 3471 3477 525 510 607 104 275 0
ER37848 3482 3482 526 511 847 145 275 0
ER37849 3483 3483 527 512 609 146 276 0
ER37850 3484 3484 527 513 610 146 486 0
ER37851 3485 3485 527 514 611 146 487 0
ER37852 3486 3486 528 515 612 146 488 0
ER37853 3487 3487 528 516 613 146 489 0
ER37854 3488 3494 528 517 614 104 281 0
ER37860 3501 3502 530 518 848 147 282 0
ER37861 3503 3508 530 519 616 101 283 0
ER37862 3509 3509 531 520 617 119 283 0
ER37863 3510 3512 531 521 618 125 284 0
ER37864 3513 3520 531 522 619 138 285 0
ER37869 3525 3531 533 523 849 104 490 0
ER37874 3536 3536 534 524 621 148 491 0
ER37875 3537 3544 535 525 622 138 684 0
ER37880 3549 3550 536 526 623 140 685 0
ER37881 3551 3557 537 527 624 104 685 0
ER37882 3558 3558 537 528 625 119 685 0
ER37887 3563 3564 539 529 626 149 494 0
ER37888 3565 3565 539 530 627 99 494 0
ER37889 3566 3566 539 531 628 137 495 0
ER37890 3567 3574 539 532 629 138 686 0
ER37895 3579 3579 541 533 630 139 687 0
ER37896 3580 3587 541 534 631 138 688 0
ER37901 3592 3593 543 535 632 140 689 0
ER37902 3594 3600 543 536 850 104 689 0
ER37903 3601 3601 544 537 851 119 689 0
ER37908 3606 3606 546 538 852 141 500 0
ER37909 3607 3607 546 539 636 142 501 0
ER37910 3608 3608 546 540 637 142 502 0
ER37911 3609 3609 547 541 638 142 503 0
ER37912 3610 3610 547 542 807 142 504 0
ER37913 3611 3611 548 543 640 142 505 0
ER37914 3612 3613 548 544 641 150 506 0
ER37915 3614 3617 549 545 642 211 506 0
ER37916 3618 3624 549 546 643 104 506 0
ER37917 3625 3625 549 547 644 119 506 0
ER37924 3632 3638 551 548 645 104 507 0
ER37929 3643 3643 553 549 853 145 507 0
ER37930 3644 3644 553 550 647 146 508 0
ER37931 3645 3645 554 551 648 146 509 0
ER37932 3646 3646 554 552 649 146 510 0
ER37933 3647 3647 554 553 650 146 511 0
ER37934 3648 3648 555 554 651 146 512 0
ER37935 3649 3655 555 555 652 104 513 0
ER37941 3662 3663 557 556 854 147 514 0
ER37942 3664 3669 557 557 654 101 515 0
ER37943 3670 3670 558 558 655 119 515 0
ER37944 3671 3673 558 559 656 125 516 0
ER37945 3674 3681 558 560 657 138 517 0
ER37950 3686 3692 560 561 855 104 518 0
ER37955 3697 3697 562 562 659 148 519 0
ER37956 3698 3705 562 563 660 138 690 0
ER37961 3710 3711 564 564 661 182 691 0
ER37962 3712 3718 564 565 856 104 691 0
ER37963 3719 3719 564 566 663 119 691 0
ER37968 3724 3725 566 567 664 149 522 0
ER37969 3726 3726 566 721 627 99 522 0
ER37971 3728 3728 567 568 857 99 523 0
ER37974 3735 3735 568 569 666 99 692 0
ER37975 3736 3738 568 570 667 212 693 0
ER37976 3739 3739 569 571 668 99 694 0
ER37977 3740 3742 569 572 669 204 695 0
ER37978 3743 3743 569 573 670 99 694 0
ER37979 3744 3744 570 574 671 99 696 0
ER37980 3745 3751 570 575 672 124 697 0
ER37981 3752 3752 570 576 673 112 697 0
ER37982 3753 3755 571 577 674 176 698 0
ER37983 3756 3756 571 578 675 99 699 0
ER37984 3757 3763 571 579 676 124 700 0
ER37985 3764 3764 572 580 677 112 700 0
ER37986 3765 3767 572 581 678 213 701 0
ER37987 3768 3768 572 582 679 126 694 0
ER37988 3769 3769 573 583 680 99 702 0
ER37989 3770 3776 573 584 681 104 703 0
ER37990 3777 3777 574 585 682 112 703 0
ER37991 3778 3780 574 586 683 176 704 0
ER37992 3781 3783 574 587 684 178 705 0
ER37993 3784 3792 575 588 685 121 706 0
ER37999 3798 3806 577 589 686 121 707 0
ER38000 3807 3807 577 590 687 112 707 0
ER38001 3808 3810 578 591 688 125 708 0
ER38003 3812 3812 579 592 689 128 709 0
ER38004 3813 3815 579 593 690 178 710 0
ER38005 3816 3818 579 594 691 179 711 0
ER38006 3819 3821 580 595 692 178 712 0
ER38007 3822 3824 580 596 693 214 712 0
ER38008 3825 3825 581 597 694 99 713 0
ER38009 3826 3826 581 598 695 128 714 0
ER38010 3827 3829 581 599 696 178 715 0
ER38011 3830 3832 582 600 697 215 716 0
ER38012 3833 3835 582 601 698 178 717 0
ER38013 3836 3838 583 602 699 216 717 0
ER38014 3839 3841 583 603 700 181 694 0
ER38015 3842 3842 584 604 701 99 694 0
ER38016 3843 3849 584 605 702 104 718 0
ER38017 3850 3850 584 606 703 112 719 0
ER38018 3851 3853 585 607 704 125 720 0
ER38019 3854 3862 585 608 705 121 721 0
ER38034 3889 3889 590 609 706 99 523 0
ER38035 3890 3890 590 610 707 99 552 0
ER38036 3891 3897 591 611 708 104 553 0
ER38037 3898 3898 591 612 709 112 553 0
ER38038 3899 3901 591 613 710 125 554 0
ER38039 3902 3902 592 614 711 99 345 0
ER38040 3903 3903 592 615 712 137 346 0
ER38041 3904 3911 592 616 713 138 722 0
ER38046 3916 3916 594 617 714 139 723 0
ER38047 3917 3924 594 618 715 138 724 0
ER38052 3929 3930 596 619 858 182 725 0
ER38053 3931 3937 596 620 932 104 725 0
ER38054 3938 3938 596 621 933 119 725 0
ER38059 3943 3943 598 622 861 141 351 0
ER38060 3944 3944 599 623 720 142 352 0
ER38061 3945 3945 599 624 721 142 557 0
ER38062 3946 3946 599 625 722 142 558 0
ER38063 3947 3947 600 626 723 142 559 0
ER38064 3948 3948 600 627 724 142 560 0
ER38065 3949 3950 601 628 725 150 357 0
ER38066 3951 3954 601 629 726 211 357 0
ER38067 3955 3961 602 630 727 104 357 0
ER38068 3962 3962 602 631 728 119 357 0
ER38075 3969 3975 604 632 729 104 358 0
ER38080 3980 3980 605 633 862 145 358 0
ER38081 3981 3981 606 634 731 146 359 0
ER38082 3982 3982 606 635 732 146 561 0
ER38083 3983 3983 606 636 733 146 562 0
ER38084 3984 3984 607 637 734 146 563 0
ER38085 3985 3985 607 638 735 146 564 0
ER38086 3986 3992 607 639 736 104 364 0
ER38092 3999 4000 609 640 737 147 365 0
ER38093 4001 4006 609 641 738 101 366 0
ER38094 4007 4007 610 642 739 119 366 0
ER38095 4008 4010 610 643 740 125 367 0
ER38096 4011 4018 610 644 741 138 368 0
ER38101 4023 4029 612 645 742 104 565 0
ER38106 4034 4034 614 646 743 148 566 0
ER38107 4035 4042 614 647 744 138 567 0
ER38112 4047 4048 616 648 863 182 568 0
ER38113 4049 4055 616 649 864 104 568 0
ER38114 4056 4056 616 650 747 119 568 0
ER38119 4061 4062 618 651 748 149 569 0
ER38120 4063 4063 618 652 749 99 569 0
ER38121 4064 4064 619 653 750 137 570 0
ER38122 4065 4072 619 654 751 138 726 0
ER38127 4077 4077 621 655 752 139 727 0
ER38128 4078 4085 621 656 753 138 728 0
ER38133 4090 4091 623 657 865 140 729 0
ER38134 4092 4098 623 658 866 104 729 0
ER38135 4099 4099 623 659 718 119 729 0
ER38140 4104 4104 625 660 867 141 575 0
ER38141 4105 4105 626 661 756 142 576 0
ER38142 4106 4106 626 662 757 142 577 0
ER38143 4107 4107 626 663 758 142 578 0
ER38144 4108 4108 627 664 759 142 579 0
ER38145 4109 4109 627 665 760 142 580 0
ER38146 4110 4111 628 666 761 150 581 0
ER38147 4112 4115 628 667 762 194 581 0
ER38148 4116 4122 629 668 763 104 581 0
ER38149 4123 4123 629 669 764 119 581 0
ER38156 4130 4136 631 670 765 104 582 0
ER38161 4141 4141 633 671 868 145 582 0
ER38162 4142 4142 633 672 767 146 583 0
ER38163 4143 4143 633 673 768 146 584 0
ER38164 4144 4144 634 674 769 146 585 0
ER38165 4145 4145 634 675 770 146 586 0
ER38166 4146 4146 634 676 771 146 587 0
ER38167 4147 4153 635 677 772 104 588 0
ER38173 4160 4161 637 678 869 147 589 0
ER38174 4162 4167 637 679 774 101 590 0
ER38175 4168 4168 637 680 775 119 590 0
ER38176 4169 4171 638 681 776 125 591 0
ER38177 4172 4179 638 682 777 138 592 0
ER38182 4184 4190 640 683 778 104 593 0
ER38187 4195 4195 641 684 779 148 594 0
ER38188 4196 4203 642 685 780 138 595 0
ER38193 4208 4209 643 686 870 182 730 0
ER38194 4210 4216 644 687 934 104 596 0
ER38195 4217 4217 644 688 935 119 596 0
ER38200 4222 4223 646 689 784 149 597 0
ER38201 4224 4224 646 722 749 99 597 0
ER40719 7408 7408 1491 732 936 86 - 0
ER40720 7409 7415 1491 733 937 104 731 102
ER40721 7416 7416 1491 734 938 119 731 102
ER40734 7429 7429 1494 735 939 86 - 0
ER40735 7430 7436 1495 736 940 104 732 103
ER40736 7437 7437 1495 737 941 188 732 103
ER40901 7735 7741 1536 759 942 157 170 0
ER40922 7817 7822 1541 760 943 198 627 0
ER40924 7824 7829 1542 761 944 199 629 0
ER40926 7831 7836 1542 762 945 199 630 0
ER40928 7838 7843 1543 763 946 199 631 0
ER40931 7852 7858 1543 764 947 157 171 0
ER40935 7868 7873 1544 765 948 198 733 0
ER40937 7875 7880 1545 766 949 199 734 0
ER40939 7882 7887 1545 767 950 199 735 0
ER40941 7889 7894 1546 768 951 199 736 0
ER40950 7924 7929 1548 769 952 199 633 0
ER40952 7931 7936 1548 770 953 199 635 0
ER40954 7938 7943 1549 771 954 199 636 0
ER40956 7945 7950 1549 772 955 199 637 0
ER40978 8022 8027 1553 773 956 199 737 0
ER40997 8098 8103 1557 774 957 217 624 0
ER41006 8133 8138 1560 775 958 199 625 0
ER41008 8140 8145 1560 776 959 199 626 0
"""),
    ),
    2009: Wave(
        wave=2009,
        setup='family/2009/FAM2009ER.sps',
        setup_sha256='4faa45e30b5a4719a3fa12f9d5d48568f644f315457ee3eed3e4ff8872459e4c',
        codebook='family/2009/FAM2009ER_codebook.pdf',
        codebook_sha256='2639c0cad9d5b6e1a08eae57c578d9698a249ed331475b79df525a0caa7c4c6b',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            "G reports for 2008 retain their original periods alongside generated annual income. Rent, interest and dividends can include the spouse's share. Trust income includes royalties.",
            'R25 includes annuities in family retirement receipt for 2007. R29 covers VA receipt. Neither has a corresponding R amount.',
            'G37 uses a single response for VA receipt and type.',
            'Head annuities include IRAs. Wife and other family members have combined pension and annuity amounts. VA income can include disability or GI Bill payments.',
            'W43 and W44 combine private annuity and IRA additions since January 2007. W48 and W49 combine pension, annuity and IRA cash-outs for the same interval.',
            'P52 records multiple status mentions. Receiving now is one of its answers. Keep P47–49 and P63–65 separate even if a person answers both. Do not infer access or vesting from an eligibility age.',
            'P45 covers earlier inclusion in a former employer plan. Current plan types use 1 formula, 3 both and 5 account. Previous plan types use 1 A (formula), 2 B (account) and 3 both.',
            'The exit amount asks what one could take on leaving this employer. It does not establish in-service withdrawal rights.',
            'W threshold answers refer to the associated flow interval. Keep them separate from amounts. P48 code 1 means withdrawal. P64 code 1 means transfer to a new employer.',
        ),
        absent=(
            'head_iras',
            'head_iras_receipt',
            'head_iras_reported',
            'head_iras_period',
            'wife_iras',
            'wife_iras_receipt',
            'wife_iras_reported',
            'wife_iras_period',
            'wife_retirement_pensions',
            'wife_retirement_pensions_receipt',
            'wife_retirement_pensions_reported',
            'wife_retirement_pensions_period',
            'wife_annuities',
            'wife_annuities_receipt',
            'wife_annuities_reported',
            'wife_annuities_period',
            'wife_other_retirement',
            'wife_other_retirement_receipt',
            'wife_other_retirement_reported',
            'wife_other_retirement_period',
            'wife_va_pension',
            'wife_va_pension_receipt',
            'wife_va_pension_reported',
            'wife_va_pension_period',
            'family_ira_addition',
            'family_annuity_addition',
            'family_pension_cashout',
            'family_annuity_cashout',
            'family_ira_cashout',
            'head_royalties',
            'wife_royalties',
            'ofum_retirement_pensions',
            'ofum_annuities',
            'ofum_iras',
            'head_access_before_retirement',
            'head_second_balance',
            'wife_access_before_retirement',
            'wife_second_balance',
            'family_rmd_identifier',
        ),
        items=_fields(r"""
ER42002 2 6 2 777 960 77 - 0
ER42992 2027 2027 322 700 961 86 - 0
ER42993 2028 2033 323 289 291 116 738 104
ER42994 2034 2034 323 290 292 112 739 104
ER43009 2049 2049 326 701 962 86 - 0
ER43010 2050 2055 326 292 294 101 740 105
ER43011 2056 2056 326 293 295 112 740 105
ER43026 2071 2071 330 702 963 86 - 0
ER43027 2072 2077 330 295 814 101 741 106
ER43028 2078 2078 330 296 298 112 741 106
ER43043 2093 2093 333 297 964 86 - 0
ER43044 2094 2099 334 703 816 101 742 107
ER43045 2100 2100 334 299 301 112 743 107
ER43109 2179 2179 349 704 965 117 - 0
ER43110 2180 2185 349 318 320 101 744 108
ER43111 2186 2186 349 319 321 119 745 108
ER43125 2200 2200 352 705 966 86 - 0
ER43126 2201 2206 352 429 819 101 746 109
ER43127 2207 2207 352 430 820 119 746 109
ER43141 2221 2221 356 706 967 86 - 0
ER43142 2222 2227 356 336 968 101 747 110
ER43143 2228 2228 356 337 969 120 747 110
ER43157 2242 2242 359 707 970 86 - 0
ER43158 2243 2248 360 351 353 101 748 111
ER43159 2249 2249 360 352 354 119 748 111
ER43325 2466 2466 401 726 971 99 749 112
ER43326 2467 2472 401 709 824 116 750 113
ER43327 2473 2473 402 710 825 112 750 113
ER43342 2488 2488 405 727 972 99 749 112
ER43343 2489 2494 406 367 827 101 751 114
ER43344 2495 2495 406 368 828 119 751 114
ER43359 2510 2510 410 728 973 99 749 112
ER43360 2511 2516 410 370 830 101 752 115
ER43361 2517 2517 410 371 831 119 752 115
ER43376 2532 2532 414 729 974 99 749 112
ER43377 2533 2538 414 373 975 101 753 116
ER43378 2539 2539 414 374 976 119 753 116
ER43457 2638 2638 436 714 977 99 754 112
ER43458 2639 2644 436 433 836 101 755 117
ER43459 2645 2645 436 434 889 119 755 117
ER43564 2844 2849 470 715 838 101 756 118
ER43565 2850 2850 470 716 839 112 757 119
ER43591 2892 2897 479 717 840 101 758 120
ER43592 2898 2898 479 718 841 112 759 121
ER43616 2938 2938 487 778 978 86 - 0
ER43617 2939 2947 487 779 533 121 760 122
ER43618 2948 2948 488 437 534 99 761 122
ER43619 2949 2949 488 438 535 99 762 123
ER43620 2950 2950 488 439 536 99 763 123
ER43621 2951 2951 489 695 979 86 - 0
ER43622 2952 2960 489 780 538 121 764 124
ER43623 2961 2961 489 442 539 99 765 124
ER43624 2962 2962 489 443 540 99 766 125
ER43625 2963 2963 490 444 541 99 767 126
ER43626 2964 2964 490 445 542 99 768 125
ER43712 3187 3187 517 446 844 99 448 0
ER43715 3194 3194 518 447 544 99 769 0
ER43716 3195 3197 518 448 545 219 770 0
ER43717 3198 3198 519 449 546 99 771 0
ER43718 3199 3200 519 450 547 220 772 0
ER43719 3201 3201 519 451 548 99 771 0
ER43720 3202 3202 520 452 549 99 773 0
ER43721 3203 3209 520 453 550 124 774 0
ER43722 3210 3210 520 454 551 112 774 0
ER43723 3211 3213 521 455 552 176 775 0
ER43724 3214 3214 521 456 553 99 776 0
ER43725 3215 3221 521 457 554 205 777 0
ER43726 3222 3222 521 458 555 112 777 0
ER43727 3223 3225 522 459 556 125 778 0
ER43728 3226 3226 522 460 557 126 771 0
ER43729 3227 3227 523 461 558 99 779 0
ER43730 3228 3234 523 462 559 104 780 0
ER43731 3235 3235 523 463 560 112 780 0
ER43732 3236 3238 524 464 561 176 781 0
ER43733 3239 3241 524 465 562 178 782 0
ER43734 3242 3250 524 466 563 121 783 0
ER43740 3256 3264 527 467 564 121 784 0
ER43741 3265 3265 527 468 565 112 784 0
ER43742 3266 3268 527 469 566 125 785 0
ER43744 3270 3270 528 470 567 128 786 0
ER43745 3271 3273 529 471 568 178 787 0
ER43746 3274 3276 529 472 569 179 788 0
ER43747 3277 3279 529 473 570 178 789 0
ER43748 3280 3282 530 474 571 179 789 0
ER43749 3283 3283 530 475 572 99 790 0
ER43750 3284 3284 531 476 573 128 791 0
ER43751 3285 3287 531 477 574 178 792 0
ER43752 3288 3289 531 478 575 221 793 0
ER43753 3290 3292 532 479 576 178 794 0
ER43754 3293 3295 532 480 577 180 794 0
ER43755 3296 3298 533 481 578 181 771 0
ER43756 3299 3299 533 482 579 99 771 0
ER43757 3300 3306 533 483 580 104 795 0
ER43758 3307 3307 534 484 581 112 795 0
ER43759 3308 3310 534 485 582 125 796 0
ER43760 3311 3319 534 486 583 121 797 0
ER43775 3346 3346 539 487 584 99 448 0
ER43776 3347 3347 540 488 585 99 477 0
ER43777 3348 3354 540 489 586 104 478 0
ER43778 3355 3355 540 490 587 112 478 0
ER43779 3356 3358 541 491 588 125 479 0
ER43780 3359 3359 541 492 589 99 262 0
ER43781 3360 3360 541 493 590 137 263 0
ER43782 3361 3368 541 494 591 138 798 0
ER43787 3373 3373 543 495 592 139 799 0
ER43788 3374 3381 543 496 593 138 800 0
ER43793 3386 3387 545 497 845 182 801 0
ER43794 3388 3394 545 498 595 104 801 0
ER43795 3395 3395 546 499 596 119 801 0
ER43800 3400 3400 547 500 846 141 268 0
ER43801 3401 3401 548 501 598 142 269 0
ER43802 3402 3402 548 502 599 142 482 0
ER43803 3403 3403 548 503 600 142 483 0
ER43804 3404 3404 549 504 601 142 484 0
ER43805 3405 3405 549 505 602 142 485 0
ER43806 3406 3407 550 506 603 183 274 0
ER43807 3408 3411 550 507 604 222 274 0
ER43808 3412 3418 551 508 605 104 274 0
ER43809 3419 3419 551 509 606 119 274 0
ER43816 3426 3432 553 510 607 104 275 0
ER43821 3437 3437 554 511 847 145 275 0
ER43822 3438 3438 555 512 609 146 276 0
ER43823 3439 3439 555 513 610 146 486 0
ER43824 3440 3440 555 514 611 146 487 0
ER43825 3441 3441 556 515 612 146 488 0
ER43826 3442 3442 556 516 613 146 489 0
ER43827 3443 3449 556 517 614 104 281 0
ER43833 3456 3457 558 518 848 147 282 0
ER43834 3458 3463 558 519 616 101 283 0
ER43835 3464 3464 559 520 617 119 283 0
ER43836 3465 3467 559 521 618 125 284 0
ER43837 3468 3475 559 522 619 138 285 0
ER43842 3480 3486 561 523 849 104 490 0
ER43847 3491 3491 562 524 621 148 491 0
ER43848 3492 3499 563 525 622 138 802 0
ER43853 3504 3505 564 526 623 140 803 0
ER43854 3506 3512 565 527 624 104 803 0
ER43855 3513 3513 565 528 625 119 803 0
ER43860 3518 3519 567 529 626 149 494 0
ER43861 3520 3520 567 530 627 99 494 0
ER43862 3521 3521 567 531 628 137 495 0
ER43863 3522 3529 567 532 629 138 804 0
ER43868 3534 3534 569 533 630 139 805 0
ER43869 3535 3542 569 534 631 138 806 0
ER43874 3547 3548 571 535 632 140 807 0
ER43875 3549 3555 571 536 850 104 807 0
ER43876 3556 3556 572 537 851 119 807 0
ER43881 3561 3561 574 538 852 141 500 0
ER43882 3562 3562 574 539 636 142 501 0
ER43883 3563 3563 574 540 637 142 502 0
ER43884 3564 3564 575 541 638 142 503 0
ER43885 3565 3565 575 542 807 142 504 0
ER43886 3566 3566 576 543 640 142 505 0
ER43887 3567 3568 576 544 641 150 506 0
ER43888 3569 3572 577 545 642 222 506 0
ER43889 3573 3579 577 546 643 104 506 0
ER43890 3580 3580 577 547 644 119 506 0
ER43897 3587 3593 579 548 645 104 507 0
ER43902 3598 3598 581 549 853 145 507 0
ER43903 3599 3599 581 550 647 146 508 0
ER43904 3600 3600 582 551 648 146 509 0
ER43905 3601 3601 582 552 649 146 510 0
ER43906 3602 3602 582 553 650 146 511 0
ER43907 3603 3603 583 554 651 146 512 0
ER43908 3604 3610 583 555 652 104 513 0
ER43914 3617 3618 585 556 854 147 514 0
ER43915 3619 3624 585 557 654 101 515 0
ER43916 3625 3625 586 558 655 119 515 0
ER43917 3626 3628 586 559 656 125 516 0
ER43918 3629 3636 586 560 657 138 517 0
ER43923 3641 3647 588 561 855 104 518 0
ER43928 3652 3652 590 562 659 148 519 0
ER43929 3653 3660 590 563 660 138 808 0
ER43934 3665 3666 592 564 661 182 809 0
ER43935 3667 3673 592 565 856 104 809 0
ER43936 3674 3674 592 566 663 119 809 0
ER43941 3679 3680 594 567 664 149 522 0
ER43942 3681 3681 594 721 627 99 522 0
ER43944 3683 3683 595 568 857 99 810 127
ER43947 3690 3690 596 569 666 99 811 127
ER43948 3691 3693 596 570 667 219 812 127
ER43949 3694 3694 597 571 668 99 813 127
ER43950 3695 3696 597 572 669 220 814 127
ER43951 3697 3697 597 573 670 99 813 127
ER43952 3698 3698 598 574 671 99 815 127
ER43953 3699 3705 598 575 672 124 816 127
ER43954 3706 3706 598 576 673 112 816 127
ER43955 3707 3709 599 577 674 176 817 127
ER43956 3710 3710 599 578 675 99 818 127
ER43957 3711 3717 599 579 676 124 819 127
ER43958 3718 3718 600 580 677 112 819 127
ER43959 3719 3721 600 581 678 125 820 127
ER43960 3722 3722 601 582 679 126 813 127
ER43961 3723 3723 601 583 680 99 821 127
ER43962 3724 3730 601 584 681 104 822 127
ER43963 3731 3731 602 585 682 112 822 127
ER43964 3732 3734 602 586 683 223 823 127
ER43965 3735 3737 603 587 684 178 824 127
ER43966 3738 3746 603 588 685 121 825 127
ER43972 3752 3760 605 589 686 121 826 127
ER43973 3761 3761 606 590 687 112 826 127
ER43974 3762 3764 606 591 688 125 827 127
ER43976 3766 3766 607 592 689 128 828 127
ER43977 3767 3769 607 593 690 178 829 127
ER43978 3770 3772 608 594 691 179 830 127
ER43979 3773 3775 608 595 692 178 831 127
ER43980 3776 3778 609 596 693 179 831 127
ER43981 3779 3779 609 597 694 99 832 127
ER43982 3780 3780 609 598 695 128 833 127
ER43983 3781 3783 610 599 696 178 834 127
ER43984 3784 3785 610 600 697 221 835 127
ER43985 3786 3788 611 601 698 178 836 127
ER43986 3789 3791 611 602 699 180 836 127
ER43987 3792 3794 611 603 700 181 813 127
ER43988 3795 3795 612 604 701 99 813 127
ER43989 3796 3802 612 605 702 104 837 127
ER43990 3803 3803 612 606 703 112 838 127
ER43991 3804 3806 613 607 704 125 839 127
ER43992 3807 3815 613 608 705 121 840 127
ER44007 3842 3842 618 609 706 99 810 127
ER44008 3843 3843 618 610 707 99 841 127
ER44009 3844 3850 619 611 708 104 842 127
ER44010 3851 3851 619 612 709 112 842 127
ER44011 3852 3854 619 613 710 125 843 127
ER44012 3855 3855 620 614 711 99 844 127
ER44013 3856 3856 620 615 712 137 845 127
ER44014 3857 3864 620 616 713 138 846 127
ER44019 3869 3869 622 617 714 139 847 127
ER44020 3870 3877 622 618 715 138 848 127
ER44025 3882 3883 624 619 858 182 849 127
ER44026 3884 3890 624 620 932 104 849 127
ER44027 3891 3891 624 621 933 119 849 127
ER44032 3896 3896 626 622 861 141 850 127
ER44033 3897 3897 627 623 720 142 851 127
ER44034 3898 3898 627 624 721 142 852 127
ER44035 3899 3899 627 625 722 142 853 127
ER44036 3900 3900 628 626 723 142 854 127
ER44037 3901 3901 628 627 724 142 855 127
ER44038 3902 3903 629 628 725 150 856 127
ER44039 3904 3907 629 629 726 222 856 127
ER44040 3908 3914 630 630 727 104 856 127
ER44041 3915 3915 630 631 728 119 856 127
ER44048 3922 3928 632 632 729 104 857 127
ER44053 3933 3933 633 633 862 145 857 127
ER44054 3934 3934 634 634 731 146 858 127
ER44055 3935 3935 634 635 732 146 859 127
ER44056 3936 3936 634 636 733 146 860 127
ER44057 3937 3937 635 637 734 146 861 127
ER44058 3938 3938 635 638 735 146 862 127
ER44059 3939 3945 636 639 736 104 863 127
ER44065 3952 3953 637 640 737 147 864 127
ER44066 3954 3959 638 641 738 101 865 127
ER44067 3960 3960 638 642 739 119 865 127
ER44068 3961 3963 638 643 740 125 866 127
ER44069 3964 3971 639 644 741 138 867 127
ER44074 3976 3982 640 645 742 104 868 127
ER44079 3987 3987 642 646 743 148 869 127
ER44080 3988 3995 642 647 744 138 870 127
ER44085 4000 4001 644 648 863 182 871 127
ER44086 4002 4008 644 649 864 104 871 127
ER44087 4009 4009 645 650 747 119 871 127
ER44092 4014 4015 646 651 748 149 872 127
ER44093 4016 4016 647 652 749 99 872 127
ER44094 4017 4017 647 653 750 137 873 127
ER44095 4018 4025 647 654 751 138 874 127
ER44100 4030 4030 649 655 752 139 875 127
ER44101 4031 4038 649 656 753 138 876 127
ER44106 4043 4044 651 657 865 140 877 127
ER44107 4045 4051 651 658 866 104 877 127
ER44108 4052 4052 652 659 718 119 877 127
ER44113 4057 4057 654 660 867 141 878 127
ER44114 4058 4058 654 661 756 142 879 127
ER44115 4059 4059 655 662 757 142 880 127
ER44116 4060 4060 655 663 758 142 881 127
ER44117 4061 4061 655 664 759 142 882 127
ER44118 4062 4062 656 665 760 142 883 127
ER44119 4063 4064 656 666 761 150 884 127
ER44120 4065 4068 657 667 762 224 884 127
ER44121 4069 4075 657 668 763 104 884 127
ER44122 4076 4076 658 669 764 119 884 127
ER44129 4083 4089 660 670 765 104 885 127
ER44134 4094 4094 661 671 868 145 885 127
ER44135 4095 4095 662 672 767 146 886 127
ER44136 4096 4096 662 673 768 146 887 127
ER44137 4097 4097 663 674 769 146 888 127
ER44138 4098 4098 663 675 770 146 889 127
ER44139 4099 4099 663 676 771 146 890 127
ER44140 4100 4106 664 677 772 104 891 127
ER44146 4113 4114 666 678 869 147 892 127
ER44147 4115 4120 666 679 774 101 893 127
ER44148 4121 4121 666 680 775 119 893 127
ER44149 4122 4124 667 681 776 125 894 127
ER44150 4125 4132 667 682 777 138 895 127
ER44155 4137 4143 669 683 778 104 896 127
ER44160 4148 4148 670 684 779 148 897 127
ER44161 4149 4156 671 685 780 138 898 127
ER44166 4161 4162 672 686 870 182 899 127
ER44167 4163 4169 673 687 934 104 900 127
ER44168 4170 4170 673 688 935 119 900 127
ER44173 4175 4176 675 689 784 149 901 127
ER44174 4177 4177 675 722 749 99 901 127
ER46688 7323 7323 1577 781 980 86 - 0
ER46689 7324 7324 1577 735 981 86 - 0
ER46809 7529 7535 1608 782 982 157 170 0
ER46830 7611 7616 1613 783 983 198 902 0
ER46832 7618 7623 1614 784 984 199 903 0
ER46834 7625 7630 1614 785 985 199 904 0
ER46836 7632 7637 1615 786 986 199 905 0
ER46839 7646 7652 1615 787 987 157 906 127
ER46843 7662 7667 1617 788 988 198 907 127
ER46845 7669 7674 1617 789 989 199 908 127
ER46847 7676 7681 1618 790 990 199 909 127
ER46849 7683 7688 1618 791 991 199 910 127
ER46858 7718 7723 1620 792 992 199 911 0
ER46860 7725 7730 1621 793 993 199 912 0
ER46862 7732 7737 1621 794 994 199 913 0
ER46864 7739 7744 1621 795 995 199 914 0
ER46886 7816 7821 1626 796 996 199 915 127
ER46905 7892 7897 1630 797 997 217 624 0
ER46914 7927 7932 1633 798 998 199 625 0
ER46916 7934 7939 1633 799 999 199 626 0
"""),
    ),
    2011: Wave(
        wave=2011,
        setup='family/2011/FAM2011ER.sps',
        setup_sha256='6a994d8b65803a515eaa3bf62c74e278dd5943b8b578428ef4fd462d96cba45c',
        codebook='family/2011/FAM2011ER_codebook.pdf',
        codebook_sha256='00c0517569b94efcc7fc6594529a263feb9e3bb9a88efff3becf5b8aaeebdd3c',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            "G reports for 2010 retain their original periods alongside generated annual income. Rent, interest and dividends can include the spouse's share. Trust income includes royalties.",
            'R25 includes annuities in family retirement receipt for 2009. R29 covers VA receipt. Neither has a corresponding R amount.',
            'G37 distinguishes VA types in separate indicators.',
            'Head annuities include IRAs. Wife and other family members have combined pension and annuity amounts. VA income can include disability or GI Bill payments.',
            'W43 and W44 combine private annuity and IRA additions since January 2009. W48 and W49 combine pension, annuity and IRA cash-outs for the same interval.',
            'P52 records multiple status mentions. Receiving now is one of its answers. Keep P47–49 and P63–65 separate even if a person answers both. Do not infer access or vesting from an eligibility age.',
            'Current and former plan types use 1 formula, 5 account and 7 both.',
            'P45 asks about expected benefits from previous employers. P46 supplies both a generic and a second-plan prompt. The numbered labels identify plan slots.',
            'W threshold answers refer to the associated flow interval. Keep them separate from amounts. P48 code 1 means withdrawal. P64 code 1 means transfer to a new employer.',
        ),
        absent=(
            'head_iras',
            'head_iras_receipt',
            'head_iras_reported',
            'head_iras_period',
            'wife_iras',
            'wife_iras_receipt',
            'wife_iras_reported',
            'wife_iras_period',
            'wife_retirement_pensions',
            'wife_retirement_pensions_receipt',
            'wife_retirement_pensions_reported',
            'wife_retirement_pensions_period',
            'wife_annuities',
            'wife_annuities_receipt',
            'wife_annuities_reported',
            'wife_annuities_period',
            'wife_other_retirement',
            'wife_other_retirement_receipt',
            'wife_other_retirement_reported',
            'wife_other_retirement_period',
            'wife_va_pension',
            'wife_va_pension_receipt',
            'wife_va_pension_reported',
            'wife_va_pension_period',
            'family_ira_addition',
            'family_annuity_addition',
            'family_pension_cashout',
            'family_annuity_cashout',
            'family_ira_cashout',
            'head_royalties',
            'wife_royalties',
            'ofum_retirement_pensions',
            'ofum_annuities',
            'ofum_iras',
            'head_access_before_retirement',
            'head_second_balance',
            'head_exit_access_reported',
            'wife_access_before_retirement',
            'wife_second_balance',
            'wife_exit_access_reported',
            'family_rmd_identifier',
        ),
        items=_fields(r"""
ER47302 2 6 3 800 1000 77 - 0
ER48314 2061 2061 356 700 1001 86 - 0
ER48315 2062 2067 356 289 291 116 916 128
ER48316 2068 2068 357 290 292 112 917 129
ER48331 2083 2083 360 701 1002 86 - 0
ER48332 2084 2089 360 292 294 101 918 130
ER48333 2090 2090 361 293 295 112 919 131
ER48348 2105 2105 364 702 1003 86 - 0
ER48349 2106 2111 365 295 814 101 920 132
ER48350 2112 2112 365 296 298 112 921 133
ER48365 2127 2127 369 297 1004 86 - 0
ER48366 2128 2133 369 703 816 101 922 134
ER48367 2134 2134 369 299 301 112 923 135
ER48431 2213 2213 386 801 1005 226 924 0
ER48432 2214 2214 386 802 1006 227 925 0
ER48433 2215 2215 386 803 1007 228 926 0
ER48434 2216 2216 387 804 1008 229 927 0
ER48435 2217 2222 387 318 320 101 928 0
ER48436 2223 2223 387 319 321 119 928 0
ER48450 2237 2237 390 705 1009 86 - 0
ER48451 2238 2243 390 429 819 101 929 136
ER48452 2244 2244 391 430 820 119 929 136
ER48466 2258 2258 394 706 1010 86 - 0
ER48467 2259 2264 395 336 968 101 930 137
ER48468 2265 2265 395 337 969 120 930 137
ER48482 2279 2279 398 707 1011 86 - 0
ER48483 2280 2285 399 351 353 101 931 138
ER48484 2286 2286 399 352 354 119 931 138
ER48650 2503 2503 445 726 1012 99 932 139
ER48651 2504 2509 445 709 824 116 933 140
ER48652 2510 2510 446 710 825 112 933 140
ER48667 2525 2525 450 727 1013 99 932 139
ER48668 2526 2531 450 367 827 101 934 141
ER48669 2532 2532 451 368 828 119 935 141
ER48684 2547 2547 455 728 1014 99 936 139
ER48685 2548 2553 455 370 830 101 937 142
ER48686 2554 2554 456 371 831 119 937 142
ER48701 2569 2569 460 729 1015 99 938 139
ER48702 2570 2575 460 373 975 101 939 143
ER48703 2576 2576 461 374 976 119 939 143
ER48782 2675 2675 486 714 1016 99 938 139
ER48783 2676 2681 486 433 836 101 940 144
ER48784 2682 2682 487 434 889 119 940 144
ER48889 2881 2886 522 715 838 101 941 145
ER48890 2887 2887 522 716 839 112 942 146
ER48916 2929 2934 531 717 840 101 943 147
ER48917 2935 2935 531 718 841 112 944 148
ER48961 3017 3017 545 778 1017 86 - 0
ER48962 3018 3026 545 805 533 121 945 149
ER48963 3027 3027 545 437 534 99 946 149
ER48964 3028 3028 545 438 535 99 947 150
ER48965 3029 3029 546 439 536 99 948 150
ER48966 3030 3030 546 695 1018 86 - 0
ER48967 3031 3039 546 806 538 121 949 151
ER48968 3040 3040 547 442 539 99 950 151
ER48969 3041 3041 547 443 540 99 951 152
ER48970 3042 3042 547 444 541 99 952 153
ER48971 3043 3043 548 445 542 99 953 152
ER49057 3266 3266 578 807 1019 99 954 154
ER49058 3267 3267 578 808 1020 99 955 155
ER49061 3274 3274 579 809 1021 99 955 155
ER49062 3275 3277 580 810 1022 230 955 155
ER49063 3278 3278 580 811 1023 99 956 155
ER49064 3279 3280 581 812 1024 220 957 156
ER49065 3281 3281 581 813 1025 99 956 155
ER49066 3282 3282 581 814 1026 99 958 157
ER49067 3283 3289 582 815 1027 124 959 158
ER49068 3290 3290 582 816 1028 112 959 158
ER49069 3291 3293 583 817 1029 176 960 158
ER49070 3294 3294 583 818 1030 99 961 158
ER49071 3295 3301 584 819 1031 205 962 159
ER49072 3302 3302 584 820 1032 112 962 159
ER49073 3303 3305 585 821 1033 231 963 159
ER49074 3306 3306 585 822 1034 232 956 155
ER49075 3307 3307 586 823 1035 99 964 160
ER49076 3308 3314 586 824 1036 104 965 161
ER49077 3315 3315 587 825 1037 112 965 161
ER49078 3316 3318 587 826 1038 176 966 161
ER49079 3319 3321 588 827 1039 233 967 161
ER49080 3322 3330 588 828 1040 121 968 160
ER49087 3337 3339 592 829 1041 234 969 162
ER49088 3340 3341 592 830 1042 235 970 163
ER49089 3342 3344 593 831 1043 236 969 162
ER49090 3345 3346 593 832 1044 237 971 164
ER49091 3347 3349 594 833 1045 181 972 165
ER49092 3350 3356 594 483 1046 104 973 155
ER49093 3357 3357 595 484 1047 112 973 155
ER49094 3358 3360 595 485 1048 125 974 155
ER49109 3383 3383 602 834 1049 99 975 166
ER49110 3384 3384 603 835 1050 99 976 167
ER49111 3385 3391 603 836 1051 104 977 168
ER49112 3392 3392 603 837 1052 112 977 168
ER49113 3393 3395 604 838 1053 125 978 168
ER49114 3396 3396 604 839 1054 99 979 169
ER49115 3397 3397 605 840 1055 238 980 170
ER49116 3398 3405 605 841 1056 138 981 171
ER49121 3410 3410 607 842 1057 139 982 171
ER49122 3411 3418 607 843 1058 138 983 172
ER49127 3423 3424 610 844 1059 182 984 172
ER49128 3425 3431 610 845 1060 104 985 172
ER49129 3432 3432 611 846 1061 119 985 172
ER49134 3437 3437 613 847 1062 141 986 171
ER49135 3438 3438 614 848 1063 142 987 173
ER49136 3439 3439 614 849 1064 142 988 173
ER49137 3440 3440 615 850 1065 142 989 173
ER49138 3441 3441 615 851 1066 142 990 173
ER49139 3442 3442 616 852 1067 142 991 173
ER49140 3443 3444 616 853 1068 183 992 174
ER49141 3445 3448 617 854 1069 239 992 174
ER49142 3449 3455 617 855 1070 104 992 174
ER49143 3456 3456 618 856 1071 119 992 174
ER49150 3463 3469 621 857 1072 104 993 174
ER49155 3474 3474 623 858 1073 145 993 174
ER49156 3475 3475 623 859 1074 146 994 175
ER49157 3476 3476 624 860 1075 146 486 0
ER49158 3477 3477 624 861 1076 146 995 175
ER49159 3478 3478 625 862 1077 146 996 175
ER49160 3479 3479 625 863 1078 146 997 175
ER49161 3480 3486 626 864 1079 104 998 174
ER49167 3493 3494 628 865 1080 147 999 174
ER49168 3495 3500 629 866 1081 101 1000 174
ER49169 3501 3501 629 867 1082 119 1001 176
ER49170 3502 3504 629 868 1083 125 1002 176
ER49175 3509 3515 632 869 1084 104 1003 174
ER49180 3520 3520 634 870 1085 148 1004 171
ER49181 3521 3528 635 871 1086 138 1005 177
ER49186 3533 3534 637 872 1087 140 1006 178
ER49187 3535 3541 637 873 1088 104 1006 178
ER49188 3542 3542 638 874 1089 119 1006 178
ER49193 3547 3548 640 875 1090 149 1007 179
ER49194 3549 3549 641 876 1091 99 1007 179
ER49195 3550 3550 641 877 1092 238 1008 180
ER49196 3551 3558 642 878 1093 138 1009 181
ER49201 3563 3563 644 879 1094 139 1010 181
ER49202 3564 3571 644 880 1095 138 1011 182
ER49207 3576 3577 646 881 1096 140 1012 183
ER49208 3578 3584 647 882 1097 104 1012 183
ER49209 3585 3585 647 883 1098 119 1012 183
ER49214 3590 3590 650 884 1099 141 1013 181
ER49215 3591 3591 650 885 1100 142 1014 184
ER49216 3592 3592 651 886 1101 142 1015 184
ER49217 3593 3593 652 887 1102 142 1016 184
ER49218 3594 3594 652 888 1103 142 1017 184
ER49219 3595 3595 653 889 1104 142 1018 184
ER49220 3596 3597 653 890 1105 150 1019 185
ER49221 3598 3601 654 891 1106 239 1019 185
ER49222 3602 3608 654 892 1107 104 1019 185
ER49223 3609 3609 655 893 1108 119 1019 185
ER49230 3616 3622 658 894 1109 104 1020 185
ER49235 3627 3627 660 895 1110 145 1020 185
ER49236 3628 3628 660 896 1111 146 1021 186
ER49237 3629 3629 661 897 1112 146 1022 186
ER49238 3630 3630 661 898 1113 146 1023 186
ER49239 3631 3631 662 899 1114 146 1024 186
ER49240 3632 3632 662 900 1115 146 1025 186
ER49241 3633 3639 663 901 1116 104 1026 185
ER49247 3646 3647 665 902 1117 147 1027 185
ER49248 3648 3653 666 903 1118 101 1028 185
ER49249 3654 3654 666 904 1119 119 1028 185
ER49250 3655 3657 667 905 1120 125 1029 187
ER49255 3662 3668 670 906 1121 104 1030 185
ER49260 3673 3673 672 907 1122 148 1031 181
ER49261 3674 3681 673 908 1123 138 1032 188
ER49266 3686 3687 675 909 1124 182 1033 188
ER49267 3688 3694 675 910 1125 104 1034 188
ER49268 3695 3695 676 911 1126 119 1034 188
ER49273 3700 3701 678 912 1127 149 1035 189
ER49274 3702 3702 679 913 1091 99 1036 180
ER49276 3704 3704 679 914 1128 99 1037 190
ER49277 3705 3705 680 915 1129 99 1038 191
ER49280 3712 3712 681 916 1130 99 1039 191
ER49281 3713 3715 681 917 1131 230 1040 192
ER49282 3716 3716 682 918 1132 99 1041 191
ER49283 3717 3718 682 919 1133 220 1042 193
ER49284 3719 3719 683 920 1134 99 1041 191
ER49285 3720 3720 683 921 1135 99 1043 194
ER49286 3721 3727 684 922 1136 124 1044 195
ER49287 3728 3728 684 923 1137 112 1044 195
ER49288 3729 3731 685 924 1138 176 1045 195
ER49289 3732 3732 685 925 1139 99 1046 195
ER49290 3733 3739 686 926 1140 124 1047 196
ER49291 3740 3740 686 927 1141 112 1047 196
ER49292 3741 3743 687 928 1142 231 1048 196
ER49293 3744 3744 688 929 1143 240 1041 191
ER49294 3745 3745 688 930 1144 99 1049 197
ER49295 3746 3752 689 931 1145 104 1050 198
ER49296 3753 3753 689 932 1146 112 1050 198
ER49297 3754 3756 690 933 1147 176 1051 198
ER49298 3757 3759 690 934 1148 233 1052 198
ER49299 3760 3768 691 935 1149 121 1053 197
ER49306 3775 3777 694 936 1150 234 1054 199
ER49307 3778 3779 695 937 1151 235 1055 200
ER49308 3780 3782 695 938 1152 236 1054 199
ER49309 3783 3784 696 939 1153 237 1056 201
ER49310 3785 3787 696 940 1154 181 1057 202
ER49311 3788 3794 697 941 1155 104 1058 202
ER49312 3795 3795 697 942 1156 112 1058 202
ER49313 3796 3798 698 943 1157 125 1059 202
ER49328 3821 3821 704 944 1158 99 1060 190
ER49329 3822 3822 705 945 1159 99 1061 203
ER49330 3823 3829 705 946 1160 104 1062 204
ER49331 3830 3830 706 947 1161 112 1063 204
ER49332 3831 3833 706 948 1162 125 1064 204
ER49333 3834 3834 707 949 1163 99 1065 205
ER49334 3835 3835 707 950 1055 238 1066 206
ER49335 3836 3843 707 951 1164 138 1067 207
ER49340 3848 3848 709 952 1165 139 1068 207
ER49341 3849 3856 710 953 1166 138 1069 208
ER49346 3861 3862 712 954 1167 182 1070 208
ER49347 3863 3869 712 955 1168 104 1070 208
ER49348 3870 3870 713 956 1169 119 1070 208
ER49353 3875 3875 715 957 1170 141 1071 207
ER49354 3876 3876 716 958 1171 142 1072 209
ER49355 3877 3877 716 959 1172 142 1073 209
ER49356 3878 3878 717 960 1173 142 1074 209
ER49357 3879 3879 717 961 1174 142 1075 209
ER49358 3880 3880 718 962 1175 142 1076 209
ER49359 3881 3882 718 963 1176 150 1077 210
ER49360 3883 3886 719 964 1177 239 1077 210
ER49361 3887 3893 719 965 1178 104 1077 210
ER49362 3894 3894 720 966 1179 119 1077 210
ER49369 3901 3907 723 967 1180 104 1078 210
ER49374 3912 3912 725 968 1181 145 1079 210
ER49375 3913 3913 725 969 1182 146 1080 211
ER49376 3914 3914 726 970 1183 146 1081 211
ER49377 3915 3915 726 971 1184 146 1082 211
ER49378 3916 3916 727 972 1185 146 1083 211
ER49379 3917 3917 727 973 1186 146 1084 211
ER49380 3918 3924 728 974 1187 104 1085 210
ER49386 3931 3932 730 975 1188 147 1086 210
ER49387 3933 3938 731 976 1189 101 1087 210
ER49388 3939 3939 731 977 1190 119 1087 210
ER49389 3940 3942 731 978 1191 125 1088 210
ER49394 3947 3953 734 979 1192 104 1089 207
ER49399 3958 3958 736 980 1193 148 1089 207
ER49400 3959 3966 736 981 1194 138 1090 212
ER49405 3971 3972 738 982 1195 182 1091 212
ER49406 3973 3979 739 983 1196 104 1091 212
ER49407 3980 3980 739 984 1197 119 1091 212
ER49412 3985 3986 742 985 1198 149 1092 213
ER49413 3987 3987 742 986 1199 99 1092 213
ER49414 3988 3988 743 987 1092 238 1093 214
ER49415 3989 3996 743 988 1200 138 1094 215
ER49420 4001 4001 745 989 1201 139 1095 215
ER49421 4002 4009 746 990 1202 138 1096 216
ER49426 4014 4015 748 991 1203 140 1097 216
ER49427 4016 4022 749 992 1204 104 1098 216
ER49428 4023 4023 749 993 634 119 1098 216
ER49433 4028 4028 752 994 1205 141 1099 215
ER49434 4029 4029 752 995 1206 142 1100 217
ER49435 4030 4030 753 996 1207 142 1101 217
ER49436 4031 4031 753 997 1208 142 1102 217
ER49437 4032 4032 754 998 1209 142 1103 217
ER49438 4033 4033 754 999 1210 142 1104 217
ER49439 4034 4035 755 1000 1211 150 1105 218
ER49440 4036 4039 756 1001 1212 239 1105 218
ER49441 4040 4046 756 1002 1107 104 1105 218
ER49442 4047 4047 757 1003 1108 119 1105 218
ER49449 4054 4060 760 1004 1109 104 1106 218
ER49454 4065 4065 762 1005 1213 145 1106 218
ER49455 4066 4066 763 1006 1214 146 1107 219
ER49456 4067 4067 763 1007 1215 146 1108 219
ER49457 4068 4068 764 1008 1216 146 1109 219
ER49458 4069 4069 764 1009 1217 146 1110 219
ER49459 4070 4070 765 1010 1218 146 1111 219
ER49460 4071 4077 765 1011 1116 104 1112 218
ER49466 4084 4085 768 1012 1219 147 1113 218
ER49467 4086 4091 768 1013 1220 101 1114 218
ER49468 4092 4092 769 1014 1221 119 1114 218
ER49469 4093 4095 769 1015 1222 125 1115 218
ER49474 4100 4106 772 1016 1223 104 1116 218
ER49479 4111 4111 774 1017 1224 148 1117 215
ER49480 4112 4119 775 1018 1225 138 1118 220
ER49485 4124 4125 777 1019 1226 182 1119 220
ER49486 4126 4132 778 1020 1227 104 1119 220
ER49487 4133 4133 778 1021 1228 119 1119 220
ER49492 4138 4139 781 1022 1229 149 1093 214
ER49493 4140 4140 781 1023 1230 99 1093 214
ER52089 7390 7390 1763 781 1231 86 - 0
ER52090 7391 7391 1763 735 1232 86 - 0
ER52217 7603 7609 1797 1024 1233 241 170 0
ER52238 7685 7690 1802 1025 1234 242 1120 0
ER52240 7692 7697 1803 1026 1235 243 1121 0
ER52242 7699 7704 1803 1027 1236 243 1122 0
ER52244 7706 7711 1804 1028 1237 243 1123 0
ER52247 7720 7726 1804 1029 1238 241 1124 221
ER52251 7736 7741 1805 1030 1239 242 1125 221
ER52253 7743 7748 1806 1031 1240 243 1126 221
ER52255 7750 7755 1806 1032 1241 243 1127 221
ER52257 7757 7762 1807 1033 1242 243 1128 221
ER52266 7792 7797 1809 1034 1243 243 1129 0
ER52268 7799 7804 1809 1035 1244 243 1130 0
ER52270 7806 7811 1810 1036 1245 243 1131 0
ER52272 7813 7818 1810 1037 1246 243 1132 0
ER52294 7890 7895 1814 1038 1247 243 1133 221
ER52313 7966 7971 1818 1039 1248 244 624 0
ER52322 8001 8006 1821 1040 1249 243 625 0
ER52324 8008 8013 1821 1041 1250 243 626 0
"""),
    ),
    2013: Wave(
        wave=2013,
        setup='family/2013/FAM2013ER.sps',
        setup_sha256='526595b50a2087adc635da3c1288a396aa7179b075c11506f10338ab6348a0b5',
        codebook='family/2013/FAM2013ER_codebook.pdf',
        codebook_sha256='40cc2de6af801b94b93518f7252e24c7c95098e713fc97f9ead1af74c4ce25d6',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            'G61g calls ER54527 the time unit (p. 495), although the setup repeats WIFE and omits PER. Its answer labels specify month, year and other.',
            'R25 combines other retirement pay, pensions and annuities for 2011. R29 covers VA receipt. Neither has a corresponding R amount.',
            'Keep G amounts for 2012 in their reported units, separate from generated annual income. Rent, dividends and interest may include a spouse share. Trust income includes royalties.',
            "The two adults have separate retirement pay or pensions, annuities, IRAs and other retirement income. Other family members have combined retirement and annuity income. G's VA amount can include several benefit types.",
            'W43 and W44 combine private annuity and IRA additions since January 2011. W48 and W49 combine pension, private annuity and IRA cash-outs for the same period.',
            'P52 records multiple status mentions. Receiving now is one of its answers. Keep P47–49 and P63–65 separate even if a person answers both. Do not infer access or vesting from an eligibility age.',
            'Current and former plan types use 1 formula, 5 account and 7 both.',
            'P45 asks about expected benefits from previous employers, with a qualification about payments that have not yet begun. P46 can say second in the text for slot one. Keep the second-plan reading open alongside the first-plan suffix. Index by numbered label.',
            'W threshold answers refer to the associated flow interval. Keep them separate from amounts. P48 code 1 means withdrawal. P64 code 1 means transfer to a new employer.',
        ),
        absent=(
            'wife_va_pension',
            'wife_va_pension_receipt',
            'wife_va_pension_reported',
            'wife_va_pension_period',
            'family_ira_addition',
            'family_annuity_addition',
            'family_pension_cashout',
            'family_annuity_cashout',
            'family_ira_cashout',
            'head_royalties',
            'wife_royalties',
            'ofum_retirement_pensions',
            'ofum_annuities',
            'ofum_iras',
            'head_access_before_retirement',
            'head_second_balance',
            'head_vesting',
            'head_exit_access_reported',
            'wife_access_before_retirement',
            'wife_second_balance',
            'wife_vesting',
            'wife_exit_access_reported',
            'family_rmd_identifier',
        ),
        items=_fields(r"""
ER53002 2 6 2 1042 1251 77 - 0
ER53991 2007 2007 345 1043 1252 86 - 0
ER53992 2008 2013 346 1044 291 116 1134 222
ER53993 2014 2014 346 1045 292 112 1135 223
ER54008 2029 2029 349 1046 1253 86 - 0
ER54009 2030 2035 350 1047 294 101 1136 224
ER54010 2036 2036 350 1048 295 112 1137 225
ER54025 2051 2051 354 1049 1254 86 - 0
ER54026 2052 2057 354 1050 814 101 1138 226
ER54027 2058 2058 354 1051 298 112 1139 227
ER54042 2073 2073 358 1052 1255 86 - 0
ER54043 2074 2079 358 1053 816 101 1140 228
ER54044 2080 2080 358 1054 301 112 1141 229
ER54109 2160 2160 376 1055 1256 226 924 0
ER54110 2161 2161 376 1056 1257 227 925 0
ER54111 2162 2162 376 1057 1258 228 926 0
ER54112 2163 2163 376 1058 1259 229 927 0
ER54113 2164 2169 377 1059 320 101 1142 0
ER54114 2170 2170 377 1060 321 119 1142 0
ER54128 2184 2184 380 705 1260 86 - 0
ER54129 2185 2190 380 1061 819 101 1143 230
ER54130 2191 2191 380 1062 820 119 1143 230
ER54144 2205 2205 384 1063 1261 86 - 0
ER54145 2206 2211 384 1064 1262 101 1144 231
ER54146 2212 2212 385 1065 1263 120 1144 231
ER54160 2226 2226 388 1066 1264 86 - 0
ER54161 2227 2232 388 1067 353 101 1145 232
ER54162 2233 2233 389 1068 354 119 1145 232
ER54176 2247 2247 392 1069 1265 86 - 0
ER54177 2248 2253 393 1070 1266 101 1146 233
ER54178 2254 2254 393 1071 1267 120 1147 233
ER54344 2471 2471 439 1072 1268 99 1148 234
ER54345 2472 2477 439 1073 824 116 1149 235
ER54346 2478 2478 440 1074 825 112 1149 235
ER54361 2493 2493 444 1075 1269 99 1148 234
ER54362 2494 2499 444 1076 827 101 1150 236
ER54363 2500 2500 445 1077 828 119 1151 236
ER54378 2515 2515 449 1078 1270 99 1152 234
ER54379 2516 2521 449 1079 830 101 1153 237
ER54380 2522 2522 450 1080 831 119 1153 237
ER54395 2537 2537 454 1081 1271 99 1154 234
ER54396 2538 2543 454 1082 975 101 1155 238
ER54397 2544 2544 455 1083 976 119 1155 238
ER54477 2644 2644 481 1084 1272 99 1154 234
ER54478 2645 2650 481 1085 1273 101 1156 239
ER54479 2651 2651 481 1086 1274 119 1156 239
ER54493 2665 2665 486 1087 1275 99 1154 234
ER54494 2666 2671 486 1088 1276 101 1157 240
ER54495 2672 2672 486 1089 1277 119 1157 240
ER54509 2686 2686 490 1090 1278 99 1154 234
ER54510 2687 2692 491 1091 1279 101 1158 241
ER54511 2693 2693 491 1092 1280 119 1158 241
ER54525 2707 2707 495 1093 1281 99 1154 234
ER54526 2708 2713 495 1094 1282 101 1159 242
ER54527 2714 2714 495 1095 1283 119 1159 242
ER54639 2936 2941 533 715 1284 101 1160 243
ER54640 2942 2942 533 716 1285 112 1160 243
ER54666 2984 2989 540 717 1286 101 1161 244
ER54667 2990 2990 541 718 1287 112 1161 244
ER54723 3090 3090 556 778 1288 86 - 0
ER54724 3091 3099 557 1096 533 121 945 245
ER54725 3100 3100 557 437 534 99 1162 245
ER54726 3101 3101 557 438 535 99 1163 246
ER54727 3102 3102 558 439 536 99 1164 246
ER54728 3103 3103 558 695 1289 86 - 0
ER54729 3104 3112 558 1097 538 121 1165 247
ER54730 3113 3113 558 442 539 99 1166 247
ER54731 3114 3114 559 443 540 99 1167 248
ER54732 3115 3115 559 444 541 99 1168 249
ER54733 3116 3116 560 445 542 99 1169 248
ER54813 3325 3325 586 807 1019 99 1170 250
ER54814 3326 3326 586 808 1020 99 1171 251
ER54817 3333 3333 587 809 1021 99 1171 251
ER54819 3335 3335 588 813 1025 99 1172 251
ER54820 3336 3336 588 814 1026 99 1173 252
ER54821 3337 3343 589 815 1027 124 1174 253
ER54822 3344 3344 589 816 1028 112 1174 253
ER54823 3345 3347 590 817 1029 176 1175 253
ER54824 3348 3348 590 818 1030 99 1176 253
ER54825 3349 3355 591 819 1031 205 1177 254
ER54826 3356 3356 591 820 1032 112 1177 254
ER54827 3357 3359 592 821 1033 231 1178 254
ER54828 3360 3360 592 822 1034 232 1172 251
ER54829 3361 3361 593 823 1035 99 1179 255
ER54830 3362 3368 593 824 1036 104 1180 256
ER54831 3369 3369 594 825 1037 112 1180 256
ER54832 3370 3372 594 1098 1290 176 1181 256
ER54833 3373 3375 595 1099 1291 246 1182 256
ER54835 3377 3379 596 827 1039 233 1183 256
ER54836 3380 3388 596 828 1040 121 1184 255
ER54843 3395 3397 599 829 1041 234 1185 257
ER54844 3398 3399 600 830 1042 235 1186 258
ER54845 3400 3402 600 831 1043 236 1185 257
ER54846 3403 3404 601 832 1044 237 1187 259
ER54847 3405 3407 601 833 1292 247 1188 260
ER54848 3408 3414 602 483 1046 104 1189 251
ER54849 3415 3415 602 484 1047 112 1189 251
ER54850 3416 3418 603 485 1048 125 1190 251
ER54861 3434 3434 607 834 1049 99 1191 261
ER54862 3435 3435 607 835 1050 99 1192 262
ER54863 3436 3442 608 836 1051 104 1193 263
ER54864 3443 3443 608 837 1052 112 1193 263
ER54865 3444 3446 609 1100 1293 125 1194 263
ER54866 3447 3449 609 1101 1294 246 1195 263
ER54867 3450 3450 610 839 1295 99 979 264
ER54868 3451 3451 610 1102 1296 248 1196 265
ER54869 3452 3452 610 840 1297 238 1197 265
ER54870 3453 3460 611 841 1056 138 1198 266
ER54875 3465 3465 613 842 1057 139 1199 266
ER54876 3466 3473 613 843 1058 138 1200 267
ER54881 3478 3479 615 844 1059 182 1201 267
ER54882 3480 3486 616 845 1060 104 1202 267
ER54883 3487 3487 616 846 1061 119 1202 267
ER54888 3492 3492 619 847 1062 141 1203 266
ER54889 3493 3493 619 848 1063 142 1204 268
ER54890 3494 3494 620 849 1064 142 1205 268
ER54891 3495 3495 620 850 1065 142 1206 268
ER54892 3496 3496 621 851 1066 142 1207 268
ER54893 3497 3497 621 852 1067 142 1208 268
ER54894 3498 3501 622 854 1069 249 1209 269
ER54895 3502 3508 622 855 1070 104 1209 269
ER54896 3509 3509 623 856 1071 119 1209 269
ER54903 3516 3522 626 857 1072 104 1210 269
ER54908 3527 3527 628 858 1073 145 1210 269
ER54909 3528 3528 628 859 1074 146 1211 270
ER54910 3529 3529 629 860 1075 146 1212 0
ER54911 3530 3530 629 861 1076 146 1213 270
ER54912 3531 3531 630 862 1077 146 1214 270
ER54913 3532 3532 630 863 1078 146 1215 270
ER54914 3533 3539 631 864 1079 104 1216 269
ER54920 3546 3547 633 865 1080 147 1217 269
ER54921 3548 3553 634 866 1081 101 1218 269
ER54922 3554 3554 634 867 1082 119 1219 271
ER54923 3555 3557 634 868 1083 125 1220 271
ER54930 3573 3579 638 869 1084 104 1221 269
ER54935 3584 3584 640 870 1085 148 1222 266
ER54936 3585 3592 641 871 1086 138 1223 272
ER54941 3597 3598 643 872 1087 140 1224 273
ER54942 3599 3605 643 873 1088 104 1224 273
ER54943 3606 3606 644 874 1089 119 1224 273
ER54948 3611 3611 646 876 1091 99 1225 274
ER54949 3612 3612 647 877 1298 238 1226 275
ER54950 3613 3620 647 878 1093 138 1227 276
ER54955 3625 3625 649 879 1094 139 1228 276
ER54956 3626 3633 650 880 1095 138 1229 277
ER54961 3638 3639 652 881 1096 140 1230 278
ER54962 3640 3646 653 882 1097 104 1230 278
ER54963 3647 3647 653 883 1098 119 1230 278
ER54968 3652 3652 656 884 1099 141 1231 276
ER54969 3653 3653 656 885 1100 142 1232 279
ER54970 3654 3654 657 886 1101 142 1233 279
ER54971 3655 3655 658 887 1102 142 1234 279
ER54972 3656 3656 658 888 1103 142 1235 279
ER54973 3657 3657 659 889 1104 142 1236 279
ER54974 3658 3661 659 891 1106 249 1237 280
ER54975 3662 3668 659 892 1107 104 1237 280
ER54976 3669 3669 660 893 1108 119 1237 280
ER54983 3676 3682 663 894 1109 104 1238 280
ER54988 3687 3687 665 895 1110 145 1238 280
ER54989 3688 3688 666 896 1111 146 1239 281
ER54990 3689 3689 666 897 1112 146 1240 281
ER54991 3690 3690 667 898 1113 146 1241 281
ER54992 3691 3691 667 899 1114 146 1242 281
ER54993 3692 3692 668 900 1115 146 1243 281
ER54994 3693 3699 668 901 1116 104 1244 280
ER55000 3706 3707 671 902 1117 147 1245 280
ER55001 3708 3713 671 903 1118 101 1246 280
ER55002 3714 3714 672 904 1119 119 1246 280
ER55003 3715 3717 672 905 1120 125 1247 282
ER55010 3733 3739 677 906 1121 104 1248 280
ER55015 3744 3744 679 907 1122 148 1249 276
ER55016 3745 3752 679 908 1123 138 1250 283
ER55021 3757 3758 682 909 1124 182 1251 283
ER55022 3759 3765 682 910 1125 104 1252 283
ER55023 3766 3766 683 911 1126 119 1252 283
ER55029 3772 3772 686 914 1128 99 1253 284
ER55030 3773 3773 686 915 1129 99 1254 285
ER55033 3780 3780 687 916 1130 99 1255 285
ER55035 3782 3782 688 920 1134 99 1256 285
ER55036 3783 3783 688 921 1135 99 1257 286
ER55037 3784 3790 689 922 1136 124 1258 287
ER55038 3791 3791 689 923 1137 112 1258 287
ER55039 3792 3794 690 924 1138 176 1259 287
ER55040 3795 3795 690 925 1139 99 1260 287
ER55041 3796 3802 691 926 1140 250 1261 288
ER55042 3803 3803 691 927 1141 112 1261 288
ER55043 3804 3806 692 928 1142 231 1262 288
ER55044 3807 3807 693 929 1143 240 1256 285
ER55045 3808 3808 693 930 1144 99 1263 289
ER55046 3809 3815 694 931 1145 104 1264 290
ER55047 3816 3816 694 932 1146 112 1264 290
ER55048 3817 3819 695 933 1299 176 1265 290
ER55049 3820 3822 695 934 1148 233 1266 290
ER55050 3823 3825 696 1103 1300 246 1267 290
ER55052 3827 3835 697 935 1149 121 1268 289
ER55059 3842 3844 700 936 1150 234 1269 291
ER55060 3845 3846 701 937 1151 235 1270 292
ER55061 3847 3849 701 938 1152 236 1269 291
ER55062 3850 3851 702 939 1153 237 1271 293
ER55063 3852 3854 702 940 1301 251 1272 294
ER55064 3855 3861 703 941 1155 104 1273 294
ER55065 3862 3862 703 942 1156 112 1273 294
ER55066 3863 3865 704 943 1157 125 1274 294
ER55077 3881 3881 708 944 1158 99 1275 284
ER55078 3882 3882 708 945 1159 99 1276 295
ER55079 3883 3889 709 946 1160 104 1277 296
ER55080 3890 3890 709 947 1161 112 1278 296
ER55081 3891 3893 710 1104 1302 125 1279 296
ER55082 3894 3896 710 1105 1303 246 1280 296
ER55083 3897 3897 711 949 1304 99 1281 297
ER55084 3898 3898 711 1106 1296 252 1282 298
ER55085 3899 3899 711 950 1297 238 1283 299
ER55086 3900 3907 712 951 1164 138 1284 300
ER55091 3912 3912 714 952 1165 139 1285 300
ER55092 3913 3920 714 953 1166 138 1286 301
ER55097 3925 3926 716 954 1167 182 1287 301
ER55098 3927 3933 717 955 1168 104 1287 301
ER55099 3934 3934 717 956 1169 119 1287 301
ER55104 3939 3939 720 957 1170 141 1288 300
ER55105 3940 3940 720 958 1171 142 1289 302
ER55106 3941 3941 721 959 1172 142 1290 302
ER55107 3942 3942 721 960 1173 142 1291 302
ER55108 3943 3943 722 961 1174 142 1292 302
ER55109 3944 3944 722 962 1175 142 1293 302
ER55110 3945 3948 723 964 1177 249 1294 303
ER55111 3949 3955 723 965 1178 104 1294 303
ER55112 3956 3956 723 966 1179 119 1294 303
ER55119 3963 3969 727 967 1180 104 1295 303
ER55124 3974 3974 729 968 1181 145 1296 303
ER55125 3975 3975 729 969 1182 146 1297 304
ER55126 3976 3976 730 970 1183 146 1298 304
ER55127 3977 3977 730 971 1184 146 1299 304
ER55128 3978 3978 731 972 1185 146 1300 304
ER55129 3979 3979 731 973 1186 146 1301 304
ER55130 3980 3986 732 974 1187 104 1302 303
ER55136 3993 3994 734 975 1188 147 1303 303
ER55137 3995 4000 735 976 1189 101 1304 303
ER55138 4001 4001 735 977 1190 119 1304 303
ER55139 4002 4004 735 978 1191 125 1305 303
ER55146 4020 4026 739 979 1192 104 1306 300
ER55151 4031 4031 741 980 1193 148 1306 300
ER55152 4032 4039 741 981 1194 138 1307 305
ER55157 4044 4045 743 982 1195 182 1308 305
ER55158 4046 4052 744 983 1196 104 1308 305
ER55159 4053 4053 744 984 1197 119 1308 305
ER55164 4058 4058 747 986 1199 99 1309 306
ER55165 4059 4059 747 987 1298 238 1310 307
ER55166 4060 4067 748 988 1200 138 1311 308
ER55171 4072 4072 750 989 1201 139 1312 308
ER55172 4073 4080 750 990 1202 138 1313 309
ER55177 4085 4086 753 991 1203 140 1314 309
ER55178 4087 4093 753 992 1204 104 1315 309
ER55179 4094 4094 754 993 634 119 1315 309
ER55184 4099 4099 756 994 1205 141 1316 308
ER55185 4100 4100 757 995 1206 142 1317 310
ER55186 4101 4101 758 996 1207 142 1318 310
ER55187 4102 4102 758 997 1208 142 1319 310
ER55188 4103 4103 759 998 1209 142 1320 310
ER55189 4104 4104 759 999 1210 142 1321 310
ER55190 4105 4108 760 1001 1212 249 1322 311
ER55191 4109 4115 760 1002 1107 104 1322 311
ER55192 4116 4116 761 1003 1108 119 1322 311
ER55199 4123 4129 764 1004 1109 104 1323 311
ER55204 4134 4134 766 1005 1213 145 1323 311
ER55205 4135 4135 767 1006 1214 146 1324 312
ER55206 4136 4136 767 1007 1215 146 1325 312
ER55207 4137 4137 768 1008 1216 146 1326 312
ER55208 4138 4138 768 1009 1217 146 1327 312
ER55209 4139 4139 769 1010 1218 146 1328 312
ER55210 4140 4146 769 1011 1116 104 1329 311
ER55216 4153 4154 772 1012 1219 147 1330 311
ER55217 4155 4160 772 1013 1220 101 1331 311
ER55218 4161 4161 773 1014 1221 119 1331 311
ER55219 4162 4164 773 1015 1222 125 1332 311
ER55226 4180 4186 777 1016 1223 104 1333 311
ER55231 4191 4191 779 1017 1224 148 1334 308
ER55232 4192 4199 780 1018 1225 138 1335 313
ER55237 4204 4205 782 1019 1226 182 1336 313
ER55238 4206 4212 783 1020 1227 104 1336 313
ER55239 4213 4213 783 1021 1228 119 1336 313
ER57893 7474 7474 1770 781 1305 86 - 0
ER57894 7475 7475 1770 735 1306 86 - 0
ER58018 7688 7694 1807 1107 1307 241 170 0
ER58039 7770 7775 1812 1108 1308 242 1337 0
ER58041 7777 7782 1813 1109 1309 243 1338 0
ER58043 7784 7789 1813 1110 1310 243 1339 0
ER58045 7791 7796 1814 1111 1311 243 1340 0
ER58048 7805 7811 1815 1112 1312 241 1341 314
ER58052 7821 7826 1816 1113 1313 242 1342 314
ER58054 7828 7833 1816 1114 1314 243 1343 314
ER58056 7835 7840 1817 1115 1315 243 1344 314
ER58058 7842 7847 1817 1116 1316 243 1345 314
ER58067 7877 7882 1819 1117 1317 243 1346 0
ER58069 7884 7889 1820 1118 1318 243 1347 0
ER58071 7891 7896 1820 1119 1319 243 1348 0
ER58073 7898 7903 1820 1120 1320 243 1349 0
ER58075 7905 7910 1821 1121 1321 243 1350 0
ER58097 7982 7987 1825 1122 1322 243 1351 314
ER58099 7989 7994 1826 1123 1323 243 1352 314
ER58101 7996 8001 1826 1124 1324 243 1353 314
ER58103 8003 8008 1827 1125 1325 243 1354 314
ER58122 8079 8084 1831 1126 1326 244 624 0
ER58131 8114 8119 1834 1127 1327 243 625 0
ER58133 8121 8126 1834 1128 1328 243 626 0
"""),
    ),
    2015: Wave(
        wave=2015,
        setup='family/2015/FAM2015ER.sps',
        setup_sha256='6500c8e88a2353e7a6c5322a898f3879662228fdefa329e0901eb254fc9e3fff',
        codebook='family/2015/FAM2015ER_codebook.pdf',
        codebook_sha256='7dcb71f823e309a286b904531410243d58cde48b8f50079401856de9ac762238',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            'R25 combines other retirement pay, pensions and annuities for 2013. R29 covers VA receipt. Neither has a corresponding R amount.',
            'Keep G amounts for 2014 in their reported units, separate from generated annual income. Rent, dividends and interest may include a spouse share. Trust income includes royalties.',
            "The two adults have separate retirement pay or pensions, annuities, IRAs and other retirement income. Other family members have combined retirement and annuity income. G's VA amount can include several benefit types.",
            'W43 and W44 combine private annuity and IRA additions since January 2013. W48 and W49 combine pension, private annuity and IRA cash-outs for the same period.',
            'P52 records multiple status mentions. Receiving now is one of its answers. Keep P47–49 and P63–65 separate even if a person answers both. Do not infer access or vesting from an eligibility age.',
            'Current and former plan types use 1 formula, 5 account and 7 both.',
            'P45 asks about expected benefits from previous employers, with a qualification about payments that have not yet begun. P46 can say second in the text for slot one. Keep the second-plan reading open alongside the first-plan suffix. Index by numbered label.',
            'W threshold answers refer to the associated flow interval. Keep them separate from amounts. P48 code 1 means withdrawal. P64 code 1 means transfer to a new employer.',
        ),
        absent=(
            'family_ira_addition',
            'family_annuity_addition',
            'family_pension_cashout',
            'family_annuity_cashout',
            'family_ira_cashout',
            'head_royalties',
            'wife_royalties',
            'ofum_retirement_pensions',
            'ofum_annuities',
            'ofum_iras',
            'head_access_before_retirement',
            'head_second_balance',
            'head_vesting',
            'head_exit_access_reported',
            'wife_access_before_retirement',
            'wife_second_balance',
            'wife_vesting',
            'wife_exit_access_reported',
            'family_rmd_identifier',
        ),
        items=_fields(r"""
ER60002 2 6 2 1129 1329 77 - 0
ER61033 2048 2048 375 1043 1330 86 - 0
ER61034 2049 2054 375 1044 291 116 1355 315
ER61035 2055 2055 375 1045 292 112 1356 316
ER61050 2070 2070 379 1046 1331 86 - 0
ER61051 2071 2076 379 1047 294 101 1357 317
ER61052 2077 2077 380 1048 295 119 1357 317
ER61067 2092 2092 383 1049 1332 86 - 0
ER61068 2093 2098 384 1050 814 101 1358 318
ER61069 2099 2099 384 1051 298 112 1358 318
ER61084 2114 2114 388 1052 1333 86 - 0
ER61085 2115 2120 388 1053 816 101 1359 319
ER61086 2121 2121 388 1054 301 119 1359 319
ER61151 2201 2201 406 1055 1334 226 924 0
ER61152 2202 2202 407 1056 1335 227 925 0
ER61153 2203 2203 407 1057 1336 228 926 0
ER61154 2204 2204 407 1058 1337 229 927 0
ER61155 2205 2210 407 1059 320 101 1360 320
ER61156 2211 2211 408 1060 321 119 1360 320
ER61170 2225 2225 412 705 1338 86 - 0
ER61171 2226 2231 412 1061 819 101 1361 321
ER61172 2232 2232 412 1062 820 119 1361 321
ER61186 2246 2246 416 1063 1339 86 - 0
ER61187 2247 2252 416 1064 1262 101 1362 322
ER61188 2253 2253 417 1065 1263 120 1362 322
ER61202 2267 2267 420 1066 1340 86 - 0
ER61203 2268 2273 420 1067 353 101 1363 323
ER61204 2274 2274 421 1068 354 119 1363 323
ER61218 2288 2288 425 1069 1341 86 - 0
ER61219 2289 2294 425 1070 1266 101 1364 324
ER61220 2295 2295 425 1071 1267 120 1364 324
ER61420 2583 2583 481 1130 1342 99 1365 325
ER61421 2584 2589 481 1131 824 253 1366 326
ER61422 2590 2590 481 1132 825 112 1367 327
ER61437 2605 2605 485 1133 1343 99 1365 325
ER61438 2606 2611 485 1134 827 101 1368 328
ER61439 2612 2612 486 1135 828 119 1369 328
ER61454 2627 2627 489 1136 1344 99 1365 325
ER61455 2628 2633 490 1137 830 101 1370 329
ER61456 2634 2634 490 1138 831 119 1370 329
ER61471 2649 2649 494 1139 1345 99 1365 325
ER61472 2650 2655 494 1140 975 101 1371 330
ER61473 2656 2656 494 1141 1346 119 1371 330
ER61569 2777 2777 524 1142 1347 254 1365 325
ER61570 2778 2778 524 1143 1348 255 1365 325
ER61571 2779 2779 524 1144 1349 256 1365 325
ER61572 2780 2780 525 1145 1350 257 1365 325
ER61573 2781 2786 525 1146 1351 101 1372 331
ER61574 2787 2787 525 1147 1352 119 1372 331
ER61588 2801 2801 530 1148 1353 99 1365 325
ER61589 2802 2807 530 1149 1273 101 1373 332
ER61590 2808 2808 530 1150 1274 119 1373 332
ER61604 2822 2822 534 1151 1354 99 1365 325
ER61605 2823 2828 534 1152 1276 101 1374 333
ER61606 2829 2829 535 1153 1277 119 1374 333
ER61620 2843 2843 538 1154 1355 99 1365 325
ER61621 2844 2849 539 1155 1279 101 1375 334
ER61622 2850 2850 539 1156 1280 119 1375 334
ER61636 2864 2864 542 1157 1356 99 1365 325
ER61637 2865 2870 543 1158 1282 101 1376 335
ER61638 2871 2871 543 1159 1283 119 1376 335
ER61750 3093 3098 579 715 1357 101 1377 336
ER61751 3099 3099 580 716 1358 119 1377 336
ER61778 3142 3147 587 717 1359 101 1378 337
ER61779 3148 3148 588 718 1360 112 1378 337
ER61834 3247 3247 604 778 1361 86 - 0
ER61835 3248 3256 604 1160 533 121 945 338
ER61836 3257 3257 604 437 534 99 1162 338
ER61837 3258 3258 605 438 535 99 1163 339
ER61838 3259 3259 605 439 536 99 1164 339
ER61839 3260 3260 605 695 1362 86 - 0
ER61840 3261 3269 606 1161 538 121 1165 340
ER61841 3270 3270 606 442 539 99 1166 340
ER61842 3271 3271 606 443 540 99 1167 341
ER61843 3272 3272 607 444 541 99 1168 342
ER61844 3273 3273 607 445 542 99 1169 341
ER61933 3476 3476 637 807 1019 99 1170 343
ER61934 3477 3477 638 808 1363 99 1171 344
ER61937 3484 3484 639 809 1021 99 1171 344
ER61939 3486 3486 639 813 1025 99 1172 344
ER61940 3487 3487 640 814 1026 99 1173 345
ER61941 3488 3494 640 815 1027 124 1174 346
ER61942 3495 3495 641 816 1028 112 1174 346
ER61943 3496 3499 641 817 1029 258 1379 346
ER61944 3500 3500 642 818 1030 99 1176 346
ER61945 3501 3507 642 819 1031 205 1177 347
ER61946 3508 3508 643 820 1032 112 1177 347
ER61947 3509 3512 643 821 1033 259 1380 347
ER61948 3513 3513 644 822 1364 232 1172 344
ER61949 3514 3514 644 823 1035 99 1179 348
ER61950 3515 3521 645 824 1036 104 1180 349
ER61951 3522 3522 645 825 1037 112 1180 349
ER61952 3523 3526 646 1098 1290 258 1381 349
ER61953 3527 3531 646 1162 1291 260 1382 349
ER61955 3533 3535 647 827 1039 233 1183 349
ER61956 3536 3544 647 828 1040 121 1184 348
ER61963 3551 3553 651 829 1041 234 1185 350
ER61964 3554 3555 651 830 1042 235 1186 351
ER61965 3556 3558 652 831 1043 236 1185 350
ER61966 3559 3560 652 832 1044 237 1187 352
ER61967 3561 3563 653 833 1292 247 1188 353
ER61969 3565 3571 653 483 1365 104 1189 344
ER61970 3572 3572 654 484 1366 112 1189 344
ER61971 3573 3577 654 485 1367 261 1383 344
ER61982 3593 3593 659 834 1049 99 1191 354
ER61983 3594 3594 659 835 1050 99 1192 355
ER61984 3595 3601 659 836 1051 104 1193 356
ER61985 3602 3602 660 837 1052 112 1193 356
ER61986 3603 3606 660 1100 1368 258 1384 356
ER61987 3607 3611 661 1163 1294 260 1385 356
ER61988 3612 3612 661 839 1295 99 979 357
ER61989 3613 3613 662 1102 1296 248 1196 358
ER61990 3614 3614 662 840 1369 238 1197 358
ER61991 3615 3622 662 841 1056 138 1198 359
ER61996 3627 3627 664 842 1057 139 1199 359
ER61997 3628 3635 665 843 1058 138 1200 360
ER62002 3640 3641 667 844 1370 182 1201 360
ER62003 3642 3648 668 845 1060 104 1202 360
ER62004 3649 3649 668 846 1061 119 1202 360
ER62009 3654 3654 670 847 1062 141 1203 359
ER62010 3655 3655 671 848 1063 142 1204 361
ER62011 3656 3656 671 849 1064 142 1205 361
ER62012 3657 3657 672 850 1065 142 1206 361
ER62013 3658 3658 672 851 1066 142 1207 361
ER62014 3659 3659 673 852 1067 142 1208 361
ER62015 3660 3663 673 854 1069 262 1386 362
ER62016 3664 3670 674 855 1070 104 1386 362
ER62017 3671 3671 674 856 1071 119 1386 362
ER62024 3678 3684 677 857 1072 104 1387 362
ER62029 3689 3689 679 858 1073 145 1387 362
ER62030 3690 3690 679 859 1074 146 1388 363
ER62031 3691 3691 680 860 1075 146 1212 0
ER62032 3692 3692 680 861 1076 146 1389 363
ER62033 3693 3693 681 862 1077 146 1390 363
ER62034 3694 3694 681 863 1078 146 1391 363
ER62035 3695 3701 682 864 1079 104 1216 362
ER62041 3708 3709 684 865 1080 147 1392 362
ER62042 3710 3715 685 866 1081 101 1393 362
ER62043 3716 3716 685 867 1082 119 1394 364
ER62044 3717 3721 685 868 1083 261 1395 364
ER62051 3737 3743 689 869 1084 104 1221 362
ER62056 3748 3748 691 870 1085 148 1222 359
ER62057 3749 3756 692 871 1086 138 1223 365
ER62062 3761 3762 694 872 1087 140 1224 366
ER62063 3763 3769 694 873 1088 104 1224 366
ER62064 3770 3770 695 874 1089 119 1224 366
ER62069 3775 3775 697 876 1091 99 1225 367
ER62070 3776 3776 698 877 1371 238 1226 368
ER62071 3777 3784 698 878 1093 138 1227 369
ER62076 3789 3789 700 879 1094 139 1228 369
ER62077 3790 3797 701 880 1095 138 1229 370
ER62082 3802 3803 703 881 1096 140 1230 371
ER62083 3804 3810 704 882 1097 104 1230 371
ER62084 3811 3811 704 883 1098 119 1230 371
ER62089 3816 3816 707 884 1099 141 1231 369
ER62090 3817 3817 707 885 1100 142 1232 372
ER62091 3818 3818 708 886 1101 142 1233 372
ER62092 3819 3819 709 887 1102 142 1234 372
ER62093 3820 3820 709 888 1103 142 1235 372
ER62094 3821 3821 710 889 1104 142 1236 372
ER62095 3822 3825 710 891 1106 262 1396 373
ER62096 3826 3832 710 892 1107 104 1396 373
ER62097 3833 3833 711 893 1108 119 1396 373
ER62104 3840 3846 714 894 1109 104 1397 373
ER62109 3851 3851 716 895 1110 145 1397 373
ER62110 3852 3852 717 896 1111 146 1398 374
ER62111 3853 3853 717 897 1112 146 1399 374
ER62112 3854 3854 718 898 1113 146 1400 374
ER62113 3855 3855 718 899 1114 146 1401 374
ER62114 3856 3856 719 900 1115 146 1402 374
ER62115 3857 3863 719 901 1116 104 1403 373
ER62121 3870 3871 722 902 1117 147 1245 373
ER62122 3872 3877 722 903 1372 101 1404 373
ER62123 3878 3878 723 904 1373 119 1404 373
ER62124 3879 3883 723 905 1374 261 1405 375
ER62131 3899 3905 728 906 1121 104 1248 373
ER62136 3910 3910 730 907 1122 148 1249 369
ER62137 3911 3918 730 908 1123 138 1250 376
ER62142 3923 3924 733 909 1124 182 1251 376
ER62143 3925 3931 733 910 1125 104 1252 376
ER62144 3932 3932 734 911 1126 119 1252 376
ER62150 3938 3938 737 1164 1375 99 1406 377
ER62151 3939 3939 737 1165 1376 99 1407 378
ER62154 3946 3946 738 1166 1130 99 1408 378
ER62156 3948 3948 739 1167 1134 99 1409 378
ER62157 3949 3949 739 1168 1135 99 1410 379
ER62158 3950 3956 740 1169 1136 124 1411 380
ER62159 3957 3957 740 1170 1137 112 1411 380
ER62160 3958 3961 741 1171 1138 258 1412 380
ER62161 3962 3962 741 1172 1139 99 1413 380
ER62162 3963 3969 742 1173 1140 250 1414 381
ER62163 3970 3970 742 1174 1141 112 1414 381
ER62164 3971 3974 743 1175 1142 259 1415 381
ER62165 3975 3975 744 1176 1377 240 1409 378
ER62166 3976 3976 744 1177 1144 99 1416 382
ER62167 3977 3983 745 1178 1145 104 1417 383
ER62168 3984 3984 745 1179 1146 112 1417 383
ER62169 3985 3988 746 1180 1299 258 1418 383
ER62170 3989 3993 746 1181 1300 260 1419 383
ER62172 3995 3997 747 1182 1148 233 1420 383
ER62173 3998 4006 748 1183 1149 121 1421 382
ER62180 4013 4015 751 1184 1150 234 1422 384
ER62181 4016 4017 752 1185 1151 235 1423 385
ER62182 4018 4020 752 1186 1152 236 1422 384
ER62183 4021 4022 753 1187 1153 237 1424 386
ER62184 4023 4025 753 1188 1301 251 1425 387
ER62186 4027 4033 754 1189 1378 104 1426 387
ER62187 4034 4034 754 1190 1379 112 1426 387
ER62188 4035 4039 755 1191 1380 261 1427 387
ER62199 4055 4055 759 1192 1381 99 1428 377
ER62200 4056 4056 759 1193 1382 99 1429 388
ER62201 4057 4063 760 1194 1160 104 1430 389
ER62202 4064 4064 760 1195 1161 112 1431 389
ER62203 4065 4068 761 1196 1383 258 1432 389
ER62204 4069 4073 761 1197 1384 260 1433 389
ER62205 4074 4074 762 1198 1385 99 1434 390
ER62206 4075 4075 762 1199 1296 252 1435 391
ER62207 4076 4076 763 1200 1369 238 1436 392
ER62208 4077 4084 763 1201 1164 138 1437 393
ER62213 4089 4089 765 1202 1165 139 1438 393
ER62214 4090 4097 765 1203 1386 138 1439 394
ER62219 4102 4103 768 1204 1387 182 1440 394
ER62220 4104 4110 768 1205 1168 104 1440 394
ER62221 4111 4111 769 1206 1169 119 1440 394
ER62226 4116 4116 771 1207 1170 141 1441 393
ER62227 4117 4117 772 1208 1171 142 1442 395
ER62228 4118 4118 772 1209 1172 142 1443 395
ER62229 4119 4119 773 1210 1173 142 1444 395
ER62230 4120 4120 773 1211 1174 142 1445 395
ER62231 4121 4121 774 1212 1175 142 1446 395
ER62232 4122 4125 774 1213 1177 262 1447 396
ER62233 4126 4132 775 1214 1178 104 1447 396
ER62234 4133 4133 775 1215 1179 119 1447 396
ER62241 4140 4146 778 1216 1180 104 1448 396
ER62246 4151 4151 780 1217 1181 145 1449 396
ER62247 4152 4152 781 1218 1182 146 1450 397
ER62248 4153 4153 781 1219 1183 146 1451 397
ER62249 4154 4154 782 1220 1184 146 1452 397
ER62250 4155 4155 782 1221 1185 146 1453 397
ER62251 4156 4156 783 1222 1186 146 1454 397
ER62252 4157 4163 783 1223 1187 104 1455 396
ER62258 4170 4171 786 1224 1188 147 1456 396
ER62259 4172 4177 786 1225 1388 101 1457 396
ER62260 4178 4178 787 1226 1389 119 1457 396
ER62261 4179 4183 787 1227 1191 261 1458 396
ER62268 4199 4205 790 1228 1390 104 1459 393
ER62273 4210 4210 792 1229 1193 148 1459 393
ER62274 4211 4218 793 1230 1194 138 1460 398
ER62279 4223 4224 795 1231 1195 182 1461 398
ER62280 4225 4231 795 1232 1196 104 1461 398
ER62281 4232 4232 796 1233 1197 119 1461 398
ER62286 4237 4237 798 1234 1199 99 1462 399
ER62287 4238 4238 799 1235 1371 238 1463 400
ER62288 4239 4246 799 1236 1200 138 1464 401
ER62293 4251 4251 801 1237 1201 139 1465 401
ER62294 4252 4259 802 1238 1202 138 1466 402
ER62299 4264 4265 804 1239 1391 140 1467 402
ER62300 4266 4272 805 1240 1204 104 1468 402
ER62301 4273 4273 805 1241 634 119 1468 402
ER62306 4278 4278 808 1242 1205 141 1469 401
ER62307 4279 4279 808 1243 1206 142 1470 403
ER62308 4280 4280 809 1244 1207 142 1471 403
ER62309 4281 4281 809 1245 1208 142 1472 403
ER62310 4282 4282 810 1246 1209 142 1473 403
ER62311 4283 4283 810 1247 1210 142 1474 403
ER62312 4284 4287 811 1248 1212 262 1475 404
ER62313 4288 4294 811 1249 1107 104 1475 404
ER62314 4295 4295 812 1250 1108 119 1475 404
ER62321 4302 4308 815 1251 1109 104 1476 404
ER62326 4313 4313 817 1252 1213 145 1476 404
ER62327 4314 4314 818 1253 1214 146 1477 405
ER62328 4315 4315 818 1254 1215 146 1478 405
ER62329 4316 4316 819 1255 1216 146 1479 405
ER62330 4317 4317 819 1256 1217 146 1480 405
ER62331 4318 4318 820 1257 1218 146 1481 405
ER62332 4319 4325 820 1258 1116 104 1482 404
ER62338 4332 4333 823 1259 1219 147 1483 404
ER62339 4334 4339 823 1260 1392 101 1484 404
ER62340 4340 4340 824 1261 1393 119 1484 404
ER62341 4341 4345 824 1262 1222 261 1485 404
ER62348 4361 4367 828 1263 1223 104 1486 404
ER62353 4372 4372 830 1264 1224 148 1487 401
ER62354 4373 4380 831 1265 1225 138 1488 406
ER62359 4385 4386 833 1266 1226 182 1489 406
ER62360 4387 4393 834 1267 1227 104 1489 406
ER62361 4394 4394 834 1268 1228 119 1489 406
ER65073 7787 7787 1900 781 1394 86 - 0
ER65074 7788 7788 1901 735 1395 86 - 0
ER65198 8001 8007 1939 1269 1396 241 1490 0
ER65217 8075 8080 1944 1270 1397 242 1491 0
ER65219 8082 8087 1944 1271 1398 243 1492 0
ER65221 8089 8094 1945 1272 1399 243 1493 0
ER65223 8096 8101 1945 1273 1400 243 1494 0
ER65226 8110 8116 1946 1274 1401 241 1495 325
ER65245 8184 8189 1951 1275 1402 242 1496 325
ER65247 8191 8196 1952 1276 1403 243 1497 325
ER65249 8198 8203 1952 1277 1404 243 1498 325
ER65251 8205 8210 1953 1278 1405 243 1499 325
ER65260 8240 8245 1955 1279 1406 243 1500 0
ER65262 8247 8252 1955 1280 1407 243 1501 0
ER65264 8254 8259 1956 1281 1408 243 1502 0
ER65266 8261 8266 1956 1282 1409 243 1503 0
ER65268 8268 8273 1957 1283 1410 243 1504 0
ER65290 8345 8350 1962 1284 1411 243 1505 325
ER65292 8352 8357 1962 1285 1412 243 1506 325
ER65294 8359 8364 1963 1286 1413 243 1507 325
ER65296 8366 8371 1963 1287 1414 243 1508 325
ER65298 8373 8378 1964 1288 1415 243 1509 325
ER65319 8456 8461 1969 1289 1416 244 624 0
ER65328 8491 8496 1972 1290 1417 243 1510 0
ER65330 8498 8503 1972 1291 1418 243 1511 0
"""),
    ),
    2017: Wave(
        wave=2017,
        setup='family/2017/FAM2017ER.sps',
        setup_sha256='24abae319022d4e3da9bce8052455dfee6b00b7b9c642004eddcfa06cb8d59e5',
        codebook='family/2017/FAM2017ER_codebook.pdf',
        codebook_sha256='19bfba9f7a3fecc82a18711466e2b2a5f00b49c9d3db0f9f8587795fad2bf8c1',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            'Keep G amounts for 2016 in their reported units, separate from generated annual income. Rent, dividends and interest may include a spouse share. Trust income includes royalties.',
            "The two adults have separate retirement pay or pensions, annuities, IRAs and other retirement income. Other family members have combined retirement and annuity income. G's VA amount can include several benefit types.",
            'W43 and W44 combine private annuity and IRA additions since January 2015. W48 and W49 combine pension, private annuity and IRA cash-outs for the same period.',
            'P52 records multiple status mentions. Receiving now is one of its answers. Keep P47–49 and P63–65 separate even if a person answers both. Do not infer access or vesting from an eligibility age.',
            'Current and former plan types use 1 formula, 5 account and 7 both.',
            'P45 asks about expected benefits from previous employers, with a qualification about payments that have not yet begun. P46 can say second in the text for slot one. Keep the second-plan reading open alongside the first-plan suffix. Index by numbered label.',
            'W threshold answers refer to the associated flow interval. Keep them separate from amounts. P48 code 1 means withdrawal. P64 code 1 means transfer to a new employer.',
        ),
        absent=(
            'family_ira_addition',
            'family_annuity_addition',
            'family_pension_cashout',
            'family_annuity_cashout',
            'family_ira_cashout',
            'head_royalties',
            'wife_royalties',
            'ofum_retirement_pensions',
            'ofum_annuities',
            'ofum_iras',
            'head_access_before_retirement',
            'head_second_balance',
            'head_vesting',
            'head_exit_access_reported',
            'wife_access_before_retirement',
            'wife_second_balance',
            'wife_vesting',
            'wife_exit_access_reported',
            'family_rmd_identifier',
        ),
        items=_fields(r"""
ER66002 2 6 2 1292 1419 77 - 0
ER67085 2160 2160 392 1293 1420 86 - 0
ER67086 2161 2166 393 1294 1421 116 1512 407
ER67087 2167 2167 393 1295 1422 112 1513 408
ER67102 2182 2182 397 1296 1423 86 - 0
ER67103 2183 2188 397 1297 1424 101 1514 409
ER67104 2189 2189 397 1298 1425 119 1514 409
ER67119 2204 2204 401 1299 1426 86 - 0
ER67120 2205 2210 401 1300 1427 101 1515 410
ER67121 2211 2211 402 1301 1428 112 1515 410
ER67136 2226 2226 405 1302 1429 86 - 0
ER67137 2227 2232 406 1303 1430 101 1516 411
ER67138 2233 2233 406 1304 1431 119 1516 411
ER67203 2313 2313 425 1305 1432 226 924 0
ER67204 2314 2314 425 1306 1433 227 925 0
ER67205 2315 2315 425 1307 1434 228 926 0
ER67206 2316 2316 426 1308 1435 264 1517 0
ER67207 2317 2322 426 1309 1436 101 1518 412
ER67208 2323 2323 426 1310 1437 119 1518 412
ER67222 2337 2337 430 1311 1438 86 - 0
ER67223 2338 2343 431 1312 1439 101 1519 413
ER67224 2344 2344 431 1313 1440 119 1519 413
ER67238 2358 2358 435 1314 1441 86 - 0
ER67239 2359 2364 435 1315 1262 101 1520 414
ER67240 2365 2365 435 1316 1263 120 1520 414
ER67254 2379 2379 439 1317 1442 86 - 0
ER67255 2380 2385 439 1318 1443 101 1521 415
ER67256 2386 2386 439 1319 1444 119 1521 415
ER67270 2400 2400 443 1320 1445 86 - 0
ER67271 2401 2406 443 1321 1446 101 1522 416
ER67272 2407 2407 444 1322 1447 120 1522 416
ER67440 2653 2653 490 1323 1448 99 1365 417
ER67441 2654 2659 490 1131 1449 253 1523 418
ER67442 2660 2660 490 1132 1450 112 1524 419
ER67457 2675 2675 494 1324 1451 99 1365 417
ER67458 2676 2681 495 1134 1424 101 1525 420
ER67459 2682 2682 495 1135 1425 119 1526 420
ER67474 2697 2697 499 1325 1452 99 1365 417
ER67475 2698 2703 499 1137 1427 101 1527 421
ER67476 2704 2704 499 1138 1428 119 1527 421
ER67491 2719 2719 503 1326 1453 99 1365 417
ER67492 2720 2725 503 1140 1430 101 1528 422
ER67493 2726 2726 503 1141 1431 119 1528 422
ER67557 2805 2805 523 1327 1454 254 1365 417
ER67558 2806 2806 524 1328 1455 255 1365 417
ER67559 2807 2807 524 1329 1456 256 1365 417
ER67560 2808 2808 524 1330 1457 265 1365 417
ER67561 2809 2814 525 1146 1436 101 1529 423
ER67562 2815 2815 525 1147 1437 119 1529 423
ER67576 2829 2829 530 1331 1458 99 1365 417
ER67577 2830 2835 530 1149 1439 101 1530 424
ER67578 2836 2836 530 1150 1440 119 1530 424
ER67592 2850 2850 534 1332 1459 99 1365 417
ER67593 2851 2856 534 1152 1262 101 1531 425
ER67594 2857 2857 535 1153 1263 119 1531 425
ER67608 2871 2871 539 1333 1460 99 1365 417
ER67609 2872 2877 539 1334 1443 101 1532 426
ER67610 2878 2878 539 1335 1444 119 1532 426
ER67624 2892 2892 543 1336 1461 99 1365 417
ER67625 2893 2898 543 1155 1446 101 1533 427
ER67626 2899 2899 544 1156 1447 119 1533 427
ER67803 3206 3211 599 715 1462 101 1534 428
ER67804 3212 3212 600 716 1463 119 1534 428
ER67832 3256 3261 608 717 1464 101 1378 429
ER67833 3262 3262 608 718 1465 112 1378 429
ER67888 3361 3361 624 778 1466 86 - 0
ER67889 3362 3370 624 1337 533 121 945 430
ER67890 3371 3371 625 437 534 99 1162 430
ER67891 3372 3372 625 438 535 99 1163 431
ER67892 3373 3373 625 439 536 99 1164 431
ER67893 3374 3374 626 695 1467 86 - 0
ER67894 3375 3383 626 1338 538 121 1165 432
ER67895 3384 3384 626 442 539 99 1166 432
ER67896 3385 3385 626 443 540 99 1167 433
ER67897 3386 3386 627 444 541 99 1168 434
ER67898 3387 3387 627 445 542 99 1169 433
ER67987 3590 3590 657 1339 1468 99 1535 435
ER67988 3591 3591 658 1340 1469 99 1536 436
ER67991 3598 3598 659 1341 1021 99 1536 436
ER67993 3600 3600 659 1342 1470 99 1537 436
ER67994 3601 3601 660 1343 1471 99 1538 437
ER67995 3602 3608 660 1344 1472 124 1539 438
ER67996 3609 3609 661 1345 1473 112 1539 438
ER67997 3610 3613 661 1346 1474 258 1540 438
ER67998 3614 3614 662 1347 1475 99 1541 438
ER67999 3615 3621 662 1348 1476 205 1542 439
ER68000 3622 3622 663 1349 1477 112 1542 439
ER68001 3623 3626 663 1350 1478 259 1543 439
ER68002 3627 3627 664 1351 1479 232 1537 436
ER68003 3628 3628 664 1352 1035 99 1544 440
ER68004 3629 3635 665 1353 1036 104 1545 441
ER68005 3636 3636 665 1354 1037 112 1545 441
ER68006 3637 3640 666 1355 1290 258 1546 441
ER68007 3641 3645 666 1356 1291 260 1547 441
ER68009 3647 3649 667 1357 1039 233 1548 441
ER68010 3650 3658 667 1358 1040 121 1549 440
ER68017 3665 3667 671 1359 1480 234 1185 442
ER68018 3668 3669 671 1360 1481 235 1550 443
ER68019 3670 3672 672 1361 1482 236 1551 442
ER68020 3673 3674 672 1362 1483 237 1187 444
ER68021 3675 3677 673 1363 1484 247 1552 445
ER68023 3679 3685 674 483 1485 104 1553 436
ER68024 3686 3686 674 484 1486 112 1553 436
ER68025 3687 3691 675 485 1487 261 1554 436
ER68036 3707 3707 679 1364 1488 99 1555 446
ER68037 3708 3708 679 1365 1050 99 1556 447
ER68038 3709 3715 679 1366 1051 104 1557 448
ER68039 3716 3716 680 1367 1052 112 1557 448
ER68040 3717 3720 680 1368 1489 258 1558 448
ER68041 3721 3725 681 1369 1490 260 1559 448
ER68042 3726 3726 681 1370 1491 99 979 449
ER68043 3727 3727 682 1371 1492 248 1196 450
ER68044 3728 3728 682 1372 1369 238 1197 450
ER68045 3729 3736 682 1373 1056 138 1198 451
ER68050 3741 3741 684 1374 1493 266 1199 451
ER68051 3742 3749 685 1375 1058 138 1200 452
ER68056 3754 3755 687 1376 1494 182 1201 452
ER68057 3756 3762 687 1377 1495 104 1202 452
ER68058 3763 3763 688 1378 1061 119 1202 452
ER68063 3768 3768 690 1379 1496 267 1203 451
ER68064 3769 3769 691 1380 1497 268 1560 453
ER68065 3770 3770 691 1381 1498 268 1205 453
ER68066 3771 3771 692 1382 1499 268 1206 453
ER68067 3772 3772 692 1383 1500 268 1207 453
ER68068 3773 3773 693 1384 1501 268 1208 453
ER68069 3774 3777 693 1385 1069 269 1386 454
ER68070 3778 3784 694 1386 1070 104 1386 454
ER68071 3785 3785 694 1387 1071 119 1386 454
ER68078 3792 3798 697 1388 1072 104 1387 454
ER68083 3803 3803 699 1389 1073 145 1387 454
ER68084 3804 3804 699 1390 1074 146 1561 455
ER68085 3805 3805 700 1391 1075 146 1562 0
ER68086 3806 3806 700 1392 1076 146 1563 455
ER68087 3807 3807 701 1393 1077 146 1564 455
ER68088 3808 3808 701 1394 1078 146 1565 455
ER68089 3809 3815 702 1395 1502 104 1216 454
ER68095 3822 3823 704 1396 1503 147 1392 454
ER68096 3824 3829 705 1397 1504 101 1393 454
ER68097 3830 3830 705 1398 1505 119 1394 456
ER68098 3831 3835 705 1399 1506 261 1395 456
ER68105 3851 3857 709 1400 1084 104 1221 454
ER68110 3862 3862 711 1401 1507 148 1222 451
ER68111 3863 3870 712 1402 1086 138 1223 457
ER68116 3875 3876 714 1403 1508 140 1224 458
ER68117 3877 3883 714 1404 1509 104 1224 458
ER68118 3884 3884 715 1405 1510 119 1224 458
ER68123 3889 3889 717 1406 1511 99 1225 459
ER68124 3890 3890 718 1407 1371 238 1226 460
ER68125 3891 3898 718 1408 1093 138 1227 461
ER68130 3903 3903 720 1409 1512 270 1228 461
ER68131 3904 3911 721 1410 1095 138 1229 462
ER68136 3916 3917 723 1411 1513 140 1230 463
ER68137 3918 3924 724 1412 1514 104 1230 463
ER68138 3925 3925 724 1413 1098 119 1230 463
ER68143 3930 3930 727 1414 1515 267 1231 461
ER68144 3931 3931 727 1415 1516 268 1566 464
ER68145 3932 3932 728 1416 1517 268 1233 464
ER68146 3933 3933 728 1417 1518 268 1234 464
ER68147 3934 3934 729 1418 1519 268 1235 464
ER68148 3935 3935 729 1419 1520 268 1236 464
ER68149 3936 3939 730 1420 1106 269 1396 465
ER68150 3940 3946 730 1421 1107 104 1396 465
ER68151 3947 3947 731 1422 1108 119 1396 465
ER68158 3954 3960 734 1423 1109 104 1397 465
ER68163 3965 3965 736 1424 1110 145 1397 465
ER68164 3966 3966 736 1425 1111 146 1567 466
ER68165 3967 3967 737 1426 1112 146 1399 466
ER68166 3968 3968 737 1427 1113 146 1400 466
ER68167 3969 3969 738 1428 1114 146 1401 466
ER68168 3970 3970 738 1429 1115 146 1402 466
ER68169 3971 3977 739 1430 1521 104 1403 465
ER68175 3984 3985 741 1431 1522 147 1245 465
ER68176 3986 3991 742 1432 1523 101 1404 465
ER68177 3992 3992 742 1433 1524 119 1404 465
ER68178 3993 3997 743 1434 1525 261 1405 467
ER68185 4013 4019 747 1435 1121 104 1248 465
ER68190 4024 4024 749 1436 1526 148 1249 461
ER68191 4025 4032 750 1437 1123 138 1250 468
ER68196 4037 4038 752 1438 1527 182 1251 468
ER68197 4039 4045 753 1439 1528 104 1252 468
ER68198 4046 4046 753 1440 1529 119 1252 468
ER68204 4052 4052 756 1164 1530 99 1568 469
ER68205 4053 4053 757 1165 1469 99 1569 470
ER68208 4060 4060 758 1166 1021 99 1570 470
ER68210 4062 4062 758 1167 1470 99 1571 470
ER68211 4063 4063 759 1168 1471 99 1572 471
ER68212 4064 4070 759 1169 1531 124 1573 472
ER68213 4071 4071 760 1170 1473 112 1573 472
ER68214 4072 4075 760 1171 1474 258 1574 472
ER68215 4076 4076 761 1172 1475 99 1575 472
ER68216 4077 4083 761 1173 1476 250 1576 473
ER68217 4084 4084 762 1174 1477 112 1576 473
ER68218 4085 4088 763 1175 1478 259 1577 473
ER68219 4089 4089 763 1176 1532 240 1571 470
ER68220 4090 4090 764 1177 1035 99 1578 474
ER68221 4091 4097 764 1178 1036 104 1579 475
ER68222 4098 4098 765 1179 1037 112 1579 475
ER68223 4099 4102 766 1180 1290 258 1580 475
ER68224 4103 4107 766 1181 1291 260 1581 475
ER68226 4109 4111 767 1182 1039 233 1582 475
ER68227 4112 4120 767 1183 1040 121 1583 474
ER68234 4127 4129 771 1184 1480 234 1584 476
ER68235 4130 4131 771 1185 1481 235 1585 477
ER68236 4132 4134 772 1186 1482 236 1586 478
ER68237 4135 4136 773 1187 1483 237 1587 479
ER68238 4137 4139 773 1188 1533 251 1588 480
ER68240 4141 4147 774 1189 1534 104 1589 480
ER68241 4148 4148 774 1190 1535 112 1589 480
ER68242 4149 4153 775 1191 1536 261 1590 480
ER68253 4169 4169 779 1192 1537 99 1591 469
ER68254 4170 4170 779 1193 1538 99 1592 481
ER68255 4171 4177 780 1194 1051 104 1593 482
ER68256 4178 4178 780 1195 1539 112 1594 482
ER68257 4179 4182 781 1196 1540 258 1595 482
ER68258 4183 4187 781 1197 1541 260 1596 482
ER68259 4188 4188 782 1198 1542 99 1434 483
ER68260 4189 4189 782 1199 1492 252 1435 484
ER68261 4190 4190 782 1200 1369 238 1436 485
ER68262 4191 4198 783 1201 1056 138 1437 486
ER68267 4203 4203 785 1202 1493 270 1438 486
ER68268 4204 4211 785 1203 1543 138 1439 487
ER68273 4216 4217 787 1204 1494 182 1440 487
ER68274 4218 4224 788 1205 1544 104 1440 487
ER68275 4225 4225 788 1206 1545 119 1440 487
ER68280 4230 4230 791 1207 1546 267 1441 486
ER68281 4231 4231 791 1208 1547 268 1597 488
ER68282 4232 4232 792 1209 1548 268 1443 488
ER68283 4233 4233 792 1210 1549 268 1444 488
ER68284 4234 4234 793 1211 1550 268 1445 488
ER68285 4235 4235 793 1212 1551 268 1446 488
ER68286 4236 4239 794 1213 1552 269 1447 489
ER68287 4240 4246 794 1214 1178 104 1447 489
ER68288 4247 4247 794 1215 1179 119 1447 489
ER68295 4254 4260 798 1216 1180 104 1448 489
ER68300 4265 4265 800 1217 1553 145 1449 489
ER68301 4266 4266 800 1218 1554 146 1598 490
ER68302 4267 4267 801 1219 1555 146 1599 490
ER68303 4268 4268 801 1220 1556 146 1600 490
ER68304 4269 4269 802 1221 1557 146 1601 490
ER68305 4270 4270 802 1222 1558 146 1602 490
ER68306 4271 4277 803 1223 1559 104 1455 489
ER68312 4284 4285 805 1224 1560 147 1456 489
ER68313 4286 4291 806 1225 1561 101 1457 489
ER68314 4292 4292 806 1226 1562 119 1457 489
ER68315 4293 4297 806 1227 1563 261 1458 489
ER68322 4313 4319 810 1228 1564 104 1459 486
ER68327 4324 4324 812 1229 1565 148 1459 486
ER68328 4325 4332 812 1230 1566 138 1460 491
ER68333 4337 4338 814 1231 1567 182 1461 491
ER68334 4339 4345 815 1232 1568 104 1461 491
ER68335 4346 4346 815 1233 1569 119 1461 491
ER68340 4351 4351 818 1234 1570 99 1462 492
ER68341 4352 4352 818 1235 1371 238 1463 493
ER68342 4353 4360 819 1236 1093 138 1464 494
ER68347 4365 4365 821 1237 1512 270 1465 494
ER68348 4366 4373 821 1238 1095 138 1466 495
ER68353 4378 4379 824 1239 1571 140 1467 495
ER68354 4380 4386 824 1240 1572 104 1468 495
ER68355 4387 4387 825 1241 1061 119 1468 495
ER68360 4392 4392 827 1242 1573 267 1469 494
ER68361 4393 4393 828 1243 1574 268 1603 496
ER68362 4394 4394 828 1244 1575 268 1471 496
ER68363 4395 4395 829 1245 1576 268 1472 496
ER68364 4396 4396 830 1246 1577 268 1473 496
ER68365 4397 4397 830 1247 1578 268 1474 496
ER68366 4398 4401 831 1248 1106 269 1475 497
ER68367 4402 4408 831 1249 1107 104 1475 497
ER68368 4409 4409 832 1250 1108 119 1475 497
ER68375 4416 4422 835 1251 1109 104 1476 497
ER68380 4427 4427 837 1252 1110 145 1476 497
ER68381 4428 4428 838 1253 1111 146 1604 498
ER68382 4429 4429 838 1254 1112 146 1478 498
ER68383 4430 4430 839 1255 1113 146 1479 498
ER68384 4431 4431 839 1256 1114 146 1480 498
ER68385 4432 4432 840 1257 1115 146 1481 498
ER68386 4433 4439 840 1258 1521 104 1482 497
ER68392 4446 4447 843 1259 1579 147 1483 497
ER68393 4448 4453 843 1260 1580 101 1484 497
ER68394 4454 4454 844 1261 1581 119 1484 497
ER68395 4455 4459 844 1262 1582 261 1485 497
ER68402 4475 4481 848 1263 1583 104 1486 497
ER68407 4486 4486 850 1264 1526 148 1487 494
ER68408 4487 4494 851 1265 1123 138 1488 499
ER68413 4499 4500 853 1266 1527 182 1489 499
ER68414 4501 4507 854 1267 1584 104 1489 499
ER68415 4508 4508 854 1268 1585 119 1489 499
ER71275 8194 8200 1991 1441 1586 241 1490 0
ER71294 8268 8273 1996 1442 1587 242 1605 0
ER71296 8275 8280 1997 1443 1588 243 1606 0
ER71298 8282 8287 1997 1444 1589 243 1607 0
ER71300 8289 8294 1998 1445 1590 243 1608 0
ER71303 8303 8309 1998 1446 1591 241 1495 417
ER71322 8377 8382 2003 1447 1592 242 1609 417
ER71324 8384 8389 2004 1448 1593 243 1610 417
ER71326 8391 8396 2005 1449 1594 243 1611 417
ER71328 8398 8403 2005 1450 1595 243 1612 417
ER71337 8433 8438 2007 1451 1596 243 1613 0
ER71339 8440 8445 2008 1452 1597 243 1614 0
ER71341 8447 8452 2008 1453 1598 243 1615 0
ER71343 8454 8459 2009 1454 1599 243 1616 0
ER71345 8461 8466 2009 1455 1600 243 1617 0
ER71367 8538 8543 2014 1456 1601 243 1618 417
ER71369 8545 8550 2015 1457 1602 243 1619 417
ER71371 8552 8557 2015 1458 1603 243 1620 417
ER71373 8559 8564 2016 1459 1604 243 1621 417
ER71375 8566 8571 2016 1460 1605 243 1622 417
ER71396 8649 8654 2021 1461 1606 244 624 0
ER71405 8684 8689 2024 1462 1607 243 1623 0
ER71407 8691 8696 2024 1463 1608 243 1624 0
"""),
    ),
    2019: Wave(
        wave=2019,
        setup='family/2019/FAM2019ER.sps',
        setup_sha256='c9f8ba8698779aeaf239c0eea4b1f98d32975b1c77767acfd35601fcb883a5b0',
        codebook='family/2019/fam2019er_codebook.pdf',
        codebook_sha256='ce637e37e0f5e306dd7f10455e85069b56c9b13d5c138d3eb4b9c8d6a8452406',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            'Keep G amounts for 2018 in their reported units, separate from generated annual income. Rent, dividends and interest may include a spouse share. Trust income includes royalties.',
            "The two adults have separate retirement pay or pensions, annuities, IRAs and other retirement income. Other family members have combined retirement and annuity income. G's VA amount can include several benefit types.",
            'W43 and W44 combine private annuity and IRA additions since January 2017. W48 and W49 combine pension, private annuity and IRA cash-outs for the same period.',
            'P52 records multiple status mentions. Receiving now is one of its answers. Keep P47–49 and P63–65 separate even if a person answers both. Do not infer access or vesting from an eligibility age.',
            'Current and former plan types use 1 formula, 5 account and 7 both.',
            'P45 asks about expected benefits from previous employers, with a qualification about payments that have not yet begun. P46 can say second in the text for slot one. Keep the second-plan reading open alongside the first-plan suffix. Index by numbered label.',
            'W threshold answers refer to the associated flow interval. Keep them separate from amounts. P48 code 1 means withdrawal. P64 code 1 means transfer to a new employer.',
        ),
        absent=(
            'family_ira_addition',
            'family_annuity_addition',
            'family_pension_cashout',
            'family_annuity_cashout',
            'family_ira_cashout',
            'head_royalties',
            'wife_royalties',
            'ofum_retirement_pensions',
            'ofum_annuities',
            'ofum_iras',
            'head_access_before_retirement',
            'head_second_balance',
            'head_vesting',
            'head_exit_access_reported',
            'head_employer_benefit_age',
            'head_full_age',
            'head_any_age',
            'wife_access_before_retirement',
            'wife_second_balance',
            'wife_vesting',
            'wife_exit_access_reported',
            'wife_employer_benefit_age',
            'wife_full_age',
            'wife_any_age',
            'family_rmd_identifier',
        ),
        items=_fields(r"""
ER72002 2 6 2 1464 1609 77 - 0
ER73108 2193 2193 401 1293 1610 86 - 0
ER73109 2194 2199 401 1294 1421 116 1625 500
ER73110 2200 2200 401 1295 1422 112 1626 501
ER73125 2215 2215 405 1296 1611 86 - 0
ER73126 2216 2221 406 1297 1424 101 1627 502
ER73127 2222 2222 406 1298 1425 119 1627 502
ER73142 2237 2237 410 1299 1612 86 - 0
ER73143 2238 2243 410 1300 1427 101 1628 503
ER73144 2244 2244 410 1301 1428 112 1628 503
ER73159 2259 2259 414 1302 1613 86 - 0
ER73160 2260 2265 414 1303 1430 101 1629 504
ER73161 2266 2273 414 1304 1431 119 1629 504
ER73226 2353 2353 433 1305 1614 226 924 0
ER73227 2354 2354 434 1306 1615 227 925 0
ER73228 2355 2355 434 1307 1616 228 926 0
ER73229 2356 2356 434 1308 1617 264 1517 0
ER73230 2357 2362 434 1309 1618 101 1630 505
ER73231 2363 2363 435 1310 1619 119 1630 505
ER73245 2377 2377 439 1311 1620 86 - 0
ER73246 2378 2383 439 1312 1439 101 1631 506
ER73247 2384 2384 439 1313 1440 119 1631 506
ER73261 2398 2398 443 1314 1621 86 - 0
ER73262 2399 2404 443 1315 1262 101 1632 507
ER73263 2405 2405 444 1316 1263 120 1632 507
ER73277 2419 2419 447 1317 1622 86 - 0
ER73278 2420 2425 447 1318 1443 101 1633 508
ER73279 2426 2426 448 1319 1444 119 1633 508
ER73293 2440 2440 452 1320 1623 86 - 0
ER73294 2441 2446 452 1321 1446 101 1634 509
ER73295 2447 2447 452 1322 1447 120 1634 509
ER73463 2693 2693 498 1323 1624 99 1365 510
ER73464 2694 2699 498 1131 1449 253 1635 511
ER73465 2700 2700 499 1132 1450 112 1636 512
ER73480 2715 2715 503 1324 1625 99 1365 510
ER73481 2716 2721 503 1134 1424 101 1637 513
ER73482 2722 2722 503 1135 1425 119 1638 513
ER73497 2737 2737 507 1465 1626 99 1365 510
ER73498 2738 2743 507 1137 1427 101 1639 514
ER73499 2744 2744 507 1138 1428 119 1639 514
ER73514 2759 2759 511 1326 1627 99 1365 510
ER73515 2760 2765 511 1140 1430 101 1640 515
ER73516 2766 2773 512 1141 1431 119 1640 515
ER73580 2852 2852 532 1327 1628 254 1365 510
ER73581 2853 2853 532 1328 1629 255 1365 510
ER73582 2854 2854 532 1329 1630 256 1365 510
ER73583 2855 2855 533 1330 1631 265 1365 510
ER73584 2856 2861 533 1146 1618 101 1641 516
ER73585 2862 2862 533 1147 1619 119 1641 516
ER73599 2876 2876 538 1331 1632 99 1365 510
ER73600 2877 2882 538 1149 1439 101 1642 517
ER73601 2883 2883 538 1150 1440 119 1642 517
ER73615 2897 2897 542 1332 1633 99 1365 510
ER73616 2898 2903 543 1152 1262 101 1643 518
ER73617 2904 2904 543 1153 1263 119 1643 518
ER73631 2918 2918 547 1333 1634 99 1365 510
ER73632 2919 2924 547 1334 1443 101 1644 519
ER73633 2925 2925 547 1335 1444 119 1644 519
ER73647 2939 2939 551 1336 1635 99 1365 510
ER73648 2940 2945 551 1155 1446 101 1645 520
ER73649 2946 2946 552 1156 1447 119 1645 520
ER73826 3253 3258 607 715 1636 101 1534 521
ER73827 3259 3259 608 716 1637 119 1534 521
ER73860 3316 3321 618 717 1638 101 1646 522
ER73861 3322 3322 618 718 1639 112 1646 522
ER73916 3421 3421 634 778 1640 86 - 0
ER73917 3422 3430 635 1466 533 121 945 523
ER73918 3431 3431 635 437 534 99 1162 523
ER73919 3432 3432 635 438 535 99 1163 524
ER73920 3433 3433 636 439 536 99 1164 524
ER73921 3434 3434 636 695 1641 86 - 0
ER73922 3435 3443 636 1467 538 121 1165 525
ER73923 3444 3444 636 442 539 99 1166 525
ER73924 3445 3445 637 443 540 99 1167 526
ER73925 3446 3446 637 444 541 99 1168 527
ER73926 3447 3447 638 445 542 99 1169 526
ER74015 3650 3650 668 1339 1468 99 1647 528
ER74016 3651 3651 668 1340 1469 99 1648 529
ER74019 3658 3658 669 1341 1021 99 1649 530
ER74021 3660 3660 670 1342 1470 99 1650 529
ER74022 3661 3661 670 1343 1471 99 1651 531
ER74023 3662 3668 671 1344 1472 124 1652 532
ER74024 3669 3669 671 1345 1473 112 1652 532
ER74025 3670 3673 671 1346 1474 258 1653 532
ER74026 3674 3674 672 1347 1475 99 1654 532
ER74027 3675 3681 672 1348 1476 205 1655 533
ER74028 3682 3682 673 1349 1477 112 1655 533
ER74029 3683 3686 673 1350 1478 259 1656 533
ER74030 3687 3687 674 1351 1642 272 1650 529
ER74031 3688 3688 674 1352 1035 99 1657 534
ER74032 3689 3695 675 1353 1036 104 1658 535
ER74033 3696 3696 675 1354 1037 112 1658 535
ER74034 3697 3700 676 1355 1290 258 1659 535
ER74035 3701 3705 676 1356 1291 260 1660 535
ER74036 3706 3714 677 1358 1040 121 1657 534
ER74043 3721 3723 680 1363 1484 247 1661 536
ER74045 3725 3731 680 483 1485 104 1662 537
ER74046 3732 3732 681 484 1486 112 1662 537
ER74047 3733 3737 681 485 1487 261 1663 537
ER74058 3753 3753 686 1364 1488 99 1664 538
ER74059 3754 3754 686 1365 1643 99 1665 539
ER74060 3755 3761 686 1366 1051 104 1666 540
ER74061 3762 3762 687 1367 1052 112 1666 540
ER74062 3763 3766 687 1368 1489 258 1667 541
ER74063 3767 3771 688 1369 1490 260 1668 542
ER74064 3772 3772 688 1370 1491 99 979 528
ER74065 3773 3773 689 1371 1492 248 1196 543
ER74066 3774 3774 689 1372 1644 272 1197 543
ER74067 3775 3782 689 1373 1056 138 1669 544
ER74072 3787 3787 691 1374 1493 266 1670 544
ER74073 3788 3795 692 1375 1058 138 1200 545
ER74078 3800 3801 694 1376 1494 182 1201 545
ER74079 3802 3808 694 1377 1495 104 1202 545
ER74080 3809 3809 695 1378 1061 119 1202 545
ER74085 3814 3814 697 1379 1496 267 1203 544
ER74086 3815 3815 698 1380 1497 268 1560 546
ER74087 3816 3816 698 1381 1498 268 1205 546
ER74088 3817 3817 699 1382 1499 268 1206 546
ER74089 3818 3818 699 1383 1500 268 1207 546
ER74090 3819 3819 700 1384 1501 268 1208 546
ER74091 3820 3823 700 1385 1069 273 1671 547
ER74092 3824 3830 701 1386 1070 104 1671 547
ER74093 3831 3831 701 1387 1071 119 1386 547
ER74098 3836 3842 703 1388 1072 104 1387 547
ER74103 3847 3847 705 1389 1073 145 1387 547
ER74104 3848 3848 706 1390 1074 146 1561 548
ER74105 3849 3849 706 1391 1075 146 1562 0
ER74106 3850 3850 706 1392 1076 146 1563 548
ER74107 3851 3851 707 1393 1077 146 1564 548
ER74108 3852 3852 707 1394 1078 146 1565 548
ER74109 3853 3859 708 1395 1502 104 1216 547
ER74115 3866 3867 710 1396 1503 147 1392 547
ER74116 3868 3873 711 1397 1504 101 1393 547
ER74117 3874 3874 711 1398 1505 119 1394 549
ER74118 3875 3879 711 1399 1506 261 1395 549
ER74125 3895 3901 715 1400 1084 104 1221 547
ER74130 3906 3906 717 1401 1507 148 1222 544
ER74131 3907 3914 718 1402 1086 138 1223 550
ER74136 3919 3920 720 1403 1508 140 1224 551
ER74137 3921 3927 720 1404 1509 104 1224 551
ER74138 3928 3928 721 1405 1510 119 1224 551
ER74143 3933 3933 723 1406 1511 99 1225 552
ER74144 3934 3934 724 1407 1645 274 1226 553
ER74145 3935 3942 724 1408 1093 138 1227 554
ER74150 3947 3947 726 1409 1512 270 1228 554
ER74151 3948 3955 727 1410 1095 138 1229 555
ER74156 3960 3961 729 1411 1513 140 1230 556
ER74157 3962 3968 730 1412 1514 104 1230 556
ER74158 3969 3969 730 1413 1098 119 1230 556
ER74163 3974 3974 733 1414 1515 267 1231 554
ER74164 3975 3975 733 1415 1516 268 1566 557
ER74165 3976 3976 734 1416 1517 268 1233 557
ER74166 3977 3977 734 1417 1518 268 1234 557
ER74167 3978 3978 735 1418 1519 268 1235 557
ER74168 3979 3979 735 1419 1520 268 1236 557
ER74169 3980 3983 736 1420 1106 273 1396 558
ER74170 3984 3990 736 1421 1107 104 1396 558
ER74171 3991 3991 737 1422 1108 119 1396 558
ER74176 3996 4002 739 1423 1109 104 1397 558
ER74181 4007 4007 741 1424 1110 145 1397 558
ER74182 4008 4008 741 1425 1111 146 1567 559
ER74183 4009 4009 742 1426 1112 146 1399 559
ER74184 4010 4010 742 1427 1113 146 1400 559
ER74185 4011 4011 743 1428 1114 146 1401 559
ER74186 4012 4012 743 1429 1115 146 1402 559
ER74187 4013 4019 744 1430 1521 104 1403 558
ER74193 4026 4027 746 1431 1522 147 1245 558
ER74194 4028 4033 747 1432 1523 101 1404 558
ER74195 4034 4034 747 1433 1524 119 1404 558
ER74196 4035 4039 748 1434 1525 261 1405 560
ER74203 4055 4061 752 1435 1121 104 1248 558
ER74208 4066 4066 754 1436 1526 148 1249 554
ER74209 4067 4074 755 1437 1123 138 1250 561
ER74214 4079 4080 757 1438 1527 182 1251 561
ER74215 4081 4087 758 1439 1528 104 1252 561
ER74216 4088 4088 758 1440 1529 119 1252 561
ER74222 4094 4094 761 1164 1530 99 1672 562
ER74223 4095 4095 762 1165 1469 99 1673 563
ER74226 4102 4102 763 1166 1021 99 1674 564
ER74228 4104 4104 763 1167 1470 99 1675 563
ER74229 4105 4105 764 1168 1471 99 1676 565
ER74230 4106 4112 764 1169 1531 124 1677 566
ER74231 4113 4113 764 1170 1473 112 1677 566
ER74232 4114 4117 765 1171 1474 258 1678 566
ER74233 4118 4118 765 1172 1475 99 1679 566
ER74234 4119 4125 766 1173 1476 250 1680 567
ER74235 4126 4126 766 1174 1477 112 1680 567
ER74236 4127 4130 767 1175 1478 259 1681 567
ER74237 4131 4131 767 1176 1646 272 1675 563
ER74238 4132 4132 768 1177 1035 99 1682 568
ER74239 4133 4139 768 1178 1036 104 1683 569
ER74240 4140 4140 769 1179 1037 112 1683 569
ER74241 4141 4144 769 1180 1290 258 1684 569
ER74242 4145 4149 770 1181 1291 260 1685 569
ER74243 4150 4158 770 1183 1040 121 1682 568
ER74250 4165 4167 773 1188 1533 251 1686 570
ER74252 4169 4175 774 1189 1534 104 1687 571
ER74253 4176 4176 774 1190 1535 112 1687 571
ER74254 4177 4181 775 1191 1536 261 1688 571
ER74265 4197 4197 779 1192 1647 99 1689 572
ER74266 4198 4198 780 1193 1538 99 1690 573
ER74267 4199 4205 780 1194 1051 104 1691 574
ER74268 4206 4206 780 1195 1539 112 1691 574
ER74269 4207 4210 781 1196 1540 258 1692 575
ER74270 4211 4215 781 1197 1541 260 1693 576
ER74271 4216 4216 782 1198 1542 99 1694 562
ER74272 4217 4217 782 1199 1492 252 1435 577
ER74273 4218 4218 783 1200 1648 274 1695 577
ER74274 4219 4226 783 1201 1056 138 1696 578
ER74279 4231 4231 785 1202 1493 270 1697 578
ER74280 4232 4239 786 1203 1543 138 1698 579
ER74285 4244 4245 788 1204 1494 182 1699 579
ER74286 4246 4252 788 1205 1544 104 1699 579
ER74287 4253 4253 789 1206 1545 119 1699 579
ER74292 4258 4258 791 1207 1546 267 1700 578
ER74293 4259 4259 792 1208 1547 268 1701 580
ER74294 4260 4260 792 1209 1548 268 1702 580
ER74295 4261 4261 793 1210 1549 268 1703 580
ER74296 4262 4262 793 1211 1550 268 1704 580
ER74297 4263 4263 794 1212 1551 268 1705 580
ER74298 4264 4267 794 1213 1552 273 1706 581
ER74299 4268 4274 795 1214 1178 104 1706 581
ER74300 4275 4275 795 1215 1179 119 1706 581
ER74305 4280 4286 797 1216 1180 104 1707 581
ER74310 4291 4291 799 1217 1553 145 1707 581
ER74311 4292 4292 800 1218 1554 146 1708 582
ER74312 4293 4293 800 1219 1555 146 1709 582
ER74313 4294 4294 801 1220 1556 146 1710 582
ER74314 4295 4295 801 1221 1557 146 1711 582
ER74315 4296 4296 802 1222 1558 146 1712 582
ER74316 4297 4303 802 1223 1559 104 1713 581
ER74322 4310 4311 805 1224 1560 147 1714 581
ER74323 4312 4317 805 1225 1561 101 1715 581
ER74324 4318 4318 806 1226 1562 119 1715 581
ER74325 4319 4323 806 1227 1563 261 1716 581
ER74332 4339 4345 809 1228 1564 104 1717 578
ER74337 4350 4350 811 1229 1565 148 1717 578
ER74338 4351 4358 812 1230 1566 138 1718 583
ER74343 4363 4364 814 1231 1567 182 1719 583
ER74344 4365 4371 814 1232 1568 104 1719 583
ER74345 4372 4372 815 1233 1569 119 1719 583
ER74350 4377 4377 817 1234 1570 99 1720 584
ER74351 4378 4378 818 1235 1645 274 1721 585
ER74352 4379 4386 818 1236 1093 138 1722 586
ER74357 4391 4391 820 1237 1512 270 1723 586
ER74358 4392 4399 821 1238 1095 138 1724 587
ER74363 4404 4405 823 1239 1571 140 1725 587
ER74364 4406 4412 824 1240 1572 104 1726 587
ER74365 4413 4413 824 1241 1061 119 1726 587
ER74370 4418 4418 827 1242 1573 267 1727 586
ER74371 4419 4419 827 1243 1574 268 1728 588
ER74372 4420 4420 828 1244 1575 268 1729 588
ER74373 4421 4421 828 1245 1576 268 1730 588
ER74374 4422 4422 829 1246 1577 268 1731 588
ER74375 4423 4423 829 1247 1578 268 1732 588
ER74376 4424 4427 830 1248 1106 273 1733 589
ER74377 4428 4434 830 1249 1107 104 1733 589
ER74378 4435 4435 831 1250 1108 119 1733 589
ER74383 4440 4446 833 1251 1109 104 1734 589
ER74388 4451 4451 835 1252 1110 145 1734 589
ER74389 4452 4452 836 1253 1111 146 1735 590
ER74390 4453 4453 836 1254 1112 146 1736 590
ER74391 4454 4454 837 1255 1113 146 1737 590
ER74392 4455 4455 837 1256 1114 146 1738 590
ER74393 4456 4456 838 1257 1115 146 1739 590
ER74394 4457 4463 838 1258 1521 104 1740 589
ER74400 4470 4471 841 1259 1579 147 1741 589
ER74401 4472 4477 841 1260 1580 101 1742 589
ER74402 4478 4478 842 1261 1581 119 1742 589
ER74403 4479 4483 842 1262 1582 261 1743 589
ER74410 4499 4505 846 1263 1583 104 1744 589
ER74415 4510 4510 848 1264 1526 148 1745 586
ER74416 4511 4518 849 1265 1123 138 1746 591
ER74421 4523 4524 851 1266 1527 182 1747 591
ER74422 4525 4531 852 1267 1584 104 1747 591
ER74423 4532 4532 852 1268 1585 119 1747 591
ER77297 8310 8316 1976 1468 1649 241 1490 0
ER77316 8384 8389 1981 1469 1650 242 1748 0
ER77318 8391 8396 1981 1470 1651 243 1749 0
ER77320 8398 8403 1982 1471 1652 243 1750 0
ER77322 8405 8410 1982 1472 1653 243 1751 0
ER77325 8419 8425 1983 1473 1654 241 1495 510
ER77344 8493 8498 1988 1474 1655 242 1752 510
ER77346 8500 8505 1989 1475 1656 243 1753 510
ER77348 8507 8512 1989 1476 1657 243 1754 510
ER77350 8514 8519 1990 1477 1658 243 1755 510
ER77359 8549 8554 1992 1478 1659 243 1756 0
ER77361 8556 8561 1992 1479 1660 243 1757 0
ER77363 8563 8568 1993 1480 1661 243 1758 0
ER77365 8570 8575 1993 1481 1662 243 1759 0
ER77367 8577 8582 1994 1482 1663 243 1760 0
ER77389 8654 8659 1999 1483 1664 243 1761 510
ER77391 8661 8666 2000 1484 1665 243 1762 510
ER77393 8668 8673 2000 1485 1666 243 1763 510
ER77395 8675 8680 2001 1486 1667 243 1764 510
ER77397 8682 8687 2001 1487 1668 243 1765 510
ER77418 8765 8770 2006 1488 1669 244 624 0
ER77427 8800 8805 2009 1489 1670 243 1766 0
ER77429 8807 8812 2009 1490 1671 243 1767 0
"""),
    ),
    2021: Wave(
        wave=2021,
        setup='family/2021/FAM2021ER.sps',
        setup_sha256='50526906dafd86271074ba15fd426ab7030c2b62f29acf3d819b577fdc9442e2',
        codebook='family/2021/FAM2021ER_codebook.pdf',
        codebook_sha256='e3b88ef394952fa05b9b98eb7f05bf9a99896840515942562aa37399e1bcd462',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            'Keep G amounts for 2020 in their reported units, separate from generated annual income. Rent, dividends and interest may include a spouse share. Trust income includes royalties.',
            "The two adults have separate retirement pay or pensions, annuities, IRAs and other retirement income. Other family members have combined retirement and annuity income. G's VA amount can include several benefit types.",
            'W43 and W44 combine private annuity and IRA additions since January 2019. W48 and W49 combine pension, private annuity and IRA cash-outs for the same period.',
            'P52 records multiple status mentions. Receiving now is one of its answers. Keep P47–49 and P63–65 separate even if a person answers both. Do not infer access or vesting from an eligibility age.',
            'Current and former plan types use 1 formula, 5 account and 7 both.',
            'P45 asks about expected benefits from previous employers, with a qualification about payments that have not yet begun. P46 can say second in the text for slot one. Keep the second-plan reading open alongside the first-plan suffix. Index by numbered label.',
            'W threshold answers refer to the associated flow interval. Keep them separate from amounts. P48 code 1 means withdrawal. P64 code 1 means transfer to a new employer.',
        ),
        absent=(
            'family_ira_addition',
            'family_annuity_addition',
            'family_pension_cashout',
            'family_annuity_cashout',
            'family_ira_cashout',
            'head_royalties',
            'wife_royalties',
            'ofum_retirement_pensions',
            'ofum_annuities',
            'ofum_iras',
            'head_access_before_retirement',
            'head_second_balance',
            'head_vesting',
            'head_exit_access_reported',
            'head_employer_benefit_age',
            'head_full_age',
            'head_any_age',
            'wife_access_before_retirement',
            'wife_second_balance',
            'wife_vesting',
            'wife_exit_access_reported',
            'wife_employer_benefit_age',
            'wife_full_age',
            'wife_any_age',
            'family_rmd_identifier',
        ),
        items=_fields(r"""
ER78002 2 6 2 1491 1672 77 - 0
ER79205 2352 2352 443 1293 1673 86 - 0
ER79206 2353 2358 443 1294 1421 116 1768 592
ER79207 2359 2359 444 1295 1422 112 1769 593
ER79222 2374 2374 448 1296 1674 86 - 0
ER79223 2375 2380 448 1297 1424 101 1770 594
ER79224 2381 2381 448 1298 1425 119 1770 594
ER79239 2396 2396 452 1299 1675 86 - 0
ER79240 2397 2402 452 1300 1427 101 1771 595
ER79241 2403 2403 452 1301 1428 112 1771 595
ER79256 2418 2418 456 1302 1676 86 - 0
ER79257 2419 2424 456 1303 1430 101 1772 596
ER79258 2425 2425 457 1304 1431 119 1772 596
ER79322 2504 2504 474 1305 1677 226 924 0
ER79323 2505 2505 474 1306 1678 227 925 0
ER79324 2506 2506 475 1307 1679 228 926 0
ER79325 2507 2507 475 1308 1680 264 1517 0
ER79326 2508 2513 475 1309 1681 101 1773 597
ER79327 2514 2514 475 1310 1682 119 1773 597
ER79341 2528 2528 479 1311 1683 86 - 0
ER79342 2529 2534 480 1312 1439 101 1774 598
ER79343 2535 2535 480 1313 1440 119 1774 598
ER79357 2549 2549 484 1314 1684 86 - 0
ER79358 2550 2555 484 1315 1262 101 1775 599
ER79359 2556 2556 484 1316 1263 120 1775 599
ER79373 2570 2570 488 1317 1685 86 - 0
ER79374 2571 2576 488 1318 1443 101 1776 600
ER79375 2577 2577 488 1319 1444 119 1776 600
ER79389 2591 2591 492 1320 1686 86 - 0
ER79390 2592 2597 493 1321 1446 101 1777 601
ER79391 2598 2598 493 1322 1447 120 1777 601
ER79585 2885 2885 547 1323 1687 99 1365 602
ER79586 2886 2891 547 1131 1449 253 1778 603
ER79587 2892 2892 547 1132 1450 112 1779 604
ER79602 2907 2907 551 1324 1688 99 1365 602
ER79603 2908 2913 551 1134 1424 101 1780 605
ER79604 2914 2914 552 1135 1425 119 1781 605
ER79619 2929 2929 555 1465 1689 99 1365 602
ER79620 2930 2935 556 1137 1427 101 1782 606
ER79621 2936 2936 556 1138 1428 119 1782 606
ER79636 2951 2951 560 1326 1690 99 1365 602
ER79637 2952 2957 560 1140 1430 101 1783 607
ER79638 2958 2958 560 1141 1431 119 1783 607
ER79701 3036 3036 579 1327 1691 254 1365 602
ER79702 3037 3037 579 1328 1692 255 1365 602
ER79703 3038 3038 579 1329 1693 256 1365 602
ER79704 3039 3039 580 1330 1694 265 1365 602
ER79705 3040 3045 580 1146 1681 101 1784 608
ER79706 3046 3046 580 1147 1682 119 1784 608
ER79720 3060 3060 585 1331 1695 99 1365 602
ER79721 3061 3066 585 1149 1439 101 1785 609
ER79722 3067 3067 585 1150 1440 119 1785 609
ER79736 3081 3081 589 1332 1696 99 1365 602
ER79737 3082 3087 590 1152 1262 101 1786 610
ER79738 3088 3088 590 1153 1263 119 1786 610
ER79752 3102 3102 594 1333 1697 99 1365 602
ER79753 3103 3108 594 1334 1443 101 1787 611
ER79754 3109 3109 594 1335 1444 119 1787 611
ER79768 3123 3123 598 1336 1698 99 1365 602
ER79769 3124 3129 598 1155 1446 101 1788 612
ER79770 3130 3130 599 1156 1447 119 1788 612
ER79948 3438 3443 654 715 1699 101 1534 613
ER79949 3444 3444 654 716 1700 119 1534 613
ER79982 3501 3506 664 717 1701 101 1646 614
ER79983 3507 3507 664 718 1702 112 1646 614
ER80038 3606 3606 681 778 1703 86 - 0
ER80039 3607 3615 681 1492 533 121 945 615
ER80040 3616 3616 681 437 534 99 1162 615
ER80041 3617 3617 681 438 535 99 1163 616
ER80042 3618 3618 682 439 536 99 1164 616
ER80043 3619 3619 682 695 1704 86 - 0
ER80044 3620 3628 682 1493 538 121 1165 617
ER80045 3629 3629 683 442 539 99 1166 617
ER80046 3630 3630 683 443 540 99 1167 618
ER80047 3631 3631 683 444 541 99 1168 619
ER80048 3632 3632 684 445 542 99 1169 618
ER80138 3836 3836 715 1339 1468 99 1647 620
ER80139 3837 3837 715 1340 1469 99 1648 621
ER80142 3844 3844 716 1341 1021 99 1649 622
ER80144 3846 3846 717 1342 1470 99 1650 621
ER80145 3847 3847 717 1343 1471 99 1651 623
ER80146 3848 3854 718 1344 1472 124 1652 624
ER80147 3855 3855 718 1345 1473 112 1652 624
ER80148 3856 3859 718 1346 1474 258 1653 624
ER80149 3860 3860 719 1347 1475 99 1654 624
ER80150 3861 3867 719 1348 1476 205 1655 625
ER80151 3868 3868 720 1349 1477 112 1655 625
ER80152 3869 3872 720 1350 1478 259 1656 625
ER80153 3873 3873 721 1351 1642 272 1650 621
ER80154 3874 3874 721 1352 1035 99 1657 626
ER80155 3875 3881 722 1353 1036 104 1658 627
ER80156 3882 3882 722 1354 1037 112 1658 627
ER80157 3883 3886 723 1355 1290 258 1659 627
ER80158 3887 3891 723 1356 1291 260 1660 627
ER80159 3892 3900 724 1358 1040 121 1657 626
ER80166 3907 3909 727 1363 1484 247 1661 628
ER80167 3910 3916 727 483 1485 104 1662 629
ER80168 3917 3917 728 484 1486 112 1662 629
ER80169 3918 3922 728 485 1487 261 1663 629
ER80180 3938 3938 732 1364 1488 99 1664 630
ER80181 3939 3939 733 1365 1050 99 1665 631
ER80182 3940 3946 733 1366 1051 104 1666 632
ER80183 3947 3947 733 1367 1052 112 1666 632
ER80184 3948 3951 734 1368 1489 258 1667 633
ER80185 3952 3956 734 1369 1490 260 1668 634
ER80186 3957 3957 735 1370 1491 99 979 620
ER80187 3958 3958 735 1371 1492 248 1196 635
ER80188 3959 3959 735 1372 1705 272 1197 635
ER80189 3960 3967 736 1373 1056 138 1669 636
ER80194 3972 3972 738 1374 1493 266 1670 636
ER80195 3973 3980 738 1375 1058 138 1200 637
ER80200 3985 3986 741 1376 1494 182 1201 637
ER80201 3987 3993 741 1377 1495 104 1202 637
ER80202 3994 3994 742 1378 1061 119 1202 637
ER80207 3999 3999 744 1379 1496 267 1203 636
ER80208 4000 4000 745 1380 1497 268 1560 638
ER80209 4001 4001 745 1381 1498 268 1205 638
ER80210 4002 4002 746 1382 1499 268 1206 638
ER80211 4003 4003 746 1383 1500 268 1207 638
ER80212 4004 4004 747 1384 1501 268 1208 638
ER80213 4005 4008 747 1385 1069 276 1386 639
ER80214 4009 4015 748 1386 1070 104 1386 639
ER80215 4016 4016 748 1387 1071 119 1386 639
ER80220 4021 4027 750 1388 1072 104 1387 639
ER80225 4032 4032 752 1389 1073 145 1387 639
ER80226 4033 4033 753 1390 1074 146 1561 640
ER80227 4034 4034 753 1391 1075 146 1562 0
ER80228 4035 4035 753 1392 1076 146 1563 640
ER80229 4036 4036 754 1393 1077 146 1564 640
ER80230 4037 4037 754 1394 1078 146 1565 640
ER80231 4038 4044 755 1395 1502 104 1216 639
ER80237 4051 4052 757 1396 1503 147 1392 639
ER80238 4053 4058 758 1397 1504 101 1393 639
ER80239 4059 4059 758 1398 1505 119 1394 641
ER80240 4060 4064 758 1399 1506 261 1395 641
ER80247 4080 4086 762 1400 1084 104 1221 639
ER80252 4091 4091 764 1401 1507 148 1222 636
ER80253 4092 4099 765 1402 1086 138 1223 642
ER80258 4104 4105 767 1403 1508 140 1224 643
ER80259 4106 4112 767 1404 1509 104 1224 643
ER80260 4113 4113 768 1405 1510 119 1224 643
ER80265 4118 4118 770 1406 1511 99 1225 644
ER80266 4119 4119 771 1407 1706 277 1226 645
ER80267 4120 4127 771 1408 1093 138 1227 646
ER80272 4132 4132 773 1409 1512 270 1228 646
ER80273 4133 4140 774 1410 1095 138 1229 647
ER80278 4145 4146 776 1411 1513 140 1230 648
ER80279 4147 4153 777 1412 1514 104 1230 648
ER80280 4154 4154 777 1413 1098 119 1230 648
ER80285 4159 4159 780 1414 1515 267 1231 646
ER80286 4160 4160 780 1415 1516 268 1566 649
ER80287 4161 4161 781 1416 1517 268 1233 649
ER80288 4162 4162 781 1417 1518 268 1234 649
ER80289 4163 4163 782 1418 1519 268 1235 649
ER80290 4164 4164 782 1419 1520 268 1236 649
ER80291 4165 4168 783 1420 1106 276 1396 650
ER80292 4169 4175 783 1421 1107 104 1396 650
ER80293 4176 4176 784 1422 1108 119 1396 650
ER80298 4181 4187 786 1423 1109 104 1397 650
ER80303 4192 4192 788 1424 1110 145 1397 650
ER80304 4193 4193 788 1425 1111 146 1567 651
ER80305 4194 4194 789 1426 1112 146 1399 651
ER80306 4195 4195 789 1427 1113 146 1400 651
ER80307 4196 4196 790 1428 1114 146 1401 651
ER80308 4197 4197 790 1429 1115 146 1402 651
ER80309 4198 4204 791 1430 1521 104 1403 650
ER80315 4211 4212 793 1431 1522 147 1245 650
ER80316 4213 4218 794 1432 1523 101 1404 650
ER80317 4219 4219 794 1433 1524 119 1404 650
ER80318 4220 4224 795 1434 1525 261 1405 652
ER80325 4240 4246 799 1435 1121 104 1248 650
ER80330 4251 4251 801 1436 1526 148 1249 646
ER80331 4252 4259 802 1437 1123 138 1250 653
ER80336 4264 4265 804 1438 1527 182 1251 653
ER80337 4266 4272 805 1439 1528 104 1252 653
ER80338 4273 4273 805 1440 1529 119 1252 653
ER80344 4279 4279 808 1164 1530 99 1672 654
ER80345 4280 4280 809 1165 1469 99 1673 655
ER80348 4287 4287 810 1166 1021 99 1674 656
ER80350 4289 4289 810 1167 1470 99 1675 655
ER80351 4290 4290 811 1168 1471 99 1676 657
ER80352 4291 4297 811 1169 1531 124 1677 658
ER80353 4298 4298 811 1170 1473 112 1677 658
ER80354 4299 4302 812 1171 1474 258 1678 658
ER80355 4303 4303 812 1172 1475 99 1679 658
ER80356 4304 4310 813 1173 1476 250 1680 659
ER80357 4311 4311 813 1174 1477 112 1680 659
ER80358 4312 4315 814 1175 1478 259 1681 659
ER80359 4316 4316 814 1176 1646 272 1675 655
ER80360 4317 4317 815 1177 1035 99 1682 660
ER80361 4318 4324 815 1178 1036 104 1683 661
ER80362 4325 4325 816 1179 1037 112 1683 661
ER80363 4326 4329 816 1180 1290 258 1684 661
ER80364 4330 4334 817 1181 1291 260 1685 661
ER80365 4335 4343 817 1183 1040 121 1682 660
ER80372 4350 4352 820 1188 1533 251 1686 662
ER80373 4353 4359 821 1189 1534 104 1687 663
ER80374 4360 4360 821 1190 1535 112 1687 663
ER80375 4361 4365 822 1191 1536 261 1688 663
ER80386 4381 4381 826 1192 1537 99 1689 664
ER80387 4382 4382 826 1193 1538 99 1690 665
ER80388 4383 4389 827 1194 1051 104 1691 666
ER80389 4390 4390 827 1195 1539 112 1691 666
ER80390 4391 4394 828 1196 1540 258 1692 667
ER80391 4395 4399 828 1197 1541 260 1693 668
ER80392 4400 4400 828 1198 1542 99 1694 654
ER80393 4401 4401 829 1199 1492 252 1435 669
ER80394 4402 4402 829 1200 1707 277 1695 669
ER80395 4403 4410 830 1201 1056 138 1696 670
ER80400 4415 4415 832 1202 1493 270 1697 670
ER80401 4416 4423 832 1203 1543 138 1698 671
ER80406 4428 4429 835 1204 1494 182 1699 671
ER80407 4430 4436 835 1205 1544 104 1699 671
ER80408 4437 4437 836 1206 1545 119 1699 671
ER80413 4442 4442 838 1207 1546 267 1700 670
ER80414 4443 4443 839 1208 1547 268 1701 672
ER80415 4444 4444 839 1209 1548 268 1702 672
ER80416 4445 4445 840 1210 1549 268 1703 672
ER80417 4446 4446 840 1211 1550 268 1704 672
ER80418 4447 4447 841 1212 1551 268 1705 672
ER80419 4448 4451 841 1213 1552 276 1706 673
ER80420 4452 4458 842 1214 1178 104 1706 673
ER80421 4459 4459 842 1215 1179 119 1706 673
ER80426 4464 4470 844 1216 1180 104 1707 673
ER80431 4475 4475 846 1217 1553 145 1707 673
ER80432 4476 4476 847 1218 1554 146 1708 674
ER80433 4477 4477 847 1219 1555 146 1709 674
ER80434 4478 4478 848 1220 1556 146 1710 674
ER80435 4479 4479 848 1221 1557 146 1711 674
ER80436 4480 4480 849 1222 1558 146 1712 674
ER80437 4481 4487 849 1223 1559 104 1713 673
ER80443 4494 4495 852 1224 1560 147 1714 673
ER80444 4496 4501 852 1225 1561 101 1715 673
ER80445 4502 4502 853 1226 1562 119 1715 673
ER80446 4503 4507 853 1227 1563 261 1716 673
ER80453 4523 4529 856 1228 1564 104 1717 670
ER80458 4534 4534 858 1229 1565 148 1717 670
ER80459 4535 4542 859 1230 1566 138 1718 675
ER80464 4547 4548 861 1231 1567 182 1719 675
ER80465 4549 4555 861 1232 1568 104 1719 675
ER80466 4556 4556 862 1233 1569 119 1719 675
ER80471 4561 4561 864 1234 1570 99 1720 676
ER80472 4562 4562 865 1235 1706 277 1721 677
ER80473 4563 4570 865 1236 1093 138 1722 678
ER80478 4575 4575 867 1237 1512 270 1723 678
ER80479 4576 4583 868 1238 1095 138 1724 679
ER80484 4588 4589 870 1239 1571 140 1725 679
ER80485 4590 4596 871 1240 1572 104 1726 679
ER80486 4597 4597 871 1241 1061 119 1726 679
ER80491 4602 4602 874 1242 1573 267 1727 678
ER80492 4603 4603 874 1243 1574 268 1728 680
ER80493 4604 4604 875 1244 1575 268 1729 680
ER80494 4605 4605 875 1245 1576 268 1730 680
ER80495 4606 4606 876 1246 1577 268 1731 680
ER80496 4607 4607 876 1247 1578 268 1732 680
ER80497 4608 4611 877 1248 1106 276 1733 681
ER80498 4612 4618 877 1249 1107 104 1733 681
ER80499 4619 4619 878 1250 1108 119 1733 681
ER80504 4624 4630 880 1251 1109 104 1734 681
ER80509 4635 4635 882 1252 1110 145 1734 681
ER80510 4636 4636 883 1253 1111 146 1735 682
ER80511 4637 4637 883 1254 1112 146 1736 682
ER80512 4638 4638 884 1255 1113 146 1737 682
ER80513 4639 4639 884 1256 1114 146 1738 682
ER80514 4640 4640 885 1257 1115 146 1739 682
ER80515 4641 4647 885 1258 1521 104 1740 681
ER80521 4654 4655 888 1259 1579 147 1741 681
ER80522 4656 4661 888 1260 1580 101 1742 681
ER80523 4662 4662 889 1261 1581 119 1742 681
ER80524 4663 4667 889 1262 1582 261 1743 681
ER80531 4683 4689 893 1263 1583 104 1744 681
ER80536 4694 4694 895 1264 1526 148 1745 678
ER80537 4695 4702 896 1265 1123 138 1746 683
ER80542 4707 4708 898 1266 1527 182 1747 683
ER80543 4709 4715 899 1267 1584 104 1747 683
ER80544 4716 4716 899 1268 1585 119 1747 683
ER81624 6557 6563 1340 1494 1708 241 1490 0
ER81643 6631 6636 1345 1495 1709 242 1789 0
ER81645 6638 6643 1345 1496 1710 243 1790 0
ER81647 6645 6650 1346 1497 1711 243 1791 0
ER81649 6652 6657 1346 1498 1712 243 1792 0
ER81652 6666 6672 1347 1499 1713 241 1495 602
ER81671 6740 6745 1352 1500 1714 242 1793 602
ER81673 6747 6752 1353 1501 1715 243 1794 602
ER81675 6754 6759 1353 1502 1716 243 1795 602
ER81677 6761 6766 1354 1503 1717 243 1796 602
ER81686 6796 6801 1356 1504 1718 243 1797 0
ER81688 6803 6808 1356 1505 1719 243 1798 0
ER81690 6810 6815 1357 1506 1720 243 1799 0
ER81692 6817 6822 1357 1507 1721 243 1800 0
ER81694 6824 6829 1358 1508 1722 243 1801 0
ER81716 6901 6906 1363 1509 1723 243 1802 602
ER81718 6908 6913 1364 1510 1724 243 1803 602
ER81720 6915 6920 1364 1511 1725 243 1804 602
ER81722 6922 6927 1365 1512 1726 243 1805 602
ER81724 6929 6934 1365 1513 1727 243 1806 602
ER81745 7012 7017 1370 1514 1728 244 624 0
ER81754 7047 7052 1373 1515 1729 243 1807 0
ER81756 7054 7059 1373 1516 1730 243 1808 0
"""),
    ),
    2023: Wave(
        wave=2023,
        setup='family/2023/FAM2023ER.sps',
        setup_sha256='915755685965a41743e96e42abbbfdddd7eab1df33234e462b0813b25d4df169',
        codebook='family/2023/FAM2023ER_codebook.pdf',
        codebook_sha256='85a4078ebb79146d023df3d9d4e2d2ef6017eced849656ca39f4b740cb5a5688',
        notes=(
            'Absences refer only to the pinned family setup and codebook. Keys head and wife include reference person and spouse or partner respectively.',
            'Keep G amounts for 2022 in their reported units, separate from generated annual income. Rent, dividends and interest may include a spouse share. Trust income includes royalties.',
            "The two adults have separate retirement pay or pensions, annuities, IRAs and other retirement income. Other family members have combined retirement and annuity income. G's VA amount can include several benefit types.",
            'W43 and W44 combine private annuity and IRA additions since January 2021. W48 and W49 combine pension, private annuity and IRA cash-outs for the same period.',
            'P52 records multiple status mentions. Receiving now is one of its answers. Keep P47–49 and P63–65 separate even if a person answers both. Do not infer access or vesting from an eligibility age.',
            'Current and former plan types use 1 formula, 5 account and 7 both.',
            'P45 asks about expected benefits from previous employers, with a qualification about payments that have not yet begun. P46 can say second in the text for slot one. Keep the second-plan reading open alongside the first-plan suffix. Index by numbered label.',
            'W threshold answers refer to the associated flow interval. Keep them separate from amounts. P48 code 1 means withdrawal. P64 code 1 means transfer to a new employer.',
        ),
        absent=(
            'family_ira_addition',
            'family_annuity_addition',
            'family_pension_cashout',
            'family_annuity_cashout',
            'family_ira_cashout',
            'head_royalties',
            'wife_royalties',
            'ofum_retirement_pensions',
            'ofum_annuities',
            'ofum_iras',
            'head_access_before_retirement',
            'head_second_balance',
            'head_vesting',
            'head_exit_access_reported',
            'head_employer_benefit_age',
            'head_full_age',
            'head_any_age',
            'wife_access_before_retirement',
            'wife_second_balance',
            'wife_vesting',
            'wife_exit_access_reported',
            'wife_employer_benefit_age',
            'wife_full_age',
            'wife_any_age',
            'family_rmd_identifier',
        ),
        items=_fields(r"""
ER82002 2 6 2 1517 1731 77 - 0
ER83180 2325 2325 431 1293 1732 86 - 0
ER83181 2326 2331 431 1294 1421 116 1809 684
ER83182 2332 2332 431 1295 1422 112 1810 685
ER83197 2347 2347 435 1296 1733 86 - 0
ER83198 2348 2353 435 1297 1424 101 1811 686
ER83199 2354 2354 436 1298 1425 119 1811 686
ER83214 2369 2369 439 1299 1734 86 - 0
ER83215 2370 2375 440 1300 1427 101 1812 687
ER83216 2376 2376 440 1301 1428 112 1812 687
ER83231 2391 2391 444 1302 1735 86 - 0
ER83232 2392 2397 444 1303 1430 101 1813 688
ER83233 2398 2398 444 1304 1431 119 1813 688
ER83297 2477 2477 462 1305 1736 226 924 0
ER83298 2478 2478 462 1306 1737 227 925 0
ER83299 2479 2479 462 1307 1738 228 926 0
ER83300 2480 2480 462 1308 1739 264 1517 0
ER83301 2481 2486 463 1309 1740 101 1814 689
ER83302 2487 2487 463 1310 1741 119 1814 689
ER83316 2501 2501 467 1311 1742 86 - 0
ER83317 2502 2507 467 1312 1439 101 1815 690
ER83318 2508 2508 468 1313 1440 119 1815 690
ER83332 2522 2522 472 1314 1743 86 - 0
ER83333 2523 2528 472 1315 1262 101 1816 691
ER83334 2529 2529 472 1316 1263 120 1816 691
ER83348 2543 2543 476 1317 1744 86 - 0
ER83349 2544 2549 476 1318 1443 101 1817 692
ER83350 2550 2550 476 1319 1444 119 1817 692
ER83364 2564 2564 480 1320 1745 86 - 0
ER83365 2565 2570 480 1321 1446 101 1818 693
ER83366 2571 2571 481 1322 1447 120 1818 693
ER83554 2843 2843 533 1323 1746 99 1365 694
ER83555 2844 2849 533 1131 1449 253 1819 695
ER83556 2850 2850 534 1132 1450 112 1820 696
ER83571 2865 2865 537 1324 1747 99 1365 694
ER83572 2866 2871 538 1134 1424 101 1821 697
ER83573 2872 2872 538 1135 1425 119 1822 697
ER83588 2887 2887 542 1465 1748 99 1365 694
ER83589 2888 2893 542 1137 1427 101 1823 698
ER83590 2894 2894 542 1138 1428 119 1823 698
ER83605 2909 2909 546 1326 1749 99 1365 694
ER83606 2910 2915 546 1140 1430 101 1824 699
ER83607 2916 2916 546 1141 1431 119 1824 699
ER83670 2994 2994 565 1327 1750 254 1365 694
ER83671 2995 2995 566 1328 1751 255 1365 694
ER83672 2996 2996 566 1329 1752 256 1365 694
ER83673 2997 2997 566 1330 1753 265 1365 694
ER83674 2998 3003 566 1146 1740 101 1825 700
ER83675 3004 3004 567 1147 1741 119 1825 700
ER83689 3018 3018 571 1331 1754 99 1365 694
ER83690 3019 3024 572 1149 1439 101 1826 701
ER83691 3025 3025 572 1150 1440 119 1826 701
ER83705 3039 3039 576 1332 1755 99 1365 694
ER83706 3040 3045 576 1152 1262 101 1827 702
ER83707 3046 3046 576 1153 1263 119 1827 702
ER83721 3060 3060 580 1333 1756 99 1365 694
ER83722 3061 3066 580 1334 1443 101 1828 703
ER83723 3067 3067 581 1335 1444 119 1828 703
ER83737 3081 3081 585 1336 1757 99 1365 694
ER83738 3082 3087 585 1155 1446 101 1829 704
ER83739 3088 3088 585 1156 1447 119 1829 704
ER83917 3396 3401 640 715 1758 101 1534 705
ER83918 3402 3402 641 716 1759 119 1534 705
ER83952 3460 3465 651 717 1760 101 1646 706
ER83953 3466 3466 651 718 1761 112 1646 706
ER84008 3565 3565 668 778 1762 86 - 0
ER84009 3566 3574 668 1518 533 121 945 707
ER84010 3575 3575 668 437 534 99 1162 707
ER84011 3576 3576 668 438 535 99 1163 708
ER84012 3577 3577 669 439 536 99 1164 708
ER84013 3578 3578 669 695 1763 86 - 0
ER84014 3579 3587 669 1519 538 121 1165 709
ER84015 3588 3588 670 442 539 99 1166 709
ER84016 3589 3589 670 443 540 99 1167 710
ER84017 3590 3590 670 444 541 99 1168 711
ER84018 3591 3591 671 445 542 99 1169 710
ER84108 3795 3795 702 1339 1468 99 1647 712
ER84109 3796 3796 702 1340 1469 99 1648 713
ER84112 3803 3803 703 1341 1021 99 1649 714
ER84114 3805 3805 704 1342 1470 99 1650 713
ER84115 3806 3806 704 1343 1471 99 1651 715
ER84116 3807 3813 705 1344 1472 124 1652 716
ER84117 3814 3814 705 1345 1473 112 1652 716
ER84118 3815 3818 705 1346 1474 258 1653 716
ER84119 3819 3819 706 1347 1475 99 1654 716
ER84120 3820 3826 706 1348 1476 205 1655 717
ER84121 3827 3827 707 1349 1477 112 1655 717
ER84122 3828 3831 707 1350 1478 259 1656 717
ER84123 3832 3832 708 1351 1642 272 1650 713
ER84124 3833 3833 708 1352 1035 99 1657 718
ER84125 3834 3840 709 1353 1036 104 1658 719
ER84126 3841 3841 709 1354 1037 112 1658 719
ER84127 3842 3845 710 1355 1290 258 1659 719
ER84128 3846 3850 710 1356 1291 260 1660 719
ER84129 3851 3859 711 1358 1040 121 1657 718
ER84136 3866 3868 714 1363 1484 247 1661 720
ER84137 3869 3875 714 483 1485 104 1662 721
ER84138 3876 3876 715 484 1486 112 1662 721
ER84139 3877 3881 715 485 1487 261 1663 721
ER84150 3897 3897 719 1364 1488 99 1664 722
ER84151 3898 3898 720 1365 1050 99 1665 723
ER84152 3899 3905 720 1366 1051 104 1666 724
ER84153 3906 3906 720 1367 1052 112 1666 724
ER84154 3907 3910 721 1368 1489 258 1667 725
ER84155 3911 3915 721 1369 1490 260 1668 726
ER84156 3916 3916 722 1370 1491 99 979 712
ER84157 3917 3917 722 1371 1492 278 1196 727
ER84158 3918 3918 722 1372 1764 272 1197 727
ER84159 3919 3926 723 1373 1056 138 1669 728
ER84164 3931 3931 725 1374 1493 266 1670 728
ER84165 3932 3939 725 1375 1058 138 1200 729
ER84170 3944 3945 728 1376 1494 182 1201 729
ER84171 3946 3952 728 1377 1495 104 1202 729
ER84172 3953 3953 729 1378 1061 119 1202 729
ER84177 3958 3958 731 1379 1496 267 1203 728
ER84178 3959 3959 732 1380 1497 268 1560 730
ER84179 3960 3960 732 1381 1498 268 1205 730
ER84180 3961 3961 733 1382 1499 268 1206 730
ER84181 3962 3962 733 1383 1500 268 1207 730
ER84182 3963 3963 734 1384 1501 268 1208 730
ER84183 3964 3967 734 1385 1069 279 1386 731
ER84184 3968 3974 735 1386 1070 104 1386 731
ER84185 3975 3975 735 1387 1071 119 1386 731
ER84190 3980 3986 737 1388 1072 104 1387 731
ER84195 3991 3991 739 1389 1073 145 1387 731
ER84196 3992 3992 740 1390 1074 146 1561 732
ER84197 3993 3993 740 1391 1075 146 1562 0
ER84198 3994 3994 740 1392 1076 146 1563 732
ER84199 3995 3995 741 1393 1077 146 1564 732
ER84200 3996 3996 741 1394 1078 146 1565 732
ER84201 3997 4003 742 1395 1502 104 1216 731
ER84207 4010 4011 744 1396 1503 147 1392 731
ER84208 4012 4017 745 1397 1504 101 1393 731
ER84209 4018 4018 745 1398 1505 119 1394 733
ER84210 4019 4023 745 1399 1506 261 1395 733
ER84217 4039 4045 749 1400 1084 104 1221 731
ER84222 4050 4050 751 1401 1507 148 1222 728
ER84223 4051 4058 752 1402 1086 138 1223 734
ER84228 4063 4064 754 1403 1508 140 1224 735
ER84229 4065 4071 754 1404 1509 104 1224 735
ER84230 4072 4072 755 1405 1510 119 1224 735
ER84235 4077 4077 757 1406 1511 99 1225 736
ER84236 4078 4078 758 1407 1765 277 1226 737
ER84237 4079 4086 758 1408 1093 138 1227 738
ER84242 4091 4091 760 1409 1512 270 1228 738
ER84243 4092 4099 761 1410 1095 138 1229 739
ER84248 4104 4105 763 1411 1513 140 1230 740
ER84249 4106 4112 764 1412 1514 104 1230 740
ER84250 4113 4113 764 1413 1098 119 1230 740
ER84255 4118 4118 767 1414 1515 267 1231 738
ER84256 4119 4119 767 1415 1516 268 1566 741
ER84257 4120 4120 768 1416 1517 268 1233 741
ER84258 4121 4121 768 1417 1518 268 1234 741
ER84259 4122 4122 769 1418 1519 268 1235 741
ER84260 4123 4123 769 1419 1520 268 1236 741
ER84261 4124 4127 770 1420 1106 279 1396 742
ER84262 4128 4134 770 1421 1107 104 1396 742
ER84263 4135 4135 771 1422 1108 119 1396 742
ER84268 4140 4146 773 1423 1109 104 1397 742
ER84273 4151 4151 775 1424 1110 145 1397 742
ER84274 4152 4152 775 1425 1111 146 1567 743
ER84275 4153 4153 776 1426 1112 146 1399 743
ER84276 4154 4154 776 1427 1113 146 1400 743
ER84277 4155 4155 777 1428 1114 146 1401 743
ER84278 4156 4156 777 1429 1115 146 1402 743
ER84279 4157 4163 778 1430 1521 104 1403 742
ER84285 4170 4171 780 1431 1522 147 1245 742
ER84286 4172 4177 781 1432 1523 101 1404 742
ER84287 4178 4178 781 1433 1524 119 1404 742
ER84288 4179 4183 782 1434 1525 261 1405 744
ER84295 4199 4205 786 1435 1121 104 1248 742
ER84300 4210 4210 788 1436 1526 148 1249 738
ER84301 4211 4218 789 1437 1123 138 1250 745
ER84306 4223 4224 791 1438 1527 182 1251 745
ER84307 4225 4231 792 1439 1528 104 1252 745
ER84308 4232 4232 792 1440 1529 119 1252 745
ER84314 4238 4238 795 1164 1530 99 1672 746
ER84315 4239 4239 796 1165 1469 99 1673 747
ER84318 4246 4246 797 1166 1021 99 1674 748
ER84320 4248 4248 797 1167 1470 99 1675 747
ER84321 4249 4249 798 1168 1471 99 1676 749
ER84322 4250 4256 798 1169 1531 124 1677 750
ER84323 4257 4257 798 1170 1473 112 1677 750
ER84324 4258 4261 799 1171 1474 258 1678 750
ER84325 4262 4262 799 1172 1475 99 1679 750
ER84326 4263 4269 800 1173 1476 250 1680 751
ER84327 4270 4270 800 1174 1477 112 1680 751
ER84328 4271 4274 801 1175 1478 259 1681 751
ER84329 4275 4275 801 1176 1646 272 1675 747
ER84330 4276 4276 802 1177 1035 99 1682 752
ER84331 4277 4283 802 1178 1036 104 1683 753
ER84332 4284 4284 803 1179 1037 112 1683 753
ER84333 4285 4288 803 1180 1290 258 1684 753
ER84334 4289 4293 804 1181 1291 260 1685 753
ER84335 4294 4302 804 1183 1040 121 1682 752
ER84342 4309 4311 807 1188 1533 251 1686 754
ER84343 4312 4318 808 1189 1534 104 1687 755
ER84344 4319 4319 808 1190 1535 112 1687 755
ER84345 4320 4324 809 1191 1536 261 1688 755
ER84356 4340 4340 813 1192 1537 99 1689 756
ER84357 4341 4341 813 1193 1538 99 1690 757
ER84358 4342 4348 814 1194 1051 104 1691 758
ER84359 4349 4349 814 1195 1539 112 1691 758
ER84360 4350 4353 815 1196 1540 258 1692 759
ER84361 4354 4358 815 1197 1541 260 1693 760
ER84362 4359 4359 815 1198 1542 99 1694 746
ER84363 4360 4360 816 1199 1492 280 1435 761
ER84364 4361 4361 816 1200 1766 277 1695 761
ER84365 4362 4369 817 1201 1056 138 1696 762
ER84370 4374 4374 819 1202 1493 270 1697 762
ER84371 4375 4382 819 1203 1543 138 1698 763
ER84376 4387 4388 822 1204 1494 182 1699 763
ER84377 4389 4395 822 1205 1544 104 1699 763
ER84378 4396 4396 823 1206 1545 119 1699 763
ER84383 4401 4401 825 1207 1546 267 1700 762
ER84384 4402 4402 826 1208 1547 268 1701 764
ER84385 4403 4403 826 1209 1548 268 1702 764
ER84386 4404 4404 827 1210 1549 268 1703 764
ER84387 4405 4405 827 1211 1550 268 1704 764
ER84388 4406 4406 828 1212 1551 268 1705 764
ER84389 4407 4410 828 1213 1552 279 1706 765
ER84390 4411 4417 829 1214 1178 104 1706 765
ER84391 4418 4418 829 1215 1179 119 1706 765
ER84396 4423 4429 831 1216 1180 104 1707 765
ER84401 4434 4434 833 1217 1553 145 1707 765
ER84402 4435 4435 834 1218 1554 146 1708 766
ER84403 4436 4436 834 1219 1555 146 1709 766
ER84404 4437 4437 835 1220 1556 146 1710 766
ER84405 4438 4438 835 1221 1557 146 1711 766
ER84406 4439 4439 836 1222 1558 146 1712 766
ER84407 4440 4446 836 1223 1559 104 1713 765
ER84413 4453 4454 839 1224 1560 147 1714 765
ER84414 4455 4460 839 1225 1561 101 1715 765
ER84415 4461 4461 840 1226 1562 119 1715 765
ER84416 4462 4466 840 1227 1563 261 1716 765
ER84423 4482 4488 843 1228 1564 104 1717 762
ER84428 4493 4493 845 1229 1565 148 1717 762
ER84429 4494 4501 846 1230 1566 138 1718 767
ER84434 4506 4507 848 1231 1567 182 1719 767
ER84435 4508 4514 848 1232 1568 104 1719 767
ER84436 4515 4515 849 1233 1569 119 1719 767
ER84441 4520 4520 851 1234 1570 99 1720 768
ER84442 4521 4521 852 1235 1765 277 1721 769
ER84443 4522 4529 852 1236 1093 138 1722 770
ER84448 4534 4534 854 1237 1512 270 1723 770
ER84449 4535 4542 855 1238 1095 138 1724 771
ER84454 4547 4548 857 1239 1571 140 1725 771
ER84455 4549 4555 858 1240 1572 104 1726 771
ER84456 4556 4556 858 1241 1061 119 1726 771
ER84461 4561 4561 861 1242 1573 267 1727 770
ER84462 4562 4562 861 1243 1574 268 1728 772
ER84463 4563 4563 862 1244 1575 268 1729 772
ER84464 4564 4564 862 1245 1576 268 1730 772
ER84465 4565 4565 863 1246 1577 268 1731 772
ER84466 4566 4566 863 1247 1578 268 1732 772
ER84467 4567 4570 864 1248 1106 279 1733 773
ER84468 4571 4577 864 1249 1107 104 1733 773
ER84469 4578 4578 865 1250 1108 119 1733 773
ER84474 4583 4589 867 1251 1109 104 1734 773
ER84479 4594 4594 869 1252 1110 145 1734 773
ER84480 4595 4595 870 1253 1111 146 1735 774
ER84481 4596 4596 870 1254 1112 146 1736 774
ER84482 4597 4597 871 1255 1113 146 1737 774
ER84483 4598 4598 871 1256 1114 146 1738 774
ER84484 4599 4599 872 1257 1115 146 1739 774
ER84485 4600 4606 872 1258 1521 104 1740 773
ER84491 4613 4614 875 1259 1579 147 1741 773
ER84492 4615 4620 875 1260 1580 101 1742 773
ER84493 4621 4621 876 1261 1581 119 1742 773
ER84494 4622 4626 876 1262 1582 261 1743 773
ER84501 4642 4648 880 1263 1583 104 1744 773
ER84506 4653 4653 882 1264 1526 148 1745 770
ER84507 4654 4661 883 1265 1123 138 1746 775
ER84512 4666 4667 885 1266 1527 182 1747 775
ER84513 4668 4674 886 1267 1584 104 1747 775
ER84514 4675 4675 886 1268 1585 119 1747 775
ER85478 6311 6317 1258 1520 1767 241 1490 0
ER85497 6385 6390 1263 1521 1768 242 1830 0
ER85499 6392 6397 1263 1522 1769 243 1831 0
ER85501 6399 6404 1264 1523 1770 243 1832 0
ER85503 6406 6411 1264 1524 1771 243 1833 0
ER85506 6420 6426 1265 1525 1772 241 1495 694
ER85525 6494 6499 1270 1526 1773 242 1834 694
ER85527 6501 6506 1271 1527 1774 243 1835 694
ER85529 6508 6513 1271 1528 1775 243 1836 694
ER85531 6515 6520 1272 1529 1776 243 1837 694
ER85540 6550 6555 1274 1530 1777 243 1838 0
ER85542 6557 6562 1274 1531 1778 243 1839 0
ER85544 6564 6569 1275 1532 1779 243 1840 0
ER85546 6571 6576 1275 1533 1780 243 1841 0
ER85548 6578 6583 1276 1534 1781 243 1842 0
ER85570 6655 6660 1281 1535 1782 243 1843 694
ER85572 6662 6667 1282 1536 1783 243 1844 694
ER85574 6669 6674 1282 1537 1784 243 1845 694
ER85576 6676 6681 1283 1538 1785 243 1846 694
ER85578 6683 6688 1283 1539 1786 243 1847 694
ER85599 6766 6771 1288 1540 1787 244 624 0
ER85608 6801 6806 1291 1541 1788 243 1848 0
ER85610 6808 6813 1291 1542 1789 243 1849 0
"""),
    ),
}

_REVIEW: dict[int, str] = {
    1975: "63b3a8e986f89b35e57aa17bf4fe1a070ff7ee561e657329bde23d7674bb9ae3",
    1976: "7537c847939b55a239255cd8000f69a33998ed784eff73b56ae32cb38a60cac3",
    1977: "2a3d05af259df3dfceae9de3a59ca96980031b36fc627deccaa89b42d02c29a2",
    1978: "cd9af56049b4b521542cb576b2711e601c9957f398b51188f9950ff7ee82fa42",
    1979: "612b0effb83d1c6edfe3a33aa84f42301038e7a18d2df7c66b337a19888c867a",
    1980: "796e18a32eba1dcf79cb0bf5296e54f9ed74bf3427f623703843df305826ebfd",
    1981: "e8db6a42605708be389566ec319464c0ef08b849bea18cb808657d30691eee21",
    1982: "0240cde63ceac2a39a2fd7fb1dfc65fe7a13ea6229e4947356ebc4eba2ff5023",
    1983: "303ad4223a12365fcf596e42e68fe3b4376232b86a15d00ef1686305f40e560b",
    1984: "af6cb597e3bd2da0510061020ceb57468769fb873c9d16a7ebe18b0112f7ff82",
    1985: "a140a581b1751757759d268764ac807797f46f85a5b38cd587d326c492379476",
    1986: "f6bb8249d23be226333de145ee37afca500274e860f1b681fb5951e88d48ad63",
    1987: "c094edcfd421e146b8c1e7a06e188998c44689b1536e4e8a12a0e1d1e71671af",
    1988: "bb5b298cf623b284334bc72d97e3e8588ce646fdd5290e663cc64f3c211fece8",
    1989: "dde38ebff574fbf7031b7c8e0580b0eb994af6a5dcaf4c9451e8f7f098fc7d18",
    1990: "db13836f6defabe379ad31e333ebb1cdd42c737198fc77215578182449a7dc62",
    1991: "d969946b290f1560e37ce22b4833aaf96ce4a955a2215949255a1c64d1cb1a93",
    1992: "72fda8015e227fcc0447668cdd01cfb767fc17cd995a68b0217e084495c4f34e",
    1993: "79f003a9517fd77df26c9fc4d045852f0ed6788d25796958f66ae80ff2a3cf67",
    1994: "ede70ace06a53dac71bc615f0237d85275c43887f6fe976087008d52672b0161",
    1995: "c40fe44a06788121423b6f072823e4888438fdd5f416f8c3ec1caf4f03facca2",
    1996: "5004dcd344e8543c5c5900604d228357bf94571ee7656cb78c46319ab18047f7",
    1997: "dbe9cbe9a8d2e585925e75ce44b80afa274878317421a0b14d07f33da11001e1",
    1999: "9b3ac87643b3d1e25deb91fdbbfbf0e64d59a980390579cf8688d74c4c12eec2",
    2001: "28222f36cc1a93f9280b1cbcd5d2aeccd61b6a6d46acbf64121c7714f0c6905f",
    2003: "a2f922dc8b1e8b057f0f2546ef675a3c259d7b65be46169251f8f1d24934d89f",
    2005: "a1b39917a4f20417cc8f808f4ace4494407f541d08da66629d2a2ccedea3bf52",
    2007: "71a2c5cb1af7165f786881847ed9749d0f3b1eb2fe0a5f303bc0926f4a22f8cf",
    2009: "33c80345bdf47daeca074a46b0d5c17980d63a311c89399ab3cd594ca14ba547",
    2011: "06bd8fd69c0d9b60d79167617d0f9b0cdd0b5d9aae1ef4f4470e5ed49d2232ef",
    2013: "741d3728124ceace1787fce494dc24e75230d7e8e6b5d67fddd6a8178d202c8c",
    2015: "b0cf91f170a809ccd5a12ea02a419588655cf67660fe1fa4afecf8fb0bef5468",
    2017: "2d29b46744f87032bab4513fa88a1921092d196bd13fc343343cdbd83c4f4aed",
    2019: "0a4b43fd978bb9870e664be6f59668e9ed5f6c29c9693f5c8cccd56a51c2b133",
    2021: "77bf4b64c83ee90289b41ebae5b9aa655208b9a47c43518d2293ffcd45d4b305",
    2023: "ce623d20c053607aa102bf4def84a1a4778d6af822b0286ef2018a5a60754541",
}
# fmt: on
