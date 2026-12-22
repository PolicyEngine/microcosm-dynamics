#!/usr/bin/env python3
"""Track B B0.2: every unit counts as seen, and who could have read it.

Reads the committed tree and ``docs/design/track_b_b0_2_dispositions.json``
and writes ``docs/design/track_b_b0_2_exposure_inventory.json``, which holds
no result. For each source in the held-out data registry it lists every
Python file that could read the source or a result computed from it, and
errs toward listing. A file is a reader for any of these reasons:

- ``loads``: it is, or imports, one of the source's loader modules;
- ``names_data``: it spells one of the source's patterns in a string;
- ``names_artifact``: it spells a run artifact computed from the source;
- ``imports_reader``: it imports a reader, or runs one by name;
- ``unresolved``: it runs or opens something the scan can't name, or it was
  changed after its review, so it counts for every source, whatever else it
  spells.

A module that only receives data from its caller isn't listed: the caller
is. ``READER_RULE`` says why, and ``LIMITS`` says what the search can miss.

``--check`` writes nothing and names what differs from the committed file.
"""

from __future__ import annotations

import argparse
import ast
import fnmatch
import hashlib
import html
import json
import re
import subprocess
import sys
from collections import defaultdict, deque
from collections.abc import Callable, Iterable, Iterator, Mapping
from functools import cache
from pathlib import Path
from typing import Any

import yaml

from populace_dynamics.track_b import holdout_registry as registry

ROOT = Path(__file__).resolve().parents[1]
INVENTORY = "docs/design/track_b_b0_2_exposure_inventory.json"
DISPOSITIONS = "docs/design/track_b_b0_2_dispositions.json"
#: This tool's own files, read even before they are committed, so that
#: committing them doesn't change what it writes.
OWN = (
    "scripts/track_b_exposure_inventory.py",
    "tests/test_track_b_exposure_inventory.py",
    DISPOSITIONS,
)
REGISTRY_MODULE = "src/populace_dynamics/track_b/holdout_registry.py"
DATA = "populace_dynamics.data."
DEFAULT = (
    "Every unit of this source, whatever its years and partition, counts as "
    "already seen."
)
NOMINATION_RULE = (
    "A unit is freed only by a nomination check: a reviewer who is blind to "
    "the gate's candidate results takes that one unit through its source's "
    "readers (its own list and every_source), the documents and the source's "
    "owner questions, and cites for each reader the line that keeps it from "
    "reading the unit. The check follows what each reader passes on, into "
    "every module it hands data to. If one reader or document can't be "
    "cleared, or one question has no answer, the unit stays exposed. The "
    "registry entry cites the check, and the check cites the commit it used."
)
READER_RULE = (
    "A reader is a Python file that could itself open a source or a result "
    "computed from it, or that runs a file that could. A module that only "
    "receives data from its caller isn't on a list, because a unit can reach "
    "it only through a file that reads the unit. So clearing every reader of "
    "a unit also clears every module they hand it to."
)
COMMIT_RULE = (
    "No file can hold the hash of the commit that contains it. The test suite "
    "regenerates this inventory at every commit, so the copy in a commit "
    "describes that commit. A nomination check cites the commit whose copy it "
    "used. A committed file that is missing from the checkout stops the "
    "generator."
)
LIMITS = (
    "The search for readers is a list of patterns: the ways of opening, "
    "listing and running files that the generator knows. A new way of reading "
    "that fits none of them is the pull request reviewer's to notice. A "
    "module that a person has read is exempt from the rule on unresolved "
    "files only while its bytes are the ones reviewed; after any change it "
    "counts for every source until someone reviews it again. A document is "
    "listed when it, or its path, names a gate or a run artifact, and an "
    "unclear mention counts. One that gives a result and names neither is "
    "also the reviewer's to notice."
)
ARTIFACT_RULE = (
    "A JSON file under runs is on a gate's disposition when one of that "
    "gate's exact identifiers stands alone in it, at any depth, as a key, a "
    "value or an identity field. It is under artifacts if it holds a scored "
    "run, a floor or a test of the gate, and under unscored if it only names "
    "the gate. "
    "Other run files that mention a gate are only on the document list, some "
    "floors files among them. That frees nothing: every unit stays exposed "
    "unless its gate's disposition says otherwise, and it can say so only "
    "after a nomination check."
)

