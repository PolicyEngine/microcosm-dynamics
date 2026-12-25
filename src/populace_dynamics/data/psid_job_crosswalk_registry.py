"""Pinned PSID job-context metadata and explicit value adjudication.

PSID use follows the project's data-access record. This registry contains
metadata only. It opens a named JSON artifact or an SPSS setup, never a
family data file, archive, codebook or questionnaire. Codebook pages and
question identifiers locate the source of each domain; source text never
supplies an inferred missing-value disposition.

Invariants (the reader module supplies the record-attachment checks):

* This module pins each wave file's metadata. A public function returns a
  meaning or a fact only for a wave, or a row of one, that equals its pin
  in every field. The metadata must be plain JSON, since a subclass, or
  its type, can redefine equality. A function that acts on a caller's
  metadata checks and uses only its own copy, since a path callback, an
  iterable or another thread can change the caller's object after a
  check. Whoever edits a wave file has to change its pin.
* Every pinned wave also passes the checks below, which run first. They
  match questions, answers, labels and slots against known wording, so
  they catch many wrong edits. They can't catch them all, since a slot and
  a codebook's note about its codes are free text.
* Verify only regular files opened without following links beneath the
  setup root. A setup holds the five commands every staged setup holds,
  once each and in that order, and they declare each variable's exact
  label and inclusive columns. Any other, missing, repeated or misplaced
  command refuses.
* Tokens are plain bytes of the inclusive field width. Adjudication
  retains them unchanged. Both signed endpoints must fit that width.
* Every listed code has exactly one explicit disposition; unverified raises.
* Every government, employment and incorporation meaning, "other" and
  "both" included, must equal the reading of its exact answer under a
  reviewed question. Postal identity requires a reviewed code mapping for
  that frame. The reason a job ended gives employment status only where the
  answer says that the worker was self-employed.
* Only supported items and phrases can establish service, and only under a
  reviewed question about work performed. A job sought never does. Neither
  does a first job, or a job held around arrival in the United States,
  since those questions don't date the work to the income year.
* A slot agrees with its question and label on whether the job was sought
  and on its number, and says so if they name a first job or a job before
  arrival. Otherwise it says that the source leaves it unresolved. No
  label, slot or question names a worker other than the row's role, except
  the labels listed in _REVIEWED_LABELS.
* A meaning with named alternatives is qualified, so it's a candidate and
  never a direct case. A state's one alternative is its postal code.
* Repeated reads and adjudications are deterministic and order independent;
  registry coordinates are unique, so a reader cannot duplicate a slot.
* Unknown waves, items and unpinned setups refuse.
* The closed schema has no frequency, count or percentage fields.
* Only named, substantive fact evidence can establish a fact; all other
  facts remain awaiting_ce2 in the separate CE3 evidence table.

Closed meanings are item specific, plus ``ambiguous`` (at least two named
alternatives). Government: federal, state, local, state_or_local,
government_unspecified, private, other. Employment: employee, self, both,
other. Incorporation: incorporated, not_incorporated, both, other. State: state
(one postal abbreviation in alternatives), frame_category (postal mapping
not established by the source), other. Industry/occupation:
frame_category. Non-substantive meanings exactly equal their disposition:
missing, not_applicable, not_asked or unverified. A frame category alone is
not a claim about a statutory service or employer relationship.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import stat
from collections.abc import Iterator
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from typing import Any

from populace_dynamics.data.psid_codebook_extraction import decode_source
from populace_dynamics.data.psid_covered_earnings_registry import (
    STAGED_INTERVIEW_WAVES,
)

SCHEMA_VERSION = "psid_job_crosswalk.v1"
ITEMS = (
    "government_level",
    "industry",
    "occupation",
    "employee_self_or_mixed",
    "incorporation",
    "state_of_residence",
)
FACTS = (
    "domestic_service",
    "agricultural_service",
    "ministerial_service",
    "railroad_covered_employer",
    "religious_order_service",
    "federal_service",
    "foreign_government_service",
    "employer_school_nexus",
)
DISPOSITIONS = frozenset(
    ("substantive", "missing", "not_applicable", "not_asked", "unverified")
)
MEANINGS = {
    "government_level": frozenset(
        (
            "federal",
            "state",
            "local",
            "state_or_local",
            "government_unspecified",
            "private",
            "other",
            "ambiguous",
        )
    ),
    "employee_self_or_mixed": frozenset(
        ("employee", "self", "both", "other", "ambiguous")
    ),
    "incorporation": frozenset(
        ("incorporated", "not_incorporated", "both", "other", "ambiguous")
    ),
    "state_of_residence": frozenset(
        ("state", "frame_category", "other", "ambiguous")
    ),
    "industry": frozenset(("frame_category", "ambiguous")),
    "occupation": frozenset(("frame_category", "ambiguous")),
}
DIRECT_MEANINGS = {
    "government_level": {"federal", "state", "local", "private"},
    "employee_self_or_mixed": {"employee", "self", "both"},
    "incorporation": {"incorporated", "not_incorporated"},
    "state_of_residence": {"state"},
    "industry": {"frame_category"},
    "occupation": {"frame_category"},
}

# SHA-256 of each wave file's JSON with its keys sorted. A change to a
# wave file refuses until someone changes its pin here too.
_WAVE_PINS = {
    1968: "151fd45925c8c9d2b20c09178375fbe0ea3361c4f783815ff61f263f52756fa2",
    1969: "4e2c9585b785cc6ca6607fb362fb9aa4c94deb8bbf7f4b7636e899922838752e",
    1970: "632134fcee2d987859b52bdff07c2f5e9831cd281d1abc6d6b6eb6cdf4cfe22b",
    1971: "0395e680ea15104e4eb78eb892865b8cf032afff9287e4255b4db077fca540b5",
    1972: "dc516a2b7c3991e6b6783b540de147ddc664e37b418758b6a643fcdf0ee7c1f7",
    1973: "a0689138a269f0866200925ed0130902880063252509daf1346b03cda3eb5537",
    1974: "c3738b80622213237351a0709d5eb49aaad61ab81144752798038852b388801d",
    1975: "b2f3fa0c406cbea720cff0cc3448d43578b6d2aaebee4f6d59c3311ba7bd2b9a",
    1976: "c23dd6b3bd0761c2e47b1be12cb3498384aeadc3dad1e92c59cf2d34f6d3d186",
    1977: "4b97544818fdc7b1389c6dc350274761fee8ec58ad026443c219abe11740727a",
    1978: "63cd111ef135030e396577699fb1745831424b63ced3934ab1053d87dadcc39a",
    1979: "3f8216070d5abc6e7f16ce97ebba2ab165520437ae8fed188c3127ae31929672",
    1980: "20c107a2ea4522d40b9004514e9a2a84280e03e595353c59c9caab844a49ede7",
    1981: "d51d629b6e4b0d00b6153cf71cbeb957edf7f76279ccc0324308d0916dab35d8",
    1982: "05616fc4cb26998d1fe04d371e73e048a5b00a785409f919106a578d4275c9f1",
    1983: "c574e5a12bf20fbd2656d115aaac8b1d4d4cb5fba7d8589ce56edf47ed810be0",
    1984: "8753aa8a2ce4607a38ee47bb8b7c5aec3b8b5a8fff9917f93ef5140a0757930e",
    1985: "c92545c19d4079e5833f25e9f52854a1f0745025ba3a8c29f91229f74c4d6078",
    1986: "81676b59bebbfcfa3f069c3f9b03ff765d839496d9eb7c45e46c7057ee13657a",
    1987: "e4acfe564b94fab1ece6af58a0a6eb56c069c48d0bd6b35574aeabec344724ea",
    1988: "0ab52e634acf5268e12e0625f52be2916e10c41000cd4167264412ff87c53df1",
    1989: "dc2e7dfd2ad59fd9304ea049c74dc159f9c2242ab012c024a2e142cfc2c6d033",
    1990: "5060f53947995149b932940ea7f897709bad090d9ee7066b95b258154d1594a9",
    1991: "cef578d3c16dc1eb33bac9987ab927455e6526d85f3afb8eea1af1d5c68707d3",
    1992: "d8bb3876b355f019046d0e2964ac5211b375b3179fd2bc66f83191b407df57e2",
    1993: "a6fe33c2c9d0d7cd9246ed517f18f1c6789ba210b3a389a59a662c52f607a4a8",
    1994: "bd4eb6f9bf52e93c0b464d7ee83e5f2f528e9bd15df8d384e2dbd283a419ab7d",
    1995: "dd4993701bc5168f964e5a172d0c9ee781da73dde0edca6d1ff2720f9497b21e",
    1996: "802e9eeb45748fbbdd79b959bf79c452f3fd357b51bc31f17fc7c8a17f8eb5d8",
    1997: "4776a989e5c964546929adbfb5c539bd487500bb3ee2f6004b108b92914f21d5",
    1999: "a2f8049f93b06fcea48dfb9a225482c501ffc8ea852c5bc6ae023e9dab32a068",
    2001: "45501509ef50dbdf4d312863471d2c17da86b0c8d3d5275f8618319d22795a6d",
    2003: "027c85240be11e42bd0ac045fdbddf00bf316211912569ba5df05692d4be7557",
    2005: "f8c5dc0df669425de05156f90425ff693991c98f8197495638f7734b47f636db",
    2007: "db0753ea5af98403f9c060f286a3fd28cc9e62a947181c5739afb3b0bb36aa5a",
    2009: "1c7d75dea4d6cf1d3c4673268b91b296b58dd45cc6cdb9b34de645b6f5fd34f6",
    2011: "188d43ac2b69117773b2d9e0f39add4e7d80fdf9b22753aa77fedad0513ed853",
    2013: "8236a1789ca2d9c14eecae35654aab7146bcedbd5f854676724de23bdcc586f8",
    2015: "81a36eedf861abab832fcc7de5c80c289919af1d7e2ce7e35dd1342a1a5dcb47",
    2017: "094d93d5e7e2d8b863453aa8d58a73c3a774a1aeb354cc697c2a3280335af844",
    2019: "75bd7f8dfa22b6119c5e0efd9cac392557c7ddbe82014388a9945fccc8902766",
    2021: "5df71af4104eba485ffd07c23e0fab231a399750f57be36ef3a45b1d4694a7ed",
    2023: "6b852286867ae917dcc49e91c28d9df318de8967ffcc4c72b7c45c1465cb70a3",
}

_WAVE_KEYS = frozenset(
    (
        "schema_version",
        "wave",
        "setup",
        "codebook",
        "record_width",
        "interview",
        "rows",
        "absences",
    )
)
_ROW_KEYS = frozenset(
    (
        "row_id",
        "role",
        "slot",
        "item",
        "variable",
        "label",
        "start",
        "end",
        "codebook_page",
        "question",
        "frame",
        "frame_text",
        "universe",
        "values",
    )
)
_VALUE_KEYS = frozenset(
    (
        "code",
        "source_text",
        "disposition",
        "meaning",
        "alternatives",
        "facts",
    )
)
_FIELD_KEYS = frozenset(("variable", "label", "start", "end"))
_ABSENCE_KEYS = frozenset(("role", "slot", "item", "statement"))
_PIN_KEYS = frozenset(("relative_path", "sha256"))
_INTEGER = re.compile(r"-?[0-9]+\Z")
_SHA256 = re.compile(r"[0-9a-f]{64}\Z")
_TOKEN = re.compile(rb" *[+-]?[0-9]+ *\Z")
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


class CrosswalkError(ValueError):
    """An artifact, source pin or token lacks verified interpretation."""


# Committed artifacts nest at most seven levels.
_MAX_DEPTH = 32


def _plain(value: Any, active: frozenset[int] = frozenset()) -> None:
    """Refuse any type but JSON's own objects, arrays, text, integers, null.

    A subclass can redefine equality, hashing, iteration and copying, and
    its type can redefine how it compares with str, so only identity checks
    run before a value is known to be plain. A container that holds itself,
    or nests far deeper than any committed artifact, refuses too.
    """
    if value is None or type(value) is str or type(value) is int:
        return
    if type(value) is dict:
        if any(type(key) is not str for key in value):
            raise CrosswalkError("Expected plain JSON metadata")
        parts = list(value.values())
    elif type(value) is list:
        parts = list(value)
    else:
        raise CrosswalkError("Expected plain JSON metadata")
    if id(value) in active or len(active) >= _MAX_DEPTH:
        raise CrosswalkError("Circular or deeply nested JSON metadata")
    active = active | {id(value)}
    for part in parts:
        _plain(part, active)


def _private_copy(value: Any) -> Any:
    """Return a plain copy of caller metadata that no caller can reach.

    A callback, a later read or another thread can change a caller's object
    after a check, so the public functions check and use only this copy.
    Another thread can also change the object between the first check and
    the copy, so the copy is checked again.
    """
    _plain(value)
    try:
        copy = json.loads(json.dumps(value))
    except (TypeError, ValueError, RecursionError) as error:
        raise CrosswalkError("Expected plain JSON metadata") from error
    _plain(copy)
    return copy


def _keys(value: Any, expected: frozenset[str], context: str) -> None:
    if not isinstance(value, dict) or set(value) != expected:
        raise CrosswalkError(f"Closed {context} schema mismatch")


def _text(value: Any, context: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise CrosswalkError(f"Expected nonempty {context} text")


def _positive_integer(value: Any, context: str) -> None:
    if type(value) is not int or value <= 0:
        raise CrosswalkError(f"Expected positive integer {context}")


def _field(field: dict, *, row: bool = False) -> None:
    if not row:
        _keys(field, _FIELD_KEYS, "interview")
    for key in ("variable", "label"):
        _text(field[key], key)
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", field["variable"]):
        raise CrosswalkError("Invalid variable identifier")
    _positive_integer(field["start"], "start")
    _positive_integer(field["end"], "end")
    if field["end"] < field["start"]:
        raise CrosswalkError("Reversed inclusive columns")


def _context(row: dict) -> tuple[str, str | None, str]:
    if row["role"] not in ("head", "spouse", "family"):
        raise CrosswalkError("Unknown role")
    if row["slot"] is not None:
        _text(row["slot"], "slot")
    if row["item"] not in ITEMS:
        raise CrosswalkError("Unknown item")
    return row["role"], row["slot"], row["item"]


def code_bounds(code: str) -> tuple[int, int]:
    """Return a listed integer or inclusive integer range's bounds."""
    if type(code) is not str:
        raise CrosswalkError("Value code must be text")
    parts = code.split(":")
    if len(parts) not in (1, 2) or any(
        not _INTEGER.fullmatch(part) for part in parts
    ):
        raise CrosswalkError("Invalid integer value domain")
    start, end = int(parts[0]), int(parts[-1])
    if end < start:
        raise CrosswalkError("Reversed value domain")
    return start, end


