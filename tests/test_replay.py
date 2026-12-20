import csv
import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cc_lab.replay import (  # noqa: E402
    CSV_FIELDS,
    DATASETS,
    REQUIRED_CSV,
    ReplayError,
    SAMPLE_COUNTS,
    _resolve_under_archive,
    replay,
)
from cc_lab.score import compute_metrics  # noqa: E402

PREFIX = "hist/root/pkg/"
ENTRIES = {
    "rs_cc": ("campaign", "redshift", "colorchecker", "accepted", PREFIX + "atlas/results/rs_cc.json", "atlas/results/rs_cc.json"),
    "rs_reg": ("campaign", "redshift", "validation_regular", "accepted", PREFIX + "atlas/results/rs_reg.json", "atlas/results/rs_reg.json"),
    "vr_cc": ("campaign", "vray", "colorchecker", "accepted", PREFIX + "atlas/results/vr_cc.json", "atlas/results/vr_cc.json"),
    "arn_cc": ("arncampaign", "arnold", "colorchecker", "clean", "hist/root/pkg/arncampaign/run1/0/json/arn_cc_cells.json", "arncampaign/run1/0/json/arn_cc_cells.json"),
    "arn_reg": ("arncampaign", "arnold", "validation_regular", "clean", "hist/root/pkg/arncampaign/run1/0/json/arn_reg_cells.json", "arncampaign/run1/0/json/arn_reg_cells.json"),
    "vr_reg": ("closing", "vray", "validation_regular", "accepted", "other/old/pkg/atlas/results/vr_reg.json", "atlas/results/vr_reg.json"),
}
OFFSETS = {
    ("arnold", "colorchecker"): 0.0,
    ("arnold", "validation_regular"): 0.0,
    ("vray", "colorchecker"): 0.01,
    ("vray", "validation_regular"): 0.01,
    ("redshift", "colorchecker"): 0.02,
    ("redshift", "validation_regular"): 0.30,
}


def sample_ids(dataset):
    if dataset == "colorchecker":
        return [f"patch_{i:02d}" for i in range(24)]
    return [f"val_{i:03d}" for i in range(400)]


def base_rgb(dataset, index):
    step = 0.0005 if dataset == "colorchecker" else 0.0001
    return [0.25 + index * step, 0.45 + index * step, 0.65 - index * step]


def samples_for(renderer, dataset, case_id="p001"):
    offset = OFFSETS[(renderer, dataset)]
    out = {}
    for index, sid in enumerate(sample_ids(dataset)):
        rgb = base_rgb(dataset, index)
        out[sid] = [value + offset for value in rgb]
    return out


def write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=True, separators=(",", ":")), encoding="utf-8", newline="\n")