#: Each source's loader modules, then the patterns its data go by, searched
#: without regard to case. A bare name is a module of ``DATA``.
SOURCE_TABLE: dict[str, tuple[str, str]] = {
    "psid": (
        "births couple_earnings deaths disability employer_dc family "
        "family_income group_attributes_psid household_composition marriage "
        "panels prior_year_labor_income psid psid_codebook_extraction "
        "psid_covered_earnings_registry psid_income_wealth "
        "psid_income_wealth_registry psid_job_context "
        "psid_job_context_registry psid_missing_reason_authority "
        "psid_questionnaire_inventory psid_setup_verifier "
        "psid_unit_authority psid_unit_predicate_authority "
        "psid_unit_title_authority psid_work_hours psid_work_hours_registry "
        "psid_worker_status psid_worker_status_registry relmap "
        "social_security_income social_security_receipt transitions "
        "u2_source_registry",
        r"psid panel\sstudy\sof\sincome ind\d{4}er fam\d{4} wlth\d{4} "
        r"(?:mh|cah)\d\d_\d\d mx\d\drel \bj\d{6}",
    ),
    "ssa_epuf": ("epuf", r"epuf earnings\spublic-use"),
    "ssa_supplement": (
        "tr2008",
        r"supplement(?!al|ary) supp20\d\d ssa_claim_ages ssa_level_anchors "
        r"covered_earnings_calibration tr2008_\w+\.json ssa_2008_vintage",
    ),
    "ssa_di_asr": (
        "tr2008",
        r"di[_\s]?asr asr20\d\d disability\sinsurance\spro "
        r"annual\sstatistical sect0\d[a-z] tr2008_\w+\.json ssa_2008_vintage",
    ),
    "census_cps_tables": (
        "asec_firm_size cps_tenure",
        r"(?<![a-z])cps(?:mar|(?![a-z])) asec current\spopulation\ssurvey "
        r"pppub (?:jan|mar)[\d*]+pub "
        r"census[\w.-]*(?:household|living|multigen|poverty|hh-?4|ad-?3) "
        r"\b(?:hh-?4|ad-?3)\b",
    ),
    "populace_us_frame": (
        "deployment_frame populace_dynamics.frame_start.reader",
        r"(?:populace|microcosm)[_-]us frame_(?:pickle|persons|provenance) "
        r"certified_pers microsimulation",
    ),
    "mermin_smith_anchors": ("", r"mermin smith"),
    "census_acs_pums": (
        "populace_dynamics.open_population.acs_reader "
        "populace_dynamics.open_population.acs_bridge",
        r"(?<![a-z])acs(?![a-z]) pums psam_ american\scommunity "
        r"multigen|b11017 usa_\d{5}",
    ),
    "census_decennial_counts": (
        "",
        r"decennial census[\w.-]*multigen multigen\w*20[0-2]0 "
        r"nc[_-]est census[_\s]?(?:19\d0|20[0-2]0) "
        r"\b20[0-2]0\scensus",
    ),
    "nchs_natality": (
        "cbo2026 tr2008 tr2026",
        r"natality \bnatl?\d{4} asfr fertility[_\s]?rate \btfr\b tr2008_\w+\.json "
        r"ssa_2008_vintage tr2026_param cbo2026_",
    ),
}
#: Modules of ``DATA`` that load no registry source, and why.
NOT_A_REGISTRY_SOURCE: dict[str, str] = {
    "__init__": "It only re-exports loaders, which its own imports cover.",
    "historical_coverage_rule_validation": (
        "It checks the syntax of legal-rule rows and reads no file."
    ),
    "life_table": "It computes life-table functions from arrays it is given.",
    "sipp_income": "The SIPP is not in the registry's vocabulary.",
    "sipp_income_registry": "The SIPP is not in the registry's vocabulary.",
    "sipp_jobs": "The SIPP is not in the registry's vocabulary.",
    "ukhls": "The UK survey is not in the registry's vocabulary.",
}
#: The SHA-256 of each module that is exempt from the ``unresolved`` rule, as
#: it was when a person read every call in it that opens, lists or runs
#: something, and found only its own source's files, committed copies of
#: them, and ``pdftotext``. So the names of other documents in it count for
#: nothing. To review a changed module, do the same and replace its hash.
REVIEWED: dict[str, str] = {
    "__init__": (
        "0e8998bc22416fe40779c3a001ff9f01bb12e02310b718750ff3c607ef11dc8d"
    ),
    "asec_firm_size": (
        "9b69b59630063baf2f20463e4b6876746025d30cb576e0cf8af97651506bca97"
    ),
    "cbo2026": (
        "f251c349596d02b6350761c023a4d5f3504b22c69ecd2cb8197c1e0202d4b014"
    ),
    "couple_earnings": (
        "a53518bcf0f0c6df5d4f7945917b5ba88016cb896b670a4985a271afb12a56e2"
    ),
    "cps_tenure": (
        "512b6d25db75042c2877d870c7b5169e2b745967cb0fa8a7a075c3485bcee994"
    ),
    "deployment_frame": (
        "c2c442d329204a52dbb9b19f8dbbcf1222d83637f4113fda4bed4289bd1ab4a3"
    ),
    "disability": (
        "06e71bd4411dd6856f9a9406ebdaa83385a085c65fac67000f94a4e2815dc093"
    ),
    "epuf": (
        "b101210f7aec5e52fe21d83cd8037af2abc591ec4649c4320fac4367c1b2fd4d"
    ),
    "family": (
        "6908023ed654f73ffcaa7892b7be81ad9a714b678f341305478dc430d09491a2"
    ),
    "family_income": (
        "394d0ac7eb52eb1c6cfbcd66a6f46f38826e83b2192fee213bbc4106d91dd51f"
    ),
    "group_attributes_psid": (
        "d51339c481640913590681ee8d59dd41efcdddad20a3193d609190d9dcb8b30f"
    ),
    "historical_coverage_rule_validation": (
        "d54907b0e56014a711309ec848b8f07a061229c4313db193e71f4051e31de0cb"
    ),
    "household_composition": (
        "9aa34c9999335d05a0dfb3cb4901cbd478d3c09b4975c4ed3d1a4a5774823c47"
    ),
    "life_table": (
        "ab9f23bd155734b219c36f2cade0d1eb926e364ef39b0b91179b9e5ccd5dff92"
    ),
    "prior_year_labor_income": (
        "17498382f19ba2b2452b4647c8aeaac13c2502d07efb04fef32dcd1275ade09e"
    ),
    "psid": (
        "b0983390f84833f1b1436f60a066a829700f6149193aa712808b87d53867e29f"
    ),
    "psid_codebook_extraction": (
        "f096db6ad4185eb57782595411196a00dd000bbea9a7d24daac252781c018181"
    ),
    "psid_income_wealth": (
        "c63d56ea18201eeb11d6d1c2bdc9c3be304ef76f88e6d14690b2791b70a9548b"
    ),
    "psid_job_context": (
        "a47d13c8f2b6441c8f0fbe5f8c81c4838f7c8aa5ba8fdcef830e61ba74d75b43"
    ),
    "psid_job_context_registry": (
        "766d52468996e3bf3dd7d733507afa982a8126d8ac975cd41fe69aa85c26d647"
    ),
    "psid_missing_reason_authority": (
        "9fa3c297b7f2e5cd61483b683799727b556488699f194ef0614b9bec7854ce7c"
    ),
    "psid_questionnaire_inventory": (
        "b742fb14d62411ed1072cf320ad7cff0b3397a5a7255584964bac4995b6acbee"
    ),
    "psid_setup_verifier": (
        "525b2cb41e507bd3922ae6a601c0fb295908450810ef0516667b90f506bab19d"
    ),
    "psid_work_hours": (
        "f3f540d36193ff8417744dc775efaec1c38cfd509c7cf8322981dfcb42868e4e"
    ),
    "psid_worker_status": (
        "f5a94af0612d01ce3ac454aee20c729f62ad9c5dfd07552de1208e58173fb98f"
    ),
    "relmap": (
        "d6ea2c5785cdb0f770c7f571cc5054ea1aaac81836042068b8398e81c906ccf7"
    ),
    "sipp_income": (
        "cb1fe997785c9b4e0f9ac28825f611729e3e7898fe31dc00d333936a2b4ad4ff"
    ),
    "sipp_income_registry": (
        "da2d8b70b7302255776752b6ce9ae91f2514f9d3bb2a83722bdc2361ecdf62bc"
    ),
    "sipp_jobs": (
        "5973fca466cabec751d1099b870b261b4fe760059181315b96928d02c9356f21"
    ),
    "social_security_income": (
        "c156b73396756aae1c79305f9459896f8b7ac37f4f48d017e68e386aedfbde8f"
    ),
    "social_security_receipt": (
        "8a6936cdbbb8c8d49162378325105ae70ed6b440df08ae0e05b7aa038efb6350"
    ),
    "tr2008": (
        "c793f1d4840f3e61403b169b52d477810f35f81b033d53a13e90e1305f25bc64"
    ),
    "tr2026": (
        "e55558964e4748212ad4ed9a4660ee36dd87b554ed5c6ac207f8d270e793af09"
    ),
    "u2_source_registry": (
        "43dbd3c9e94462e8026444fa6dd2605bf3c4a79c8b2c621801a045ad262b962f"
    ),
    "ukhls": (
        "9e2b0d9937a3f350fc1f31682566f1721270fbb8f3892bf3b4c67114b3a6575e"
    ),
    "populace_dynamics.frame_start.reader": (
        "9b48b7f63ebc6b74d1fba5df345091bf68138b668deced3147a1ef84fa24aae0"
    ),
    "populace_dynamics.open_population.acs_bridge": (
        "23bd0f927db3fe5cb72aa8fd4b2326941d1b4e82435ff090195ae6b99793a01e"
    ),
    "populace_dynamics.open_population.acs_reader": (
        "dac128d66b7430005ee00812696d9299755fbf9572b49cbc23cd834535e7d6a8"
    ),
}
#: Files that can hold a result outside ``runs``, and count as artifacts.
RECORDS = (".json", ".jsonl", ".csv", ".npz", ".parquet")
#: The list of files that count as readers of every source.
EVERY = "every_source"
KINDS = ("registered", "import_proposed", "holds_nothing_out", "unsettled")
#: What a published table can be to a gate, and the sources of such tables.
ROLES = ("gated", "report_only")
TABLE_SOURCES = {"ssa_supplement", "ssa_di_asr", "census_cps_tables"}
#: Names that load code, with the argument that says which code.
IMPORTERS = {"import_module": 0, "__import__": 0, "importorskip": 0}
IMPORTERS |= {"run_module": 0, "run_path": 0}
IMPORTERS |= {"spec_from_file_location": 1, "SourceFileLoader": 1}
CODE_RX = re.compile(
    rf"exec|eval|(.*\.)?({'|'.join(IMPORTERS)})|pytest\.main"
    r"|subprocess\.(run|call|check_\w+|Popen|get\w+)"
    r"|os\.(system|popen|exec\w+|spawn\w+|posix_spawn\w*)"
    r"|(.*\.)?(sql|execute)|(duckdb|sqlite3)\.\w+"  # SQL can name any file
)
#: What says which code a command runs.
PROGRAM_RX = re.compile(
    r"(\.|\*\*)?/?(scripts|src|tests|docs)/[\w./-]+\.py"
    r"|populace_dynamics[\w.]+"
)
METHODS = {"open", "read_text", "read_bytes", "write_text", "write_bytes"}
METHODS |= {"glob", "rglob", "iterdir"}
READ_RX = re.compile(
    r"(.*\.)?(open|fdopen|(read|scan|open)_\w+|r?glob|iterdir|listdir|scandir"
    r"|(Excel|Parquet|Tar|Zip)?File|FileIO|HDFStore|loadtxt|genfromtxt"
    r"|fromfile|memmap"
    r"|load_workbook|urlopen|urlretrieve|hf_hub_download)"
    r"|(np|numpy|joblib|torch)\.load|os\.walk|shutil\.copy\w*|sys\.stdin"
    r"|(builtins\.)?input"
    r"|(ET|.*[Tt]ree)\.parse|(requests|httpx|fileinput)\.\w+"
)
#: Modules whose calls the two patterns above know by the module's name.
KNOWN_MODULES = {"subprocess", "os", "shutil", "duckdb", "sqlite3", "numpy"}
KNOWN_MODULES |= {"joblib", "torch", "requests", "httpx", "fileinput"}
#: Calls that write the path they are called on, or given first.
WRITE_RX = re.compile(
    r"write_(text|bytes|new|exclusive)|save(z\w*|txt)?|to_(csv|json|parquet)"
)
#: Calls that build a path from what they are called on and given.
BUILDERS = {"Path", "PurePath", "PurePosixPath", "join", "joinpath", "str"}
BUILDERS |= {"fspath", "resolve", "absolute", "expanduser", "sorted", "list"}
BUILDERS |= {"glob", "rglob"}
#: What stands for a part of a path that the file doesn't spell.
UNKNOWN = "**"
TOKEN_RX = re.compile(r"[\w.*/-]+")
WORD_RX = re.compile(r"[^\W_]+")
#: A gate's short form, such as ``2b`` or ``m4``.
SHORT_RX = re.compile(r"[a-z]\d|\d[a-z]")
#: What can stand between "gates" and the last of several that a text names.
LISTED = r"(?: (?:gates?|and|or|to|through|[a-z]?\d[a-z]?)(?= ))*"
NUMERALS = {"1": "(?:1|one)", "2": "(?:2|two)", "3": "(?:3|three)"}
NUMERALS |= {"4": "(?:4|four)", "9": "(?:9|nine)"}
CITED_RX = re.compile(r"([\w./-]+):(\d+)(?:-(\d+))?")
YEARS_RX = re.compile(r"(19\d\d|20\d\d|2100)(-(19\d\d|20\d\d|2100))?")
RESULT_RX = re.compile(r"\b(percent|pass(es|ed)?|fail(s|ed|ures?)?)\b", re.I)