_FACT_ITEMS = {
    "domestic_service": {"industry", "occupation"},
    "agricultural_service": {"industry", "occupation"},
    "ministerial_service": {"occupation"},
    "railroad_covered_employer": {"industry"},
    "religious_order_service": {"industry", "occupation"},
    "federal_service": {"government_level", "employee_self_or_mixed"},
    "foreign_government_service": {"government_level", "industry"},
    "employer_school_nexus": {"industry", "occupation"},
}
# Exact source meanings, not a substring classifier. In particular,
# "except Private Household" and "not federal" establish neither fact.
_FACT_MEANINGS = {
    "domestic_service": {
        "private household workers",
        "service workers: private household workers (980-984)",
        "service workers: private household workers",
        "private households",
        "domestic service",
        "domestic servants",
    },
    "agricultural_service": {
        "farm laborers and farm foremen",
        "laborers: farm laborers and foremen",
        "laborers: farm laborers and foremen (821-824)",
        "farm laborers and foremen",
    },
    "ministerial_service": {
        "clergy",
        "clergymen",
        "ministers",
        "ministerial service",
    },
    "railroad_covered_employer": {
        "covered railroad employer",
        "railroad retirement covered employer",
    },
    "religious_order_service": {
        "religious order service",
        "members of religious orders",
        "religious orders",
    },
    "federal_service": {"federal government", "federal service"},
    "foreign_government_service": {
        "foreign government",
        "foreign government service",
    },
    "employer_school_nexus": {
        "student employed by enrolled school",
        "employee is enrolled at employer school",
    },
}

