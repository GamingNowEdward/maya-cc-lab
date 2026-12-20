import csv
import hashlib
import json
import re
import unittest
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"
THRESHOLD = 0.05
# Channel notation such as R/G/B is not a path; R/<archive-dir> and opencode/ are forbidden.
FORBIDDEN = re.compile(r"opencode/|\bR/(?!G/B\b)|[A-Za-z]:[\\/]|/Users/|/home/|morgan", re.I)
REF_RE = re.compile(r"^ref:(D\d{4,})$")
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


def load_csv(name):
    with open(DATA / name, encoding="utf-8", newline="") as f:
        return list(csv.DictReader(f))


def load_json(name):
    with open(DATA / name, encoding="utf-8") as f:
        return json.load(f)


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def iter_strings(obj, where="root"):
    if isinstance(obj, str):
        yield where, obj
    elif isinstance(obj, dict):
        for key, value in obj.items():
            yield from iter_strings(value, "%s.%s" % (where, key))
    elif isinstance(obj, list):
        for i, value in enumerate(obj):
            yield from iter_strings(value, "%s[%d]" % (where, i))


class TestCuratedEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mapping = load_csv("mapping.csv")
        cls.compat = load_csv("compatibility.csv")
        cls.production = load_csv("production.csv")
        cls.native = load_json("native.json")
        cls.caveats = load_json("caveats.json")
        cls.manifest = load_json("manifest.json")
        cls.definitions = cls.caveats["definitions"]

    def resolve(self, value):
        if isinstance(value, str) and value.startswith("ref:"):
            match = REF_RE.match(value)
            self.assertIsNotNone(match, "malformed shared-definition ref: %r" % value)
            code = match.group(1)
            self.assertIn(code, self.definitions, "missing shared definition %s" % code)
            return self.definitions[code]
        return value

    def assertNoForbiddenPaths(self, rows, resolve_text=False):
        for i, row in enumerate(rows):
            for key, value in row.items():
                text = self.resolve(value) if resolve_text and key in COMPAT_TEXT_FIELDS else str(value)
                self.assertIsNone(FORBIDDEN.search(text), "forbidden path pattern at row %d col %s" % (i, key))

    def assertNoEllipsisCutoff(self, value, where):
        text = str(value)
        self.assertFalse(text.rstrip().endswith("..."), "trailing ellipsis cutoff at %s" % where)
        self.assertFalse(text.rstrip().endswith("\u2026"), "trailing ellipsis cutoff at %s" % where)
        for match in re.finditer(r"\.\.\.", text):
            self.assertGreater(match.start(), 0, "unexpected ellipsis at %s: %r" % (where, text[:120]))
            self.assertEqual(
                text[match.start() - 1 : match.end() + 1],
                "(...)",
                "non-formula ellipsis at %s: %r" % (where, text[max(0, match.start() - 40) : match.end() + 40]),
            )

    def test_mapping_shape_and_coverage(self):
        rows = self.mapping
        self.assertEqual(len(rows), 48)
        self.assertEqual(len({r["mapping_id"] for r in rows}), 48)
        pairs = {(r["source_renderer"], r["source_mode"], r["target_renderer"], r["target_mode"]) for r in rows}
        self.assertEqual(len(pairs), 48)
        self.assertEqual(
            Counter(r["direction"] for r in rows),
            Counter(
                {
                    "arnold_to_redshift": 4,
                    "arnold_to_vray": 4,
                    "redshift_to_arnold": 4,
                    "redshift_to_vray": 16,
                    "vray_to_arnold": 4,
                    "vray_to_redshift": 16,
                }
            ),
        )
        self.assertTrue(all(r["mapping_id"].startswith("MAP") for r in rows))
        self.assertNoForbiddenPaths(rows)
        for r in rows:
            for key in (
                "applicability_class",
                "formulas_conditions_and_boundaries",
                "pair_triple_interactions_order",
                "native_mode_semantics_source",
                "native_mode_semantics_target",
                "recommended_action",
                "evidence_level_primary",
                "evidence_caveats",
            ):
                self.assertTrue(r[key].strip(), "empty %s for %s" % (key, r["mapping_id"]))
            self.assertIn("111 accepted clean tags", r["evidence_caveats"])
            self.assertIn("QC gate ambiguous", r["evidence_caveats"])
            self.assertIn("legacy pre-rescore scope superseded", r["evidence_caveats"])
            self.assertIn("non_scored rows never pass/fail", r["evidence_caveats"])
            self.assertIn("primary_rescore_rows", r)
            # Complete interaction witness text is retained instead of stripped.
            self.assertIn("roundtrip/detour witness", r["pair_triple_interactions_order"])

    def test_mapping_modebridge_supplement(self):
        mb = [r for r in self.mapping if r["modebridge_supplement"] == "yes"]
        self.assertEqual(len(mb), 10)
        expected = {
            "MAP013_redshift_default__TO__vray_advanced_printer",
            "MAP022_redshift_xsi__TO__vray_advanced_fstops",
            "MAP023_redshift_xsi__TO__vray_advanced_printer",
            "MAP027_redshift_both__TO__vray_advanced_fstops",
            "MAP028_redshift_both__TO__vray_advanced_printer",
            "MAP042_vray_advanced_fstops__TO__redshift_xsi",
            "MAP043_vray_advanced_fstops__TO__redshift_both",
            "MAP045_vray_advanced_printer__TO__redshift_default",
            "MAP047_vray_advanced_printer__TO__redshift_xsi",
            "MAP048_vray_advanced_printer__TO__redshift_both",
        }
        self.assertEqual({r["mapping_id"] for r in mb}, expected)
        self.assertTrue(all(r["primary_rescore_rows"] == "0" for r in mb))
        for r in mb:
            self.assertEqual(r["modebridge_matched_readback_verified"], "true")
            self.assertIn(r["modebridge_level_only_pass"] + "/" + r["modebridge_level_only_total"], {"3/20", "14/20"})
            self.assertTrue(r["modebridge_levels_tested"])
            self.assertTrue(r["modebridge_datasets_tested"])
            self.assertTrue(r["modebridge_by_level"])
            self.assertIn("NOT production conversion", r["evidence_caveats"])
            self.assertIn("level-only", r["evidence_caveats"])
            self.assertIn("excluded", r["evidence_caveats"])
        non_mb = [r for r in self.mapping if r["modebridge_supplement"] == "no"]
        self.assertEqual(len(non_mb), 38)
        self.assertTrue(all(r["modebridge_level_only_pass"] == "" for r in non_mb))
        # Rescore cells cover all directed pairs with primary metrics (38 cells have rows; 10 supplemented cells have zero rows).
        self.assertEqual(sum(1 for r in self.mapping if int(r["primary_rescore_rows"]) > 0), 38)

    def test_compatibility_shape_and_row_kinds(self):
        rows = self.compat
        self.assertEqual(len(rows), 790)
        self.assertEqual(len({r["compat_id"] for r in rows}), 790)
        self.assertEqual([r["compat_id"] for r in rows], ["C%04d" % i for i in range(1, 791)])
        self.assertEqual(
            Counter(r["row_kind"] for r in rows),
            Counter({"common_parameter": 336, "source_extra_control": 435, "target_only_capability": 19}),
        )
        common = [r for r in rows if r["row_kind"] == "common_parameter"]
        combos = Counter((r["direction"], r["source_mode"], r["target_mode"], r["parameter_or_control"]) for r in common)
        self.assertEqual(len(combos), 336)
        self.assertTrue(all(v == 1 for v in combos.values()))
        self.assertEqual(
            set(r["parameter_or_control"] for r in common),
            {"gain", "offset", "gamma", "contrast", "contrast_pivot", "saturation", "hue"},
        )
        self.assertNoForbiddenPaths(rows)

    def test_compatibility_formulas_guards_evidence(self):
        valid_codes = set(self.caveats["codes"].keys())
        rows = self.compat
        resolved_rows = [{key: self.resolve(value) for key, value in row.items()} for row in rows]
        self.assertNoForbiddenPaths(resolved_rows)
        for r in resolved_rows:
            for key in COMPAT_TEXT_FIELDS:
                self.assertTrue(str(r[key]).strip(), "empty %s for %s" % (key, r["compat_id"]))
                self.assertIsNone(FORBIDDEN.search(r[key]), "forbidden path pattern for %s %s" % (r["compat_id"], key))
                self.assertNoEllipsisCutoff(r[key], "%s.%s" % (r["compat_id"], key))
                self.assertNotRegex(r[key], r"\bfor g\b")
            codes = set(r["caveat_codes"].split(";"))
            self.assertTrue(codes <= valid_codes, "unknown caveat code for %s: %r" % (r["compat_id"], codes))
            self.assertTrue({"A", "B", "C", "D", "E"} <= codes)
            self.assertTrue(r["formula_and_conditions"].strip())
            self.assertTrue(r["boundaries_short"].strip())
            if r["row_kind"] == "source_extra_control":
                self.assertIn("G", codes)
                self.assertNotIn("H", codes)
            if r["row_kind"] == "target_only_capability":
                self.assertIn("H", codes)
                self.assertNotIn("G", codes)
        by_id = {r["compat_id"]: r for r in resolved_rows}
        # Complete archived field text: previously truncated tails must remain.
        c0001 = by_id["C0001"]
        self.assertTrue(c0001["target_formula"].endswith("(103/130 >0.05)"))
        self.assertTrue(c0001["guards_and_rejection_reasons"].endswith("printer unsupported"))
        self.assertTrue(c0001["valid_range_short"].endswith("see rejection_reasons and empirical missing labels"))
        self.assertTrue(c0001["recommended_action_short"].endswith("flag VR derived gamma gain folding."))
        self.assertIn("clean_alpha_arnold_vr_rs; primary_rescore_param_rows=144 scored=88", c0001["evidence_short"])
        self.assertIn("dra/nra fitted 31/36 & 35/36", c0001["measured_errors_short"])
        self.assertIn("single_param_worst=FAIL maxAE=127.0001", c0001["empirical_scoring_short"])
        # Extra-control target_formula keeps parenthetical semantics instead of regex-stripping them.
        c0337 = by_id["C0337"]
        self.assertIn("(Standard clamp vs Advanced preclamp)", c0337["target_formula"])
        self.assertTrue(c0337["target_formula"].endswith("RS none."))
        self.assertIn("TARGET_SIDE:", c0337["formula_and_conditions"])
        # Channel notation R/G/B must survive path sanitization; formula ellipsis is preserved.
        adv = by_id["C0538"]
        self.assertIn("per-channel substage for R/G/B:", adv["source_formula"])
        self.assertIn("per-channel substage for R/G/B:", adv["formula_and_conditions"])
        self.assertIn("max(curve(...),0)", by_id["C0544"]["source_formula"])
        max_len = {
            "source_formula": max(len(r["source_formula"]) for r in resolved_rows),
            "target_formula": max(len(r["target_formula"]) for r in resolved_rows),
            "formula_and_conditions": max(len(r["formula_and_conditions"]) for r in resolved_rows),
            "boundaries_short": max(len(r["boundaries_short"]) for r in resolved_rows),
            "guards_and_rejection_reasons": max(len(r["guards_and_rejection_reasons"]) for r in resolved_rows),
            "valid_range_short": max(len(r["valid_range_short"]) for r in resolved_rows),
            "evidence_short": max(len(r["evidence_short"]) for r in resolved_rows),
            "empirical_scoring_short": max(len(r["empirical_scoring_short"]) for r in resolved_rows),
            "measured_errors_short": max(len(r["measured_errors_short"]) for r in resolved_rows),
            "recommended_action_short": max(len(r["recommended_action_short"]) for r in resolved_rows),
        }
        self.assertGreater(max_len["source_formula"], 600)
        self.assertGreater(max_len["target_formula"], 600)
        self.assertGreater(max_len["formula_and_conditions"], 800)
        self.assertGreater(max_len["boundaries_short"], 500)
        self.assertGreater(max_len["guards_and_rejection_reasons"], 550)
        self.assertGreater(max_len["valid_range_short"], 1400)
        self.assertGreater(max_len["evidence_short"], 500)
        self.assertGreater(max_len["empirical_scoring_short"], 1000)
        self.assertGreater(max_len["measured_errors_short"], 1000)
        self.assertGreater(max_len["recommended_action_short"], 350)
        # Direct-mode gain supplement attaches only to the 10 modebridge gain rows.
        gain_supp = [
            r
            for r in resolved_rows
            if r["row_kind"] == "common_parameter"
            and r["parameter_or_control"] == "gain"
            and "direct_mode_gain_supplement" in r["evidence_short"]
        ]
        self.assertEqual(len(gain_supp), 10)
        self.assertTrue(all("F" in r["caveat_codes"].split(";") for r in gain_supp))
        self.assertTrue(all("direct_mode_gain_supplement_level_only_pass" in r["evidence_short"] for r in gain_supp))
        extra_gain = [
            r
            for r in resolved_rows
            if r["row_kind"] == "common_parameter"
            and r["parameter_or_control"] == "gain"
            and r["direction"] == "arnold_to_redshift"
        ]
        self.assertEqual(len(extra_gain), 4)
        self.assertTrue(all("primary_rescore_param_rows=" in r["evidence_short"] for r in extra_gain))
        # Shared-definition refs only appear in text fields and all definitions are used.
        for raw in self.compat:
            refs = [key for key, value in raw.items() if value.startswith("ref:")]
            self.assertTrue(set(refs) <= set(COMPAT_TEXT_FIELDS), "ref outside text fields in %s" % raw["compat_id"])
        self.assertEqual(set(self.definitions.keys()), {m.group(1) for m in (REF_RE.match(v) for row in self.compat for v in row.values()) if m})

    def test_no_truncated_fields_across_exports(self):
        # Mapping and production fields must not end in arbitrary ellipses or contain non-formula ellipses.
        for name, rows in (("mapping.csv", self.mapping), ("compatibility.csv", self.compat), ("production.csv", self.production)):
            for i, row in enumerate(rows):
                for key, value in row.items():
                    resolved = self.resolve(value) if name == "compatibility.csv" and key in COMPAT_TEXT_FIELDS else value
                    where = "%s[%d].%s" % (name, i, key)
                    self.assertNoEllipsisCutoff(resolved, where)
                    self.assertIsNone(FORBIDDEN.search(str(resolved)), "forbidden path pattern at %s" % where)
        for name, obj in (
            ("native.json", self.native),
            ("caveats.json", self.caveats),
            ("manifest.json", self.manifest),
        ):
            for where, value in iter_strings(obj, name):
                self.assertNoEllipsisCutoff(value, where)
                self.assertIsNone(FORBIDDEN.search(value), "forbidden path pattern at %s" % where)
        # Shared definitions are complete standalone text, prefixed explicitly, and non-empty.
        self.assertGreater(len(self.definitions), 0)
        for code, text in self.definitions.items():
            self.assertIsInstance(text, str)
            self.assertTrue(text.strip(), "empty shared definition %s" % code)
            self.assertNotIn("\n", text)
            self.assertNoEllipsisCutoff(text, "definitions.%s" % code)
            self.assertIsNone(FORBIDDEN.search(text), "forbidden path pattern in definition %s" % code)
        # Previously clipped fields now carry full-length values, not truncated 90-300 char summaries.
        for field, minimum in (
            ("target_formula", 600),
            ("guards_and_rejection_reasons", 550),
            ("valid_range_short", 1400),
            ("recommended_action_short", 350),
            ("evidence_short", 500),
            ("measured_errors_short", 1000),
        ):
            values = [self.resolve(r[field]) for r in self.compat]
            self.assertGreater(max(len(v) for v in values), minimum, field)
            self.assertTrue(all(v.strip() for v in values), field)
        self.assertFalse(any(str(v).endswith("...") for r in self.mapping for v in r.values()))
        self.assertFalse(any(str(v).endswith("...") for r in self.production for v in r.values()))

    def test_native_registry_complete(self):
        n = self.native
        self.assertEqual(n["baseline_commit"], "ee28f4c")
        self.assertEqual(n["schema"], "maya_cc_native_registry_v1")
        self.assertEqual(set(n["nodes"].keys()), {"aiColorCorrect", "RedshiftColorCorrection", "VRayColorCorrection"})
        expected_counts = {"aiColorCorrect": 40, "RedshiftColorCorrection": 24, "VRayColorCorrection": 58}
        for name, node in n["nodes"].items():
            self.assertEqual(node["attribute_count"], expected_counts[name])
            self.assertEqual(len(node["attributes"]), expected_counts[name])
            self.assertTrue(node["plugin"])
            self.assertTrue(node["plugin_version_observed"])
            self.assertTrue(node["config_file"])
            for attr, rec in node["attributes"].items():
                self.assertEqual(set(rec.keys()), {
                    "query_type", "getattr_type", "flags", "default_declared", "default_effective",
                    "default_mismatch", "range", "enum", "parent", "children", "role", "config_references",
                })
                self.assertTrue(rec["query_type"])
                self.assertTrue(rec["getattr_type"])
                self.assertTrue(rec["role"])
                for flag in ("readable", "writable", "connectable", "keyable", "hidden", "is_inherited_base"):
                    self.assertIn(flag, rec["flags"])
                self.assertEqual(set(rec["range"].keys()), {"hard_min", "hard_max", "soft_min", "soft_max"})
        # Mode switches and documented default mismatches/effective-vs-declared values.
        rs = n["nodes"]["RedshiftColorCorrection"]
        self.assertEqual(rs["mode_switch_attributes"], ["updatedMode", "xsiMode"])
        self.assertEqual(rs["attributes"]["updatedMode"]["default_declared"], 0.0)
        self.assertIs(rs["attributes"]["updatedMode"]["default_effective"], True)
        self.assertTrue(rs["attributes"]["updatedMode"]["default_mismatch"])
        self.assertFalse(rs["attributes"]["xsiMode"]["default_effective"])
        self.assertFalse(rs["attributes"]["xsiMode"]["default_mismatch"])
        self.assertEqual(rs["attributes"]["gamma"]["range"], {"hard_min": 0.0, "hard_max": 100.0, "soft_min": 0.0, "soft_max": 4.0})
        self.assertEqual(rs["attributes"]["hue"]["range"]["hard_max"], 360.0)
        ai = n["nodes"]["aiColorCorrect"]
        self.assertEqual(ai["mode_switch_attributes"], [])
        self.assertAlmostEqual(ai["attributes"]["contrastPivot"]["default_effective"], 0.18000000715255737)
        self.assertFalse(ai["attributes"]["contrastPivot"]["flags"]["keyable"])
        vr = n["nodes"]["VRayColorCorrection"]
        self.assertEqual(vr["mode_switch_attributes"], ["adv_exposure_mode", "adv_use_blue", "adv_use_green", "adv_use_red", "lightness_mode"])
        self.assertEqual(vr["mode_switch_groups"]["rgb_flags"], ["adv_use_blue", "adv_use_green", "adv_use_red"])
        self.assertTrue(vr["attributes"]["outColor"]["default_mismatch"])
        self.assertEqual(vr["attributes"]["outColor"]["default_effective"], [0.0, 0.0, 0.0])
        self.assertEqual(vr["attributes"]["outColor"]["default_declared"], [0.5, 0.5, 0.5])
        self.assertEqual(vr["attributes"]["rewire_red"]["enum"]["id_to_label"]["10"], "Zero")
        self.assertFalse(vr["attributes"]["outColor"]["flags"]["writable"])
        # No local user/absolute paths in portable registry.
        raw = json.dumps(n, ensure_ascii=False)
        self.assertIsNone(FORBIDDEN.search(raw))

    def test_production_audit_counts_and_causes(self):
        rows = self.production
        self.assertEqual(len(rows), 152)
        self.assertEqual(len({r["link_id"] for r in rows}), 152)
        self.assertEqual(
            Counter(r["direction"] for r in rows),
            Counter(
                {
                    "arnold->redshift": 14,
                    "arnold->vray": 38,
                    "redshift->arnold": 23,
                    "redshift->vray": 18,
                    "vray->arnold": 45,
                    "vray->redshift": 14,
                }
            ),
        )
        self.assertEqual(Counter(r["outcome"] for r in rows), Counter({"pass": 104, "fail": 48}))
        self.assertTrue(all(r["threshold"] == "0.05" for r in rows))
        self.assertNoForbiddenPaths(rows)
        for r in rows:
            cc = float(r["colorchecker_max_abs_error"])
            reg = float(r["validation_regular_max_abs_error"])
            hdr = float(r["hdr_max_abs_error"])
            neg = float(r["negative_max_abs_error"])
            for val in (cc, reg, hdr, neg):
                self.assertTrue(val >= 0.0)
            self.assertEqual(r["colorchecker_pass_0p05"], "yes" if cc <= THRESHOLD else "no")
            self.assertEqual(r["validation_regular_pass_0p05"], "yes" if reg <= THRESHOLD else "no")
            self.assertEqual(r["hdr_pass_0p05"], "yes" if hdr <= THRESHOLD else "no")
            self.assertEqual(r["negative_pass_0p05"], "yes" if neg <= THRESHOLD else "no")
            both = cc <= THRESHOLD and reg <= THRESHOLD
            self.assertEqual(r["both_cc_and_reg_pass_0p05"], "yes" if both else "no")
            self.assertEqual(r["outcome"], "pass" if both else "fail")
            if both:
                self.assertEqual(r["cause_code"], "")
                self.assertEqual(r["cause"], "")
            else:
                self.assertTrue(r["cause_code"])
                self.assertTrue(r["cause_class"])
                self.assertTrue(r["contract_class"])
                self.assertTrue(r["cause"])
        self.assertEqual(Counter(r["colorchecker_pass_0p05"] for r in rows), Counter({"yes": 111, "no": 41}))
        self.assertEqual(Counter(r["validation_regular_pass_0p05"] for r in rows), Counter({"yes": 104, "no": 48}))
        self.assertEqual(Counter(r["hdr_pass_0p05"] for r in rows), Counter({"yes": 93, "no": 59}))
        self.assertEqual(Counter(r["negative_pass_0p05"] for r in rows), Counter({"yes": 13, "no": 139}))
        fails = [r for r in rows if r["outcome"] == "fail"]
        self.assertEqual(
            Counter(r["cause_code"] for r in fails),
            Counter(
                {
                    "rs_legacy_hsl_level": 24,
                    "negative_offset_clamp": 8,
                    "negative_gain_clamp": 6,
                    "contrast_negative_clamp": 6,
                    "contrast_clamp_marginal_tolerance": 4,
                }
            ),
        )
        # Float32 marginal-tolerance cases exceed 0.05 strictly and remain failures.
        marginal = [r for r in fails if r["cause_code"] == "contrast_clamp_marginal_tolerance"]
        self.assertEqual(len(marginal), 4)
        for r in marginal:
            self.assertGreater(float(r["validation_regular_max_abs_error"]), THRESHOLD)
            self.assertEqual(r["colorchecker_pass_0p05"], "yes")

    def test_caveats_legend_and_manifest(self):
        self.assertEqual(self.caveats["schema"], "maya_cc_lab_evidence_caveats_v1")
        for code in ("A", "B", "C", "D", "E", "F", "G", "H"):
            self.assertIn(code, self.caveats["codes"])
        self.assertIn("104", self.caveats["production_audit"])
        self.assertIn("48", self.caveats["production_audit"])
        self.assertEqual(self.caveats["definition_refs"]["prefix"], "ref:")
        self.assertEqual(self.caveats["definition_refs"]["format"], "ref:D####")
        self.assertEqual(set(self.caveats["definition_refs"]["fields"]), set(COMPAT_TEXT_FIELDS))
        self.assertEqual(self.manifest["baseline_commit"], "ee28f4c")
        self.assertEqual(self.manifest["schema"], "maya_cc_lab_evidence_manifest_v1")
        self.assertIn("complete", self.manifest["export_notes"])
        self.assertIn("ref:D####", self.manifest["export_notes"])
        input_paths = [x["path"] for x in self.manifest["inputs"]]
        self.assertEqual(
            input_paths,
            [
                "CC_MAPPING_MATRIX.csv",
                "CC_PARAMETER_COMPATIBILITY.csv",
                "CC_NATIVE_ATTRIBUTES.json",
                "rescore/out/link_dataset_metrics.csv",
                "audit48/failures.csv",
            ],
        )
        for rec in self.manifest["inputs"] + self.manifest["outputs"]:
            self.assertRegex(rec["sha256"], r"^[0-9a-f]{64}$")
            self.assertFalse(Path(rec["path"]).is_absolute())
            self.assertNotIn("\\", rec["path"])
        outputs = {Path(x["path"]).name: x for x in self.manifest["outputs"]}
        self.assertEqual(set(outputs), {"mapping.csv", "compatibility.csv", "native.json", "production.csv", "caveats.json"})
        for name, rec in outputs.items():
            path = DATA / name
            self.assertEqual(sha256(path), rec["sha256"], "manifest hash mismatch for %s" % name)
            self.assertEqual(path.stat().st_size, rec["bytes"])
        self.assertEqual(outputs["mapping.csv"]["rows"], 48)
        self.assertEqual(outputs["compatibility.csv"]["rows"], 790)
        self.assertEqual(outputs["compatibility.csv"]["definitions"], len(self.definitions))
        self.assertEqual(outputs["native.json"]["attributes"], 122)
        self.assertEqual(outputs["production.csv"]["rows"], 152)
        self.assertEqual(outputs["production.csv"]["pass_both_cc_and_reg"], 104)
        self.assertEqual(outputs["production.csv"]["fail"], 48)
        self.assertEqual(outputs["caveats.json"]["codes"], 8)
        self.assertEqual(outputs["caveats.json"]["definitions"], len(self.definitions))
        raw = json.dumps(self.manifest, ensure_ascii=False) + json.dumps(self.caveats, ensure_ascii=False)
        self.assertIsNone(FORBIDDEN.search(raw))


if __name__ == "__main__":
    unittest.main()