class InventoryError(ValueError):
    """The tree or the dispositions break a rule of the inventory."""


def legible(name: str) -> bool:
    """Whether a file name with ``*`` in it has letters enough to match. A
    version suffix isn't enough."""
    stem = name.rsplit("/", 1)[-1].split(".")[0]
    stem = re.sub(r"_v\d*$", "", stem)
    return re.search(r"\w{3}", stem) is not None


def every_run(path: str) -> bool:
    """Whether a path is a glob that takes in the whole ``runs`` folder."""
    folder, _, last = path.rpartition("/")
    return folder.endswith("runs") and "*" in last and UNKNOWN not in last


def spoken(node: ast.AST) -> str:
    """The dotted name a node spells, with ``?`` for anything else."""
    if isinstance(node, ast.Attribute):
        return f"{spoken(node.value)}.{node.attr}"
    return node.id if isinstance(node, ast.Name) else "?"


def digest(content: bytes) -> str:
    """The SHA-256 of a file's bytes."""
    return hashlib.sha256(content).hexdigest()


def dotted(path: str) -> str:
    """A Python file's path, or a module's name, as a dotted name."""
    name = path.rsplit("*", 1)[-1].removesuffix(".py").replace("/", ".")
    return name.strip(".").removeprefix("src.").removesuffix(".__init__")


