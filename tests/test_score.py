import json
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cc_lab.score import (  # noqa: E402
    ScoreError,
    compute_metrics,
    percentile_linear,
    score_fixture,
    strict_loads,
    validate_fixture,
    validate_observation,
)


class ScoreTests(unittest.TestCase):
    def test_example_fixture_matches_raw_reference(self):
        report = score_fixture(ROOT / "examples" / "saturation.json")
        self.assertEqual(report["schema"], "cc_lab_score_v1")
        self.assertEqual(report["threshold"], 0.05)
        self.assertEqual(report["comparison_count"], 2)
        self.assertFalse(report["all_pass"])
        by_name = {item["name"]: item for item in report["comparisons"]}
        arnold = by_name["arnold_p113_vs_vray_p055"]
        redshift = by_name["redshift_p108_vs_vray_p055"]
        self.assertEqual(arnold["sample_count"], 24)
        self.assertEqual(arnold["channel_count"], 72)
        self.assertEqual(redshift["sample_count"], 24)
        self.assertEqual(arnold["max_abs_error"], 0.18605348382607784)
        self.assertEqual(redshift["max_abs_error"], 0.1861565402568945)
        self.assertEqual(round(arnold["max_abs_error"], 8), 0.18605348)
        self.assertEqual(round(redshift["max_abs_error"], 8), 0.18615654)
        for item in (arnold, redshift):
            self.assertEqual(item["worst_sample_id"], "patch_r2_c3")
            self.assertEqual(item["worst_channel"], 2)
            self.assertEqual(item["worst_channel_name"], "B")
            self.assertEqual(item["worst_abs_error"], item["max_abs_error"])
            self.assertFalse(item["pass"])
            self.assertTrue(item["over_threshold_count"] <= item["sample_count"])
            self.assertTrue(0.0 <= item["channel_fraction_gt_threshold"] <= 1.0)

    def test_metrics_inclusive_threshold_and_fractions(self):
        ref = {
            "a": [0.0, 0.0, 0.0],
            "b": [1.0, 1.0, 1.0],
        }
        cand = {
            "a": [0.05, 0.10, 0.20],
            "b": [1.30, 1.0, 1.0],
        }
        m = compute_metrics(ref, cand, 0.05)
        errors = sorted([0.05, 0.10, 0.20, 0.30000000000000004, 0.0, 0.0])
        self.assertAlmostEqual(m["p95_abs_channel_error"], 0.275)
        self.assertAlmostEqual(m["mae"], sum(errors) / 6)
        self.assertAlmostEqual(
            m["rmse"], math.sqrt(sum(v * v for v in errors) / 6)
        )
        self.assertEqual(m["max_abs_error"], 0.30000000000000004)
        self.assertFalse(m["pass"])
        self.assertEqual(m["over_threshold_count"], 2)
        self.assertEqual(m["over_threshold_ratio"], 1.0)
        self.assertEqual(m["channel_over_threshold_count"], 3)
        self.assertAlmostEqual(m["channel_fraction_gt_threshold"], 3 / 6)
        self.assertEqual(m["worst_sample_id"], "b")
        self.assertEqual(m["worst_channel"], 0)
        boundary = compute_metrics({"s": [0.0, 0.0, 0.0]}, {"s": [0.25, 0.0, 0.0]}, 0.25)
        self.assertTrue(boundary["pass"])
        self.assertEqual(boundary["over_threshold_count"], 0)
        self.assertEqual(boundary["channel_over_threshold_count"], 0)
        inclusive = compute_metrics(ref, cand, 0.35)
        self.assertTrue(inclusive["pass"])
        self.assertEqual(inclusive["over_threshold_count"], 0)
        self.assertEqual(inclusive["channel_over_threshold_count"], 0)
        self.assertEqual(percentile_linear([1.0]), 1.0)
        self.assertAlmostEqual(percentile_linear([0.0, 10.0, 20.0], 0.5), 10.0)
        just_over = compute_metrics({"s": [1.0, 1.0, 1.0]}, {"s": [1.0500000001, 1.0, 1.0]})
        self.assertFalse(just_over["pass"])

    def test_unclamped_values_and_no_bypass_subtraction(self):
        ref = {"s": [2.0, 0.0, 5.0]}
        cand = {"s": [1.90, 0.0, 5.10]}
        m = compute_metrics(ref, cand, 0.05)
        self.assertEqual(m["sample_count"], 1)
        self.assertAlmostEqual(m["max_abs_error"], 0.10)
        self.assertAlmostEqual(m["mae"], 0.20 / 3)
        self.assertFalse(m["pass"])
        self.assertTrue(math.isclose(m["worst_reference_rgb"][0], 2.0))

    def test_strict_malformed_and_finite_checks(self):
        with self.assertRaises(ScoreError):
            strict_loads('{"a": 1, "a": 2}')
        with self.assertRaises(ScoreError):
            strict_loads('{"a": NaN}')
        with self.assertRaises(ScoreError):
            strict_loads('{"a": Infinity}')
        with self.assertRaises(ScoreError):
            strict_loads("{")
        for bad in (
            {"s": [float("inf"), 0.0, 0.0]},
            {"s": [float("nan"), 0.0, 0.0]},
            {"s": [True, 0.0, 0.0]},
            {"s": ["0.1", 0.0, 0.0]},
            {"s": [0.1, 0.0]},
            {"s": [0.1, 0.0, 0.0, 0.0]},
            {},
            {"": [0.0, 0.0, 0.0]},
        ):
            with self.assertRaises(ScoreError):
                validate_observation(bad, "test")
        with self.assertRaises(ScoreError):
            compute_metrics({"a": [0.0, 0.0, 0.0]}, {"b": [0.0, 0.0, 0.0]})
        with self.assertRaises(ScoreError):
            compute_metrics({"a": [0.0, 0.0, 0.0]}, {"a": [0.0, 0.0, 0.0]}, float("nan"))
        with self.assertRaises(ScoreError):
            compute_metrics({"a": [0.0, 0.0, 0.0]}, {"a": [0.0, 0.0, 0.0]}, -1.0)
        fixture = {
            "observations": {"a": {"s": [0.0, 0.0, 0.0]}},
            "comparisons": [{"name": "x", "reference": "a", "candidate": "a"}],
        }
        with self.assertRaises(ScoreError):
            validate_fixture(fixture)
        fixture["comparisons"][0]["candidate"] = "missing"
        with self.assertRaises(ScoreError):
            validate_fixture(fixture)
        fixture["comparisons"][0]["candidate"] = "a"
        fixture["threshold"] = 0.05
        fixture["observations"]["b"] = {"s": [0.01, 0.0, 0.0]}
        fixture["comparisons"][0]["candidate"] = "b"
        fixture["extra"] = 1
        with self.assertRaises(ScoreError):
            validate_fixture(fixture)
        with tempfile.TemporaryDirectory() as tmp:
            bad_path = Path(tmp) / "bad.json"
            bad_path.write_text('{"threshold": NaN}', encoding="utf-8")
            with self.assertRaises(ScoreError):
                score_fixture(bad_path)
            bad_utf = Path(tmp) / "bad_utf.json"
            bad_utf.write_bytes(b"\xff\xfe")
            with self.assertRaises(ScoreError):
                score_fixture(bad_utf)
            missing = Path(tmp) / "missing.json"
            with self.assertRaises(ScoreError):
                score_fixture(missing)

    def test_cli_help_and_example(self):
        help_run = subprocess.run(
            [sys.executable, "-B", "-m", "cc_lab.score", "--help"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(help_run.returncode, 0)
        self.assertIn("usage: python -B -m cc_lab.score", help_run.stdout)
        run = subprocess.run(
            [sys.executable, "-B", "-m", "cc_lab.score", "examples/saturation.json"],
            cwd=ROOT,
            capture_output=True,
            text=True,
        )
        self.assertEqual(run.returncode, 0, run.stderr)
        report = json.loads(run.stdout)
        self.assertEqual(report["comparisons"][0]["max_abs_error"], 0.18605348382607784)
        self.assertEqual(report["comparisons"][1]["max_abs_error"], 0.1861565402568945)
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "bad.json"
            bad.write_text("[1, 2, 3]", encoding="utf-8")
            bad_run = subprocess.run(
                [sys.executable, "-B", "-m", "cc_lab.score", str(bad)],
                cwd=ROOT,
                capture_output=True,
                text=True,
            )
            self.assertEqual(bad_run.returncode, 2)
            self.assertIn("cc_lab.score: error:", bad_run.stderr)
            self.assertEqual(bad_run.stdout, "")


if __name__ == "__main__":
    unittest.main()
