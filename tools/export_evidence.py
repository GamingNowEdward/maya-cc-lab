#!/usr/bin/env python3
"""Export curated Maya CC evidence datasets from the read-only archive.

Reads only the authoritative archive artifacts below and writes deterministic
UTF-8 CSV/JSON files to --out (default outputs/export). It never writes to the
source archive or repository unless the caller explicitly targets such a path.

Curated text fields preserve the complete archive text (never sentence- or
number-sliced). Repeated long compatibility text values are stored once in
caveats.json "definitions" and referenced as ref:D####.
"""
import argparse
import csv
import hashlib
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from cc_lab import registry  # noqa: E402

BASELINE = "ee28f4c"
INPUT_FILES = [
    "CC_MAPPING_MATRIX.csv",
    "CC_PARAMETER_COMPATIBILITY.csv",
    "CC_NATIVE_ATTRIBUTES.json",
    "rescore/out/link_dataset_metrics.csv",
    "audit48/failures.csv",
]
THRESHOLD = 0.05
SHARED_MIN_LEN = 80
SHARED_MIN_COUNT = 4
SHARED_REF_PREFIX = "ref:"

COMPAT_TEXT_FIELDS = [
    "source_native_name",
    "source_native_type_and_domain",
    "target_native_name",
    "target_native_type_and_domain",
    "source_formula",
    "target_formula",
    "formula_and_conditions",
    "boundaries_short",
    "current_config_status",
    "issue_codes",
    "guards_and_rejection_reasons",
    "mathematical_candidate_status",
    "valid_range_short",
    "evidence_short",
    "empirical_scoring_short",
    "measured_errors_short",
    "recommended_action_short",
]

PATH_REPLACEMENTS = {
    "opencode/cc_lab/three_cc_research/": "",
    "R/cross": "legacy_cross",
    "R/finalmatrix": "legacy_finalmatrix",
    "R/rescore": "rescore",
    "R/aimath": "aimath",
    "R/refine": "refine",
    "R/PATHS": "paths",
    "R/paths": "paths",
    "R/modebridge": "modebridge",
    "R/native": "native",
    "R/arncampaign": "arncampaign",
    "R/alpha": "alpha",
    "R/vrmath": "vrmath",
    "R/rsmath": "rsmath",
    "R/rsrisk": "rsrisk",
    "R/planning": "planning",
    "R/production": "production",
    "R/audit48": "audit48",
    "R/closing": "closing",
    "R/quality": "quality",
    "R/finalindex": "finalindex",
}


def read_csv(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.DictReader(f))