class Scan:
    """What one Python file spells, imports, writes and can't name."""

    def __init__(self, text: str) -> None:
        self.strings: set[str] = set()
        self.imports: list[tuple[int, str, list[str]]] = []
        self.unresolved: set[str] = set()
        self.modules: set[str] = set()
        self.writes: set[str] = set()
        self.reads: set[str] = set()
        self.bound: dict[str, list[ast.AST]] = defaultdict(list)
        self.folded: dict[str, str] = {}
        self.skipped: set[int] = set()
        try:
            marks = (ast.expr_context, ast.operator, ast.cmpop)
            nodes = ast.walk(ast.parse(text))
            nodes = [n for n in nodes if not isinstance(n, marks)]
            for visit in (self.bind, self.read):
                for node in nodes:
                    visit(node)
        except (SyntaxError, ValueError, RecursionError):
            self.unresolved.add("syntax")

    def bind(self, node: ast.AST) -> None:
        """Note an import, or what a name stands for."""
        if isinstance(node, ast.Import):
            self.imports += [(0, item.name, []) for item in node.names]
            self.modules |= {item.asname or item.name for item in node.names}
            if any(
                item.name in KNOWN_MODULES and item.asname not in {None, "np"}
                for item in node.names
            ):
                self.unresolved.add("code")
        elif isinstance(node, ast.ImportFrom):
            names = [item.name for item in node.names]
            self.imports.append((node.level, node.module or "", names))
            for item in node.names:
                name = f"{node.module}.{item.name}"
                renamed = not READ_RX.fullmatch(item.asname or item.name)
                if CODE_RX.fullmatch(name):
                    self.unresolved.add("code")
                elif renamed and READ_RX.fullmatch(name):
                    self.unresolved.add("path")
        elif isinstance(node, ast.arg):
            self.bound[node.arg].append(node)
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = getattr(node, "targets", None) or [node.target]
            if node.value and isinstance(targets[0], ast.Name):
                self.bound[targets[0].id].append(node.value)
                self.skipped.add(id(targets[0]))
        elif isinstance(node, ast.Name) and id(node) not in self.skipped:
            if isinstance(node.ctx, ast.Store):  # a loop, ``with`` or tuple
                self.bound[node.id].append(node.ctx)

    def read(self, node: ast.AST) -> None:
        """Note what a node spells, runs, opens or writes. A call comes
        before the name it calls, so it can mark that name as settled."""
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            self.skipped.add(id(node.value))  # a docstring is a comment
        elif isinstance(node, ast.JoinedStr):
            self.skipped.update(id(part) for part in node.values)
        elif isinstance(node, ast.BinOp) and not isinstance(node.op, ast.Mod):
            self.skipped |= {
                id(side)
                for side in (node.left, node.right)
                if isinstance(side, (ast.Constant, ast.JoinedStr, ast.BinOp))
            }
        if id(node) in self.skipped:
            return
        if isinstance(node, ast.Call):
            self.call(node, spoken(node.func))
        elif isinstance(node, (ast.Name, ast.Attribute)):
            name = spoken(node)
            if CODE_RX.fullmatch(name):
                self.unresolved.add("code")
            elif READ_RX.fullmatch(name) and name != "glob":
                self.unresolved.add("path")  # renamed or handed on
        if isinstance(
            node, (ast.Constant, ast.JoinedStr, ast.BinOp, ast.Call)
        ):
            self.strings.add(self.fold(node))

    def call(self, node: ast.Call, name: str) -> None:
        given = [*node.args, *(item.value for item in node.keywords)]
        last = name.rsplit(".", 1)[-1]
        if READ_RX.fullmatch(name):
            self.skipped.add(id(node.func))
        if len(given) > IMPORTERS.get(last, len(given)):
            code = self.fold(given[IMPORTERS[last]])
            if "*" not in code.rsplit("/", 1)[-1] and code[:1] != ".":
                self.imports.append((0, dotted(code), []))
                self.skipped.add(id(node.func))
        elif CODE_RX.fullmatch(name) and given:
            words = [self.fold(n) for n in getattr(given[0], "elts", given)]
            if programs := {*filter(PROGRAM_RX.fullmatch, words)}:
                self.imports += [(0, dotted(word), []) for word in programs]
                self.skipped.add(id(node.func))
        owner, targets = getattr(node.func, "value", None), given[:1]
        method = last in METHODS and owner is not None
        method = method and spoken(owner) not in self.modules
        if last in {"glob", "rglob"}:
            targets = [node]
        elif method:
            targets = [owner]
        elif last == "input" and owner is None:
            targets = []  # what it is given is a prompt
        paths = set().union(*map(self.each, targets)) or {UNKNOWN}
        modes = self.modes(node, method) if last == "open" else set()
        if WRITE_RX.fullmatch(last) or any(
            re.fullmatch(r"[wax][bt+]*", mode) for mode in modes
        ):
            self.writes |= paths
        only = modes and all(re.fullmatch(r"[wax][bt]*", m) for m in modes)
        if READ_RX.fullmatch(name) and not only:
            inside = "/*" * last.endswith(("dir", "walk"))
            self.reads |= {path + inside for path in paths}

    def each(self, node: ast.AST) -> set[str]:
        """What a node can stand for: each value its name is given."""
        values = self.bound.get(getattr(node, "id", "")) or [node]
        return {self.fold(value) for value in values}

    def modes(self, node: ast.Call, method: bool) -> set[str]:
        """Every mode that a call of ``open`` can have."""
        given = [item.value for item in node.keywords if item.arg == "mode"]
        given += node.args[0 if method else 1 :][:1]
        return self.each(given[0]) if given else {"r"}

    def fold(self, node: ast.AST) -> str:
        """The string or path a node spells, with ``UNKNOWN`` for the rest."""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return re.sub(r"%[\w.]*[a-z]|\{[^{}]*\}", UNKNOWN, node.value)
        if isinstance(node, ast.Name) and node.id != "__file__":
            if node.id not in self.folded:
                self.folded[node.id] = UNKNOWN  # while its value is read
                paths = [self.fold(value) for value in self.bound[node.id]]
                self.folded[node.id] = min(paths, key=legible, default=UNKNOWN)
            return self.folded[node.id]
        if isinstance(node, ast.arg) and node.arg.startswith("tmp_path"):
            return "tmp_path"
        if isinstance(node, ast.JoinedStr):
            return "".join(self.fold(part) for part in node.values)
        if isinstance(node, (ast.Subscript, ast.FormattedValue)):
            return self.fold(node.value)
        if isinstance(node, ast.BinOp):
            slash = "/" if isinstance(node.op, ast.Div) else ""
            right = (
                "" if isinstance(node.op, ast.Mod) else self.fold(node.right)
            )
            return self.fold(node.left) + slash + right
        name = spoken(getattr(node, "func", node)).rsplit(".", 1)[-1]
        if name in {"__file__", "parent", "parents"}:
            return "."
        if isinstance(node, ast.Call) and name in BUILDERS:
            owner = getattr(node.func, "value", None)
            parts = [owner, *node.args] if owner else node.args
            return "/".join(self.fold(part) for part in parts)
        return UNKNOWN