def build_archive(archive):
    archive.mkdir(parents=True)
    shas = {}
    for tag, (manifest_name, renderer, dataset, status, manifest_path, actual_rel) in ENTRIES.items():
        cells = [
            {"case_id": "p001", "sample_id": sid, "mean_rgb": rgb, "finite": True}
            for sid, rgb in samples_for(renderer, dataset).items()
        ]
        if tag == "arn_cc":
            cells.append({"case_id": "bypass", "sample_id": "patch_00", "mean_rgb": [0.0, 0.0, 0.0], "finite": True})
        raw_path = archive / actual_rel
        write_json(
            raw_path,
            {
                "renderer": renderer,
                "dataset_name": dataset,
                "tag": tag,
                "all_finite": True,
                "cells": cells,
            },
        )
        shas[manifest_path] = hashlib.sha256(raw_path.read_bytes()).hexdigest()
    manifests = {name: [] for name in ("campaign", "arncampaign", "closing")}
    for tag, (manifest_name, renderer, dataset, status, manifest_path, _actual) in ENTRIES.items():
        manifests[manifest_name].append(
            {
                "group": "production",
                "renderer": renderer,
                "dataset": dataset,
                "path": manifest_path,
                "tag": tag,
                "status": status,
            }
        )
    manifests["campaign"].append(
        {"group": "production", "renderer": "vray", "dataset": "colorchecker", "path": PREFIX + "missing/failed.json", "tag": "failed_tag", "status": "failed"}
    )
    manifests["arncampaign"].append(
        {"group": "fit", "renderer": "arnold", "dataset": "fit", "path": PREFIX + "missing/fit.json", "tag": "fit_tag", "status": "clean"}
    )
    for name, items in manifests.items():
        write_json(archive / name / "manifest.json", items)
    rows = []
    specs = [
        ("link__arnold_p001_to_vray_p001", "arnold", "vray", "arn_cc", "vr_cc", "arn_reg", "vr_reg"),
        ("link__vray_p001_to_redshift_p001", "vray", "redshift", "vr_cc", "rs_cc", "vr_reg", "rs_reg"),
    ]
    for link_id, sr, tr, s_cc, t_cc, s_reg, t_reg in specs:
        for dataset in DATASETS:
            src_samples = samples_for(sr, dataset)
            tgt_samples = samples_for(tr, dataset)
            metrics = compute_metrics(src_samples, tgt_samples, 0.05)
            ws = metrics["worst_sample_id"]
            abs_diffs = [
                abs(tgt_samples[ws][ch] - src_samples[ws][ch]) for ch in range(3)
            ]
            source_tag = s_cc if dataset == "colorchecker" else s_reg
            target_tag = t_cc if dataset == "colorchecker" else t_reg
            source_path = ENTRIES[source_tag][4]
            target_path = ENTRIES[target_tag][4]
            row = {
                "source_group": "production",
                "direction": f"{sr}->{tr}",
                "link_id": link_id,
                "link_variant": "production",
                "source_plan_status": "planned_ok",
                "issue_reasons": "",
                "source_renderer": sr,
                "source_id": "p001",
                "target_renderer": tr,
                "target_id": "p001",
                "dataset": dataset,
                "dataset_sample_count": str(SAMPLE_COUNTS[dataset]),
                "eval_status": "ok",
                "pass": "true" if metrics["pass"] else "false",
                "threshold": "0.05",
                "max_abs_error": repr(metrics["max_abs_error"]),
                "mae": repr(metrics["mae"]),
                "rmse": repr(metrics["rmse"]),
                "p95_abs_channel_error": repr(metrics["p95_abs_channel_error"]),
                "over_threshold_count": str(metrics["over_threshold_count"]),
                "over_threshold_ratio": repr(metrics["over_threshold_ratio"]),
                "channel_over_threshold_count": str(metrics["channel_over_threshold_count"]),
                "channel_count": str(metrics["channel_count"]),
                "channel_fraction_gt_threshold": repr(metrics["channel_fraction_gt_threshold"]),
                "patch_count": str(metrics["sample_count"]),
                "worst_sample_id": ws,
                "worst_abs_diff_rgb": ";".join(repr(v) for v in abs_diffs),
                "source_files_json": json.dumps([{"path": source_path, "tag": source_tag, "sha256": shas[source_path]}], separators=(",", ":")),
                "target_files_json": json.dumps([{"path": target_path, "tag": target_tag, "sha256": shas[target_path]}], separators=(",", ":")),
            }
            rows.append(row)
    csv_path = archive / "rescore" / "out" / "link_dataset_metrics.csv"
    csv_path.parent.mkdir(parents=True, exist_ok=True)
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=sorted(REQUIRED_CSV), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return archive


