"""Check the draft OP0.1 audit contract using documentation only."""

from __future__ import annotations

import json
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RECORDS_PATH = ROOT / "docs/design/open_population_op0_1_records.json"
AUDIT_PATH = ROOT / "docs/design/open_population_op0_1.md"
DESIGN_PATH = ROOT / "docs/design/open_population.md"
SCHEMA = "open_population_op0_record.v1"
RECORD_IDS = {
    "gate_birth",
    "gate_imm",
    "emigration_check",
    "demographic_target_manifest",
    "gate_pop",
    "demographic_horizon",
}
REQUIRED_ELEMENTS = {
    "source_release",
    "variables",
    "population",
    "exposure_history",
    "holdout_partition",
    "critical_cells",
    "numerical_tolerances",
    "uncertainty_treatment",
    "pass_conjunction",
    "power_procedure",
    "universe_bridge",
    "date_mapping",
    "target_manifest",
    "fitted_support",
    "access",
    "registry_snapshot",
}
REGISTRY_PATH = "docs/design/track_b_holdout_registry.json"
REGISTRY_COMMIT = "4f99edfb"
REGISTRY_SHA256 = (
    "084b8d50ba3c0fe7cf9bd70e3c7c700c" "60ae682644ead99cca2bb116bfb2ef88"
)
SHA256 = re.compile(r"[0-9a-f]{64}")
MANIFEST_FIELDS = {
    "id",
    "source",
    "table",
    "row",
    "column",
    "vintage",
    "captured_byte_hash",
    "status",
}
MANIFEST_STATUSES = {"available", "not_available", "validation_only"}
# Natality years whose values the repository's code prints
# (scripts/fetch_nchs_asfr.py:119, tests/test_nchs_asfr.py:46 and
# baselines/asfr.py:22,124). They are exposed, so no natality record may
# hold one out as an unused observation.
CODE_PRINTED_NATALITY_YEARS = {2023, 2024}
NATALITY_SOURCES = {"nchs"}
# Most exemptions cover a product. CPS is limited to two releases.
RULING_RELEASES = {
    "acs": ["ACS PUMS"],
    "cbo": ["CBO projections"],
    "census2020": [
        "2020 Census counts",
        "2020 Demographic Analysis coverage tables",
    ],
    "census2023": ["Census 2023 national population projections"],
    "cps_fertility": ["June 2012", "June 2014"],
    "nchs": ["NCHS natality"],
    "popest": ["Census resident population estimates"],
}
# The ordinary J rows use shorter names for the Census products.
J_SOURCES = {
    "gate_birth": (
        f"{RULING_RELEASES['nchs'][0]}, {RULING_RELEASES['acs'][0]}, "
        "Census estimates or the "
        f"{' and '.join(RULING_RELEASES['cps_fertility'])} CPS files"
    ),
    "gate_imm": RULING_RELEASES["acs"][0],
    "emigration_check": f"{RULING_RELEASES['acs'][0]} or Census projections",
    "gate_pop": (
        f"{RULING_RELEASES['acs'][0]}, Census counts or estimates or the "
        f"{RULING_RELEASES['census2020'][1]}"
    ),
}
J_FREEZE_PICKS = {
    "gate_birth": [("nchs", 2015)],
    "gate_imm": [("acs", 2014)],
    "emigration_check": [],
    "gate_pop": [("census2020", 2020), ("acs", 2019)],
}
FREEZE_NAMES = {"nchs": "NCHS", "acs": "ACS", "census2020": "Census"}
OACT_ROW = "Track B J (OACT V.A1 and V.A2)"
PSID_ROW = "Track B J (PSID panel)"
PSID_RECORDS = {
    "gate_birth",
    "demographic_target_manifest",
    "gate_pop",
    "demographic_horizon",
}
# Other overlap partners, including the distinct Track B source checks.
OTHER_OVERLAPS = {
    "gate_birth": {"gate_pop", "Track B J"},
    "gate_imm": {
        "OP5 / gate_pop / gate_birth",
        "Track B J",
        "OP4 Census 2023 emigration assumptions",
    },
    "emigration_check": {"gate_pop / gate_entrant_earn (OP0.2)", "Track B J"},
    "demographic_target_manifest": {
        "gate_birth / gate_imm / emigration_check / gate_pop"
    },
    "gate_pop": {
        "gate_imm",
        "emigration_check",
        "gate_entrant_earn (OP0.2)",
        "Track B J",
    },
    "demographic_horizon": {"gate_birth / gate_pop / OP0.2"},
}
POWER_FIELDS = {
    "name",
    "operating_characteristic",
    "inputs",
    "procedure",
    "status",
}


