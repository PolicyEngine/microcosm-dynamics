#!/usr/bin/env python3
"""Track B B0.2: every unit counts as seen, and who could have read it.

Reads the committed tree and ``docs/design/track_b_b0_2_dispositions.json``
and writes ``docs/design/track_b_b0_2_exposure_inventory.json``, which holds
no result. For each source in the held-out data registry it lists every
Python file that could read the source or a result computed from it, and
errs toward listing. A file is a reader for any of these reasons:

- ``loads``: it is, or imports, one of the source's loader modules;
- ``names_data``: it spells one of the source's patterns in a string;
- ``names_artifact``: it names, or could mean, a committed file that holds
  the source or a result computed from it;
- ``imports_reader``: it imports a reader, or runs one by name;
- ``unresolved``: nothing proves what it opens and runs, or it was changed
  after its review, so it counts for every source, whatever else it spells.

``unsettled`` says what proof is, ``READER_RULE`` why a module that only
receives data isn't listed, and ``LIMITS`` what the search can miss.
``--check`` writes nothing and names what differs from the committed file.
Run it before you use a list: ``COMMIT_RULE`` says why.

Declaring a gate alone requires no disposition. A gate needs one when
``scored_runs`` matches a committed file to it, even if the file only names
the gate, or when the registry pins a run for it.
"""

from __future__ import annotations

import argparse
import ast
import fnmatch
import hashlib
import html
import json
import math
import re
import subprocess
import sys
from collections import Counter, defaultdict, deque
from collections.abc import Callable, Iterable, Iterator, Mapping
from functools import cache
from itertools import product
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
    "every module it hands data to. It doesn't rest on this program alone: "
    "someone also opens each committed Python file that is on neither list, "
    "at the commit that the nomination names, and says whether it could have "
    "read the unit. A file read in an earlier check, at the same bytes, needs "
    "no second look. If one file or document can't be cleared, or one "
    "question has no answer, the unit stays exposed. The registry entry cites "
    "the check, and the check cites the commit it used."
)
READER_RULE = (
    "A reader is a Python file that could itself open a source or a result "
    "computed from it, that spells one of the source's patterns in those "
    "words of a string that count, that names a committed non-Python file "
    "holding either, or that imports or runs a reader. The class Scan and "
    "GAP_RX decide which words count. They skip bytes and any string constant "
    "that stands alone, such as a docstring, but an f-string that stands "
    "alone can count even when it has no fields. Words between braces, as in "
    "{name} or JSON, or in a percent format, as in %(name)s, can be skipped "
    "or counted, so a file that spells a source only there may be missing "
    "from its list. "
    "Within what limits says, a pattern names each file it could match, a "
    "folder that is opened names each file in it, and a file holds what the "
    "script that writes it reads, and what whoever imports or runs that "
    "script reads. A module that only receives data from its caller isn't on "
    "a list, because a unit can reach it only through a file that reads the "
    "unit. So clearing every reader of a unit clears every module they hand "
    "it to. A Python file counts for every source until settled: a module "
    "under reviewed_modules only by a review of its very bytes, any other "
    "file by a proof. A reviewed module still passes on what it names, but "
    "for the files that a text under names_not_opened could mean and no path "
    "it opens could. The proof is that all code it runs is committed Python "
    "or imported by name, and that every path it opens to read, list or add "
    "to is Python source, in a test's own temporary folder, a committed file "
    "spelled out in full, which passes on what it holds, or named for a "
    "source, which lists the reader there. A text that can't be parsed or a "
    "name hard to follow, as after a star import, leaves no proof."
)
COMMIT_RULE = (
    "No file can hold the hash of the commit that contains it, and the "
    "readers, every_source_causes and documents in this copy may be older "
    "than that commit: the test suite refuses a copy only when another part "
    "of it is stale. In a clean checkout of a commit, where nothing is "
    "changed or staged, --check says whether that commit's copy is current. A "
    "list may be used only from a commit whose copy passes, and a nomination "
    "check cites such a commit. A committed file that is missing from the "
    "checkout stops the generator. The one exception is this inventory "
    "itself: the generator makes it anew, and --check fails without it."
)
LIMITS = (
    "The search for readers is a list: the ways of opening, listing, writing "
    "and running files that the generator knows. A way that isn't on it is "
    "the pull request reviewer's to notice, such as a function reached "
    "through its name in a string or through a module that another file "
    "renamed, a value that one file sets in another, sys.path changed without "
    "a call, a path's own copy method, configparser, text typed after a "
    "command and used as data, or tmp_path replaced by a test's own value. A "
    "name of letters, digits and the marks . * _ and - is looked up as it "
    "stands, whole and up to its first dot. A file answers to its whole name, "
    "or under runs to what stands before its first dot, so a.* names "
    "runs/a.json. Beyond that, a pattern with a gap in the file's own name, "
    "such as a star, is matched with committed files only if it spells one of "
    "four things: three letters, digits or underscores in a row in that name, "
    "before its first dot and apart from a version such as _v1 at the end; a "
    "source in that name; the folder right before it, by a letter, digit or "
    "underscore at the end of its name or by three in a row before a gap; or "
    "an ending of such characters that starts with a small letter, such as "
    ".json, with at most one star after it. Question marks and character "
    "classes in patterns stored without a recognized opening or listing call "
    "may be missed. A file's name is believed when it gives a source, but a "
    "committed file's only as the next sentence says. A committed file that "
    "isn't Python counts for every source unless a Python file outside the "
    "tests folder writes it by its full path, from nothing, and never reads "
    "it, itself or through another file, or it is outside runs, names no gate "
    "and no other file's run artifact, and either lies in a data folder under "
    "a file name that gives its source or is prose (.md, .qmd or .rst) "
    "elsewhere. A writer in the tests folder passes on what it reads only to "
    "committed files whose paths it spells in full. A caller that reads a "
    "file and hands its old contents to a separate writer can hide its "
    "earlier exposure. A review settles a module only while its bytes are the "
    "ones reviewed. A document that gives a result and names no gate and no "
    "artifact is the reviewer's to notice."
)
ARTIFACT_RULE = (
    "A JSON file under runs is on a gate's disposition when a name that "
    "belongs to that gate alone stands by itself in it, in that exact "
    "spelling, at any depth, as a key, a value or an identity field. A short "
    "form that nobody declared, such as 2b, counts only in an identity field. "
    "The identity fields are gate, registration_id and the name in a mapping "
    "under gate. One counts where it holds a text, a whole number or a list, "
    "and each text or whole number in the list is a name. A name there that "
    "is no gate's own stops the generator, and so, in such a file, does a "
    "JSON object that gives the same key twice. An empty list, true, null or "
    "a number with a decimal point is no name there and stops nothing. A "
    "person lists the file under artifacts if it holds a scored run, a floor "
    "or a test of the gate, and under unscored if it only names the gate. The "
    "generator checks this only for runs that the registry pins. Any other "
    "file under runs that mentions a gate and isn't Python is only on the "
    "document list, some floors files among them. None of this frees a unit: "
    "every unit stays exposed unless a nomination check frees it."
)