def full_name(module: str) -> str:
    """A module of the tables above, by its whole name."""
    return dotted(module if "." in module else DATA + module)


def module_index(paths: Iterable[str]) -> dict[str, set[str]]:
    """Python files by module name. A script or test answers to every
    suffix of its dotted path, since scripts extend ``sys.path``."""
    index: dict[str, set[str]] = defaultdict(set)
    for path in paths:
        parts = dotted(path).split(".")
        for start in range(1 if path.startswith("src/") else len(parts)):
            index[".".join(parts[start:])].add(path)
    return index


def leads_to(
    path: str, scans: Mapping[str, Scan], index: Mapping[str, set[str]]
) -> set[str]:
    """The committed files that run when a file does: those it imports,
    their packages, its pytest plugins and every ``conftest.py`` above it."""
    scan, names = scans[path], {dotted(path)}
    folder = path.split("/")[:-1]
    for level, module, items in scan.imports:
        if level:
            base = dotted("/".join(folder[: len(folder) - level + 1]))
            module = f"{base}.{module}".strip(".")
        names |= {module, *(f"{module}.{item}" for item in items)}
    if "pytest_plugins" in scan.bound:
        names |= scan.strings
    for name in list(names):
        parts = name.split(".")
        names |= {".".join(parts[:end]) for end in range(1, len(parts))}
    found = set().union(*(index.get(name, ()) for name in names))
    beside = {f"{up}/conftest.py" for up in Path(path).parents}
    return (found | beside & scans.keys()) - {path}


def matcher(committed: Iterable[str]) -> Callable[[str], set[str]]:
    """A function from a text to the committed files it names."""
    files: dict[str, set[str]] = defaultdict(set)
    stems: dict[str, set[str]] = defaultdict(set)
    for path in committed:
        name = path.rsplit("/", 1)[-1]
        files[name].add(path)
        whole = not path.startswith("runs/")  # its stem may be a plain word
        stems[name if whole else name.split(".")[0]].add(path)

    @cache
    def one(token: str) -> frozenset[str]:
        last = token.rsplit("/", 1)[-1]
        stem = last.split(".")[0]
        if "*" not in stem:
            return frozenset().union(*(stems.get(n, ()) for n in (stem, last)))
        if not legible(stem):
            whole = f"runs/{last}" if every_run(token) else ""
            return frozenset(fnmatch.filter(committed, whole))
        hits = {*fnmatch.filter(files, last)}
        hits |= {*fnmatch.filter(files, f"{last}.*")}
        return frozenset().union(*(files[hit] for hit in hits))

    return lambda text: set().union(*map(one, TOKEN_RX.findall(text)))


def trace(seeds: Iterable[str], users: Mapping[str, set[str]]) -> dict:
    """Everything that leads to a seed, each with its next step there."""
    steps: dict[str, str | None] = dict.fromkeys(sorted(seeds))
    queue = deque(steps)
    while queue:
        step = queue.popleft()
        for user in sorted(users.get(step, set()) - steps.keys()):
            steps[user] = step
            queue.append(user)
    return steps


def spelled_sources(strings: Iterable[str]) -> dict[str, str]:
    """The sources that strings name, each with a pattern that does. An
    unknown part is also read as a year, so ``f"fam{wave}er"`` counts."""
    gaps = [string for string in strings if "*" in string]
    years = [re.sub(r"\*+", y, gap) for gap in gaps for y in ("2010", "10")]
    text = "\0".join(sorted([*strings, *years]))  # no match across two
    return {
        source: pattern
        for source, (_, patterns) in SOURCE_TABLE.items()
        for pattern in patterns.split()
        if re.search(pattern, text, re.I)
    }


def settled(read: str, named: Callable[[str], set[str]]) -> bool:
    """Whether a path that a file opens says what is in it. Python source
    and a test's own folder hold no data."""
    last = read.rstrip("/").rsplit("/", 1)[-1]
    own = read.startswith("tmp_path") or last.endswith(".py")
    return bool(own or named(read) or spelled_sources([last]))


def is_record(path: str) -> bool:
    """Whether a file that isn't Python can hold data or a result of any
    source. A data file that is named for its source holds that source."""
    if "/data/" in f"/{path}" and not path.startswith("runs/"):
        return not spelled_sources([path.rsplit("/", 1)[-1]])
    return path.startswith("runs/") or path.endswith(RECORDS)


def readers(
    texts: Mapping[str, str],
    committed: Iterable[str],
    telling: Iterable[str] = (),
) -> tuple[dict[str, dict[str, dict[str, Any]]], dict[str, str]]:
    """The readers of each source and, under ``EVERY``, the files that
    count as readers of all of them, with one trigger for each reason. Then
    what put them there: the first files and artifacts, each with why.
    ``telling`` holds the documents that name a gate or an artifact, which
    can hold a result as an artifact can."""
    index, named = module_index(texts), matcher(committed)
    scans = {path: Scan(text) for path, text in texts.items()}
    loaders: dict[str, dict[str, str]] = {EVERY: {}}
    for source, (modules, _) in SOURCE_TABLE.items():
        full = map(full_name, modules.split())
        loaders[source] = {f: m for m in full for f in index.get(m, ())}
    reviews = {
        file: digest(texts[file].encode()) == sha
        for module, sha in REVIEWED.items()
        for file in index.get(full_name(module), ())
    }
    spells: dict[str, dict[str, str]] = {source: {} for source in loaders}
    names: dict[str, set[str]] = {}
    imports: dict[str, set[str]] = {}
    users: dict[str, set[str]] = defaultdict(set)
    made: set[str] = set()
    for path, scan in scans.items():
        names[path] = set().union(*map(named, scan.strings | scan.reads))
        if reviews.get(path):  # the review saw which other files it opens
            names[path] = {n for n in names[path] if n.startswith("runs/")}
        imports[path] = leads_to(path, scans, index)
        for used in imports[path] | names[path]:
            users[used].add(path)
        for source, hit in spelled_sources(scan.strings | scan.reads).items():
            spells[source][path] = hit
        if not all(settled(read, named) for read in scan.reads):
            scan.unresolved.add("path")
        if not reviews.get(path, True):
            spells[EVERY][path] = "changed"
        elif scan.unresolved and path not in reviews:
            spells[EVERY][path] = min(scan.unresolved)
        if path.startswith("tests/"):
            continue
        for written in scan.writes:
            file = "*" + written.removeprefix("./")
            if "*" not in written.rsplit("/", 1)[-1]:
                sure = {a for a in named(written) if fnmatch.fnmatch(a, file)}
                users[path] |= sure
                made |= sure
    telling = {*telling}
    for path in sorted({*committed} - made):
        if path in telling or is_record(path):
            spells[EVERY][path] = "no producer"
    listed: dict[str, dict[str, dict[str, Any]]] = {}
    for source, files in loaders.items():
        steps = trace({*files, *spells[source]}, users)
        listed[source] = {}
        for path in sorted(steps.keys() & scans.keys()):
            loaded = files.keys() & {path, *imports[path]}
            step = {steps[path]}
            read = names[path] & steps.keys()
            nexts = imports[path] & steps.keys()
            keys = filter(registry.parse_key, scans[path].strings)
            row = {
                "loads": files[min(loaded)] if loaded else None,
                "names_data": (
                    None if source == EVERY else spells[source].get(path)
                ),
                "names_artifact": min(step & read or read, default=None),
                "imports_reader": min(step & nexts or nexts, default=None),
                "unresolved": spells[EVERY].get(path),
                "unit_keys": sorted(
                    key for key in keys if key.split(":")[0] == source
                ),
            }
            listed[source][path] = {w: hit for w, hit in row.items() if hit}
    return listed, spells[EVERY]