def unique_fields(pairs):
    # A repeated JSON key would silently replace the first rule or list.
    result = dict(pairs)
    assert len(result) == len(pairs), "Duplicate JSON field"
    return result


def load_records():
    return json.loads(
        RECORDS_PATH.read_text(encoding="utf-8"),
        object_pairs_hook=unique_fields,
    )


def audit_text():
    return AUDIT_PATH.read_text(encoding="utf-8")


def audit_sections():
    """Stop at the next level-two heading, including for the last record."""
    body = audit_text().split("<!-- records:start -->", 1)[1]
    body = body.split("## Exposure inventory", 1)[0]
    sections = {}
    for section in re.split(r"^## ", body, flags=re.MULTILINE)[1:]:
        (name,) = re.findall(
            r"^\*\*`(\w+)` — draft\.\*\*", section, re.MULTILINE
        )
        assert name not in sections, name
        sections[name] = section.splitlines()
    assert sections.keys() == RECORD_IDS
    return sections


def audit_table(lines):
    """Keep the whole table, including any break between its rows."""
    rows = [i for i, line in enumerate(lines) if "|" in line]
    return lines[rows[0] : rows[-1] + 1] if rows else []


def populated(value):
    """Required audit elements carry explanatory content, not placeholders."""
    if isinstance(value, str):
        return bool(value.strip())
    return isinstance(value, (list, dict)) and bool(value)