#: Each source's loader modules, then the patterns its data go by, searched
#: without regard to case. A bare name is a module of ``DATA``.
SOURCE_TABLE: dict[str, tuple[str, str]] = {
    "psid": (
        "births couple_earnings deaths disability employer_dc family "
        "family_accuracy family_income group_attributes_psid "
        "household_composition marriage "
        "panels prior_year_labor_income psid psid_codebook_extraction "
        "psid_completed_schooling "
        "psid_covered_earnings_registry psid_income_items "
        "psid_income_items_registry psid_income_wealth "
        "psid_income_wealth_registry psid_job_context "
        "psid_job_context_registry psid_job_crosswalk "
        "psid_job_crosswalk_evidence psid_job_crosswalk_registry "
        "psid_missing_reason_authority "
        "psid_questionnaire_inventory psid_setup_verifier "
        "psid_unit_authority psid_unit_predicate_authority "
        "psid_unit_title_authority psid_work_hours psid_work_hours_registry "
        "psid_worker_status psid_worker_status_registry "
        "psid_yearly_labor_income psid_yearly_labor_income_registry relmap "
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
#: The SHA-256 of each module that a review settles, as it was when a reviewer
#: read every call in it that opens, lists or runs something, and found only
#: its own source's files, committed copies of them, and ``pdftotext``. What it
#: names still counts, but for the texts in ``NOT_OPENED``. To review a changed
#: module, do the same, replace its hash and check its texts there.
REVIEWS = """\
0e8998bc22416fe40779c3a001ff9f01bb12e02310b718750ff3c607ef11dc8d __init__
9b69b59630063baf2f20463e4b6876746025d30cb576e0cf8af97651506bca97 asec_firm_size
f251c349596d02b6350761c023a4d5f3504b22c69ecd2cb8197c1e0202d4b014 cbo2026
a53518bcf0f0c6df5d4f7945917b5ba88016cb896b670a4985a271afb12a56e2 couple_earnings
512b6d25db75042c2877d870c7b5169e2b745967cb0fa8a7a075c3485bcee994 cps_tenure
c2c442d329204a52dbb9b19f8dbbcf1222d83637f4113fda4bed4289bd1ab4a3 deployment_frame
06e71bd4411dd6856f9a9406ebdaa83385a085c65fac67000f94a4e2815dc093 disability
b101210f7aec5e52fe21d83cd8037af2abc591ec4649c4320fac4367c1b2fd4d epuf
6908023ed654f73ffcaa7892b7be81ad9a714b678f341305478dc430d09491a2 family
394d0ac7eb52eb1c6cfbcd66a6f46f38826e83b2192fee213bbc4106d91dd51f family_income
d51339c481640913590681ee8d59dd41efcdddad20a3193d609190d9dcb8b30f group_attributes_psid
d54907b0e56014a711309ec848b8f07a061229c4313db193e71f4051e31de0cb historical_coverage_rule_validation
9aa34c9999335d05a0dfb3cb4901cbd478d3c09b4975c4ed3d1a4a5774823c47 household_composition
ab9f23bd155734b219c36f2cade0d1eb926e364ef39b0b91179b9e5ccd5dff92 life_table
17498382f19ba2b2452b4647c8aeaac13c2502d07efb04fef32dcd1275ade09e prior_year_labor_income
b0983390f84833f1b1436f60a066a829700f6149193aa712808b87d53867e29f psid
f096db6ad4185eb57782595411196a00dd000bbea9a7d24daac252781c018181 psid_codebook_extraction
6a5dc93a86e0f0047b5e5384ad25d8a079edd4a41f0ec69964dbcb74e1911789 psid_income_items_registry
c63d56ea18201eeb11d6d1c2bdc9c3be304ef76f88e6d14690b2791b70a9548b psid_income_wealth
a47d13c8f2b6441c8f0fbe5f8c81c4838f7c8aa5ba8fdcef830e61ba74d75b43 psid_job_context
766d52468996e3bf3dd7d733507afa982a8126d8ac975cd41fe69aa85c26d647 psid_job_context_registry
9fa3c297b7f2e5cd61483b683799727b556488699f194ef0614b9bec7854ce7c psid_missing_reason_authority
b742fb14d62411ed1072cf320ad7cff0b3397a5a7255584964bac4995b6acbee psid_questionnaire_inventory
525b2cb41e507bd3922ae6a601c0fb295908450810ef0516667b90f506bab19d psid_setup_verifier
f3f540d36193ff8417744dc775efaec1c38cfd509c7cf8322981dfcb42868e4e psid_work_hours
f5a94af0612d01ce3ac454aee20c729f62ad9c5dfd07552de1208e58173fb98f psid_worker_status
d6ea2c5785cdb0f770c7f571cc5054ea1aaac81836042068b8398e81c906ccf7 relmap
cb1fe997785c9b4e0f9ac28825f611729e3e7898fe31dc00d333936a2b4ad4ff sipp_income
da2d8b70b7302255776752b6ce9ae91f2514f9d3bb2a83722bdc2361ecdf62bc sipp_income_registry
5973fca466cabec751d1099b870b261b4fe760059181315b96928d02c9356f21 sipp_jobs
c156b73396756aae1c79305f9459896f8b7ac37f4f48d017e68e386aedfbde8f social_security_income
8a6936cdbbb8c8d49162378325105ae70ed6b440df08ae0e05b7aa038efb6350 social_security_receipt
c793f1d4840f3e61403b169b52d477810f35f81b033d53a13e90e1305f25bc64 tr2008
e55558964e4748212ad4ed9a4660ee36dd87b554ed5c6ac207f8d270e793af09 tr2026
43dbd3c9e94462e8026444fa6dd2605bf3c4a79c8b2c621801a045ad262b962f u2_source_registry
9e2b0d9937a3f350fc1f31682566f1721270fbb8f3892bf3b4c67114b3a6575e ukhls
9b48b7f63ebc6b74d1fba5df345091bf68138b668deced3147a1ef84fa24aae0 populace_dynamics.frame_start.reader
23bd0f927db3fe5cb72aa8fd4b2326941d1b4e82435ff090195ae6b99793a01e populace_dynamics.open_population.acs_bridge
dac128d66b7430005ee00812696d9299755fbf9572b49cbc23cd834535e7d6a8 populace_dynamics.open_population.acs_reader
"""
REVIEWED = {n: sha for sha, n in map(str.split, REVIEWS.splitlines())}
#: Texts in a reviewed module that stand for no file it opens: a pointer in an
#: error message, a list of hashes, or words with a gap that read like a path.
#: The committed files they could mean aren't passed on, unless a path that
#: the module opens could mean them too. "5/*" is from "({}=5/{}=00)" in an
#: answer, and "pensions*" from "pension" with an "s" for more than one.
NOT_OPENED: dict[str, list[str]] = {
    "disability": ["psid-data/README.md"],
    "epuf": ["data/external/epuf_2006/provenance.md"],
    "family_income": ["psid-data/README.md"],
    "psid": ["psid-data/README.md"],
    "psid_income_items_registry": ["5/*", "pensions*"],
    "sipp_income_registry": ["data/external/sipp_income/*"],
}
#: Prose. Any other committed file can hold data or a result.
PROSE = (".md", ".qmd", ".rst")
#: The list of files that count as readers of every source.
EVERY = "every_source"
#: The parts of the inventory that can move when any file of the tree does.
LISTS = "readers", f"{EVERY}_causes", "documents"
KINDS = ("registered", "import_proposed", "holds_nothing_out", "unsettled")
#: What a published table can be to a gate, and the sources of such tables.
ROLES = ("gated", "report_only")
TABLE_SOURCES = {"ssa_supplement", "ssa_di_asr", "census_cps_tables"}
#: Each group of cells that a gate uses in a published table.
TABLE_CELLS = """\
ssa_supplement:2023:6.b5.1 The share of awards that are conversions from disability benefits.
ssa_supplement:2023:6.b5.1 The claim ages, which the claiming module samples from this table.
ssa_supplement:2023:6.b4 The benefit level.
ssa_supplement:2023:6.b3 The benefit level.
ssa_di_asr:2023:table_19 The age bands of disabled workers in payment.
census_cps_tables:2023:hh-4 The published shares of household sizes.
census_cps_tables:2023:ad-3 The published share living with a spouse.
"""
#: The fields of the dispositions file that hold more than a text.
MAPPINGS = {"dispositions", "artifacts", "unscored", "owner_questions"}
ROW_LISTS = {"identity_aliases", "gates", "units", "tables", "roles", "notes"}
TEXT_LISTS = {"cites", "revisions", "selectors", "records"}
#: Names that load a module by its name, then all that load code, each with
#: the argument that says which.
BY_NAME = ("import_module", "__import__", "importorskip", "run_module")
IMPORTERS = dict.fromkeys((*BY_NAME, "run_path"), 0)
IMPORTERS |= {"spec_from_file_location": 1, "SourceFileLoader": 1}
CODE_RX = re.compile(
    rf"(.*\.)?({'|'.join(IMPORTERS)}|create_subprocess_\w+|pytest\.main"
    r"|sql|execute(many|script)?|(duckdb|sqlite3)\.\w+"  # SQL can name a file
    r"|subprocess\.(run|call|check_\w+|Popen|get\w+)"
    r"|os\.(system|popen|exec\w+|spawn\w+|posix_spawn\w*))"
    r"|(builtins\.)?(exec|eval)"
)
METHODS = {"open", "read_text", "read_bytes", "write_text", "write_bytes"}
METHODS |= {"iterdir"}
READ_RX = re.compile(
    r"(.*\.)?(open|fdopen|(read|scan|open)_\w+|[ir]?glob|iterdir|listdir"
    r"|scandir|f?chdir|(Excel|Parquet|Tar|Zip)?File|FileIO|HDFStore|loadtxt"
    r"|genfromtxt|fromfile|memmap|load_workbook|urlopen|urlretrieve"
    r"|hf_hub_download|input|stdin|symlink(_to)?|hardlink_to"
    r"|os\.(f?walk|link|rename|replace)|shutil\.(copy\w*|move)"
    r"|(np|numpy|joblib|torch)\.load|(ET|\w*[Tt]ree)\.parse"
    r"|(requests|httpx|fileinput|linecache|pkgutil)\.\w+)"
)
#: Calls that write the path they are called on, or given first.
WRITE_RX = re.compile(
    r"write_(text|bytes|new|exclusive)|save(z\w*|txt)?|to_(csv|json|parquet)"
)
#: Functions, then methods, that build a path from what they are given.
BUILD_RX = re.compile(
    r"pathlib\.(Pure)?(Posix)?Path|str|os\.fspath|glob\.i?glob"
    r"|os\.path\.(join|abspath|realpath)"
)
PATH_METHODS = {"joinpath", "resolve", "absolute", "glob", "rglob"}
#: What stands for a part of a path that the file doesn't spell, and for a
#: test's own temporary folder.
UNKNOWN = "**"
TEMPORARY = "\x1a"
#: A part of a text that ``%`` or ``format`` fills in: ``%(key)-5s``, ``{}``.
GAP_RX = re.compile(r"%(\(\w+\))?[-+#\d.*]*[hlL]?[a-zA-Z]|\{[^{}]*\}")
#: The nodes that spell a string or a part of one.
SPELLS = (ast.Constant, ast.JoinedStr, ast.BinOp)
TOKEN_RX = re.compile(r"[\w.*/\x1a-]+")
WORD_RX = re.compile(r"[^\W_]+")
#: Rows of a gate's name, the gate, and whether the name is an ``id`` or
#: plain ``words`` that somebody declared, or a ``guess``.
Names = set[tuple[str, str, str]]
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


def refuse(problems: Iterable[str]) -> None:
    """Stop with every problem there is, or go on if there's none."""
    if found := sorted(problems):
        raise InventoryError("\n".join(found))


def digest(content: bytes) -> str:
    """The SHA-256 of a file's bytes."""
    return hashlib.sha256(content).hexdigest()


def above(path: str, levels: int) -> str:
    """The folder that many levels above a path, if the path spells it."""
    parts = path.split("/")
    known = 0 < levels < len(parts) and "" not in parts and "*" not in path
    return "/".join(parts[:-levels]) if known else UNKNOWN


def dotted(path: str) -> str:
    """A Python file's path, or a module's name, as a dotted name."""
    name = path.removesuffix(".py").replace("/", ".").strip(".")
    return name.removeprefix("src.").removesuffix(".__init__")


class Scan:
    """What one Python file spells, imports, runs, opens and writes. A path
    stands here once for each value that the file can give it."""

    def __init__(self, path: str, text: str) -> None:
        self.strings, self.runs, self.unresolved = set(), set(), set()
        self.reads, self.writes, self.makes = set(), set(), set()
        self.imports: list[tuple[int, str, list[str]]] = []
        self.modules, self.is_test = {"os.path"}, path.startswith("tests/")
        self.real: dict[str, str] = {}
        self.bound: dict[str, list[ast.AST]] = defaultdict(list)
        self.bound["__file__"].append(ast.Constant(f"./{path}"))
        self.folded: dict[str, set[str]] = {}
        self.skipped, self.temporary = set(), set()
        try:
            nodes = [*ast.walk(ast.parse(text))]
            for visit in (self.bind, self.read):
                for node in nodes:
                    visit(node)
        except (SyntaxError, ValueError, RecursionError):
            self.unresolved.add("syntax")

    def bind(self, node: ast.AST) -> None:
        """Note an import, or what a name stands for."""
        name = getattr(node, "asname", None) or getattr(node, "name", None)
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            names, module = [item.name for item in node.names], ""
            if isinstance(node, ast.Import):
                self.imports += [(0, name, []) for name in names]
                self.modules |= {*names}
            else:
                self.imports.append((node.level, node.module or "", names))
                module = f"{node.module or ''}."
            for item in node.names:
                full, name = module + item.name, item.asname or item.name
                vague = self.real.setdefault(name, full) != full or name == "*"
                if vague or (module and CODE_RX.fullmatch(full)):
                    self.unresolved.add("code")
                if READ_RX.fullmatch(full) and not READ_RX.fullmatch(name):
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
        elif isinstance(name, str):  # an import, a function or a class
            self.bound[name].append(node)
            marks = getattr(node, "decorator_list", ())
            marks = [self.spoken(getattr(m, "func", m)) for m in marks]
            own = name.startswith("test_") or "pytest.fixture" in marks
            if self.is_test and own and hasattr(node, "args"):
                args = [arg for arg in node.args.args if arg.arg == "tmp_path"]
                self.temporary |= {id(arg) for arg in args}

    def spoken(self, node: ast.AST) -> str:
        """The dotted name a node spells, whatever the file calls it."""
        if isinstance(node, ast.Attribute):
            return f"{self.spoken(node.value)}.{node.attr}"
        name = getattr(node, "id", "?")
        return self.real.get(name, name)

    def read(self, node: ast.AST) -> None:
        """Note what a node spells, runs, opens or writes. A call comes
        before the name it calls, so it can mark that name as settled."""
        parts, _ = self.parts(node)
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            parts = [node.value]  # a docstring is a comment
        self.skipped |= {id(p) for p in parts if isinstance(p, SPELLS)}
        if id(node) in self.skipped:
            return
        if isinstance(node, ast.Call):
            self.call(node, self.spoken(node.func))
        elif isinstance(node, (ast.Name, ast.Attribute)):
            name = self.spoken(node)
            if CODE_RX.fullmatch(name):
                self.unresolved.add("code")
            elif READ_RX.fullmatch(name) and name not in self.modules:
                self.unresolved.add("path")  # handed on, not called
        if isinstance(node, (*SPELLS, ast.Call)):
            self.strings |= self.fold(node)

    def call(self, node: ast.Call, name: str) -> None:
        """Note what a call runs, opens or writes. A write that may keep
        some of what the file held counts as a read too."""
        owner, _, last = name.rpartition(".")
        opens, writes = READ_RX.fullmatch(name), WRITE_RX.fullmatch(last)
        if owner == "sys.path":  # where ``module_index`` may not look
            folders = set().union(*map(self.fold, node.args[-1:]))
            if any("src/" in f or UNKNOWN in f for f in folders):
                self.unresolved.add("code")
        if CODE_RX.fullmatch(name):
            self.skipped.add(id(node.func))
            self.run(node, name, last)
        if not opens and not writes:
            return
        self.skipped.add(id(node.func))
        options = {item.arg: item.value for item in node.keywords}
        targets, rest = node.args[:1] or [*options.values()], node.args[1:]
        called = getattr(node.func, "value", None)  # a path or a module
        if called and last in METHODS and owner not in self.modules:
            targets, rest = [called], node.args
        if last == "input":
            targets = []  # what it is given is a prompt
        elif last.endswith("glob"):
            targets = [node]
        paths = set().union(*map(self.fold, targets)) or {UNKNOWN}
        gap = r"(\[[^][]*\]|[?%])+"  # what else can stand for a part
        paths = {re.sub(gap, "*", p.removeprefix("./")) for p in paths}
        mode = [options[k] for k in (None, "mode", "append") if k in options]
        mode += rest if last == "open" else []
        modes = self.fold(mode[0]) if mode else {"r" if opens else "w"}
        if not all(re.fullmatch(r"r[bt]*", mode) for mode in modes):
            self.writes |= paths
        if all(re.fullmatch(r"[wx][bt]*", mode) for mode in modes):
            self.makes |= paths
        else:
            inside = "/*" * last.endswith(("dir", "walk"))
            self.reads |= {path + inside for path in paths}

    def run(self, node: ast.Call, name: str, last: str) -> None:
        """Note the code a call runs: a module it imports by its whole name,
        the one file it loads or hands to this Python, or ``UNKNOWN``."""
        words, place = node.args, IMPORTERS.get(last, 1)
        if last not in IMPORTERS:  # a command, with nothing else set for it
            alone = len(words) == 1 and not node.keywords
            words = getattr(words[0], "elts", []) if alone else []
            python = words and self.spoken(words[0]) == "sys.executable"
            words = words if python and "subprocess." in name else []
        codes = self.fold(words[place]) if place < len(words) else {UNKNOWN}
        main = ["__main__"] * (last == "run_module")  # what a package runs
        self.imports += [(0, dotted(c), main) for c in codes if "*" not in c]
        if last in BY_NAME:  # as good as an ``import`` line
            codes = {c for c in codes if not re.fullmatch(r"\w[\w.]*", c)}
        self.runs |= {code.removeprefix("./") for code in codes}

    def fold(self, node: ast.AST) -> set[str]:
        """Every string or path a node can be, as far as the file spells
        it, with ``UNKNOWN`` for each part that it doesn't."""
        if isinstance(node, ast.Name):
            if node.id not in self.folded:
                self.folded[node.id] = {UNKNOWN}  # while its values are read
                values = map(self.fold, self.bound.get(node.id, ()))
                self.folded[node.id] = set().union(*values) or {UNKNOWN}
            return self.folded[node.id]
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return {GAP_RX.sub(UNKNOWN, node.value)}
        if id(node) in self.temporary:
            return {TEMPORARY}
        if isinstance(node, ast.FormattedValue) and not node.format_spec:
            return self.fold(node.value) if node.conversion < 0 else {UNKNOWN}
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Mod):
            return self.fold(node.left)
        if isinstance(node, ast.Attribute) and node.attr == "parent":
            return {above(path, 1) for path in self.fold(node.value)}
        if isinstance(node, ast.Subscript):
            up, level = node.value, getattr(node.slice, "value", None)
            if getattr(up, "attr", "") == "parents" and type(level) is int:
                return {above(path, level + 1) for path in self.fold(up.value)}
        parts, gap = self.parts(node)
        return self.joined(parts, gap) if parts else {UNKNOWN}

    def parts(self, node: ast.AST) -> tuple[list[ast.AST], str]:
        """What a node puts a string or a path together from, and what goes
        between. A part counts in its place, and not by itself."""
        if isinstance(node, ast.JoinedStr):
            return node.values, ""
        if isinstance(node, ast.BinOp) and not isinstance(node.op, ast.Mod):
            return [node.left, node.right], "/" * isinstance(node.op, ast.Div)
        if isinstance(node, ast.Call) and not node.keywords:
            if BUILD_RX.fullmatch(self.spoken(node.func)):
                return node.args, "/"
            if getattr(node.func, "attr", "") in PATH_METHODS:
                return [node.func.value, *node.args], "/"
        return [], ""

    def joined(self, parts: Iterable[ast.AST], gap: str) -> set[str]:
        """Every way to put parts together. If there are too many, a part
        with several values is unknown."""
        values = [self.fold(part) for part in parts]
        if math.prod(map(len, values)) > 100:
            values = [v if len(v) == 1 else {UNKNOWN} for v in values]
        return {gap.join(way) for way in product(*values)}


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
        # A script finds what lies beside it first, under ``src`` too.
        modules = [module, dotted("/".join([*folder, module]))]
        if level:
            base = dotted("/".join(folder[: len(folder) - level + 1]))
            modules = [f"{base}.{module}".strip(".")]
        for name in modules:
            names |= {name, *(f"{name}.{item}" for item in items)}
    if "pytest_plugins" in scan.bound:
        names |= scan.strings
    for name in list(names):
        parts = name.split(".")
        names |= {".".join(parts[:end]) for end in range(1, len(parts))}
    found = set().union(*(index.get(name, ()) for name in names))
    above_it = {str(up / "conftest.py") for up in Path(path).parents}
    return (found | above_it & scans.keys()) - {path}


def matcher(committed: Iterable[str]) -> Callable[[str], set[str]]:
    """A function from a text to the committed files it names, or could
    mean by a pattern that spells three letters, digits or underscores of a
    name, a source, a folder or an ending. In the first case the folder
    counts for nothing."""
    # A folder, or the start of its name, or an ending.
    place = r"(\w|\w{3}\**)/[^/]*$|\.[a-z]\w*\*?$"
    files: dict[str, set[str]] = defaultdict(set)
    stems: dict[str, set[str]] = defaultdict(set)
    for path in committed:
        name = path.rsplit("/", 1)[-1]
        files[name].add(path)
        whole = not path.startswith("runs/")  # its stem may be a plain word
        stems[name if whole else name.split(".")[0]].add(path)

    @cache
    def one(token: str) -> frozenset[str]:
        token = re.sub(r".*\.\./|/(?=/)", "", token)
        last = token.rsplit("/", 1)[-1]
        found = [stems.get(name, ()) for name in (last, last.split(".")[0])]
        stem = re.sub(r"_v\d*$", "", last.split(".")[0])
        for more in ("", ".*") if "*" in last else ():
            if re.search(r"\w{3}", stem):
                found += map(files.get, fnmatch.filter(files, last + more))
            elif re.search(place, token) or spelled_sources([last]):
                end = "*" + token.lstrip("*./") + more
                found.append(fnmatch.filter(committed, end))
        return frozenset().union(*found)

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
    """The sources that strings name, each with a pattern that does."""
    text = "\0".join(sorted(strings))  # no match across two
    return {
        source: pattern
        for source, (_, patterns) in SOURCE_TABLE.items()
        for pattern in patterns.split()
        if re.search(pattern, text, re.I)
    }


def unsettled(
    scan: Scan, review: bool | None, data: set[str], code: Mapping[str, str]
) -> str | None:
    """Why a file counts for every source, or ``None`` if it's settled. No
    other rule takes a file off that list. A review of its very bytes
    settles it, or a proof: all the code it runs is committed Python, and
    every path it opens is Python source, a file in a test's own temporary
    folder, a committed file spelled out in full, which passes on what it
    holds, or a file whose name gives a source, which lists the reader."""

    def proven(path: str) -> bool:
        folder, *rest = path.split("/")
        inside = not {"", ".."} & {*rest} and UNKNOWN not in path
        return (
            path.endswith(".py")
            or (folder == TEMPORARY and inside)
            or path in data
            or bool(spelled_sources([path.rsplit("/", 1)[-1]]))
        )

    if review is not None:
        return None if review else "changed"
    if not scan.runs <= code.keys():
        return "code"
    if not all(map(proven, scan.reads)):
        return "path"
    return min(scan.unresolved, default=None)


def is_record(path: str) -> bool:
    """Whether a committed file that isn't Python can hold data or a result
    of any source. A data file that is named for a source holds that one."""
    if "/data/" in f"/{path}" and not path.startswith("runs/"):
        return not spelled_sources([path.rsplit("/", 1)[-1]])
    return path.startswith("runs/") or not path.endswith(PROSE)


def readers(
    texts: Mapping[str, str],
    committed: Iterable[str],
    telling: Iterable[str] = (),
) -> tuple[dict[str, dict[str, dict[str, Any]]], dict[str, str]]:
    """The readers of each source and, under ``EVERY``, the files that
    count as readers of all of them, with one trigger for each reason. Then
    what put them there: the first files and artifacts, each with why.
    ``committed`` are the files that aren't Python. ``telling`` are the ones
    that name a gate or an artifact, and so can hold a result."""
    committed = {*committed}
    index, named = module_index(texts), matcher(committed)

    @cache
    def meant(path: str) -> set[str]:
        """The committed files that a path or a pattern can stand for."""
        bare = "*" + re.sub(r".*\.\./", "", path).lstrip("*./")
        return {path, *fnmatch.filter(named(path), bare)} & committed

    scans = {path: Scan(path, text) for path, text in texts.items()}
    loaders: dict[str, dict[str, str]] = {EVERY: {}}
    for source, (modules, _) in SOURCE_TABLE.items():
        full = map(full_name, modules.split())
        loaders[source] = {f: m for m in full for f in index.get(m, ())}
    reviews = {
        file: digest(texts[file].encode()) == sha
        for module, sha in REVIEWED.items()
        for file in index.get(full_name(module), ())
    }
    closed = {
        file: set().union(*map(named, given))
        for module, given in NOT_OPENED.items()
        for file in index.get(full_name(module), ())
        if reviews.get(file)
    }
    spells: dict[str, dict[str, str]] = {source: {} for source in loaders}
    users: dict[str, set[str]] = defaultdict(set)
    causes, names, imports, makers, opened, holds = {}, {}, {}, [], {}, {}
    for path, scan in scans.items():
        spelled = scan.strings | scan.reads
        names[path] = {text.removeprefix("./") for text in spelled} & committed
        inside = {f"{read}/*" for read in scan.reads}  # if it's a folder
        opened[path] = set().union(*map(meant, scan.reads | inside))
        names[path] = names[path].union(*map(named, spelled))
        names[path] = names[path] - closed.get(path, set()) | opened[path]
        imports[path] = leads_to(path, scans, index)
        for used in imports[path] | names[path]:
            users[used].add(path)
        for year in ("2010", "10"):  # so that ``f"fam{wave}er"`` counts
            spelled |= {re.sub(r"\*+", year, text) for text in spelled}
        for source, hit in spelled_sources(spelled).items():
            spells[source][path] = hit
        if why := unsettled(scan, reviews.get(path), committed, texts):
            causes[path] = why
        holds[path] = scan.writes & committed  # they hold what it reads
        if not path.startswith("tests/"):
            makers += [(path, new) for new in scan.makes & committed]
            holds[path] = holds[path].union(*map(meant, scan.writes))
    # So far a Python file's users are those that import or run it, and they
    # can hand it data. What it writes then holds what any of them reads.
    callers = {path: [*trace({path}, users)] for path in holds if holds[path]}
    for path, handing in callers.items():
        for caller in handing:
            users[caller] |= holds[path]
    telling, made = {*telling}, set()
    for path, new in makers:  # no origin of a file that leads back to it
        openers = {p for p, files in opened.items() if new in files}
        # A script that names a file and only writes it doesn't read it.
        only = {f: users[f] - {path} for f in holds[path] - opened[path]}
        if path not in trace(openers, users | only | {new: set()}):
            made.add(new)
    for path in sorted(committed):
        for source, hit in spelled_sources([path]).items():
            spells[source][path] = hit
        if path not in made and (path in telling or is_record(path)):
            causes[path] = "no producer"
    listed: dict[str, dict[str, dict[str, Any]]] = {}
    for source, files in loaders.items():
        first = causes if source == EVERY else spells[source]
        steps = trace({*files, *first}, users)
        listed[source] = {}
        for path in sorted(steps.keys() & scans.keys()):
            loaded = files.keys() & {path, *imports[path]}
            step = {steps[path]}
            read = names[path] & steps.keys()
            nexts = imports[path] & steps.keys()
            keys = filter(registry.parse_key, scans[path].strings)
            keys = [key for key in keys if key.split(":")[0] == source]
            row = {
                "loads": files[min(loaded)] if loaded else None,
                "names_data": spells[source].get(path),
                "names_artifact": min(step & read or read, default=None),
                "imports_reader": min(step & nexts or nexts, default=None),
                "unresolved": causes.get(path),
                "unit_keys": sorted(keys),
            }
            listed[source][path] = {w: hit for w, hit in row.items() if hit}
    return listed, causes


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
    gates: Mapping[str, Any],
    entries: Iterable[Mapping[str, Any]] = (),
    aliases: Iterable[Mapping[str, Any]] = (),
) -> Names:
    """The one table of the gates' names: what ``gates.yaml``, the registry
    and the aliases declare, as written, and guesses at a short form that
    opens an id or at an id without ``gate_``. Two gates may declare the same
    words, and never the same identifier."""
    table, problems = set(), []
    fields = {"id", "registration_id", "name"}
    for item in everything(gates):  # a gate can stand inside another
        for gate, block in item.items() if isinstance(item, dict) else ():
            inner = re.match(r"gate_\w", str(gate)) and type(block) is dict
            if item is not gates and not (inner and fields & block.keys()):
                continue
            for field in fields:
                name = str(block.get(field) or gate)
                words = " " in name or not re.search(r"[\d_]", name)
                kind = "words" if field == "name" and words else "id"
                table |= {(gate, gate, "id"), (name, gate, kind)}
    listed = [*registry.REGISTRATIONS_OUTSIDE_GATES_YAML.items()]
    listed += [(e["gate"], e.get("gate_identifiers", ())) for e in entries]
    for gate, ids in listed:
        table |= {(str(name), gate, "id") for name in (gate, *ids)}
    for name, gate, _ in [*table]:
        bare = name.removeprefix("gate_")
        forms = (name.split("_")[0].lower(), bare)
        forms = {*filter(SHORT_RX.fullmatch, forms)}
        if bare != name and re.match(r"[a-z]{3}", bare):
            forms.add(bare)
        table |= {(form, gate, "guess") for form in forms}
    known, taken = {gate for _, gate, _ in table}, {*owners(table)}
    for alias in aliases:
        name, gate = alias["identifier"], alias["gate"]
        if squeezed(name) in taken:
            problems.append(f"{name} already names a gate or is given twice")
        if gate not in known:
            problems.append(f"the alias {name}: {gate} is no gate")
        if not are_lines(alias.get("cites")):
            problems.append(f"the alias {name} needs a line")
        taken.add(squeezed(name))
        table.add((name, gate, "id"))
    owned = owners(table)
    for name, gate, kind in table:
        if kind == "id" and owned[squeezed(name)] != {gate}:
            problems.append(f"{name} is {gate}'s and another gate's")
    refuse(problems)
    return table