# The registry has no reviewed state-code table yet. A future mapping must
# bind a single code and its printed label to the specific source frame.
_POSTAL_BY_SOURCE: dict[tuple[str, str, str], str] = {}

_GOVERNMENT_PHRASES = {
    "federal": {"federal government"},
    "state": {"state government"},
    "local": {"local government", "local government; public school system"},
    "state_or_local": {
        "state or local government",
        "state and local government",
    },
    "private": {
        "private company; non-government",
        "private company; nongovernment",
        "private company",
        "private non-government",
        "private nongovernment",
        "non-government",
    },
}

# A question about any government, without naming levels, gets a bare yes
# or no. A choice question gets a named answer.
_GOVERNMENT_ANSWERS = {
    **{
        phrase: meaning
        for meaning, phrases in _GOVERNMENT_PHRASES.items()
        for phrase in phrases
    },
    "government": "government_unspecified",
    "other": "other",
    "self-employed": "other",
}
_BARE_GOVERNMENT_ANSWERS = {"yes": "government_unspecified", "no": "other"}

# Every printed question behind a government answer, and every one behind
# a service claim, matches one of these forms in full. "YEAR" stands for
# the printed year. Codebooks misspell "business" in one wave.
_QUESTION_ID = re.compile(r"(?<![a-z0-9])(?:el|[a-z]{1,2}[0-9]+[a-z]?)\.\s*")
_YEAR = re.compile(r"\b(?:19|20)[0-9]{2}\b")
_WORKER = (
    r"(?:(?:do|does|did|\(do/did\)|\(does/did\)|\(do/does/did\)) "
    r'(?:she|you|you \((?:head|wife/"wife")\)|your \(wife/"wife"\)'
    r'|\(you ?/(?:head|she|he/she|spouse/partner|wife/"wife")\))'
    r"|\(\[do/did\] you/\[does/did\] "
    r"(?:reference person|\[spouse/partner\])\))"
)
_GOVERNMENT_QUESTION = re.compile(
    r"(?:when you work for others, "
    r"|\(in (?:her|your) work for someone else,?\) )?" + _WORKER + " ?"
    r"work for (?:the federal, state,? or local government"
    r"(?P<choice>, a private company, or what)?"
    r"|(?P<probed>the government or a private company))"
)
_GOVERNMENT_PROBE = re.compile(
    r"(?:current or most recent main job|job [2-4]) if r says government "
    r"probe: is that the federal, state, or local government"
)
_HOLDER = (
    r"(?:her|your(?: \((?:head's|wife's/(?:\"wife's\"|\"wife\"'s"
    r"|friend's))\))?)"
)
_WORK_QUESTION = re.compile(
    r"\(?(?:previous main job )?"
    r"(?:tell me a little more about what (?:she does|you do)\. )?(?:"
    rf"what (?:is|was) {_HOLDER} main occupation"
    rf"|what (?:is|was) {_HOLDER} occupation"
    rf"(?: on (?:{_HOLDER} last job|that job in YEAR)"
    r"| when (?:she|you(?: \(head\))?) (?:first )?started working for "
    r"(?:them|that employer(?: (?:in|during) YEAR)?"
    rf"|{_HOLDER} (?:present|last|other present|other previous) employer "
    r"in YEAR))?"
    rf"|what (?:are|were) (?:{_HOLDER}|\[your/her/his\]) most important "
    r"activities (?:and|or) duties"
    r"|what (?:kind|sort) of work (?:do|does|did) "
    r"(?:she|you|your \(wife/friend\)) do"
    rf"(?: (?:in|on) {_HOLDER} last job| when you worked)?"
    r"|what do you do when you work"
    r"|(?:think of your first full-time, regular job; )?"
    r"what did (?:she|you) do)"
)
_INDUSTRY_QUESTION = re.compile(
    r"what kind of (?:business|buisness)(?: (?:or|of) industry)? "
    r"(?:is|was|\(is/was\)) (?:that|it)(?: in)?"
)
_SOUGHT_QUESTION = re.compile(
    r'what kind of job (?:are you(?: \((?:head|wife/"wife")\))?'
    r"|is (?:she|your \(wife/friend\))) looking for"
    r"|what kind of job do you have in mind"
)
_JOB_NUMBER = re.compile(
    r"(?:\b|_|x)j(?:o)?b[ _]?([1-4])(?![0-9])"
    r"|\b(first|second|third|fourth) extra job\b",
    re.IGNORECASE,
)
_ORDINALS = {"first": "1", "second": "2", "third": "3", "fourth": "4"}
_SOUGHT = re.compile("sought|seek|looking", re.IGNORECASE)
# These phrases say who answers, or offer an answer. They ask about no job
# sought.
_NOT_ABOUT_A_JOB_SOUGHT = (
    "unemployed and looking for work",
    "(for those looking for work or unemployed)",
)
# A first job, or one held around arrival in the United States. The source
# asks about it whatever the year.
_HISTORICAL = re.compile(r"first_(?:full_time_)?job|last_job_before_us")
_HISTORICAL_TEXT = re.compile(
    r"\bfirst (?:full-time|regular job|occupation|job)\b"
    r"|\b1st (?:full|job)|-hd 1st\b"
    r"|\bbefore (?:you |she )?came to\b"
    r"|\bworking for someone else at that time\b",
    re.IGNORECASE,
)
# Labels that name a worker other than the row's role. The first ends in
# "W-E", but its question and inapplicable text name the head. The others
# belong to one checkpoint that answers for both workers.
_REVIEWED_LABELS = frozenset(
    {
        ("head", "B45 WRK GOV-OTR EMP? W-E"),
        ("head", "G1A WHETHER HEAD OR SPOUSE FARMER"),
        ("spouse", "G1A WHETHER HEAD OR SPOUSE FARMER"),
        ("head", "G1A WHETHER REF PERSON OR SPOUSE FARMER"),
        ("spouse", "G1A WHETHER REF PERSON OR SPOUSE FARMER"),
    }
)
# These questions name their worker after the question mark.
_WORKER_NOTE = re.compile(r'\?--(?:state for )?(head|wife/"wife")')
_WORKERS = {
    "head": re.compile(
        r"\bhead|ref(?:erence)? person|\b(?:hd?|hu|rp)\b", re.IGNORECASE
    ),
    "spouse": re.compile(
        r"wife|spouse|partner|friend|\b(?:wf?|wu|sp)\b", re.IGNORECASE
    ),
}
# After a government, employment or incorporation question a codebook
# prints nothing but a job or business, a year or an unresolved slot.
_ANSWER_NOTE = re.compile(
    r"(?:-{1,2}(?:current or most recent main job|job [2-4]"
    r"|(?:next-to-)?last position"
    r"|(?:first|second|third|fourth) extra job"
    r"|(?:first|second|third|fourth|fifth) business))?"
    r"(?: slot remains unresolved between named source alternatives: "
    r"[a-z0-9_]+ versus [a-z0-9_]+\. the source label and its "
    r"inapplicable universe are preserved\.)?"
    r"| ?\(19[0-9]{2}(?: question)?\)"
)
# Six occupation fields end with one of these work questions, printed
# without a question mark.
_UNMARKED_QUESTION = re.compile(
    r"[a-z][0-9]+\. (?:tell me a little more about what (?:you do|she does)\."
    r"|what were her most important activities or duties(?=-))"
)