def walk(value):
    yield value
    if isinstance(value, dict):
        for child in value.values():
            yield from walk(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk(child)


def test_all_six_records_are_drafts_with_required_elements():
    document = load_records()
    assert isinstance(document, dict)
    assert document["schema"] == SCHEMA
    assert document["status"] == "draft"
    records = document["records"]
    assert isinstance(records, list)
    assert len(records) == len(RECORD_IDS)
    assert all(isinstance(record, dict) for record in records)
    assert {record["id"] for record in records} == RECORD_IDS
    for record in records:
        assert record["schema"] == SCHEMA, record["id"]
        assert record["status"] == "draft", record["id"]
        assert REQUIRED_ELEMENTS <= record.keys(), record["id"]
        for field in REQUIRED_ELEMENTS:
            assert populated(record[field]), (record["id"], field)


def test_no_nested_element_marks_the_audit_frozen():
    for value in walk(load_records()):
        if isinstance(value, str):
            assert value.strip().casefold() != "frozen"
        elif isinstance(value, dict):
            for marker in ("frozen", "is_frozen"):
                if marker in value:
                    assert value[marker] is False


def test_holdout_years_are_pending_the_pinned_registry():
    document = load_records()
    assert (
        f"The permitted registry snapshot is `{REGISTRY_COMMIT}:"
        f"{REGISTRY_PATH}`, SHA-256 `{REGISTRY_SHA256}`."
    ) in audit_text()
    for record in document["records"]:
        snapshot = record["registry_snapshot"]
        assert isinstance(snapshot, dict), record["id"]
        assert snapshot["path"] == REGISTRY_PATH, record["id"]
        assert snapshot["commit"] == REGISTRY_COMMIT, record["id"]
        assert snapshot["sha256"] == REGISTRY_SHA256, record["id"]
        assert SHA256.fullmatch(snapshot["sha256"]), record["id"]
        assert snapshot == document["registry_snapshot"]

        partition = record["holdout_partition"]
        assert isinstance(partition, dict), record["id"]
        years = partition["held_out_years"]
        assert isinstance(years, list), record["id"]
        for year in years:
            assert isinstance(year, dict), record["id"]
            assert {"source", "year", "status"} <= year.keys()
            assert isinstance(year["source"], str)
            assert year["source"].strip()
            assert type(year["year"]) is int
            assert 1900 <= year["year"] <= 2200
            assert year["status"] == "pending_registry"


def test_pending_tables_match_each_holdout_partition():
    sections = audit_sections()
    header = "| Source | Tentative year | Status | Reason |"
    no_holdout = (
        "No held-out year proposed: this record is conformance, "
        "sensitivity or report-only."
    )
    for record in load_records()["records"]:
        name = record["id"]
        years = record["holdout_partition"]["held_out_years"]
        lines = sections[name]
        start = lines.index("### Exposure and partition")
        stop = lines.index("### Cells, tolerance and uncertainty")
        partition = lines[start:stop]
        if not years:
            assert partition.count(no_holdout) == 1, name
            assert header not in lines, name
            assert audit_table(partition) == [], name
            continue

        assert no_holdout not in lines, name
        assert lines.count(header) == 1, name
        expected = [header, "| --- | --- | --- | --- |"]
        expected.extend(
            f"| {pick['source']} | {pick['year']} | "
            f"{pick['status']} | {pick['reason']} |"
            for pick in years
        )
        assert audit_table(partition) == expected, name


def test_manifests_and_unrun_power_procedures_are_explicit():
    for record in load_records()["records"]:
        manifest = record["target_manifest"]
        assert isinstance(manifest, list) and manifest, record["id"]
        identifiers = []
        for entry in manifest:
            assert isinstance(entry, dict), record["id"]
            assert MANIFEST_FIELDS <= entry.keys(), record["id"]
            for field in MANIFEST_FIELDS - {"vintage"}:
                assert isinstance(entry[field], str), field
                assert entry[field].strip(), field
            assert isinstance(entry["vintage"], (str, int))
            assert not isinstance(entry["vintage"], bool)
            assert str(entry["vintage"]).strip()
            assert entry["status"] in MANIFEST_STATUSES
            digest = entry["captured_byte_hash"]
            assert digest == "to capture" or SHA256.fullmatch(digest)
            identifiers.append(entry["id"])
        assert len(set(identifiers)) == len(identifiers), record["id"]

        power = record["power_procedure"]
        assert isinstance(power, dict), record["id"]
        assert POWER_FIELDS <= power.keys(), record["id"]
        for field in POWER_FIELDS:
            assert populated(power[field]), (record["id"], field)
        assert isinstance(power["name"], str)
        assert power["status"] == "not_run_no_real_data"


def test_access_distinguishes_documentation_from_data_reachability():
    for record in load_records()["records"]:
        access = record["access"]
        assert isinstance(access, list) and access, record["id"]
        for source in access:
            for field in (
                "source_id",
                "url",
                "documentation_url",
                "licence_or_terms",
                "reason",
            ):
                assert isinstance(source[field], str) and source[field].strip()
            assert source["url"].startswith("https://")
            assert source["documentation_url"].startswith("https://")
            assert isinstance(source["public"], bool)
            assert source["reachability"] in {"confirmed", "unverified"}
            assert source["documentation_reachability"] in {
                "confirmed",
                "unverified",
            }
            if source["documentation_reachability"] == "confirmed":
                assert source["read_date"] == "2026-10-24"


def test_access_table_and_records_match_the_catalog():
    document = load_records()
    catalog = document["source_catalog"]
    table = audit_text().split("## Access table\n", 1)[1].split("\n## ", 1)[0]
    expected = [
        "| Source | URL / documentation | Licence or terms | Public | "
        "Documentation/date | Data-file reachability and reason |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for source_id, source in catalog.items():
        licence = source["licence_or_terms"]
        assert licence.startswith("See the project's data-access record.")
        url = source["url"]
        expected.append(
            f"| {source_id}: {source['name']} | [{url}]({url}) / "
            f"[documentation]({source['documentation_url']}) | "
            f"{licence} | {source['public']} | "
            f"{source['documentation_reachability']} / "
            f"{source['read_date']} | "
            f"{source['reachability']}: {source['reason']} |"
        )
    assert audit_table(table.splitlines()) == expected

    for record in document["records"]:
        for entry in record["access"]:
            source_id = entry["source_id"]
            copy = {"source_id": source_id, **catalog[source_id]}
            if record["id"] == "gate_imm" and source_id == "census2023":
                copy["role"] = "conditional_exit_timing_bridge_input"
            assert entry == copy, (record["id"], source_id)


def test_oact_death_probabilities_are_validation_only():
    """Design section 4: OP6 selects nothing against OACT's death q."""
    entries = [
        entry
        for record in load_records()["records"]
        for entry in record["target_manifest"]
        if "death probabilities" in entry["table"].casefold()
    ]
    assert entries
    for entry in entries:
        assert entry["status"] == "validation_only", entry["id"]
        assert "no_op6_selection" in entry["role"], entry["id"]


def test_code_printed_natality_years_are_exposed_not_held_out():
    records = {record["id"]: record for record in load_records()["records"]}
    for record in records.values():
        for year in record["holdout_partition"]["held_out_years"]:
            if year["source"] in NATALITY_SOURCES:
                assert year["year"] not in CODE_PRINTED_NATALITY_YEARS, record[
                    "id"
                ]
    excluded = set()
    birth = records["gate_birth"]["holdout_partition"]
    for entry in birth["excluded_years"]:
        first, _, last = str(entry["years"]).partition("–")
        excluded.update(range(int(first), int(last or first) + 1))
    assert CODE_PRINTED_NATALITY_YEARS <= excluded


def test_summary_preserves_the_two_freeze_dependencies():
    design = DESIGN_PATH.read_text(encoding="utf-8")
    assert (
        "OP0.1's current picks need not wait for J; each freezes only after "
        "the coordinator's registry PR lands and the lane appends its pick "
        "at the preceding step (§5.2). J first still binds sources the "
        "ruling does not name."
    ) in design
    assert (
        "OP0.2 takes `gate_ssa_totals`' SSA Annual Statistical Supplement "
        "years only from those left after Track B's J has recorded its "
        "candidates"
    ) in design
    status = (
        "held-out years pending the shared registry, under the "
        "coordinator's ruling on J's sources."
    )
    assert status.casefold() in load_records()["status_note"].casefold()
    (line,) = [
        line
        for line in audit_text().splitlines()
        if line.startswith("**Status:")
    ]
    assert status in line.replace("’", "'")


def test_ruling_names_the_exempt_products_and_releases():
    document = load_records()
    ruling = document["registry_ruling"]
    assert ruling["source_ids"] == list(RULING_RELEASES)
    assert ruling["source_releases"] == RULING_RELEASES
    assert RULING_RELEASES.keys() <= document["source_catalog"].keys()
    sources = ruling["j_takes_no_unit_from"]
    assert sources == [
        "ACS PUMS",
        "NCHS natality",
        "Census counts, estimates and projections, the 2020 Demographic "
        "Analysis coverage tables among them",
        "CBO projections",
        "the June 2012 and June 2014 files of the CPS June Fertility "
        "Supplement",
    ]
    sentence = (
        "J takes no unit from "
        + "; ".join(sources[:-1])
        + "; or "
        + sources[-1]
        + "."
    )
    audit = audit_text()
    assert sentence in audit
    assert "J first still binds every other CPS release" in audit
    assert sentence in DESIGN_PATH.read_text(encoding="utf-8")
    assert ruling["j_first_still_binds"] == (
        "Every other CPS release and every source the ruling doesn't "
        "name, OP0.2's SSA picks for gate_ssa_totals among them."
    )


def exempt_pick(pick, releases):
    """The CPS source ID already identifies June. Check its year as well."""
    source = pick["source"]
    allowed = releases.get(source, [])
    if source == "cps_fertility":
        expected = f"June {pick['year']}"
        return (
            expected in allowed and pick.get("release", expected) == expected
        )
    # Other source IDs identify whole products in the catalogue.
    return bool(allowed) and (
        "release" not in pick or pick["release"] in allowed
    )


def test_every_held_out_year_comes_from_a_source_the_ruling_names():
    document = load_records()
    releases = document["registry_ruling"]["source_releases"]
    years = [
        year
        for record in document["records"]
        for year in record["holdout_partition"]["held_out_years"]
    ]
    assert years
    for year in years:
        assert exempt_pick(year, releases), year


def test_only_the_two_named_june_files_may_precede_j():
    releases = load_records()["registry_ruling"]["source_releases"]
    pending = {"source": "cps_fertility", "status": "pending_registry"}
    for year in (2012, 2014):
        pick = dict(pending, year=year, release=f"June {year}")
        assert exempt_pick(pick, releases)
    later = dict(pending, year=2016)
    assert not exempt_pick(later, releases)
    assert not exempt_pick(dict(later, release="June 2014"), releases)
    assert not exempt_pick(
        dict(pending, year=2014, release="June 2016"), releases
    )


def test_freeze_requires_the_registry_pr_and_then_the_lanes_pick():
    document = load_records()
    ruling = document["registry_ruling"]
    assert ruling["leaves_in_place"] == [
        '"No unit" clears no year, and each record keeps its '
        "upstream-exposure disclosures.",
        "B3's and B4's own rows stay with the overlap rule.",
        "gate_imm's 2014 dependency on Census 2023's exit assumptions "
        "goes to Max as a holdout pattern.",
    ]
    assert ruling["freeze_order"] == [
        "The coordinator's registry PR adds reviewed source and family "
        "definitions and this ruling, and no pick.",
        "No gate with a held-out year freezes until that PR lands and "
        "its pick sits in the registry.",
        "This lane appends each pick at the step before its freeze, "
        "because an entry's units never change once committed.",
        "Each freeze request names its held-out years, and the coordinator "
        "answers with the B3 and B4 rows that overlap, by row name and year.",
    ]
    snapshot = document["registry_snapshot"]
    assert snapshot["state"] == "merged_on_master"
    assert snapshot["j_candidates"] == "not_recorded"
    assert snapshot["freeze_action"] == (
        "The coordinator's registry PR adds source and family definitions "
        "and the ruling on J's sources. This lane appends each pick at the "
        "step before its freeze, the coordinator names the B3 and B4 rows "
        "that overlap each held-out year, and the record then cites the "
        "merged commit and SHA-256."
    )
    for record in document["records"]:
        partition = record["holdout_partition"]
        if partition["held_out_years"]:
            expected = (
                "J takes no unit from this record's held-out sources under "
                "the coordinator's ruling, and J first still binds any "
                "source the ruling doesn't name. Absence from the registry "
                "clears no year, and no pick freezes until the coordinator's "
                "registry PR lands and the pick sits in the registry."
            )
        elif record["id"] == "demographic_horizon":
            expected = (
                "No empirical future holdout reserved; any future "
                "retrospective test follows the registry's order, with J "
                "first for any source the coordinator's ruling doesn't name."
            )
        else:
            expected = (
                "This record holds out no year. J first still binds any "
                "source the coordinator's ruling doesn't name, and absence "
                "from the registry clears no year."
            )
        assert partition["registry_rule"] == expected, record["id"]


def test_oact_fertility_and_migration_remain_controls():
    sections = audit_sections()
    controls = set()
    for record in load_records()["records"]:
        for entry in record["target_manifest"]:
            table = entry["table"]
            if table not in {"TR2026 V.A1", "TR2026 V.A2"}:
                continue
            controls.add(table)
            assert entry["source"] == "oact"
            assert entry["status"] == "available"
            assert entry["role"] == "control"
            prefix = f"| {entry['id']} / oact | {table} |"
            assert any(
                line.startswith(prefix)
                and line.endswith("| available / control |")
                for line in sections[record["id"]]
            ), entry["id"]
    assert controls == {"TR2026 V.A1", "TR2026 V.A2"}


def test_ordinary_j_rows_name_the_exempt_sources_and_freeze_picks():
    for record in load_records()["records"]:
        name = record["id"]
        if "Track B J" not in OTHER_OVERLAPS[name]:
            continue
        partition = record["holdout_partition"]
        (row,) = (
            item
            for item in partition["overlaps"]
            if item["with"] == "Track B J"
        )
        assert row["years"] == [], name
        picks = J_FREEZE_PICKS[name]
        assert [
            (pick["source"], pick["year"])
            for pick in partition["held_out_years"]
        ] == picks, name
        if picks:
            request = " and ".join(
                f"{FREEZE_NAMES[source]} {year}" for source, year in picks
            )
            pronoun = "it" if len(picks) == 1 else "them"
            freeze = (
                f"This record's freeze request names {request}, and the "
                "coordinator answers with any B3 or B4 row that overlaps "
                f"{pronoun}."
            )
        else:
            freeze = (
                "This record holds out no year, and the coordinator's "
                "registry PR carries the source and family definitions."
            )
        assert row["reason"] == (
            f"J takes no unit from {J_SOURCES[name]} under the coordinator's "
            f"ruling. {freeze}"
        ), name


def test_each_oact_or_psid_use_carries_its_row():
    document = load_records()
    ruling = document["registry_ruling"]
    design = DESIGN_PATH.read_text(encoding="utf-8")
    assert ruling["oact"] in design
    assert ruling["psid_panel"] in design
    assert ruling["oact"] == (
        "OP0.1 reserves no OACT unit. If J's author uses V.A1 or V.A2, "
        "each side's registration names the other: the earlier record "
        "carries a pointer, and the later one names the use. If J holds "
        "out a unit from a series OP uses as a control, J's registration "
        "says it doesn't test that margin independently."
    )
    shared_units = (
        "B0.2's exposure inventory lists the fit, and if J's candidate "
        "shares PSID units with that panel, J's registration excludes "
        "them or discloses the overlap."
    )
    assert ruling["psid_panel"] == (
        "OP's record and J's registration both name the panel behind OP's "
        "fitted laws, and it isn't a held-out conflict. " + shared_units
    )
    disclosure = (
        "OP holds out no PSID year, so both records name the panel, "
        "and it isn't a held-out conflict. " + shared_units
    )
    for record in document["records"]:
        name = record["id"]
        overlaps = record["holdout_partition"]["overlaps"]
        rows = {row["with"]: row for row in overlaps}
        assert len(rows) == len(overlaps), name
        assert rows.keys() - {OACT_ROW, PSID_ROW} == OTHER_OVERLAPS[name]
        sources = {entry["source_id"] for entry in record["access"]}
        assert ("oact" in sources) == (name != "gate_birth"), name
        assert (OACT_ROW in rows) == ("oact" in sources), name
        if OACT_ROW in rows:
            assert rows[OACT_ROW]["years"] == [], name
            assert rows[OACT_ROW]["reason"] == ruling["oact"], name

        # Upstream weight documentation alone does not consume a fitted law.
        support = " ".join(
            item["support"] for item in record["fitted_support"]
        )
        sources.update(item["source"] for item in record["source_release"])
        uses_panel = "psid" in support.casefold() or "psid" in sources
        assert uses_panel == (name in PSID_RECORDS), name
        assert (PSID_ROW in rows) == uses_panel, name
        if uses_panel:
            row = rows[PSID_ROW]
            assert row["years"] == [], name
            assert row["reason"].endswith(disclosure), name
            inputs = ["PSID", "fertility"]
            if name in {"gate_pop", "demographic_horizon"}:
                inputs.append("marital")
            if name == "demographic_horizon":
                inputs.append("household composition")
            if name == "demographic_target_manifest":
                inputs.append("replay births")
            for term in inputs:
                assert term in support, (name, term)
                assert term in row["reason"].removesuffix(disclosure), (
                    name,
                    term,
                )


def test_the_audit_states_the_registry_lines_as_its_companion_does():
    """Compare whole collections so stray or repeated entries also fail."""
    sections = audit_sections()
    for record in load_records()["records"]:
        name = record["id"]
        lines = sections[name]
        snapshot = record["registry_snapshot"]
        partition = record["holdout_partition"]
        expected = [
            f"- with: {row['with']}; years: {row['years']}; "
            f"reason: {row['reason']}"
            for row in partition["overlaps"]
        ]
        expected += [
            f"Registry rule: {partition['registry_rule']}",
            f"Registry: `{snapshot['commit']}:{snapshot['path']}`, "
            f"SHA-256 `{snapshot['sha256']}`; J candidates absent; "
            "recheck merged commit/hash before freeze.",
        ]
        actual = [
            line
            for line in lines
            if re.match(
                r"^\s*(?:[-*+]\s+)?(?:with:|Registry(?: rule)?:)", line
            )
        ]
        assert actual == expected, name


def test_fitted_support_matches_each_audit_section():
    sections = audit_sections()
    for record in load_records()["records"]:
        name = record["id"]
        lines = sections[name]
        (start,) = (
            i
            for i, line in enumerate(lines)
            if line.startswith("| Component |")
        )
        expected = [
            f"| {item['component']} | {item['support']} | "
            f"{item['outside_rule']} |"
            for item in record["fitted_support"]
        ]
        assert [
            line for line in lines[start + 2 :] if line.startswith("|")
        ] == expected, name