def table_problems(paths: Iterable[str]) -> list[str]:
    """Loader modules that the table misses or lists on both sides."""
    folder = "src/" + DATA.replace(".", "/")
    present = {
        path.removeprefix(folder).removesuffix(".py").replace("/", ".")
        for path in paths
        if path.startswith(folder) and path.endswith(".py")
    }
    mapped = set(" ".join(names for names, _ in SOURCE_TABLE.values()).split())
    other = set(NOT_A_REGISTRY_SOURCE)
    problems = [f"no table lists {DATA}{n}" for n in present - mapped - other]
    problems += [f"two tables list {DATA}{name}" for name in mapped & other]
    problems += [f"no review of {DATA}{n}" for n in other - REVIEWED.keys()]
    if set(SOURCE_TABLE) != set(registry.SOURCES):
        problems.append("the table's sources aren't the registry's")
    return sorted(problems)


def gate_names(
    gates: Mapping[str, Any], entries: Iterable[Mapping[str, Any]] = ()
) -> dict[str, set[str]]:
    """Each gate's ids and declared name in ``gates.yaml`` and the registry,
    plus the short form that opens an id, such as ``2b`` or ``m4``."""
    blocks = dict(gates)
    for block in gates.values():
        for name, inner in block.items():
            if re.fullmatch(r"gate_\w+", name) and "id" in (inner or ()):
                blocks[name] = inner
    fields = ("id", "name", "registration_id")
    names = {
        gate: {gate, *(str(block[k]) for k in fields if k in block)}
        for gate, block in blocks.items()
    }
    for gate, ids in registry.REGISTRATIONS_OUTSIDE_GATES_YAML.items():
        names[gate] = {gate, *ids}
    for entry in entries:
        ids = map(str, entry.get("gate_identifiers", ()))
        names.setdefault(entry["gate"], {entry["gate"]}).update(ids)
    for ids in names.values():
        starts = {name.split("_")[0].lower() for name in ids}
        ids |= {start for start in starts if SHORT_RX.fullmatch(start)}
        whole = {name.removeprefix("gate_") for name in ids}
        ids |= {name for name in whole if re.match(r"[a-z]{3}", name)}
    return names


def with_aliases(
    names: Mapping[str, set[str]], aliases: Iterable[Mapping[str, Any]]
) -> dict[str, set[str]]:
    """The gates' names with the dispositions' aliases among them. An alias
    can only add a name: one that is a gate's already would move that gate's
    runs to another."""
    taken = {squeezed(name) for ids in names.values() for name in ids}
    merged = {gate: {*ids} for gate, ids in names.items()}
    given: set[str] = set()
    problems = []
    for alias in aliases:
        name, gate = str(alias["identifier"]), alias["gate"]
        if squeezed(name) in taken:
            problems.append(f"the alias {name} already names a gate")
        if squeezed(name) in given:
            problems.append(f"the alias {name} is given twice")
        if gate not in names:
            problems.append(f"the alias {name}: {gate} is no gate")
        if not are_lines(alias.get("cites")):
            problems.append(f"the alias {name} needs a line")
        given.add(squeezed(name))
        merged.setdefault(gate, set()).add(name)
    if problems:
        raise InventoryError("\n".join(problems))
    return merged


def plain(text: str) -> str:
    """A text's words in lower case, one space apart, whatever stood between
    them. ``\\0`` parts two passages, and stays a line break."""
    passages = text.lower().split("\0")
    return "\n".join(" ".join(WORD_RX.findall(p)) for p in passages)


def squeezed(name: str) -> str:
    """A name without anything that spellings of it may differ in."""
    return "".join(WORD_RX.findall(name.lower()))


def spelling(name: str) -> str:
    """A pattern for a gate's name in ``plain`` text: its letters and digits
    in order, together or apart."""
    if SHORT_RX.fullmatch(name.lower()):
        return name.lower()
    parts = re.findall(r"[^\W\d_]+|\d+", name.lower())
    words = [NUMERALS.get(part, part) for part in parts]
    if words[0] == "gate":
        words[0] = f"gates?{LISTED}"
    return " ?".join(words)


def documents(
    texts: Mapping[str, str],
    gates: Mapping[str, set[str]],
    artifacts: Iterable[str],
) -> dict[str, dict[str, list[str]]]:
    """Every committed text that names a gate or a run artifact, or whose
    path names a gate."""
    named = matcher(artifacts)
    patterns = {
        gate: re.compile(
            rf"(?<!\S)(?:{'|'.join(map(spelling, sorted(ids)))})(?!\S)"
        )
        for gate, ids in sorted(gates.items())
    }
    listed = {}
    for path, text in sorted(texts.items()):
        words = plain(f"{path}\0{text}")
        bare = re.sub(r"\*\*|(?<![\w/])\*(?=\w)", " ", text)  # emphasis
        found = {
            "gates": [g for g, rx in patterns.items() if rx.search(words)],
            "artifacts": sorted(named(bare)),
        }
        if any(found.values()):
            listed[path] = found
    return listed


def parsed(path: str, content: bytes) -> list[Any]:
    """A JSON file's document, or one for each line of a ``.jsonl``."""
    lines = content.splitlines() if path.endswith("l") else [content]
    try:
        return [json.loads(line) for line in lines if line.strip()]
    except ValueError as error:
        raise InventoryError(f"{path} isn't JSON") from error


def everything(document: Any) -> Iterator[Any]:
    """A parsed document, and every key and value in it at any depth."""
    waiting = [document]
    while waiting:
        item = waiting.pop()
        yield item
        if isinstance(item, dict):
            waiting += [*item.keys(), *item.values()]
        elif isinstance(item, list):
            waiting += item