# Question IDs repeat across waves. Match the wording in frame_text, not
# an ID alone. Job suffixes follow the question mark in these choice items.
_EMPLOYMENT_ANSWERS = {
    "employee": "employee",
    "someone else": "employee",
    "someone else only": "employee",
    "both someone else and self": "both",
    "both someone and self": "both",
    "self-employed": "self",
    "self-employed only": "self",
    "self only": "self",
}
_EMPLOYER_ANSWERS = {
    "federal government": "employee",
    "state government": "employee",
    "local government; public school system": "employee",
    "private company; non-government": "employee",
    "self-employed": "self",
    "other": "other",
}
_INCORPORATION_ANSWERS = {
    "both": "both",
    "other": "other",
    "corporation": "incorporated",
    "incorporated": "incorporated",
    "unincorporated": "not_incorporated",
    "not incorporated": "not_incorporated",
}
_BINARY_INCORPORATION = {
    "is your business incorporated?",
    "is your own business incorporated?",
}
_EMPLOYER_QUESTION = re.compile(
    r'did (?:she|you \(head\)|your \(wife/"wife"\)) work for the federal, '
    r"state,? or local government, a private company, or what"
)
_INCORPORATION_QUESTION = re.compile(
    r"(?:(?:is|was|\(is/was\)) that an unincorporated business or a corporation"
    r"|(?:\(please remind me,?\) )?(?:is|was) it a corporation or an "
    r"unincorporated business(?:, or (?:do|did) (?:you|\(you/ ?he/she/they\)) "
    r"have (?:an )?interest in both kinds)?)"
)
# These entries print two questions, a worker or a coding note after one, or
# answers that no other question may use. Each needs its whole printed text
# to match. One 1985 entry prints only the first part of its question about
# the previous employer.
_ONE_OR_TWO_JOBS = re.compile(
    r"by that do you mean (?:you have|you had|she has|she had) one job, and "
    r"(?:are|were|is|was) employed (?:both by|by both) someone(?: else)? and "
    r"(?:yourself|herself)\? or two separate jobs, one for someone else and "
    r"another which (?:is|was) self- ?employ(?:ment|ed)\?"
)
_FAMILY_BUSINESS = re.compile(
    r"did you \(r and family\) own a business at any time in 1967 or have a "
    r"financial interest in any business enterprise\? is it a corporation or "
    r"an unincorporated business, or both\?"
)
_PREVIOUS_EMPLOYER = re.compile(
    r"we want to know what (?:you \((?:head|wife/\"wife\")\) were"
    r"|your \(wife/(?:friend|\"wife\")\) was) doing just before "
    r"(?:you|she) started (?:your current|her current|that) "
    r"\(position/work situation\)\. did (?:you|she) have another position "
    r"with the same employer, (?:were you|was she) unemployed and"
    r"(?: looking for work, temporarily laid off, working for "
    r"(?:another|a different) employer, self- ?employed, or what\?"
    r"(?: contingencies followed for this variable depended on [^?]*)?)?"
    r"|(?:were you|was she) working for the same employer "
    r"(?:as (?:you have|she has) now|that we just talked about), a different "
    r"one, or (?:were you|was she) self-employed\?"
)
_BEFORE_ARRIVAL = re.compile(
    r"were you self-employed or working for someone else at that time\?--head"
    r"|was she self-employed or working for someone else at that time\?"
    r"--wife/\"wife\""
)
# What happened to the job named by an earlier question. Three entries print a
# second question, and four of 1969 and 1970 print a note. The answer "was
# self-employed" gives that job's status, and no other printed answer does.
# Most of the others list reasons the job ended. Some say that there was no
# such job. One each in 1970 and 1971 includes taking a second job, and one
# each in 1972, 1973 and 1974 includes still holding the previous job.
_JOB_ENDED = re.compile(
    r"what happened to (?:the job you had before|that job) ?--? ?"
    r"did the company (?:fold|go out of business), "
    r"(?:were you|was she) laid[ -]off(?:,| -)? or what\?"
    r"(?: g5\. did the company you worked for fold, were you laid off, "
    r"or what\?"
    r"| why are you no longer working\?"
    r"|(?: \(unemployed\))? \(1970 question\)"
    r"| \(1969 question\) see variable 651 for those currently unemployed\."
    r"| \(for those looking for work or unemployed\) \(1969\) see v643 for "
    r"code for those currently working or not in the labor force on this "
    r"variable\.)?"
)
_JOB_ENDED_REASONS = (
    (
        "company folded, changed hands, moved out of town, employer died, "
        "went out of business"
    ),
    (
        "company folded, changed hands, moved out of town; employer died, "
        "went out of business"
    ),
    (
        "company folded/changed hands/moved out of town; employer died/ went "
        "out of business;"
    ),
    (
        "company folded/changed hands/moved out of town; employer died/went "
        "out of business"
    ),
    (
        "company folded/changed hands/moved out of town; employer died/went "
        "out of business;"
    ),
    (
        "first full time or permanent job head ever had; wasn't working "
        "before this"
    ),
    "first full time or permanent job i ever had, wasn't working before this",
    "first full time or permanent job i ever had; wasn't working before this",
    "job completed, seasonal work",
    "job completed; seasonal work",
    "job completed; seasonal work; temporary job",
    "job stopped; work was seasonal",
    "job was completed, seasonal work",
    "job was completed; seasonal work",
    "job was completed; seasonal work; was a temporary job",
    "laid off, fired",
    "laid off; fired",
    "other (including drafted into service or any mention of service)",
    "other (transfer; any mention of armed services)",
    "other (transfer; any mention of armed services) mention of service)",
    "other - (including drafted into service or any mention of service)",
    "other - including drafted into service (or any mention of service)",
    "other -- including drafted into service (or any mention of service)",
    "other--(including drafted into service or any mention of service)",
    "other--(transfers; any mention of armed services)",
    (
        "other; drafted (in service) and did not come back to same job after "
        "service; just wanted a change in job; needed more money; was in "
        "service, any mention of service, seasonal work, job ended"
    ),
    "other; transfer; any mention of armed services",
    "quit or resigned, retired, pregnant",
    "quit, resigned, retired, became pregnant, just wanted to change jobs",
    (
        "quit, resigned, retired, became pregnant, needed more money, just "
        "wanted a change in jobs"
    ),
    "quit, resigned; retired; pregnant; just wanted to change jobs",
    "quit; resigned; retired; pregnant",
    (
        "quit; resigned; retired; pregnant, needed more money; just wanted a "
        "change in jobs; has taken a second job; promotion"
    ),
    "quit; resigned; retired; pregnant; just want to change jobs",
    "quit; resigned; retired; pregnant; just wanted to change jobs",
    (
        "quit; resigned; retired; pregnant; needed more money; just wanted a "
        "change in jobs; has taken a second job; promotion"
    ),
    (
        "quit; resigned; retired; pregnant; needed more money; just wanted a "
        "change in jobs; promotion; still has previous job (in addition to "
        "the job in d2)"
    ),
    (
        "quit; resigned; retired; pregnant; needed more money; just wanted to"
        " change jobs"
    ),
    "strike or lockout",
    "strike, lockout",
    "strike; lockout",
    "wasn't working before this",
)
_REVIEWED_ENTRIES = (
    (
        "employee_self_or_mixed",
        _BEFORE_ARRIVAL,
        {
            "self-employed": "self",
            "working for someone else": "employee",
            "both": "both",
        },
    ),
    (
        "employee_self_or_mixed",
        _ONE_OR_TWO_JOBS,
        {"one job": "both", "two jobs": "ambiguous"},
    ),
    (
        "incorporation",
        _FAMILY_BUSINESS,
        {
            "yes, incorporated": "incorporated",
            "yes, unincorporated": "not_incorporated",
            "yes, both kinds": "both",
        },
    ),
    (
        "employee_self_or_mixed",
        _PREVIOUS_EMPLOYER,
        {
            "different": "employee",
            "different employer": "employee",
            "self-employed": "self",
            "same": "employee",
            "same employer": "employee",
            "unemployed and looking for work": "other",
            "temporarily laid off": "other",
            "not working and not looking": "other",
            "other": "other",
            "other: out of labor force (housewife, student, retired, etc.)": (
                "other"
            ),
        },
    ),
    (
        "employee_self_or_mixed",
        _JOB_ENDED,
        {
            "was self-employed": "self",
            "was self-employed before": "self",
            **dict.fromkeys(_JOB_ENDED_REASONS, "other"),
        },
    ),
)
_DERIVED_EMPLOYMENT = (
    "(Collapsed V. 197) Whether working at time of interview in 1968 "
    "and whether self-employed or not"
)
_DERIVED_EMPLOYMENT_ANSWERS = {
    "self-employed businessmen and farmers (v. 197 = 3, 8)": "self",
    "not self-employed (v. 197 = 1 - 2, 4 - 7)": "other",
    "not working (v. 197 = 0)": "other",
    "miscellaneous, na (v. 197 = 9)": "ambiguous",
}
_EMPLOYMENT_QUESTIONS = {
    "([are/were] you/[is/was] [spouse/partner]) self-employed, ([are/were] you/[is/was] [spouse/partner]) employed by someone else, or what",
    "([are/were] you/[is/was] reference person) self-employed, ([are/were] you/[is/was] [he/she]) employed by someone else, or what",
    (
        "(are/were) (you /head) self-employed, (are/were) (you/he/she) "
        "employed by someone else, or what"
    ),
    (
        "(are/were) (you/(head) self-employed, (are/were/is/was) (you/he/she) "
        "employed by someone else, or what"
    ),
    (
        "(are/were) you (head) self-employed, (are/were) you employed by "
        "someone else, or what"
    ),
    (
        "(are/were/is/was) (you /head) self-employed, (are/were/is/was) "
        "(you/he/she) employed by someone else, or what"
    ),
    (
        "(are/were/is/was) (you/head) self-employed, (are/were/is/was) "
        "(you/he/she) employed by someone else, or what"
    ),
    (
        "(is/was) (you/(spouse/partner) self-employed, (are/were/is/was) "
        "(you/he/she) employed by someone else, or what"
    ),
    (
        '(is/was) (you/(wife/"wife") self-employed, (are/were/is/was) '
        "(you/she) employed by someone else, or what"
    ),
    (
        '(is/was) was your (wife/"wife") self-employed, (is/was) she employed '
        "by someone else, or what"
    ),
    (
        '(is/was) your (wife/"wife") self-employed, (is/was) she employed by '
        "someone else, or what"
    ),
    (
        '(is/was) your wife/"wife" self-employed, (is/was) she employed by '
        "someone else, or what"
    ),
    "do you (head) work for someone else, yourself, or what",
    "do you work for someone else, yourself or what",
    "do you work for someone else, yourself, or what",
    "does your (wife/friend) work for someone else, herself, or what",
    (
        'on her main job, is your (wife/"wife") self-employed, is she '
        "employed by someone else, or what"
    ),
    (
        "on that main job are you self-employed, are you employed by someone "
        "else, or what"
    ),
    (
        "on that main job is she self-employed, is she employed by someone "
        "else, or what"
    ),
    (
        "on that main job was she self-employed, was she employed by someone "
        "else, or what"
    ),
    (
        "on that main job were you self-employed, were you employed by "
        "someone else, or what"
    ),
    (
        "on this main job, was she self-employed, was she employed by someone "
        "else, or what"
    ),
    (
        'on this main job, was your (wife/"wife") self-employed, was she '
        "employed by someone else, or what"
    ),
    (
        "on this main job, were you (head) self-employed, were you employed "
        "by someone else, or what"
    ),
    (
        "on your main job, are you (head) self-employed, are you employed by "
        "someone else, or what"
    ),
    (
        'on your main job, are you (wife/"wife") self-employed, are you '
        "employed by someone else, or what"
    ),
    "was she self-employed, was she employed by someone else, or what",
    "was she working for someone else, herself, or what",
    "were you self-employed, were you employed by someone else, or what",
    "were you working for someone else, yourself, or what",
}