def owners(table: Names) -> dict[str, set[str]]:
    """The gates that each name can mean, by its letters and digits. What a
    gate declares goes before a guess."""
    guessed, declared = defaultdict(set), defaultdict(set)
    for name, gate, kind in table:
        rows = guessed if kind == "guess" else declared
        rows[squeezed(name)].add(gate)
    return guessed | declared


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
    parts = re.findall(r"[^\W\d_]+|\d+", name.lower())
    words = [NUMERALS.get(part, part) for part in parts]
    if words[0] == "gate":
        words[0] = f"gates?{LISTED}"
    return " ?".join(words)


def documents(
    texts: Mapping[str, str], table: Names, artifacts: Iterable[str]
) -> dict[str, dict[str, list[str]]]:
    """Every committed text that names a gate or another file's run
    artifact, in itself or in its path. A name that several gates share
    lists them all."""
    named = matcher(artifacts)
    stems = {a: plain(a.rsplit("/", 1)[-1].split(".")[0]) for a in artifacts}
    stems = {a: f" {s} " for a, s in stems.items() if " " in s}  # no one word
    names: dict[str, set[str]] = defaultdict(set)
    for name, gate, _ in table:
        names[gate].add(spelling(name))
    patterns = {
        gate: re.compile(rf"(?<!\S)(?:{'|'.join(sorted(ids))})(?!\S)")
        for gate, ids in sorted(names.items())
    }
    listed = {}
    for path, text in sorted(texts.items()):
        words = plain(f"{path}\0{text}")
        # No emphasis, and no pattern without a folder.
        bare = re.sub(r"\*\*/?\*?|(?<!\w)(?<!\w/)\*", " ", text)
        whole = f" {plain(path)} "
        here = named(path) | {a for a, stem in stems.items() if stem in whole}
        own = {a for a in here if a.startswith(path)}  # its sidecars
        found = {
            "gates": [g for g, rx in patterns.items() if rx.search(words)],
            "artifacts": sorted(here - own | named(bare) - {path}),
        }
        if any(found.values()):
            listed[path] = found
    return listed