def rewrite_csv(archive, mutate):
    path = archive / "rescore" / "out" / "link_dataset_metrics.csv"
    with open(path, encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        fieldnames = reader.fieldnames
        rows = list(reader)
    mutate(rows)
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def mutate_raw(archive, actual_rel, mutate, fix_sha=True):
    raw_path = archive / actual_rel
    payload = json.loads(raw_path.read_text(encoding="utf-8"))
    mutate(payload)
    write_json(raw_path, payload)
    if fix_sha:
        new_sha = hashlib.sha256(raw_path.read_bytes()).hexdigest()
        csv_path = archive / "rescore" / "out" / "link_dataset_metrics.csv"
        with open(csv_path, encoding="utf-8-sig", newline="") as handle:
            rows = list(csv.DictReader(handle))
        for row in rows:
            for field in ("source_files_json", "target_files_json"):
                if actual_rel in row[field]:
                    old = json.loads(row[field])[0]["sha256"]
                    row[field] = row[field].replace(old, new_sha)
        with open(csv_path, "w", encoding="utf-8-sig", newline="") as handle:
            writer = csv.DictWriter(handle, fieldnames=sorted(REQUIRED_CSV), lineterminator="\n")
            writer.writeheader()
            writer.writerows(rows)


class ReplayTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.archive = build_archive(self.tmp / "archive")

    def tearDown(self):
        self._tmp.cleanup()

    def test_replay_recomputes_both_datasets_and_writes_csv(self):
        csv_out = self.tmp / "outputs" / "replay.csv"
        summary = replay(
            self.archive,
            csv_out,
            expected_links=2,
            expected_both_pass=1,
            expected_fail=1,
        )
        self.assertEqual(summary["schema"], "cc_lab_replay_v1")
        self.assertEqual(summary["links"], 2)
        self.assertEqual(summary["both_pass"], 1)
        self.assertEqual(summary["failed_any"], 1)
        self.assertEqual(summary["failed_both"], 0)
        self.assertEqual(summary["reference"]["both_pass"], 1)
        self.assertEqual(summary["reference"]["failed_any"], 1)
        self.assertEqual(summary["reference"]["failed_both"], 0)
        self.assertEqual(summary["delta"]["both_pass"], 0)
        self.assertEqual(summary["delta"]["failed_any"], 0)
        self.assertEqual(summary["delta"]["failed_both"], 0)
        self.assertNotIn("both_fail", summary)
        self.assertEqual(summary["datasets"]["colorchecker"]["pass"], 2)
        self.assertEqual(summary["datasets"]["validation_regular"]["pass"], 1)
        self.assertEqual(set(summary["directions"]), {"arnold->vray", "vray->redshift"})
        self.assertEqual(summary["directions"]["arnold->vray"]["both_pass"], 1)
        self.assertEqual(summary["directions"]["arnold->vray"]["failed_any"], 0)
        self.assertEqual(summary["directions"]["arnold->vray"]["failed_both"], 0)
        self.assertEqual(summary["directions"]["vray->redshift"]["failed_any"], 1)
        self.assertEqual(summary["directions"]["vray->redshift"]["failed_both"], 0)
        self.assertEqual(summary["directions"]["vray->redshift"]["pass"]["colorchecker"], 1)
        self.assertEqual(summary["directions"]["vray->redshift"]["fail"]["validation_regular"], 1)
        self.assertEqual(
            summary["directions"]["vray->redshift"]["reference"]["failed_any"], 1
        )
        self.assertEqual(
            summary["directions"]["vray->redshift"]["reference"]["failed_both"], 0
        )
        for direction in summary["directions"].values():
            self.assertEqual(direction["delta"]["links"], 0)
            self.assertEqual(direction["delta"]["both_pass"], 0)
            self.assertEqual(direction["delta"]["failed_any"], 0)
            self.assertEqual(direction["delta"]["failed_both"], 0)
            self.assertTrue(all(v == 0 for v in direction["delta"]["pass"].values()))
        self.assertEqual(summary["max_metric_abs_delta"]["max_abs_error"], 0.0)
        self.assertTrue(summary["reference_match"])
        self.assertTrue(summary["csv_written"])
        with open(csv_out, encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        self.assertEqual(len(rows), 4)
        self.assertEqual(set(rows[0]), set(CSV_FIELDS))
        self.assertEqual({row["dataset"] for row in rows}, set(DATASETS))

    def test_mixed_pass_fail_regression(self):
        summary = replay(
            self.archive,
            expected_links=2,
            expected_both_pass=1,
            expected_fail=1,
        )
        mixed = summary["directions"]["vray->redshift"]
        self.assertEqual(mixed["pass"], {"colorchecker": 1, "validation_regular": 0})
        self.assertEqual(mixed["fail"], {"colorchecker": 0, "validation_regular": 1})
        self.assertEqual(mixed["both_pass"], 0)
        self.assertEqual(mixed["failed_any"], 1)
        self.assertEqual(mixed["failed_both"], 0)
        self.assertEqual(mixed["reference"]["failed_any"], 1)
        self.assertEqual(mixed["reference"]["failed_both"], 0)
        self.assertEqual(summary["failed_any"], 1)
        self.assertEqual(summary["failed_both"], 0)

    def test_path_normalization_only_under_archive(self):
        root = self.archive.resolve()
        resolved, normalized = _resolve_under_archive(root, ENTRIES["arn_cc"][4])
        self.assertTrue(resolved.is_file())
        self.assertEqual(normalized, ENTRIES["arn_cc"][5])
        for bad in ("../outside.json", "/etc/passwd", "C:/x.json", "a/../b.json", ""):
            with self.assertRaises(ReplayError):
                _resolve_under_archive(root, bad)
        with self.assertRaises(ReplayError):
            _resolve_under_archive(root, "hist/root/pkg/does-not-exist.json")

    def test_absent_and_missing_archive(self):
        with self.assertRaises(ReplayError):
            replay(self.tmp / "no_such_archive")
        (self.archive / "atlas" / "results" / "rs_cc.json").unlink()
        with self.assertRaises(ReplayError):
            replay(self.archive)

    def test_sha_taint_and_wrong_identity_fail_closed(self):
        raw = self.archive / "atlas" / "results" / "rs_cc.json"
        payload = json.loads(raw.read_text(encoding="utf-8"))
        payload["cells"][0]["mean_rgb"][0] += 0.001
        write_json(raw, payload)
        with self.assertRaises(ReplayError):
            replay(self.archive)

        archive2 = build_archive(self.tmp / "archive2")
        mutate_raw(
            archive2,
            "atlas/results/rs_cc.json",
            lambda p: p.__setitem__("renderer", "bogus"),
        )
        with self.assertRaises(ReplayError):
            replay(archive2)

    def test_nonfinite_and_missing_cells_fail_closed(self):
        archive2 = build_archive(self.tmp / "archive2")
        mutate_raw(
            archive2,
            "arncampaign/run1/0/json/arn_reg_cells.json",
            lambda p: p["cells"][0].__setitem__("mean_rgb", [float("nan"), 0.0, 0.0]),
        )
        with self.assertRaises(ReplayError):
            replay(archive2)

        archive3 = build_archive(self.tmp / "archive3")
        mutate_raw(
            archive3,
            "arncampaign/run1/0/json/arn_reg_cells.json",
            lambda p: p["cells"][0].__setitem__("finite", False),
        )
        with self.assertRaises(ReplayError):
            replay(archive3)

        archive4 = build_archive(self.tmp / "archive4")
        mutate_raw(
            archive4,
            "arncampaign/run1/0/json/arn_reg_cells.json",
            lambda p: p["cells"].pop(0),
        )
        with self.assertRaises(ReplayError):
            replay(archive4)

    def test_manifest_taint_duplicates_and_traversal_fail_closed(self):
        campaign = self.archive / "campaign" / "manifest.json"
        items = json.loads(campaign.read_text(encoding="utf-8"))
        for item in items:
            if item["tag"] == "rs_cc":
                item["status"] = "failed"
        write_json(campaign, items)
        with self.assertRaises(ReplayError):
            replay(self.archive)

        archive2 = build_archive(self.tmp / "archive2")
        closing = archive2 / "closing" / "manifest.json"
        items = json.loads(closing.read_text(encoding="utf-8"))
        items.append(dict(items[0]))
        write_json(closing, items)
        with self.assertRaises(ReplayError):
            replay(archive2)

        archive3 = build_archive(self.tmp / "archive3")
        arn = archive3 / "arncampaign" / "manifest.json"
        items = json.loads(arn.read_text(encoding="utf-8"))
        items[0]["path"] = "../outside.json"
        write_json(arn, items)
        with self.assertRaises(ReplayError):
            replay(archive3)

    def test_reference_mismatch_and_missing_rows_fail_closed(self):
        def bump_metric(rows):
            for row in rows:
                if row["dataset"] == "colorchecker":
                    row["max_abs_error"] = repr(float(row["max_abs_error"]) + 0.001)
                    break

        rewrite_csv(self.archive, bump_metric)
        with self.assertRaises(ReplayError):
            replay(self.archive)

        archive2 = build_archive(self.tmp / "archive2")
        rewrite_csv(
            archive2,
            lambda rows: rows.__setitem__(
                slice(None), [r for r in rows if r["dataset"] != "validation_regular"]
            ),
        )
        with self.assertRaises(ReplayError):
            replay(archive2)

    def test_expected_counts_and_csv_archive_guard(self):
        for kwargs in (
            {"expected_links": 3},
            {"expected_both_pass": 2},
            {"expected_fail": 0},
        ):
            with self.assertRaises(ReplayError):
                replay(self.archive, **kwargs)
        target = self.archive / "should_not_exist.csv"
        with self.assertRaises(ReplayError):
            replay(self.archive, target)
        self.assertFalse(target.exists())

    def test_cli_help(self):
        run = subprocess.run(
            [sys.executable, "-B", "-m", "cc_lab.replay", "--help"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(run.returncode, 0)
        self.assertIn("usage: python -B -m cc_lab.replay", run.stdout)


if __name__ == "__main__":
    unittest.main()