def _question_clauses(row: dict) -> list[str]:
    """Split a row's printed question at its question marks.

    Drop each clause's question ID. _question_note returns the text after
    the last question mark.
    """
    text = " ".join(row["frame_text"].split()).casefold()
    text = _YEAR.sub("YEAR", _QUESTION_ID.sub("", text))
    return [clause.lstrip(" )-") for clause in text.split("?")[:-1]]


def _question_note(row: dict) -> str:
    """Return the normalized text after the last question mark in frame_text,
    including registry annotations.
    """
    text = " ".join(row["frame_text"].split()).casefold()
    return text.rpartition("?")[2]


def _check_worker(row: dict) -> None:
    """Refuse a label, slot or question that names the other worker.

    A label in _REVIEWED_LABELS is excused; its slot and question aren't.
    """
    asked = " ".join(_question_clauses(row))
    text = " ".join(row["frame_text"].split()).casefold()
    noted = " ".join(_WORKER_NOTE.findall(text))
    slot = (row["slot"] or "").replace("_", " ")
    reviewed = (row["role"], row["label"]) in _REVIEWED_LABELS
    label = "" if reviewed else row["label"]
    printed = " ".join((label, slot, asked, noted))
    for role, words in _WORKERS.items():
        if role != row["role"] and words.search(printed):
            raise CrosswalkError("Source text names another worker")
    pronouns = set(re.findall(r"\b(?:you|your|he|his|she|her)\b", asked))
    if pronouns and pronouns <= {"she", "her"} and row["role"] != "spouse":
        raise CrosswalkError("Source text names another worker")