def each_key_once(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    """A JSON object, unless a key in it would hide an earlier one."""
    if len(pairs) > len(dict(pairs)):
        raise ValueError("a key is given twice")
    return dict(pairs)


def parsed(path: str, content: bytes) -> list[Any]:
    """A JSON file's document, or one for each line of a ``.jsonl``."""
    lines = content.splitlines() if path.endswith("l") else [content]
    lines = [line for line in lines if line.strip()]
    try:
        return [json.loads(x, object_pairs_hook=each_key_once) for x in lines]
    except ValueError as error:
        raise InventoryError(f"{path} isn't sound JSON: {error}") from error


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
    contents: Mapping[str, bytes], table: Names
) -> dict[str, dict[str, str]]:
    """Each gate's JSON artifacts and their hashes, found by the gate each
    names. A name that fits two gates places none, and an identity field
    must hold one that does. A short guess counts only there, since ``2b``
    can be anything elsewhere."""
    found: dict[str, dict[str, str]] = defaultdict(dict)
    owned = owners(table)
    gates = {n: g for n, g, _ in table if owned[squeezed(n)] == {g}}
    anywhere = {
        name
        for name, gate, kind in table
        if gates.get(name) == gate
        and (kind != "guess" or not SHORT_RX.fullmatch(name))
    }
    for path, content in sorted(contents.items()):
        if not path.endswith((".json", ".jsonl")):
            continue
        for name in sorted({*identities(parsed(path, content), anywhere)}):
            if name not in gates:
                raise InventoryError(f"{path}: {name} is no gate's own name")
            found[gates[name]][path] = digest(content)
    return dict(found)