def wording(path: str, content: bytes) -> str:
    """What a file that isn't Python says: a JSON file's strings and whole
    numbers, each once, or any other text with and without its markup.
    Bytes that are no text say nothing."""
    if b"\0" in content[:8192]:
        return ""
    if path.endswith((".json", ".jsonl")):
        try:
            items = everything(parsed(path, content))
            return "\0".join({str(i) for i in items if type(i) in (str, int)})
        except InventoryError:
            pass
    text = html.unescape(content.decode("utf-8", "replace"))
    text = text.replace("\0", " ")
    return f"{text}\0{re.sub('<[^<>]*>', ' ', text)}" if "<" in text else text


def identities(document: Any, gates: Iterable[str]) -> Iterator[str]:
    """Every gate a parsed document names as such, at any depth: what an
    identity field holds, and a key or value that is one of ``gates``."""
    for item in everything(document):
        if isinstance(item, dict):
            for field in registry.IDENTITY_FIELDS:
                ids = registry.lookup(item, field)
                for name in ids if isinstance(ids, list) else [ids]:
                    if type(name) in (str, int):
                        yield str(name)
        elif type(item) in (str, int) and str(item) in gates:
            yield str(item)


def scored_runs(
    contents: Mapping[str, bytes], gates: Mapping[str, str]
) -> dict[str, dict[str, str]]:
    """Each gate's JSON artifacts and their hashes, found by the gate each
    names. ``gates`` maps every known identifier to its gate."""
    found: dict[str, dict[str, str]] = defaultdict(dict)
    whole = {name for name in gates if not SHORT_RX.fullmatch(name)}
    for path, content in sorted(contents.items()):
        if not path.endswith((".json", ".jsonl")):
            continue
        for name in sorted({*identities(parsed(path, content), whole)}):
            if name not in gates:
                raise InventoryError(f"{path}: no known gate {name}")
            found[gates[name]][path] = digest(content)
    return dict(found)


def are_lines(cites: Any) -> bool:
    """Whether citations are a list that names a file and line each."""
    return (
        isinstance(cites, list)
        and bool(cites)
        and all(CITED_RX.fullmatch(str(cite)) for cite in cites)
    )


def check_text(value: Any, known: set[str], lines: Mapping[str, int]) -> None:
    """Refuse a number, or a word such as "passed", anywhere in the
    dispositions file. A digit may stand only in a known id, a unit key, a
    hash, a year, or a file and line that exist. A person must still read
    the sentences, because other words can state a result too."""
    if isinstance(value, (Mapping, list)):
        items = value.values() if isinstance(value, Mapping) else value
        for item in items:
            check_text(item, known, lines)
        return
    if not isinstance(value, str) or RESULT_RX.search(value):
        raise InventoryError(f"a result, or no text: {value!r}")
    for word in re.findall(r"[^\s(),;]+", value):
        word = word.strip(".:?!'\"")
        if cited := CITED_RX.fullmatch(word):
            start, end = int(cited[2]), int(cited[3] or cited[2])
            if not 1 <= start <= end <= lines.get(cited[1], 0):
                raise InventoryError(f"nothing to cite at {word}")
        elif not (
            word in known
            or YEARS_RX.fullmatch(word)
            or re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", word)
            or (registry.parse_key(word) or ("",))[0] in registry.SOURCES
        ) and any(char.isnumeric() or char in "%$£€" for char in word):
            raise InventoryError(f"a number, {word!r}, in: {value!r}")


def holder_problems(holder: Mapping[str, Any]) -> Iterator[str]:
    """What is wrong with the partition and citations of a held-out unit, or
    of a disposition that rests on a registry entry."""
    if not str(holder.get("partition") or "").strip():
        yield "it needs a partition"
    cites = holder.get("cites") or {}
    if set(cites) != {"source", "years", "partition"} or not all(
        map(are_lines, cites.values())
    ):
        yield "it needs a line for its source, years and partition"


def unit_problems(unit: Mapping[str, Any]) -> Iterator[str]:
    """What is wrong with one unit of a proposed import."""
    name = unit.get("unit_key")
    source, years = registry.parse_key(name) or (None, None)
    if source is None:
        yield f"no valid unit_key, but {name}"
    elif source not in registry.SOURCES:
        yield f"{name} names no registered source"
    elif years is None and registry.SOURCES[source]["key_year"] != "undated":
        yield f"{name} gives no years"
    yield from (f"{name}: {p}" for p in holder_problems(unit))


def table_role_problems(
    entry: Mapping[str, Any], item: Mapping[str, Any], revisions: list[str]
) -> Iterator[str]:
    """What is wrong with the published tables of a gate whose registry
    entry names some. Each has a role at every revision of the contract."""
    promised = {
        key
        for key in item["unit_keys"]
        if "tables_named" in item["units"]
        and key.split(":")[0] in TABLE_SOURCES
    }
    tables = entry.get("tables", [])
    keys = [table.get("unit_key") for table in tables]
    for key in sorted(promised.symmetric_difference(keys), key=str):
        yield f"{key} is missing from its tables or from the registry entry"
    if len(keys) > len(set(keys)):
        yield "one of its tables is given twice"
    for key, table in zip(keys, tables, strict=True):
        named = [row.get("revisions") for row in table.get("roles", [])]
        if not all(named):
            yield f"{key} has a role that names no revision"
        if {r for names in named for r in names or ()} != {*revisions}:
            yield f"{key} needs a role at every revision"
        for row in table.get("roles", []):
            if row.get("role") not in ROLES:
                yield f"{key} has no such role as {row.get('role')}"
            if not str(row.get("cells") or "").strip():
                yield f"{key} has a role that doesn't say its cells"
            if not are_lines(row.get("cites")):
                yield f"{key} has a role without a line"


def disposition_problems(
    entry: Mapping[str, Any],
    runs: Mapping[str, str],
    entries: list[Any],
    revisions: list[str],
) -> Iterator[str]:
    """What is wrong with one gate's disposition."""
    kind, units = entry["disposition"], entry.get("units", [])
    given = entry["artifacts"] | entry.get("unscored", {})
    for path in sorted({p for p, _ in given.items() ^ runs.items()}):
        yield f"{path} is missing, left out or changed"
    if entry["artifacts"].keys() & entry.get("unscored", {}).keys():
        yield "one file is on both of its lists"
    if kind not in KINDS or not runs:
        yield "it has no known disposition or no committed scored run"
    needed = {"import_proposed": "units", "holds_nothing_out": "reason"}
    needed |= {"unsettled": "question"}
    if kind in needed and not entry.get(needed[kind]):
        yield f"it needs {needed[kind]}"
    for unit in units:
        yield from unit_problems(unit)
    if kind == "registered":
        item = {(item["id"], item["gate"]): item for item in entries}.get(
            (entry.get("registry_entry"), entry["gate"])
        )
        if item is None:
            yield "the registry has no such entry for it"
        else:
            yield from table_role_problems(entry, item, revisions)
        yield from holder_problems(entry)


