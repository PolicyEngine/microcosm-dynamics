"""Pinned PSID job-context metadata and explicit value adjudication.

PSID use follows the project's data-access record. This registry contains
metadata only. It opens a named JSON artifact or an SPSS setup, never a
family data file, archive, codebook or questionnaire. Codebook pages and
question identifiers locate the source of each domain; source text never
supplies an inferred missing-value disposition.

Invariants (the reader module supplies the record-attachment checks):

* Verify only regular files opened without following links beneath the
  setup root. A setup holds only the five commands every staged setup
  holds, once each and in that order, and they declare each variable's
  exact label and inclusive columns. Any other command refuses.
* Tokens are plain bytes of the inclusive field width. Adjudication
  retains them unchanged. Both signed endpoints must fit that width.
* Every listed code has exactly one explicit disposition; unverified raises.
* Every government, employment and incorporation meaning, "other" and
  "both" included, must equal the reading of its exact answer under a
  reviewed question. Postal identity requires a reviewed code mapping for
  that frame.
* Only supported items and phrases can establish service, and only under a
  reviewed question about work performed. A job sought never does.
* A slot agrees with its question and label on whether the job was sought
  and on its number, or says that the source leaves it unresolved.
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
    if not isinstance(code, str):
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
)
_JOB_NUMBER = re.compile(
    r"(?:\b|x)j(?:o)?b[ _]?([1-4])(?![0-9])"
    r"|\b(first|second|third|fourth) extra job\b",
    re.IGNORECASE,
)
_ORDINALS = {"first": "1", "second": "2", "third": "3", "fourth": "4"}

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

    Drop each clause's question ID. Text after the last question mark is
    the codebook's note about its codes.
    """
    text = " ".join(row["frame_text"].split()).casefold()
    text = _YEAR.sub("YEAR", _QUESTION_ID.sub("", text))
    return [clause.lstrip(" )-") for clause in text.split("?")[:-1]]


def _job_numbers(text: str) -> set[str]:
    return {
        _ORDINALS.get(str(match[2]).casefold(), match[1])
        for match in _JOB_NUMBER.finditer(text)
    }


def job_attachment(row: dict) -> str:
    """Name the job context that a row's question, label and slot share.

    The slot is free text, so it can't settle the context by itself. A
    question about a job sought needs a slot that says so. A question that
    also covers work performed, or a label and question that give different
    job numbers, needs a slot marked unresolved. Any other pairing refuses.
    """
    slot = row["slot"] or ""
    clauses = _question_clauses(row)
    sought = [c for c in clauses if _SOUGHT_QUESTION.fullmatch(c)]
    printed = " ".join(row["frame_text"].split()).casefold()
    if printed.count("looking for") != len(sought):
        raise CrosswalkError("Unreviewed question about a job sought")
    if "unresolved_" in slot:
        return "unresolved_source_slot"
    if bool(sought) != ("job_sought" in slot) or 0 < len(sought) < len(
        clauses
    ):
        raise CrosswalkError("Slot and question disagree on the job sought")
    numbers = [
        found
        for found in map(_job_numbers, (row["label"], row["frame_text"], slot))
        if found
    ]
    if any(found != numbers[0] for found in numbers):
        raise CrosswalkError("Slot, label and question number other jobs")
    return "prospective_job_sought" if sought else "source_context"


def _asks_about_work_performed(row: dict) -> bool:
    """Require every printed clause to be a reviewed work question."""
    clauses = _question_clauses(row)
    if row["item"] == "occupation":
        forms = (_WORK_QUESTION,)
    elif row["item"] == "industry":
        forms = (_INDUSTRY_QUESTION,)
    else:
        forms = (_GOVERNMENT_QUESTION, _GOVERNMENT_PROBE)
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
    prefix = row["question"] + ". "
    if not frame.startswith(prefix):
        return None
    question = frame[len(prefix) :].casefold()
    if item == "incorporation" and question in _BINARY_INCORPORATION:
        return {"yes": "incorporated", "no": "not_incorporated"}.get(text)
    body, mark, _ = question.partition("?")
    if not mark:
        return None
    if item == "incorporation":
        if _INCORPORATION_QUESTION.fullmatch(body):
            return _INCORPORATION_ANSWERS.get(text)
    elif _EMPLOYER_QUESTION.fullmatch(body):
        return _EMPLOYER_ANSWERS.get(text)
    elif body in _EMPLOYMENT_QUESTIONS:
        return _EMPLOYMENT_ANSWERS.get(text)
    return None


def supported_facts(row: dict, value: dict) -> set[str]:
    """Check a declared meaning and return the facts this context supports.

    A service claim requires the reviewed item, the complete source phrase
    and a reviewed question about work performed. Without that question the
    claim stays a candidate, as it does for a job sought.
    """
    attachment = job_attachment(row)
    if value["disposition"] != "substantive":
        return set()
    item, meaning = row["item"], value["meaning"]
    direct = meaning in DIRECT_MEANINGS[item]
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

    performed = (
        attachment != "prospective_job_sought"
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
    supported_facts(row, value)
    return bounds


def validate_row(row: dict) -> None:
    """Reject undeclared fields, overlapping codes and unsupported meanings."""
    _keys(row, _ROW_KEYS, "row")
    _context(row)
    _field(row, row=True)
    for key in ("row_id", "frame", "frame_text", "universe"):
        _text(row[key], key)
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


def validate_registry(registry: dict) -> None:
    """Validate the closed metadata schema without opening any source."""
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
    """Load one registered wave as a fresh, validated JSON object."""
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
            raise CrosswalkError("Unsupported setup command")
        name = " ".join(command[0].upper().split())
        if name not in remaining:
            raise CrosswalkError("Repeated or misplaced setup command")
        del remaining[: remaining.index(name) + 1]
        data = name == "DATA LIST"
        if data:
            header = _LAYOUT_HEADER.match(statement, command.end())
            if not header or header.end() == len(statement):
                raise CrosswalkError("Ambiguous setup layout header")
            pos = header.end()
            pattern, fields = _LAYOUT, layout
        elif name == "VARIABLE LABELS":
            if not layout:
                raise CrosswalkError("Setup labels precede DATA LIST")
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
    return layout, labels


def verify_setup(registry: dict, setup_path: Path) -> None:
    """Read an SPSS setup only, verifying its bytes, labels and columns."""
    validate_registry(registry)
    path = Path(setup_path)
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
    Blanks, absent codes and any explicitly unverified value always refuse.
    """
    validate_row(row)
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
    supported = supported_facts(row, value)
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