def says(value: Any) -> bool:
    """Whether a value is a text with something in it."""
    return isinstance(value, str) and re.search(r"\w", value) is not None


def misshapen(value: Any, field: str, inside: str = "") -> Iterator[str]:
    """The fields of the dispositions file that aren't what they should be:
    a mapping, a list of rows, a list of texts, or else a text."""
    rows, fits = [], says(value)
    if field in MAPPINGS or field == "cites" and inside in {"gates", "units"}:
        fits = isinstance(value, dict)
        rows = [value]
    elif field in ROW_LISTS or inside == "owner_questions":
        fits = isinstance(value, list) and {*map(type, value)} <= {dict}
        rows = value
    elif field in TEXT_LISTS or inside == "cites":
        fits = isinstance(value, list) and all(map(says, value))
    if not fits:
        yield f"{field} in {inside} is no text, list or mapping, or is blank"
    for row in rows if fits else ():
        for name, item in row.items():
            yield from misshapen(item, name, field)


def are_lines(cites: Any) -> bool:
    """Whether citations are a list that names a file and line each."""
    given = cites if isinstance(cites, list) else []
    return given != [] and all(CITED_RX.fullmatch(str(c)) for c in given)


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
    """What is wrong with the partition and citations of what is held out."""
    if not says(holder.get("partition")):
        yield "it needs a partition"
    cites = holder.get("cites") or {}
    cited = {part for part, given in cites.items() if are_lines(given)}
    if not cited == cites.keys() == {"source", "years", "partition"}:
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
    entry names some. Each group of cells in ``TABLE_CELLS`` needs exactly
    one role at each revision of the contract."""
    keys = item["unit_keys"] if "tables_named" in item["units"] else ()
    keys = {key for key in keys if key.split(":")[0] in TABLE_SOURCES}
    groups = [line.split(" ", 1) for line in TABLE_CELLS.splitlines()]
    groups = [(key, cells) for key, cells in groups if key in keys]
    yield from (f"{key} has no cells" for key in keys - {*dict(groups)})
    given = Counter()
    for table in entry.get("tables", []):
        for row in table.get("roles") or [{}]:
            group = table.get("unit_key"), row.get("cells")
            role = row.get("role")
            given.update((*group, r) for r in row.get("revisions") or [None])
            if role not in ROLES or not are_lines(row.get("cites")):
                yield f"{group} has no such role as {role}, or no line"
    needed = Counter((*group, r) for group in groups for r in revisions)
    for group in (needed - given) + (given - needed):
        yield f"{group} is a role that is missing, unknown or given twice"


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
    if kind != "registered" and entry["gate"] in {e["gate"] for e in entries}:
        yield "the registry has an entry for it, so it must be registered"
    needed = {"import_proposed": "units", "holds_nothing_out": "reason"}
    needed |= {"unsettled": "question"}
    if kind in needed and not entry.get(needed[kind]):
        yield f"it needs {needed[kind]}"
    for unit in units:
        yield from unit_problems(unit)
    if kind == "registered":
        key = entry.get("registry_entry"), entry["gate"]
        items = {(item["id"], item["gate"]): item for item in entries}
        if (item := items.get(key)) is None:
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
        found = disposition_problems(entry, runs, entries, revisions)
        problems += [f"{entry['gate']}: {problem}" for problem in found]
    refuse(problems)
    return {entry["gate"]: entry for entry in given["gates"]}


def check_pinned(placed: Mapping[str, Mapping[str, Any]]) -> None:
    """Refuse dispositions that leave out a scored run that the registry
    pins, whatever the run file itself says."""
    refuse(
        f"{path} is a scored run in the registry, not in {gate}'s artifacts"
        for path, (gate, sha) in registry.SCORED_RUNS.items()
        if placed.get(gate, {"artifacts": {}})["artifacts"].get(path) != sha
    )


def source_rows(questions: Mapping[str, list[Any]]) -> dict[str, Any]:
    """Each source's default, table row and owner questions. A question
    under an unknown source stops here."""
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
    sources, listed = document["sources"], document["readers"]
    return (
        sources.keys() == registry.SOURCES.keys() == listed.keys() - {EVERY}
        and all(row["default"] == "exposed" for row in sources.values())
        and {*scored} <= document["dispositions"].keys()
    )


def tracked(root: Path) -> list[str]:
    """The committed files and ``OWN``, without the inventory. Every one
    must be in the checkout: a reader that isn't there can't be found."""
    listing = subprocess.run(
        ["git", "ls-files", "-z"], cwd=root, capture_output=True, check=True
    ).stdout.decode()
    paths = sorted({*listing.split("\0"), *OWN} - {"", INVENTORY})
    gone = [path for path in paths if not (root / path).is_file()]
    refuse(f"missing from this checkout: {path}" for path in gone)
    return paths


def build(root: Path, paths: list[str]) -> dict[str, Any]:
    """The inventory of one tree."""
    refuse(table_problems(paths))
    code, texts, runs, lines = {}, {}, {}, {}
    for path in paths:
        content = (root / path).read_bytes()
        lines[path] = len(re.findall(rb".*\n|.+", content))
        if path.endswith(".py"):
            code[path] = content.decode("utf-8", "replace")
            continue
        texts[path] = wording(path, content)
        if path.startswith("runs/"):
            runs[path] = content
    given = json.loads((root / DISPOSITIONS).read_bytes())
    refuse(misshapen(given, "dispositions"))
    entries = json.loads((root / registry.REGISTRY).read_bytes())["entries"]
    gates = yaml.safe_load((root / registry.GATES).read_bytes())["gates"]
    fields = "history", "amendment_history"
    history = {
        gate: [row["id"] for f in fields for row in block.get(f) or ()]
        for gate, block in gates.items()
    }
    aliases = given["identity_aliases"]
    table = gate_names(gates, entries, aliases)
    known = {name for name, _, _ in table}
    ids = {*known, *map(str.upper, known), *(e["id"] for e in entries), *paths}
    ids |= {revision for past in history.values() for revision in past}
    check_text(given, ids, lines)
    scored = scored_runs(runs, table)
    placed = dispositions(given, scored, entries, history)
    check_pinned(placed)
    told = documents(texts, table, runs)
    listed, causes = readers(code, texts, told)
    module = (root / REGISTRY_MODULE).read_bytes()
    document = {
        "generator": "track_b_exposure_inventory.v3",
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
        "names_not_opened": NOT_OPENED,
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
            inside = f"{where}/{key}"
            yield from differences(old.get(key), new.get(key), inside)
    elif old != new:
        kept = "changed" if new is not None else "removed"
        yield f"{where}: {'added' if old is None else kept}"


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