def dispositions(
    given: Mapping[str, Any],
    scored: Mapping[str, Any],
    entries: list[Any],
    history: Mapping[str, list[str]] | None = None,
) -> dict[str, dict[str, Any]]:
    """Each scored gate's disposition, checked against its artifacts and
    the revisions in its contract's ``history``."""
    gates = [entry["gate"] for entry in given["gates"]]
    problems = [f"{gate} has no disposition" for gate in scored.keys() - gates]
    if len(gates) > len(set(gates)):
        problems.append("a gate has two dispositions")
    for entry in given["gates"]:
        runs = scored.get(entry["gate"], {})
        revisions = (history or {}).get(entry["gate"], [])
        problems += [
            f"{entry['gate']}: {problem}"
            for problem in disposition_problems(
                entry, runs, entries, revisions
            )
        ]
    if problems:
        raise InventoryError("\n".join(sorted(problems)))
    return {entry["gate"]: entry for entry in given["gates"]}


def check_pinned(placed: Mapping[str, Mapping[str, Any]]) -> None:
    """Refuse dispositions that leave out a scored run that the registry
    pins, whatever the run file itself says."""
    problems = [
        f"{path} is a scored run in the registry, not in {gate}'s artifacts"
        for path, (gate, sha) in sorted(registry.SCORED_RUNS.items())
        if placed.get(gate, {"artifacts": {}})["artifacts"].get(path) != sha
    ]
    if problems:
        raise InventoryError("\n".join(problems))


def source_rows(questions: Mapping[str, list[Any]]) -> dict[str, Any]:
    """Each source's default, table row and owner questions. A question
    under an unknown source stops here, and a source left out isn't
    complete."""
    return {
        source: {
            "default": "exposed",
            "loaders": SOURCE_TABLE[source][0].split(),
            "patterns": SOURCE_TABLE[source][1].split(),
            "owner_questions": asked,
        }
        for source, asked in questions.items()
    }


def is_complete(document: Mapping[str, Any], scored: Iterable[str]) -> bool:
    """Whether every registry source has its default and its readers, and
    every gate with a committed scored run has a disposition."""
    sources = document["sources"]
    return (
        set(sources) == set(registry.SOURCES)
        and all(
            entry["default"] == "exposed" and source in document["readers"]
            for source, entry in sources.items()
        )
        and set(scored) <= set(document["dispositions"])
    )


def tracked(root: Path) -> list[str]:
    """The committed files and ``OWN``, without the inventory. Every one
    must be in the checkout: a reader that isn't there can't be found."""
    listing = subprocess.run(
        ["git", "ls-files", "-z"], cwd=root, capture_output=True, check=True
    ).stdout.decode()
    paths = sorted({*listing.split("\0"), *OWN} - {"", INVENTORY})
    if gone := [path for path in paths if not (root / path).is_file()]:
        raise InventoryError(
            "\n".join(f"missing from this checkout: {path}" for path in gone)
        )
    return paths


def build(root: Path, paths: list[str]) -> dict[str, Any]:
    """The inventory of one tree."""
    if problems := table_problems(paths):
        raise InventoryError("\n".join(problems))
    code: dict[str, str] = {}
    texts: dict[str, str] = {}
    runs: dict[str, bytes] = {}
    lines: dict[str, int] = {}
    for path in paths:
        content = (root / path).read_bytes()
        lines[path] = content.count(b"\n") + 1
        if path.endswith(".py"):
            code[path] = content.decode("utf-8", "replace")
            continue
        texts[path] = wording(path, content)
        if path.startswith("runs/"):
            runs[path] = content
    given = json.loads((root / DISPOSITIONS).read_bytes())
    entries = json.loads((root / registry.REGISTRY).read_bytes())["entries"]
    gates = yaml.safe_load((root / registry.GATES).read_bytes())["gates"]
    history = {
        gate: [
            row["id"]
            for field in ("history", "amendment_history")
            for row in block.get(field) or ()
        ]
        for gate, block in gates.items()
    }
    aliases = given["identity_aliases"]
    names = with_aliases(gate_names(gates, entries), aliases)
    known = {name: gate for gate, ids in names.items() for name in ids}
    ids = {*known, *map(str.upper, known), *(e["id"] for e in entries), *paths}
    ids |= {revision for past in history.values() for revision in past}
    check_text(given, ids, lines)
    scored = scored_runs(runs, known)
    placed = dispositions(given, scored, entries, history)
    check_pinned(placed)
    told = documents(texts, names, runs)
    listed, causes = readers(code, texts, told)
    module = (root / REGISTRY_MODULE).read_bytes()
    document = {
        "generator": "track_b_exposure_inventory.v2",
        "registry_module": {"path": REGISTRY_MODULE, "sha256": digest(module)},
        "complete": False,
        "commit_rule": COMMIT_RULE,
        "default": DEFAULT,
        "nomination_rule": NOMINATION_RULE,
        "reader_rule": READER_RULE,
        "limits": LIMITS,
        "sources": source_rows(given["owner_questions"]),
        f"{EVERY}_causes": causes,
        "readers": listed,
        "not_a_registry_source": NOT_A_REGISTRY_SOURCE,
        "reviewed_modules": REVIEWED,
        "identity_aliases": aliases,
        "artifact_rule": ARTIFACT_RULE,
        "dispositions": placed,
        "documents": told,
    }
    document["complete"] = is_complete(document, scored)
    return document


def render(document: Mapping[str, Any]) -> str:
    """The document's text, with one line for each reader and document."""
    text = json.dumps(document, indent=1, ensure_ascii=False) + "\n"
    return re.sub(r"\n {4,}|\n {3}(?=[]}])", " ", text)


def differences(old: Any, new: Any, where: str = "") -> Iterator[str]:
    """Where two documents differ, one line each."""
    if isinstance(old, Mapping) and isinstance(new, Mapping):
        for key in sorted(old.keys() | new.keys()):
            yield from differences(
                old.get(key), new.get(key), f"{where}/{key}"
            )
    elif old != new:
        gone = (
            "added" if old is None else "removed" if new is None else "changed"
        )
        yield f"{where}: {gone}"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--check", action="store_true", help="write nothing")
    check, output = parser.parse_args(argv).check, ROOT / INVENTORY
    try:
        document = build(ROOT, tracked(ROOT))
    except InventoryError as error:
        print(error, file=sys.stderr)
        return 1
    if not check:
        output.write_text(render(document), encoding="utf-8")
        return 0
    old = output.read_text(encoding="utf-8") if output.is_file() else "{}"
    if old == render(document):
        return 0
    found = [*differences(json.loads(old), document)]
    print("\n".join(found or ["the layout differs"]), file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