def _job_numbers(text: str) -> set[str]:
    return {
        _ORDINALS.get(str(match[2]).casefold(), match[1])
        for match in _JOB_NUMBER.finditer(text)
    }


def _job_attachment(row: dict) -> str:
    """Name the job context that a row's question, label and slot share.

    The slot is free text, so it can't settle the context by itself. A
    question about a job sought needs a slot that says so, and a slot or
    label that says so needs that question. A question that also covers work
    performed, or a label and question that give different job numbers, needs
    a slot marked unresolved. A label or question that names a first job or a
    job before arrival needs a slot that says so. Any other pairing refuses.
    """
    slot = row["slot"] or ""
    clauses = _question_clauses(row)
    sought = [c for c in clauses if _SOUGHT_QUESTION.fullmatch(c)]
    printed = " ".join(row["frame_text"].split()).casefold()
    asked = printed
    for phrase in _NOT_ABOUT_A_JOB_SOUGHT:
        asked = asked.replace(phrase, "")
    if len(re.findall("looking for|have in mind", asked)) != len(sought):
        raise CrosswalkError("Unreviewed question about a job sought")
    if "unresolved_" in slot:
        return "unresolved_source_slot"
    if (
        bool(sought) != bool(_SOUGHT.search(slot))
        or (_SOUGHT.search(row["label"]) and not sought)
        or 0 < len(sought) < len(clauses)
    ):
        raise CrosswalkError(
            "Slot, label and question disagree on the job sought"
        )
    historical = bool(_HISTORICAL.search(slot))
    named = f"{row['label']} {' '.join(clauses)}"
    if _HISTORICAL_TEXT.search(named) and not historical:
        raise CrosswalkError("Slot omits the work history its source names")
    numbers = map(_job_numbers, (row["label"], row["frame_text"], slot))
    if len(set().union(*numbers)) > 1:
        raise CrosswalkError("Slot, label and question number other jobs")
    if historical:
        return "historical_job"
    return "prospective_job_sought" if sought else "source_context"


def _asks_about_work_performed(row: dict) -> bool:
    """Require every printed clause to be a reviewed work question.

    After the last question mark, occupation and industry text may hold no
    other question ID except in the two reviewed prompts, and employer text
    must match a reviewed suffix. Any other added instruction changes the
    row, so its pin no longer matches.
    """
    clauses = _question_clauses(row)
    note = _question_note(row)
    if row["item"] in ("occupation", "industry"):
        occupation = row["item"] == "occupation"
        forms = (_WORK_QUESTION if occupation else _INDUSTRY_QUESTION,)
        if _QUESTION_ID.search(_UNMARKED_QUESTION.sub("", note)):
            return False
    else:
        forms = (_GOVERNMENT_QUESTION, _GOVERNMENT_PROBE)
        if not _ANSWER_NOTE.fullmatch(note):
            return False
    return bool(clauses) and all(
        any(form.fullmatch(clause) for form in forms) for clause in clauses
    )


def _government_meaning(row: dict, text: str) -> str | None:
    """Read a government answer only under a reviewed question."""
    if not _asks_about_work_performed(row):
        return None
    question = _GOVERNMENT_QUESTION.fullmatch(_question_clauses(row)[0])
    if question is None:
        return None
    if question["choice"] is None and question["probed"] is None:
        answer = _BARE_GOVERNMENT_ANSWERS.get(text)
        if answer is not None:
            return answer
    return _GOVERNMENT_ANSWERS.get(text)


def _question_prefix(question: str, frame: str) -> str | None:
    """Return the question ID, or the list of IDs, that opens the text.

    A row that names several questions needs each ID printed in its text.
    """
    first, *others = question.split("; ")
    if any(f" {other}. " not in frame for other in others):
        return None
    for prefix in (f"{first}. ", ", ".join((first, *others)) + ". "):
        if frame.startswith(prefix):
            return prefix
    return None


def _question_meaning(row: dict, text: str) -> str | None:
    """Resolve only reviewed answer and question pairs."""
    frame = " ".join(row["frame_text"].split())
    item = row["item"]
    if item == "government_level":
        return _government_meaning(row, text)
    if row["question"] is None:
        # The derived 1968 occupation category has no questionnaire ID.
        if item == "employee_self_or_mixed" and frame == _DERIVED_EMPLOYMENT:
            return _DERIVED_EMPLOYMENT_ANSWERS.get(text)
        return None
    prefix = _question_prefix(row["question"], frame)
    if prefix is None:
        return None
    question = frame[len(prefix) :].casefold()
    for entry_item, entry, answers in _REVIEWED_ENTRIES:
        if item == entry_item and entry.fullmatch(question):
            return answers.get(text)
    if item == "incorporation" and question in _BINARY_INCORPORATION:
        return {"yes": "incorporated", "no": "not_incorporated"}.get(text)
    body, mark, note = question.partition("?")
    if not mark or not _ANSWER_NOTE.fullmatch(note):
        return None
    if item == "incorporation":
        if _INCORPORATION_QUESTION.fullmatch(body):
            return _INCORPORATION_ANSWERS.get(text)
    elif _EMPLOYER_QUESTION.fullmatch(body):
        return _EMPLOYER_ANSWERS.get(text)
    elif body in _EMPLOYMENT_QUESTIONS:
        return _EMPLOYMENT_ANSWERS.get(text)
    return None


def _names_work_history(row: dict) -> bool:
    """Tell whether the slot, label or question names a first job or a job
    before arrival.
    """
    named = f"{row['label']} {' '.join(_question_clauses(row))}"
    return bool(
        _HISTORICAL.search(row["slot"] or "") or _HISTORICAL_TEXT.search(named)
    )