def read_json(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def sanitize(value):
    if value is None:
        return ""
    s = str(value).replace("\r", " ").replace("\n", " ")
    s = re.sub(r"\s+", " ", s).strip()
    for old, new in PATH_REPLACEMENTS.items():
        s = s.replace(old, new)
    # Only archive directory names are lowercase; this keeps channel notation R/G/B intact.
    s = re.sub(r"\bR/([a-z][A-Za-z0-9_]*)(?:/[^\s;,)\]]*)?", lambda m: m.group(1).lower(), s)
    s = re.sub(r"config/colorCorrection/([A-Za-z0-9_.]+)", r"\1", s)
    s = re.sub(r"\b[A-Za-z]:[\\/][^\s;,)\]]*", "local_path", s)
    s = s.replace(" || ", " ; ")
    s = re.sub(r"  +", " ", s)
    return s.strip()


def clean(value):
    return sanitize(value)


def write_csv(path, rows):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def write_json(path, obj):
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def build_mapping(archive):
    rows = read_csv(archive / "CC_MAPPING_MATRIX.csv")
    if len(rows) != 48:
        raise ValueError("expected 48 mapping rows, got %d" % len(rows))
    caveat_base = (
        "Primary authoritative rescore: 111 accepted clean tags (campaign71+arnold24+closing10+quality_exact_fit6); "
        "3928 rows=3751 scored (1499 pass/2252 fail)+176 unsupported_input+1 missing_source_case; "
        "non_scored rows never pass/fail; exact_match rows diagnostic only; legacy pre-rescore scope superseded (107 tags/4016 rows), not primary. "
        "QC gate ambiguous: 4 tags (cm_h_transfer_rs_e5ebd8_c01,cm_h_production_rs_10768b_c01,cm_n_production_rs_300a00_c01,cm_pr_fix5_rs_reg_612281_c01) "
        "primary-accepted but legacy-quarantined by stricter std>0.001 gate (max_std 0.001690423/0.004228485/0.002536771/0.001689598; soft_rows_above_0p001 1/2/2/1, under dataset gates); both labels preserved; failed tags never approved."
    )
    caveat_mb = (
        " Direct-mode supplement: controlled native level-only scalar gain probe (levels 0.5,1,1.25,2,4 x 4 datasets; 20 rows/cell; readback verified; accepted QC tags only; hue90/sat0p7 probes excluded), "
        "NOT production conversion, config blocked status unchanged, no Arnold/clipping/extension to untested controls; some levels fail."
    )
    out = []
    for r in rows:
        emp = r["empirical_cross_scoring"]
        meas = r["measured_errors"]
        m = re.search(
            r"rows=(\d+) scored=(\d+) pass=(\d+) fail=(\d+) non_scored=(\d+) \(unsupported_input=(\d+); missing_source_case=(\d+)\)",
            emp,
        )
        resc = [int(x) for x in m.groups()] if m else [0, 0, 0, 0, 0, 0, 0]
        wf = re.search(
            r"RESCORE_MEASURED_FAIL_WORST\(total_fail_rows=(\d+)\): FAIL maxAE=([^ ]+) \[([^\]]+)\]",
            meas,
        )
        wp = re.search(
            r"RESCORE_MEASURED_PASS_WORST\(total_pass_rows=(\d+)\): PASS maxAE=([^ ]+) \[([^\]]+)\]",
            meas,
        )
        mb = "DIRECT_MODE_GAIN_SUPPLEMENT" in emp
        mbp = re.search(
            r"level_rows_pass=(\d+)/(\d+); level_worst_max_ae=([0-9.eE+-]+); matched_readback_verified=(\w+); extra_only_rows_excluded_from_integration=(\d+)/(\d+)",
            emp,
        )
        by_level = re.search(r"by_level_summary=(.*?); matched_readback_verified", meas)
        levels = re.search(r"levels=([^;]+);", emp)
        datasets = re.search(r"datasets=([^;]+);", emp)
        scope = re.search(r"scope_note=([^)]+)\)", emp)
        rec = {
            "mapping_id": r["mapping_id"],
            "direction": r["direction"],
            "source_renderer": r["source_renderer"],
            "source_node_type": r["source_node_type"],
            "source_mode": r["source_mode"],
            "source_mode_switches": r["source_mode_switches"],
            "source_mode_config_status": clean(r["source_mode_config_status"]),
            "target_renderer": r["target_renderer"],
            "target_node_type": r["target_node_type"],
            "target_mode": r["target_mode"],
            "target_mode_switches": r["target_mode_switches"],
            "target_mode_config_status": clean(r["target_mode_config_status"]),
            "applicability_class": r["applicability_class"],
            "transferable_common_params_active": clean(r["transferable_common_params_active"]),
            "common_params_rejected_or_missing": clean(r["common_params_rejected_or_missing"]),
            "current_config_parameter_dispositions": clean(r["current_config_parameter_dispositions"]),
            "mathematical_candidates_summary": clean(r["mathematical_candidates_summary"]),
            "source_native_controls_impact": clean(r["source_native_controls_impact"]),
            "target_only_capabilities": clean(r["target_only_capabilities"]),
            "native_mode_semantics_source": clean(r["native_mode_semantics_source"]),
            "native_mode_semantics_target": clean(r["native_mode_semantics_target"]),
            "formulas_conditions_and_boundaries": clean(r["formulas_conditions_and_boundaries"]),
            "pair_triple_interactions_order": clean(r["pair_triple_interactions_order"]),
            "mode_conflicts_and_selection_effects": clean(r["mode_conflicts_and_selection_effects"]),
            "directional_inverse_summary": clean(r["directional_inverse_summary"]),
            "recommended_action": clean(r["recommended_action"]),
            "evidence_level_primary": clean(r["evidence_level_primary"]),
            "primary_rescore_rows": resc[0],
            "primary_rescore_scored": resc[1],
            "primary_rescore_pass": resc[2],
            "primary_rescore_fail": resc[3],
            "primary_rescore_non_scored": resc[4],
            "primary_rescore_unsupported_input": resc[5],
            "primary_rescore_missing_source": resc[6],
            "primary_rescore_worst_fail_maxae": wf.group(2) if wf else "",
            "primary_rescore_worst_fail_link": clean(wf.group(3)) if wf else "",
            "primary_rescore_worst_pass_maxae": wp.group(2) if wp else "",
            "primary_rescore_worst_pass_link": clean(wp.group(3)) if wp else "",
            "modebridge_supplement": "yes" if mb else "no",
            "modebridge_level_only_pass": int(mbp.group(1)) if mbp else "",
            "modebridge_level_only_total": int(mbp.group(2)) if mbp else "",
            "modebridge_level_worst_maxae": mbp.group(3) if mbp else "",
            "modebridge_matched_readback_verified": (mbp.group(4).lower() if mbp else ""),
            "modebridge_extra_only_excluded": (mbp.group(5) + "/" + mbp.group(6)) if mbp else "",
            "modebridge_levels_tested": levels.group(1) if (mb and levels) else "",
            "modebridge_datasets_tested": datasets.group(1) if (mb and datasets) else "",
            "modebridge_by_level": clean(by_level.group(1)) if by_level else "",
            "modebridge_scope_note": clean(scope.group(1)) if scope else "",
            "evidence_caveats": caveat_base + (caveat_mb if mb else ""),
        }
        out.append(rec)
    ids = {r["mapping_id"] for r in out}
    if len(ids) != 48:
        raise ValueError("mapping_id values are not unique")
    mb_ids = {r["mapping_id"] for r in out if r["modebridge_supplement"] == "yes"}
    if len(mb_ids) != 10:
        raise ValueError("expected 10 modebridge mapping rows, got %d" % len(mb_ids))
    return out


def build_compatibility(archive):
    rows = read_csv(archive / "CC_PARAMETER_COMPATIBILITY.csv")
    if len(rows) != 790:
        raise ValueError("expected 790 compatibility rows, got %d" % len(rows))
    out = []
    for r in rows:
        rk = r["row_kind"]
        common = rk == "common_parameter"
        extra = rk == "source_extra_control"
        target_only = rk == "target_only_capability"
        rec = {
            "compat_id": r["compat_id"],
            "row_kind": rk,
            "direction": r["direction"],
            "source_renderer": r["source_renderer"],
            "source_mode": r["source_mode"],
            "target_renderer": r["target_renderer"],
            "target_mode": r["target_mode"],
            "parameter_or_control": r["parameter_or_control"],
            "common_parameter_group": r["common_parameter_group"],
            "source_native_name": sanitize(r["source_native_name"]),
            "source_native_type_and_domain": sanitize(r["source_native_type_and_domain"]),
            "target_native_name": sanitize(r["target_native_name"]),
            "target_native_type_and_domain": sanitize(r["target_native_type_and_domain"]),
            "source_formula": sanitize(r["source_decode_formula"]),
            "target_formula": sanitize(r["target_encode_formula"]),
            "formula_and_conditions": sanitize(r["mathematical_candidate_formula_and_conditions"]),
            "boundaries_short": sanitize(r["approximations_and_boundaries"]),
            "current_config_status": sanitize(r["current_config_status"]),
            "issue_codes": sanitize(r["current_config_issue_codes"]),
            "guards_and_rejection_reasons": sanitize(r["rejection_reasons"]),
            "mathematical_candidate_status": sanitize(r["mathematical_candidate_status"]),
            "valid_range_short": sanitize(r["valid_range"]),
            "evidence_short": sanitize(r["evidence_level"]),
            "empirical_scoring_short": sanitize(r["empirical_cross_scoring"]),
            "measured_errors_short": sanitize(r["measured_errors"]),
            "recommended_action_short": sanitize(r["recommended_action"]),
        }
        for field in COMPAT_TEXT_FIELDS:
            if not rec[field]:
                raise ValueError("empty %s for %s" % (field, rec["compat_id"]))
        codes = ["A", "B", "C", "D", "E"]  # primary, legacy superseded, QC ambiguous, non-scored neutral, exact diagnostic
        if extra:
            codes.append("G")
        if target_only:
            codes.append("H")
        if common and "direct_mode_gain_supplement" in rec["evidence_short"]:
            codes.append("F")
        rec["caveat_codes"] = ";".join(codes)
        out.append(rec)
    ids = [r["compat_id"] for r in out]
    if len(set(ids)) != 790:
        raise ValueError("compat_id values are not unique")
    kinds = Counter(r["row_kind"] for r in out)
    if kinds != Counter({"common_parameter": 336, "source_extra_control": 435, "target_only_capability": 19}):
        raise ValueError("unexpected row_kind counts: %r" % kinds)
    common_pairs = Counter((r["direction"], r["source_mode"], r["target_mode"], r["parameter_or_control"]) for r in out if r["row_kind"] == "common_parameter")
    if len(common_pairs) != 336 or any(v != 1 for v in common_pairs.values()):
        raise ValueError("common parameter rows are not 48 cells x 7 params")
    return out


def dedupe_compatibility(rows):
    counts = Counter()
    for row in rows:
        for field in COMPAT_TEXT_FIELDS:
            value = row[field]
            if len(value) >= SHARED_MIN_LEN:
                counts[value] += 1
    shared = {v for v, n in counts.items() if n >= SHARED_MIN_COUNT}
    assert SHARED_REF_PREFIX not in shared
    definitions = {}
    refs = {}
    for row in rows:
        for field in COMPAT_TEXT_FIELDS:
            value = row[field]
            if value in shared and value not in refs:
                code = "D%04d" % (len(definitions) + 1)
                definitions[code] = value
                refs[value] = SHARED_REF_PREFIX + code
    for row in rows:
        for field in COMPAT_TEXT_FIELDS:
            value = row[field]
            if value in refs:
                row[field] = refs[value]
    return definitions


def compact_enum(enum_obj):
    if not enum_obj:
        return None
    return {
        "id_to_label": enum_obj.get("id_to_label"),
        "labels": enum_obj.get("raw_tokens"),
        "contiguous_from_zero": enum_obj.get("contiguous_from_zero"),
        "raw_list": enum_obj.get("raw_list_enum"),
    }


def build_native(archive):
    src = read_json(archive / "CC_NATIVE_ATTRIBUTES.json")
    nodes_out = {}
    current = registry.get_registry()
    native_targets = []
    for renderer in current.evidence_ids():
        info = current.native_export(renderer)
        native_targets.append((info["node_type"], info["attribute_count"]))
    expected_counts = dict(native_targets)
    for name, _expected_count in native_targets:
        node = src["nodes"][name]
        inv = node["attribute_inventory"]
        details = inv["all_attributes_details"]
        roles = node["role_classification"]
        if len(details) != expected_counts[name]:
            raise ValueError("unexpected attribute count for %s: %d" % (name, len(details)))
        attrs = {}
        for attr in sorted(details):
            d = details[attr]
            role = roles.get(attr, {})
            enum_obj = compact_enum(d.get("enum"))
            attrs[attr] = {
                "query_type": d["attribute_query_type"],
                "getattr_type": d["getattr_type"],
                "flags": {
                    "is_inherited_base": d["is_inherited_base"],
                    "is_swatch_control": d["is_swatch_control"],
                    "readable": d["readable"],
                    "writable": d["writable"],
                    "connectable": d["connectable"],
                    "keyable": d["keyable"],
                    "hidden": d["hidden"],
                    "used_as_color": d["used_as_color"],
                    "used_as_filename": d["used_as_filename"],
                    "multi": d["multi"],
                    "storable": d["storable"],
                    "internal": d["internal"],
                },
                "default_declared": d["list_default"],
                "default_effective": d["fresh_value"],
                "default_mismatch": bool(d["fresh_equals_list_default"] is False),
                "range": {
                    "hard_min": d["hard_min"],
                    "hard_max": d["hard_max"],
                    "soft_min": d["soft_min"],
                    "soft_max": d["soft_max"],
                },
                "enum": enum_obj,
                "parent": d["parent"],
                "children": d["children"],
                "role": role.get("role"),
                "config_references": role.get("config_references", []),
            }
        switch_groups = {}
        for group, value in node["mode_tests"]["mode_switch_attributes"].items():
            if isinstance(value, dict) and "attribute" in value:
                switch_groups[group] = [value["attribute"]]
            elif isinstance(value, dict):
                switch_groups[group] = sorted(value.keys())
            else:
                switch_groups[group] = [group]
        flat_switches = sorted(x for names in switch_groups.values() for x in names)
        config_cmp = node["config_comparison"]
        nodes_out[name] = {
            "node_type": node["node_type"],
            "plugin": node["plugin"],
            "plugin_version_observed": node["plugin_version_observed"],
            "config_file": os.path.basename(node["config_file_relative"]),
            "attribute_count": inv["count_total"],
            "type_counts": inv["type_counts"],
            "inherited_base_attributes": inv["inherited_base_attributes"],
            "mode_switch_groups": switch_groups,
            "mode_switch_attributes": flat_switches,
            "mode_combination_count": len(node["mode_tests"]["mode_combinations"]),
            "config_contract": {
                "declared_renderer": config_cmp.get("declared_renderer"),
                "declared_input": config_cmp.get("declared_input"),
                "declared_output": config_cmp.get("declared_output"),
                "declared_target_modes": config_cmp.get("declared_target_modes"),
            },
            "attributes": attrs,
        }
    env = src.get("environment", {})
    plugins = {}
    for plugin, info in env.get("plugins", {}).items():
        plugins[plugin] = {"loaded": info.get("loaded"), "version": info.get("version")}
    out = {
        "schema": "maya_cc_native_registry_v1",
        "source_schema": src.get("schema"),
        "baseline_commit": src.get("baseline_commit"),
        "source_generated_utc": src.get("generated_utc"),
        "maya_version": env.get("maya_version"),
        "maya_api_version": env.get("maya_api_version"),
        "plugins": plugins,
        "evidence_policy": "Maya native attribute metadata/readback only; no render or pixel evidence; readback-response probes are DG/getAttr readback only.",
        "enum_parsing_note": "Maya listEnum uses label=id tokens for non-contiguous IDs and increments IDs for following bare labels.",
        "common_parameters_config": src.get("common_parameters_config"),
        "nodes": nodes_out,
    }
    return out


def build_production(archive):
    rescore = read_csv(archive / "rescore/out/link_dataset_metrics.csv")
    prod = [
        r
        for r in rescore
        if r["source_group"] == "production"
        and r["link_variant"] == "production"
        and r["source_plan_status"] == "planned_ok"
    ]
    by_link = {}
    for r in prod:
        by_link.setdefault(r["link_id"], {})[r["dataset"]] = r
    if len(by_link) != 152:
        raise ValueError("expected 152 planned_ok production links, got %d" % len(by_link))
    failures = {r["link_id"]: r for r in read_csv(archive / "audit48/failures.csv")}
    if len(failures) != 48:
        raise ValueError("expected 48 audit48 failures, got %d" % len(failures))
    datasets = ["colorchecker", "validation_regular", "hdr", "negative"]
    out = []
    for link_id in sorted(by_link):
        ds = by_link[link_id]
        if sorted(ds.keys()) != sorted(datasets):
            raise ValueError("unexpected datasets for %s: %r" % (link_id, list(ds.keys())))
        base = ds["colorchecker"]
        vals = {}
        flags = {}
        for name in datasets:
            row = ds[name]
            if row["eval_status"] != "ok":
                raise ValueError("non-ok eval_status for %s/%s" % (link_id, name))
            raw = row["max_abs_error"]
            ok = float(raw) <= THRESHOLD
            if (row["pass"] == "true") != ok:
                raise ValueError("pass flag mismatch for %s/%s" % (link_id, name))
            vals[name] = raw
            flags[name] = ok
        both = flags["colorchecker"] and flags["validation_regular"]
        fail = failures.get(link_id)
        if both and fail is not None:
            raise ValueError("audit48 failure marked passing in rescore: %s" % link_id)
        if not both and fail is None:
            raise ValueError("rescore failure missing from audit48 failures: %s" % link_id)
        for name, key in (
            ("colorchecker", "cc_max_abs_error"),
            ("validation_regular", "reg_max_abs_error"),
            ("hdr", "hdr_max_abs_error"),
            ("negative", "neg_max_abs_error"),
        ):
            if fail is not None and float(fail[key]) != float(vals[name]):
                raise ValueError("audit48 maxAE mismatch for %s/%s" % (link_id, name))
        rec = {
            "link_id": link_id,
            "pair_id": base["pair_id"],
            "direction": base["direction"],
            "source_renderer": base["source_renderer"],
            "source_id": base["source_id"],
            "source_mode": base["source_mode_link"],
            "source_attrs_json": base["source_attrs_json"],
            "target_renderer": base["target_renderer"],
            "target_id": base["target_id"],
            "target_mode": base["target_mode_link"],
            "target_attrs_json": base["target_attrs_json"],
            "common_params": base["common_json"],
            "threshold": "0.05",
            "colorchecker_max_abs_error": vals["colorchecker"],
            "colorchecker_pass_0p05": "yes" if flags["colorchecker"] else "no",
            "validation_regular_max_abs_error": vals["validation_regular"],
            "validation_regular_pass_0p05": "yes" if flags["validation_regular"] else "no",
            "hdr_max_abs_error": vals["hdr"],
            "hdr_pass_0p05": "yes" if flags["hdr"] else "no",
            "negative_max_abs_error": vals["negative"],
            "negative_pass_0p05": "yes" if flags["negative"] else "no",
            "both_cc_and_reg_pass_0p05": "yes" if both else "no",
            "outcome": "pass" if both else "fail",
            "cause_code": fail["cause_code"] if fail else "",
            "cause_class": fail["cause_class"] if fail else "",
            "contract_class": fail["contract_class"] if fail else "",
            "cause": sanitize(fail["cause"]) if fail else "",
            "trigger_values": sanitize(fail["trigger_values"]) if fail else "",
            "alt_control": sanitize(fail["alt_control"]) if fail else "",
            "alt_cc_max_abs_error": fail["alt_cc_max_abs_error"] if fail else "",
            "alt_reg_max_abs_error": fail["alt_reg_max_abs_error"] if fail else "",
            "alt_hdr_max_abs_error": fail["alt_hdr_max_abs_error"] if fail else "",
            "alt_neg_max_abs_error": fail["alt_neg_max_abs_error"] if fail else "",
            "proposed_option": sanitize(fail["proposed_option"]) if fail else "",
        }
        out.append(rec)
    passed = sum(1 for r in out if r["outcome"] == "pass")
    if passed != 104 or len(out) != 152:
        raise ValueError("expected 104/152 production passes, got %d/%d" % (passed, len(out)))
    if set(failures.keys()) != {r["link_id"] for r in out if r["outcome"] == "fail"}:
        raise ValueError("audit48 failure set does not match production failures")
    return out


def build_caveats(archive, production_rows, definitions):
    counts = Counter(
        (r["cause_code"], r["cause_class"], r["contract_class"])
        for r in production_rows
        if r["cause_code"]
    )
    cause_text = ", ".join(
        "%s %d" % (code, sum(v for (c, _, _), v in counts.items() if c == code))
        for code in ("rs_legacy_hsl_level", "negative_offset_clamp", "negative_gain_clamp", "contrast_negative_clamp", "contrast_clamp_marginal_tolerance")
    )
    return {
        "schema": "maya_cc_lab_evidence_caveats_v1",
        "primary_scope": "Authoritative primary rescore: 111 accepted clean tags = campaign 71 + arnold 24 + closing 10 + quality_exact_fit 6; 3928 link-dataset rows = 3751 scored (1499 pass, 2252 fail) + 176 unsupported_input + 1 missing_source_case; link_summary_rows 1114; failed/nonaccepted manifest entries and invalid/quarantined tags never approved.",
        "legacy_scope": "Legacy pre-rescore scope (superseded, audit only): 107 tags (accepted_non_arnold 73 + arnold clean 24 + closing 10), 4016 rows = 3928 primary + 88 legacy rsrisk fit rows, scored 3337 pass 1359 fail 1978 non_scored 679; quarantined Arnold clean manifest entries and excluded 4 campaign accepted tags under stricter gate; not used for primary labels.",
        "qc_gate_ambiguous": "QC gate discrepancy marked ambiguous: cm_h_transfer_rs_e5ebd8_c01, cm_h_production_rs_10768b_c01, cm_n_production_rs_300a00_c01, cm_pr_fix5_rs_reg_612281_c01 were accepted by campaign manifest/QC and primary rescore but quarantined by legacy stricter local spatial std >0.001 gate (max_std 0.001690423/0.004228485/0.002536771/0.001689598; soft_rows_above_0p001 1/2/2/1, all under dataset gates); both scope labels preserved, ambiguity explicit; failed tags never approved.",
        "non_scored_neutral": "unsupported_input and missing_source_case rows are non-scored and never count as pass or fail.",
        "exact_match_diagnostic": "exact_match rows are fit-parameter diagnostic candidates only, never production acceptance.",
        "direct_gain_level_only": "Modebridge direct-mode gain supplement: controlled native matched level-only scalar gain/level probes for 10 blocked mode cells, levels 0.5,1,1.25,2,4 x 4 datasets (colorchecker, validation_regular, hdr, negative), 20 rows/cell, matched_readback_verified=true, accepted QC tags only; extra hue90/sat0p7 probe rows excluded; NOT production conversion, does not change config blocked status, no Arnold, no clipping, not extended to other controls; some level cases measured fail.",
        "extra_control_unmodeled": "Source extra control/attribute is not modeled/mapped by conversion config; conversion links score common parameters only, not extras, so no conversion pass/fail is fabricated; native behavior evidence is separate and not conversion acceptance.",
        "target_only_capability": "Target-only native capability row, not a source-target link cell; no conversion pass/fail; consult target mode status and evidence.",
        "outside_verified_generic": "Outside verified envelope/untested: negative or NaN values, out-of-envelope values, nonuniform RGB on broadcast targets, missing/unmatched mode configs, zero or inverse singularities.",
        "codes": {
            "A": "PRIMARY: authoritative primary rescore scope (see primary_scope)",
            "B": "LEGACY_SUPERSEDED: legacy pre-rescore scope preserved for audit only, not primary labels (see legacy_scope)",
            "C": "QC_AMBIGUOUS: four tags primary accepted but legacy quarantined; ambiguity explicit (see qc_gate_ambiguous)",
            "D": "NONSCORE_NEUTRAL: non-scored rows never pass/fail (see non_scored_neutral)",
            "E": "EXACT_DIAG: exact_match rows diagnostic only (see exact_match_diagnostic)",
            "F": "DIRECT_GAIN_LEVEL_ONLY_NOT_PRODUCTION: modebridge controlled native level-only gain/level supplement, not production conversion (see direct_gain_level_only)",
            "G": "EXTRA_UNMODELED: extra source control unmodeled/unscored (see extra_control_unmodeled)",
            "H": "TARGET_ONLY: target-only capability, not link cell (see target_only_capability)",
        },
        "definition_refs": {
            "prefix": SHARED_REF_PREFIX,
            "format": "ref:D####",
            "resolve_in": "caveats.json definitions[code]",
            "rule": "compatibility.csv text cells containing ref:D#### resolve to the complete archived text stored once in definitions; repeated values with length >= %d and occurrence >= %d are deduplicated, all other cells carry complete inline text. No arbitrary truncation." % (SHARED_MIN_LEN, SHARED_MIN_COUNT),
            "fields": COMPAT_TEXT_FIELDS,
        },
        "definitions": definitions,
        "production_audit": "Production planned_ok audit: 152 unique production links = 608 link-dataset rows, all eval_status=ok; threshold <=0.05 inclusive on unrounded linear ACEScg mean_rgb MaxAE; colorchecker+validation_regular both pass 104, fail 48; fail causes: %s; see data/production.csv." % cause_text,
    }


def build_manifest(archive, out_dir, summary):
    inputs = []
    for rel in INPUT_FILES:
        path = archive / rel
        inputs.append(
            {
                "path": rel.replace(os.sep, "/"),
                "bytes": path.stat().st_size,
                "sha256": sha256_file(path),
            }
        )
    outputs = []
    for name in ("mapping.csv", "compatibility.csv", "native.json", "production.csv", "caveats.json"):
        path = out_dir / name
        rec = {
            "path": "data/" + name,
            "bytes": path.stat().st_size,
            "sha256": sha256_file(path),
        }
        if name in summary:
            rec.update(summary[name])
        outputs.append(rec)
    return {
        "schema": "maya_cc_lab_evidence_manifest_v1",
        "baseline_commit": BASELINE,
        "archive_read_only": "Read-only historical archive; relative paths and hashes of authoritative inputs are listed below.",
        "export_notes": "Curated exports preserve complete archived text (no sentence/number slicing or trailing ellipsis cutoffs); archive path prefixes are normalized; repeated long compatibility values are stored once in caveats.json.definitions and referenced as ref:D####.",
        "reproduce": "python -B tools/export_evidence.py --archive <archive-path> --out <output-dir>",
        "inputs": inputs,
        "outputs": outputs,
    }


def export(archive, out_dir):
    archive = Path(archive)
    out_dir = Path(out_dir)
    if not archive.is_dir():
        raise SystemExit("archive directory not found: %s" % archive)
    try:
        out_resolved = out_dir.resolve()
        archive_resolved = archive.resolve()
        if out_resolved == archive_resolved or archive_resolved in out_resolved.parents:
            raise SystemExit("refusing to write inside the read-only archive")
    except OSError:
        pass
    mapping = build_mapping(archive)
    compatibility = build_compatibility(archive)
    definitions = dedupe_compatibility(compatibility)
    native = build_native(archive)
    production = build_production(archive)
    caveats = build_caveats(archive, production, definitions)
    out_dir.mkdir(parents=True, exist_ok=True)
    write_csv(out_dir / "mapping.csv", mapping)
    write_csv(out_dir / "compatibility.csv", compatibility)
    write_json(out_dir / "native.json", native)
    write_csv(out_dir / "production.csv", production)
    write_json(out_dir / "caveats.json", caveats)
    summary = {
        "mapping.csv": {"rows": len(mapping)},
        "compatibility.csv": {
            "rows": len(compatibility),
            "common_parameter": sum(1 for r in compatibility if r["row_kind"] == "common_parameter"),
            "source_extra_control": sum(1 for r in compatibility if r["row_kind"] == "source_extra_control"),
            "target_only_capability": sum(1 for r in compatibility if r["row_kind"] == "target_only_capability"),
            "definitions": len(definitions),
        },
        "native.json": {
            "nodes": len(native["nodes"]),
            "attributes": sum(len(v["attributes"]) for v in native["nodes"].values()),
        },
        "production.csv": {
            "rows": len(production),
            "pass_both_cc_and_reg": sum(1 for r in production if r["outcome"] == "pass"),
            "fail": sum(1 for r in production if r["outcome"] == "fail"),
        },
        "caveats.json": {
            "codes": len(caveats["codes"]),
            "definitions": len(caveats["definitions"]),
        },
    }
    manifest = build_manifest(archive, out_dir, summary)
    write_json(out_dir / "manifest.json", manifest)
    return summary


def main(argv=None):
    parser = argparse.ArgumentParser(description="Export curated Maya CC evidence datasets from the read-only archive.")
    parser.add_argument("--archive", default=".local/archive", help="read-only archive directory (default: .local/archive)")
    parser.add_argument("--out", default="outputs/export", help="output directory (default: outputs/export)")
    parser.add_argument("--renderman", action="store_true",
                        help="also write the independent RenderMan validation export (renderman_validation.json + manifest) without modifying historical 5-file output or manifest")
    args = parser.parse_args(argv)
    summary = export(args.archive, args.out)
    if args.renderman:
        from cc_lab.renderman_validation import (
            RendermanValidationError, write_evidence_export)
        try:
            summary["renderman_validation"] = write_evidence_export(args.out)
        except RendermanValidationError as exc:
            raise SystemExit("renderman validation export failed: %s" % exc)
    print("EXPORT_OK " + json.dumps(summary, sort_keys=True))


if __name__ == "__main__":
    main()