def _supported_facts(row: dict, value: dict) -> set[str]:
    """Check a declared meaning and return the facts this context supports.

    A service claim requires the reviewed item, the complete source phrase
    and a reviewed question about work performed. Without that question the
    claim stays a candidate, as it does if the slot or label names a job
    sought, or if the slot, label or question names a work history, even
    among unresolved alternatives. Named alternatives also keep a meaning
    from being direct.
    """
    _job_attachment(row)  # Refuses a slot its question or label contradicts.
    if value["disposition"] != "substantive":
        return set()
    item, meaning = row["item"], value["meaning"]
    direct = meaning in DIRECT_MEANINGS[item] and (
        item == "state_of_residence" or not value["alternatives"]
    )
    text = " ".join(value["source_text"].split()).casefold()
    if item in (
        "government_level",
        "employee_self_or_mixed",
        "incorporation",
    ):
        reading = _question_meaning(row, text)
        if reading != meaning and (meaning != "ambiguous" or reading):
            raise CrosswalkError(
                "Answer and question lack exact source meaning"
            )
    elif item == "state_of_residence" and direct:
        key = row["frame"], value["code"], value["source_text"]
        postal = _POSTAL_BY_SOURCE.get(key)
        if postal is None or value["alternatives"] != [postal]:
            raise CrosswalkError("State lacks a source-backed postal mapping")

    named = f"{row['label']} {row['slot']}"
    performed = (
        not _SOUGHT.search(named)
        and not _names_work_history(row)
        and _asks_about_work_performed(row)
    )
    supported = {item} if direct else set()
    for fact, claim in value["facts"].items():
        if claim != "establishes":
            continue
        if item not in _FACT_ITEMS[fact]:
            raise CrosswalkError("Establishing fact uses an unsupported item")
        if text not in _FACT_MEANINGS[fact]:
            raise CrosswalkError(
                "Establishing fact lacks exact source meaning"
            )
        if performed:
            supported.add(fact)
    return supported


def _value(value: dict, row: dict) -> tuple[int, int]:
    item = row["item"]
    _keys(value, _VALUE_KEYS, "value")
    bounds = code_bounds(value["code"])
    _text(value["source_text"], "source")
    disposition = value["disposition"]
    if not isinstance(disposition, str) or disposition not in DISPOSITIONS:
        raise CrosswalkError("Unknown disposition")
    meaning = value["meaning"]
    if not isinstance(meaning, str):
        raise CrosswalkError("Meaning must be text")
    if disposition == "substantive":
        if meaning not in MEANINGS[item]:
            raise CrosswalkError("Meaning outside item's closed vocabulary")
    elif meaning != disposition:
        raise CrosswalkError("Non-substantive meaning/disposition mismatch")
    alternatives = value["alternatives"]
    if not isinstance(alternatives, list):
        raise CrosswalkError("Alternatives must be a list")
    for alternative in alternatives:
        _text(alternative, "alternative")
    if len(set(alternatives)) != len(alternatives):
        raise CrosswalkError("Duplicate named alternative")
    if meaning == "ambiguous" and len(alternatives) < 2:
        raise CrosswalkError("Ambiguous meaning needs named alternatives")
    facts = value["facts"]
    if not isinstance(facts, dict) or set(facts).difference(FACTS):
        raise CrosswalkError("Unknown fact")
    if any(
        evidence not in ("establishes", "candidate_only")
        for evidence in facts.values()
    ):
        raise CrosswalkError("Unknown fact evidence disposition")
    if disposition != "substantive" and facts:
        raise CrosswalkError("Non-substantive value cannot carry facts")
    if meaning == "ambiguous" and "establishes" in facts.values():
        raise CrosswalkError("Ambiguous value cannot establish a fact")
    _supported_facts(row, value)
    return bounds


def validate_row(row: dict) -> None:
    """Reject undeclared fields, overlapping codes and unsupported meanings.

    A row that passes isn't pinned yet, so adjudicate_code still refuses it.
    """
    row = _private_copy(row)
    _keys(row, _ROW_KEYS, "row")
    _context(row)
    _field(row, row=True)
    for key in ("row_id", "frame", "frame_text", "universe"):
        _text(row[key], key)
    _check_worker(row)
    _positive_integer(row["codebook_page"], "codebook page")
    if row["question"] is not None:
        _text(row["question"], "question")
    values = row["values"]
    if not isinstance(values, list) or not values:
        raise CrosswalkError("Expected nonempty explicit value domain")
    bounds = sorted(_value(value, row) for value in values)
    width = row["end"] - row["start"] + 1
    if any(len(str(n)) > width for pair in bounds for n in pair):
        raise CrosswalkError("Value domain exceeds field width")
    if any(
        left[1] >= right[0]
        for left, right in zip(bounds, bounds[1:], strict=False)
    ):
        raise CrosswalkError("Duplicate or overlapping value dispositions")


def _pin(pin: dict, *, suffix: str) -> None:
    _keys(pin, _PIN_KEYS, "source pin")
    _text(pin["relative_path"], "source path")
    path = Path(pin["relative_path"])
    if (
        path.is_absolute()
        or ".." in path.parts
        or path.suffix.lower() != suffix
    ):
        raise CrosswalkError("Invalid metadata relative path")
    if not isinstance(pin["sha256"], str) or not _SHA256.fullmatch(
        pin["sha256"]
    ):
        raise CrosswalkError("Invalid source SHA-256")


def _digest(metadata: dict) -> str:
    """Hash plain metadata as JSON, whatever order its keys come in."""
    text = json.dumps(metadata, sort_keys=True)
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def _require_pinned(registry: dict) -> None:
    if _digest(registry) != _WAVE_PINS.get(registry["wave"]):
        raise CrosswalkError("Wave metadata differs from its pin")


@lru_cache(maxsize=1)
def _pinned_rows() -> frozenset[str]:
    """Hash every row of every pinned wave."""
    return frozenset(
        _digest(row)
        for wave in _WAVE_PINS
        for row in wave_registry(wave)["rows"]
    )


def _require_pinned_row(row: dict) -> None:
    if _digest(row) not in _pinned_rows():
        raise CrosswalkError("Row differs from every pinned row")


def validate_registry(registry: dict) -> None:
    """Validate the closed metadata schema, then compare it with its pin."""
    registry = _private_copy(registry)
    _keys(registry, _WAVE_KEYS, "wave")
    if registry["schema_version"] != SCHEMA_VERSION:
        raise CrosswalkError("Unknown schema version")
    if (
        type(registry["wave"]) is not int
        or registry["wave"] not in STAGED_INTERVIEW_WAVES
    ):
        raise CrosswalkError("Unknown PSID interview wave")
    _pin(registry["setup"], suffix=".sps")
    _pin(registry["codebook"], suffix=".pdf")
    _positive_integer(registry["record_width"], "record width")
    _field(registry["interview"])
    if not isinstance(registry["rows"], list) or not isinstance(
        registry["absences"], list
    ):
        raise CrosswalkError("Rows and absences must be lists")
    row_ids: set[str] = set()
    contexts: set[tuple[str, str | None, str]] = set()
    for row in registry["rows"]:
        validate_row(row)
        context = _context(row)
        if row["row_id"] in row_ids or context in contexts:
            raise CrosswalkError("Duplicate row identifier or context")
        row_ids.add(row["row_id"])
        contexts.add(context)
    for absence in registry["absences"]:
        _keys(absence, _ABSENCE_KEYS, "absence")
        context = _context(absence)
        _text(absence["statement"], "absence statement")
        if context in contexts:
            raise CrosswalkError("Duplicate or contradictory absence")
        contexts.add(context)
    for field in [registry["interview"], *registry["rows"]]:
        if field["end"] > registry["record_width"]:
            raise CrosswalkError("Field exceeds registered record width")
    if not contexts:
        raise CrosswalkError("Wave has no covered items or absences")
    _require_pinned(registry)


def _directory(directory: Path | None) -> Path:
    if directory is not None:
        return Path(directory)
    return (
        Path(__file__).resolve().parents[3]
        / "data"
        / "external"
        / "psid_job_crosswalk_v1"
    )


def _unique_object(pairs: list[tuple[str, Any]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise CrosswalkError("Duplicate JSON field")
        result[key] = value
    return result


def wave_registry(wave: int, directory: Path | None = None) -> dict:
    """Load one registered wave as a fresh, validated, pinned object."""
    if type(wave) is not int:
        raise CrosswalkError("Wave must be an integer")
    path = _directory(directory) / f"wave{wave:04d}.json"
    if not path.is_file():
        raise CrosswalkError(f"Unregistered PSID job-crosswalk wave {wave}")
    try:
        registry = json.loads(
            path.read_bytes(), object_pairs_hook=_unique_object
        )
    except (UnicodeError, json.JSONDecodeError) as error:
        raise CrosswalkError("Invalid wave JSON") from error
    validate_registry(registry)
    if registry["wave"] != wave:
        raise CrosswalkError("Wave filename and registry disagree")
    return registry


def registered_waves(directory: Path | None = None) -> tuple[int, ...]:
    """List only waves with valid, individually named metadata artifacts."""
    base = _directory(directory)
    waves = []
    for path in base.glob("wave????.json"):
        match = re.fullmatch(r"wave([0-9]{4})\.json", path.name)
        if match:
            wave = int(match[1])
            wave_registry(wave, base)
            waves.append(wave)
    return tuple(sorted(waves))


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
            raise CrosswalkError("Expected a regular file for the setup")
        return b"".join(iter(lambda: os.read(descriptor, 1024 * 1024), b""))
    except (OSError, AttributeError) as error:
        raise CrosswalkError("Cannot securely open SPSS setup") from error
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
            raise CrosswalkError("Stray line break inside a setup line")
        if not line.strip():
            if pending:
                raise CrosswalkError("Blank line inside a setup statement")
            continue
        if not pending:
            comment = bool(_COMMENT.match(line))
        elif not line[0].isspace() and not (comment and line[0] == "*"):
            raise CrosswalkError("Unterminated setup statement")
        pending.append(line)
        if not comment:
            # SPSS joins strings across lines only with +, so none crosses.
            code = _STRING.sub("", line)
            if re.search("[\"']", code):
                raise CrosswalkError("Unterminated setup string")
            if "/*" in code:
                raise CrosswalkError("Comment inside a setup statement")
        if line.rstrip().endswith("."):
            yield "\n".join(pending).strip()[:-1].strip()
            pending = []
    if pending:
        raise CrosswalkError("Unterminated setup statement")


def _setup_fields(text: str) -> tuple[dict, dict]:
    """Parse fixed-column declarations and literal labels without gaps.

    Other commands can end a program, hold inline data or run text only
    under a condition. An abbreviated name can relabel a field. So every
    command outside _COMMANDS refuses, and so does a setup that lacks one
    of them, repeats one or changes their order.
    """
    layout = {}
    labels = {}
    due = iter(_COMMANDS)
    for statement in _setup_statements(text):
        if _COMMENT.match(statement):
            continue
        command = _COMMAND.match(statement)
        if command is None:
            raise CrosswalkError("Unsupported setup command")
        name = " ".join(command[0].upper().split())
        if name != next(due, None):
            raise CrosswalkError("Misplaced setup command")
        data = name == "DATA LIST"
        if data:
            header = _LAYOUT_HEADER.match(statement, command.end())
            if not header or header.end() == len(statement):
                raise CrosswalkError("Ambiguous setup layout header")
            pos = header.end()
            pattern, fields = _LAYOUT, layout
        elif name == "VARIABLE LABELS":
            pos = command.end()
            pattern, fields = _LABEL, labels
        else:
            if name == "EXECUTE" and command.end() != len(statement):
                raise CrosswalkError("Ambiguous setup declaration")
            continue
        while pos < len(statement):
            declaration = pattern.match(statement, pos)
            if declaration is None:
                raise CrosswalkError("Ambiguous setup declaration")
            variable = declaration[1].upper()
            if variable in fields:
                raise CrosswalkError("Duplicate setup variable declaration")
            if data:
                layout[variable] = (int(declaration[2]), int(declaration[3]))
            else:
                literal = declaration[2]
                labels[variable] = literal[1:-1].replace(
                    literal[0] * 2, literal[0]
                )
            pos = declaration.end()
    if next(due, None) is not None:
        raise CrosswalkError("Missing setup command")
    return layout, labels


def verify_setup(registry: dict, setup_path: Path) -> None:
    """Read an SPSS setup only, verifying its bytes, labels and columns.

    It checks and uses only its own copy of the registry.
    """
    text_path = os.fspath(setup_path)
    if type(text_path) is not str:
        raise CrosswalkError("Expected a plain setup path")
    path = Path(text_path)
    registry = _private_copy(registry)
    validate_registry(registry)
    if path.suffix.lower() != ".sps":
        raise CrosswalkError("Expected a pinned SPSS setup file")
    relative_parts = Path(registry["setup"]["relative_path"]).parts
    if path.parts[-len(relative_parts) :] != relative_parts:
        raise CrosswalkError("Setup path differs from its registered identity")
    source = _read_setup(path, relative_parts)
    if hashlib.sha256(source).hexdigest() != registry["setup"]["sha256"]:
        raise CrosswalkError("Unpinned PSID setup file")
    try:
        text = decode_source(source).text
    except ValueError as error:
        raise CrosswalkError(
            "Setup encoding has no registered decoder"
        ) from error
    layout, labels = _setup_fields(text)
    if (
        not layout
        or max(end for _, end in layout.values()) != registry["record_width"]
    ):
        raise CrosswalkError("Setup record width differs from registry")
    for field in [registry["interview"], *registry["rows"]]:
        variable = field["variable"].upper()
        if layout.get(variable) != (field["start"], field["end"]):
            raise CrosswalkError(
                "Setup inclusive columns differ from registry"
            )
        if labels.get(variable) != field["label"]:
            raise CrosswalkError("Setup exact label differs from registry")


def adjudicate_code(row: dict, token: bytes) -> dict:
    """Keep an exact token beside its explicit, single source disposition.

    Parsing an ASCII numeric projection does not change the returned bytes.
    Blanks, absent codes and any explicitly unverified value always refuse,
    and so does any row that differs from the pinned metadata. It checks
    and uses only its own copy of the row.
    """
    row = _private_copy(row)
    validate_row(row)
    _require_pinned_row(row)
    if type(token) is not bytes or len(token) != row["end"] - row["start"] + 1:
        raise CrosswalkError("Raw token width/type differs from registry")
    if not _TOKEN.fullmatch(token):
        raise CrosswalkError("Raw token has no registered integer code")
    number = int(token)
    matches = [
        value
        for value in row["values"]
        if code_bounds(value["code"])[0]
        <= number
        <= code_bounds(value["code"])[1]
    ]
    if len(matches) != 1:
        raise CrosswalkError("Raw code has no unique registered disposition")
    value = matches[0]
    if value["disposition"] == "unverified":
        raise CrosswalkError("Unverified value code refuses adjudication")
    supported = _supported_facts(row, value)
    result = {
        "row_id": row["row_id"],
        "raw_token": token,
        "numeric_code": number,
        **deepcopy(value),
    }
    for fact in result["facts"]:
        if fact not in supported:
            result["facts"][fact] = "candidate_only"
    return result
