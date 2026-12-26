"""Tests for cc_lab.models forward models (unittest; skip only if numpy is absent)."""

from __future__ import annotations

import json
import unittest
from pathlib import Path

try:
    import numpy as np
except ImportError:  # pragma: no cover - exercised only without numpy
    np = None

if np is not None:
    from cc_lab.models import SUPPORTED_RENDERERS, predict
    from cc_lab.models import arnold as arnold_model
    from cc_lab.models import redshift as redshift_model
    from cc_lab.models import renderman as renderman_model
    from cc_lab.models import vray as vray_model

REFERENCE_PATH = Path(__file__).resolve().parent.parent / "cc_lab" / "models" / "reference_cases.json"


@unittest.skipIf(np is None, "numpy is unavailable")
class ModelTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(REFERENCE_PATH, "r", encoding="utf-8") as fh:
            cls.reference = json.load(fh)
        cls.cases_by_renderer = {name: [] for name in SUPPORTED_RENDERERS}
        for case in cls.reference["cases"]:
            cls.cases_by_renderer[case["renderer"]].append(case)

    def test_reference_fixture_is_populated_for_all_renderers(self):
        self.assertEqual(tuple(self.cases_by_renderer),
                         ("arnold", "redshift", "vray", "renderman"))
        for name in SUPPORTED_RENDERERS:
            cases = self.cases_by_renderer[name]
            self.assertGreaterEqual(len(cases), 10, name)
            sources = {c["source"] for c in cases}
            if name == "renderman":
                self.assertIn("renderman_maya2027_semantics", sources, name)
                self.assertIn("renderman_maya2027_masks", sources, name)
            else:
                self.assertIn("holdout_validation_regular", sources, name)
            for case in cases:
                self.assertGreaterEqual(len(case["samples"]), 2, case["case_id"])
                self.assertGreater(case["tolerance"], 0.0)

    def test_reference_cases_match_accepted_data_within_known_tolerances(self):
        checked = 0
        for name in SUPPORTED_RENDERERS:
            for case in self.cases_by_renderer[name]:
                with self.subTest(renderer=name, case=case["case_id"]):
                    inputs = np.array([s["input"] for s in case["samples"]], dtype=np.float64)
                    observed = np.array([s["observed"] for s in case["samples"]], dtype=np.float64)
                    pred = predict(name, inputs, case["attrs"])
                    self.assertEqual(pred.shape, inputs.shape)
                    self.assertEqual(pred.dtype, np.float64)
                    max_err = float(np.max(np.abs(pred - observed)))
                    self.assertLessEqual(
                        max_err,
                        case["tolerance"] + 1e-12,
                        "%s/%s max error %.6g exceeds tolerance %.6g"
                        % (name, case["case_id"], max_err, case["tolerance"]),
                    )
                    checked += 1
        self.assertGreaterEqual(checked, 40)

    def test_public_api_shapes_and_renderer_validation(self):
        rgb = [[0.2, 0.4, 0.6]]
        for name in SUPPORTED_RENDERERS:
            out_batch = predict(name, rgb)
            self.assertEqual(out_batch.shape, (1, 3))
            self.assertEqual(out_batch.dtype, np.float64)
            out_single = predict(name, [0.2, 0.4, 0.6])
            self.assertEqual(out_single.shape, (1, 3))
            np.testing.assert_array_equal(out_batch, out_single)
            out_upper = predict(name.upper(), rgb)
            np.testing.assert_array_equal(out_batch, out_upper)
            out_padded = predict("  %s  " % name.upper(), rgb)
            np.testing.assert_array_equal(out_batch, out_padded)
            out_empty = predict(name, np.zeros((0, 3), dtype=np.float64))
            self.assertEqual(out_empty.shape, (0, 3))
            with self.assertRaises(ValueError):
                predict(name, np.zeros((4, 2)))
            with self.assertRaises(ValueError):
                predict(name, np.zeros((2, 2, 3)))
            with self.assertRaises(ValueError):
                predict(name, [0.1, 0.2])
            with self.assertRaises(TypeError):
                predict(name, rgb, attrs=[("a", 1)])
            base = predict(name, rgb, {})
            ignored = predict(name, rgb, {"not_a_supported_attribute": 123})
            np.testing.assert_array_equal(base, ignored)
        with self.assertRaises(ValueError):
            predict("unknown", rgb)
        with self.assertRaises(ValueError):
            predict(None, rgb)
        # alpha is a V-Ray-only extension for rewire Alpha codes.
        with self.assertRaises(ValueError):
            predict("arnold", rgb, {}, alpha=1.0)
        with self.assertRaises(ValueError):
            predict("redshift", rgb, {}, alpha=1.0)
        with self.assertRaises(ValueError):
            predict("renderman", rgb, {}, alpha=1.0)

    def test_arnold_stage_order_and_semantics(self):
        p = lambda rgb, attrs: predict("arnold", np.array([rgb], dtype=float), attrs)
        # Contrast without output clamp, default pivot 0.18.
        np.testing.assert_allclose(p([1, 0, 0], {"contrast": 3.0}), [[2.64, -0.36, -0.36]], atol=1e-12)
        # Hue is in turns; +0.25 turns maps red to [0.5, 1, 0].
        np.testing.assert_allclose(p([1, 0, 0], {"hueShift": 0.25}), [[0.5, 1.0, 0.0]], atol=1e-12)
        np.testing.assert_allclose(p([1, 0, 0], {"hueShift": 1.0}), [[1.0, 0.0, 0.0]], atol=1e-12)
        # Gamma acts only on positive channels; non-positive values pass through.
        np.testing.assert_allclose(p([-0.1, 0.0, 0.25], {"gamma": 2.0}), [[-0.1, 0.0, 0.5]], atol=1e-12)
        # HSV saturation clamps to [0, 1] and uses V=max, not HSL.
        np.testing.assert_allclose(p([0, 0, 1], {"saturation": 2.0}), [[0.0, 0.0, 1.0]], atol=1e-12)
        np.testing.assert_allclose(p([1, 0, 0], {"saturation": 0.5}), [[1.0, 0.5, 0.5]], atol=1e-12)
        np.testing.assert_allclose(p([0.25, 0.5, 0.75], {"saturation": 0.0}), [[0.75, 0.75, 0.75]], atol=1e-12)
        # Gain = 2**exposure * multiply, then additive add, then optional mask.
        np.testing.assert_allclose(
            p([0.2, 0.3, 0.4], {"exposure": 2.0, "multiply": [2.0, 0.5, 0.0]}),
            [[1.6, 0.6, 0.0]], atol=1e-12,
        )
        np.testing.assert_allclose(p([0.2, 0.3, 0.4], {"add": [-0.25, 0.5, 0.75]}), [[-0.05, 0.8, 1.15]], atol=1e-12)
        # Mask interpolates from the raw input (before invert).
        np.testing.assert_allclose(
            p([0.2, 0.3, 0.4], {"invert": True, "mask": 0.0}), [[0.2, 0.3, 0.4]], atol=1e-12
        )
        np.testing.assert_allclose(
            p([0.2, 0.3, 0.4], {"invert": True, "mask": 0.25}),
            [[0.75 * 0.2 + 0.25 * 0.8, 0.75 * 0.3 + 0.25 * 0.7, 0.75 * 0.4 + 0.25 * 0.6]],
            atol=1e-12,
        )
        # Contrast=0 forces the pivot; pivot=0 and pivot=1 are accepted.
        np.testing.assert_allclose(p([0.2, 0.3, 0.4], {"contrast": 0.0}), [[0.18] * 3], atol=1e-12)
        np.testing.assert_allclose(p([1, 0, 0], {"contrast": 2.0, "contrastPivot": 1.0}), [[1, -1, -1]], atol=1e-12)
        # Saturation precedes hue: an in-gamut case is order-invariant, but
        # stress/negative evidence shows the clamping order (covered by fixture case stress_arnold_24).
        # Alpha attributes are accepted but do not affect RGB.
        alpha_attrs = {
            "invertAlpha": True,
            "alphaIsLuminance": True,
            "alphaMultiply": 0.5,
            "alphaAdd": -0.25,
        }
        base = p([0.2, 0.3, 0.4], {})
        np.testing.assert_array_equal(p([0.2, 0.3, 0.4], alpha_attrs), base)
        with self.assertRaises(ValueError):
            p([0.2, 0.3, 0.4], {"gamma": 0.0})
        with self.assertRaises(TypeError):
            p([0.2, 0.3, 0.4], {"invert": 1})
        with self.assertRaises(ValueError):
            p([0.2, 0.3, 0.4], {"multiply": [1.0, 2.0]})

    def test_redshift_modes_quantization_and_limits(self):
        def p(rgb, attrs):
            return predict("redshift", np.array([rgb], dtype=float), attrs)

        # Defaults equal the explicit updated/neutral attribute set.
        rgb = [0.25, 0.5, 0.75]
        default = p(rgb, {})
        np.testing.assert_array_equal(
            default,
            p(rgb, {"xsiMode": False, "updatedMode": True, "level": 1.0, "gamma": 1.0,
                    "contrast": 0.5, "saturation": 1.0, "hue": 0.0}),
        )
        # Updated saturation=0 anchors at V=max; legacy anchors HSL and multiplies S/L.
        np.testing.assert_allclose(p([0.25, 0.5, 0.75], {"saturation": 0.0}), [[0.75001125, 0.75004125, 0.75001125]], atol=1e-12)
        np.testing.assert_allclose(
            p([0.25, 0.5, 0.75], {"updatedMode": False, "saturation": 0.0}),
            [[0.5000075, 0.5000275, 0.5000075]], atol=1e-12,
        )
        # Negative inputs are taken by absolute value before gamma/contrast.
        np.testing.assert_allclose(p([-0.25, 0.5, 0.75], {"level": 1.0}), p([0.25, 0.5, 0.75], {}), atol=0.0)
        # xsiMode is dormant in the smooth model (updated and non-pathological legacy).
        np.testing.assert_array_equal(p(rgb, {"updatedMode": True}), p(rgb, {"updatedMode": True, "xsiMode": True}))
        legacy = {"updatedMode": False, "level": 1.5, "gamma": 2.0, "contrast": 0.4, "saturation": 0.5, "hue": 30.0}
        legacy_xsi = dict(legacy, xsiMode=True)
        np.testing.assert_array_equal(p(rgb, legacy), p(rgb, legacy_xsi))
        # IEEE binary16 input/output rounding plus measured output channel gain.
        np.testing.assert_allclose(p([0.5, 0.5, 0.5], {}), [[0.5000075, 0.5000275, 0.5000075]], atol=1e-12)
        np.testing.assert_allclose(p([0.5002, 0.5002, 0.5002], {}), p([0.5, 0.5, 0.5], {}), atol=0.0)
        np.testing.assert_allclose(
            p([0.5003, 0.5003, 0.5003], {}),
            [[0.50048828125 * 1.000015, 0.50048828125 * 1.000055, 0.50048828125 * 1.000015]],
            atol=1e-12,
        )
        # Rec.709 luma cap scales all channels after quantization/gain.
        capped = p([8.0, 8.0, 8.0], {"level": 8.0})
        luma = capped @ np.array([0.2126, 0.7152, 0.0722])
        self.assertAlmostEqual(float(luma[0]), 21.113, places=12)
        self.assertTrue(np.all(capped > 21.11) and np.all(capped < 21.115))
        # Updated near-neutral collapse (S < 1/64 before hue) removes tiny chroma.
        collapsed = p([0.5, 0.499, 0.5], {"hue": 120.0})
        self.assertLess(float(np.max(collapsed) - np.min(collapsed)), 3e-5)
        colored = p([0.9, 0.5, 0.9], {"hue": 120.0})
        self.assertGreater(float(np.max(colored) - np.min(colored)), 0.1)
        # Legacy clips to [0,1] before HSL; updated does not pre-clip HDR values.
        hdr_legacy = p([4.0, 4.0, 4.0], {"updatedMode": False, "level": 1.0})
        hdr_updated = p([4.0, 4.0, 4.0], {"updatedMode": True, "level": 1.0})
        np.testing.assert_allclose(hdr_legacy, [[1.000015, 1.000055, 1.000015]], atol=1e-12)
        np.testing.assert_allclose(hdr_updated, [[4.00006, 4.00022, 4.00006]], atol=1e-9)
        # Contrast curve endpoints/floors (c=0 special, c=1 uses effective 1-1e-5).
        x = np.array([0.0, 0.25, 0.5, 0.75, 1.0])
        np.testing.assert_allclose(redshift_model.contrast_scalar(x, 0.0), [0.0, 0.5, 0.5, 0.5, 1.0], atol=0.0)
        np.testing.assert_allclose(redshift_model.contrast_scalar(x, 0.5), x, atol=1e-15)
        near_one = redshift_model.contrast_scalar(np.array([0.49, 0.51]), 1.0 - redshift_model.CONTRAST_EPS)
        self.assertTrue(near_one[0] < 0.01 and near_one[1] > 0.99)
        self.assertAlmostEqual(float(redshift_model.quantize_binary16(70000.0)), 65504.0)
        with self.assertRaises(ValueError):
            p(rgb, {"gamma": 0.0})
        with self.assertRaises(TypeError):
            p(rgb, {"level": "1.0"})

    def test_vray_modes_gate_offsets_powers_and_alpha(self):
        def p(rgb, attrs, alpha=None):
            return predict("vray", np.array([rgb], dtype=float), attrs, alpha=alpha)

        rgb = [0.25, 0.5, 0.75]
        # Positive neutral defaults preserve RGB (Standard, plus_one saturation=0).
        np.testing.assert_allclose(p(rgb, {}), [rgb], atol=1e-15)
        np.testing.assert_allclose(p(rgb, {}), p(rgb, vray_model.DEFAULTS), atol=1e-15)
        # Standard ignores all advanced attributes; advanced ignores Standard contrast/brightness.
        std = {"lightness_mode": 0, "brightness": 0.1, "contrast": 1.2, "saturation": 0.2}
        std_adv = dict(std, adv_exposure_mode=2, adv_brightness=3.0, adv_offset=0.5, adv_contrast=2.0,
                       adv_printer_lights_per=10.0, adv_use_red=True, adv_rgb_offset=[0.2, 0.0, 0.0])
        np.testing.assert_array_equal(p(rgb, std), p(rgb, std_adv))
        adv = {"lightness_mode": 1, "adv_exposure_mode": 1, "adv_brightness": 2.0}
        adv_std = dict(adv, brightness=0.5, contrast=1.5)
        np.testing.assert_array_equal(p(rgb, adv), p(rgb, adv_std))
        # Standard: z = 0.5 + (y - 0.5) * contrast + brightness, final clamp only at 0.
        np.testing.assert_allclose(p(rgb, {"brightness": -0.25, "contrast": 1.5}), [[0.0, 0.25, 0.625]], atol=1e-15)
        # Negative mid gate forces FLOOR=-1e-4 before plain additive brightness.
        np.testing.assert_allclose(p([-0.5, -0.5, -0.5], {"brightness": 0.0002}), [[0.0001] * 3], atol=1e-15)
        np.testing.assert_allclose(p([-0.5, -0.5, -0.5], {"brightness": 0.0}), [[0.0] * 3], atol=1e-15)
        # Rewire enum: One/Zero/invert/monochrome and negative gate with hue/saturation.
        np.testing.assert_allclose(p([0.2, 0.3, 0.4], {"rewire_red": 10, "rewire_green": 9, "rewire_blue": 8}),
                                   [[0.0, 1.0, 0.3]], atol=1e-15)
        # Rewire code 4 (Redinv) maps red to 1-R; beyond 1.0 the negative mid gates to 0.
        np.testing.assert_allclose(p([0.75, 0.0, 0.0], {"rewire_red": 4}), [[0.25, 0.0, 0.0]], atol=1e-15)
        np.testing.assert_allclose(p([1.5, 0.0, 0.0], {"rewire_red": 4}), [[0.0, 0.0, 0.0]], atol=1e-15)
        # Gain, F-Stop and Printer Lights exposure modes.
        np.testing.assert_allclose(p([0.2, 0.3, 0.4], {"lightness_mode": 1, "adv_brightness": 2.0}),
                                   [[0.4, 0.6, 0.8]], atol=1e-15)
        np.testing.assert_allclose(p([0.2, 0.3, 0.4], {"lightness_mode": 1, "adv_exposure_mode": 1, "adv_brightness": 2.0}),
                                   [[0.8, 1.2, 1.6]], atol=1e-12)
        np.testing.assert_allclose(p([0.2, 0.3, 0.4], {"lightness_mode": 1, "adv_exposure_mode": 2,
                                                       "adv_brightness": 2.0, "adv_printer_lights_per": 10.0}),
                                   [[20.0, 30.0, 40.0]], atol=1e-12)
        np.testing.assert_allclose(p([0.2, 0.3, 0.4], {"lightness_mode": 1, "adv_exposure_mode": 2,
                                                       "adv_brightness": 1.0, "adv_printer_lights_per": 0.0}),
                                   [[0.0, 0.0, 0.0]], atol=0.0)
        # Curve: base * (v/base) ** (1/contrast); negative value with integer exponent
        # becomes positive (contrast 0.5 -> exponent 2), non-integer exponent is NaN->0.
        np.testing.assert_allclose(p([-0.5, -0.5, -0.5], {"lightness_mode": 1, "adv_contrast": 0.5, "adv_offset": 0.25}),
                                   [[0.25000001] * 3], atol=1e-15)
        np.testing.assert_allclose(p([-0.5, -0.5, -0.5], {"lightness_mode": 1, "adv_contrast": 3.0, "adv_offset": 0.5}),
                                   [[0.0] * 3], atol=0.0)
        # Plain global offset happens before per-channel stage; per-channel offsets are plain too.
        out = p([0.0, 0.0, 0.0], {"lightness_mode": 1, "adv_offset": 0.2, "adv_use_red": True,
                                  "adv_rgb_brightness": [2.0, 1.0, 1.0], "adv_rgb_offset": [0.1, 0.0, 0.0]})
        np.testing.assert_allclose(out, [[0.5, 0.2, 0.2]], atol=1e-15)
        # Hue and tint (unbounded HSV rotation, direct linear hue interpolation).
        np.testing.assert_allclose(p([1.0, 0.0, 0.0], {"hue_shift": 120.0}), [[0.0, 1.0, 0.0]], atol=1e-15)
        tint = p([1.0, 0.0, 0.0], {"hue_tint": [0.0, 0.0, 1.0], "tint_strength": 1.0})
        np.testing.assert_allclose(tint, [[0.0, 0.0, 1.0]], atol=1e-15)
        half_tint = p([1.0, 0.0, 0.0], {"hue_tint": [0.0, 0.0, 1.0], "tint_strength": 0.5})
        np.testing.assert_allclose(half_tint, [[0.0, 1.0, 0.0]], atol=1e-15)
        # Rewire Alpha: implicit Rec.601 luma when alpha is omitted, explicit alpha when given.
        alpha_attrs = {"rewire_red": 3, "rewire_green": 3, "rewire_blue": 3}
        np.testing.assert_allclose(p([0.2, 0.4, 0.6], alpha_attrs), [[0.362] * 3], atol=1e-15)
        np.testing.assert_allclose(p([0.2, 0.4, 0.6], alpha_attrs, alpha=1.0), [[1.0] * 3], atol=1e-15)
        np.testing.assert_allclose(p([0.2, 0.4, 0.6], alpha_attrs, alpha=0.25), [[0.25] * 3], atol=1e-15)
        np.testing.assert_allclose(p([0.2, 0.4, 0.6], {"rewire_red": 7, "rewire_green": 7, "rewire_blue": 7}, alpha=0.25),
                                   [[0.75] * 3], atol=1e-15)
        # Per-channel curves, F-Stop/Printer units, invalid domains.
        self.assertEqual(vray_model.exposure_factor(2.0, 0, 10.0), 2.0)
        self.assertEqual(vray_model.exposure_factor(3.0, 1, 10.0), 8.0)
        self.assertEqual(vray_model.exposure_factor(2.0, 2, 10.0), 100.0)
        self.assertEqual(vray_model.exposure_factor(2.0, 2, 0.0), 0.0)
        self.assertEqual(vray_model.exposure_factor(3.0, 2, -2.0), -8.0)
        with self.assertRaises(ValueError):
            vray_model.exposure_factor(0.5, 2, -2.0)
        with self.assertRaises(ValueError):
            vray_model.exposure_factor(1.0, 3, 10.0)
        np.testing.assert_allclose(vray_model.curve(np.array([0.0, 4.0]), 2.0, 0.5), [0.0, 8.0], atol=1e-15)
        self.assertTrue(np.isnan(vray_model.curve(np.array([-1.0]), 1.0, 3.0)[0]))
        with self.assertRaises(ValueError):
            vray_model.curve(1.0, 0.0, 1.0)
        with self.assertRaises(ValueError):
            vray_model.curve(1.0, 1.0, 0.0)
        with self.assertRaises(ValueError):
            p(rgb, {"rewire_red": 11})
        with self.assertRaises(ValueError):
            p(rgb, {"lightness_mode": 1, "adv_exposure_mode": 4})
        with self.assertRaises(ValueError):
            p(rgb, {"lightness_mode": 1, "adv_base": 0.0, "adv_contrast": 2.0})
        with self.assertRaises(ValueError):
            p(rgb, {"lightness_mode": 1, "adv_use_red": True, "adv_use_green": True, "adv_use_blue": True,
                    "adv_rgb_contrast": [1.0, 2.0, 1.0], "adv_rgb_base": [1.0, -1.0, 1.0]})

    def test_renderman_stages_masks_and_limits(self):
        def p(rgb, attrs):
            return predict("renderman", np.array([rgb], dtype=float), attrs)

        rgb = [0.2, 0.3, 0.4]
        # Neutral defaults are identity and match the explicit neutral spec.
        np.testing.assert_allclose(p(rgb, {}), [rgb], atol=1e-15)
        neutral = {
            "inputMask": 1.0, "invertMask": False, "mixMask": 1.0,
            "inputMin": [0.0, 0.0, 0.0], "inputMax": [1.0, 1.0, 1.0],
            "gamma": [1.0, 1.0, 1.0], "contrast": [0.0, 0.0, 0.0],
            "contrastPivot": [0.5, 0.5, 0.5], "rgbGain": [1.0, 1.0, 1.0],
            "hsv": [0.0, 1.0, 1.0], "exposure": 0.0,
            "outputMin": [0.0, 0.0, 0.0], "outputMax": [1.0, 1.0, 1.0],
            "clampOutput": False, "clampMin": [0.0, 0.0, 0.0],
            "clampMax": [1.0, 1.0, 1.0],
        }
        np.testing.assert_allclose(p(rgb, neutral), [rgb], atol=1e-15)
        # Per-channel input range and gamma; gamma <= 0 follows max(g,1e-5).
        np.testing.assert_allclose(
            p([0.2, 0.4, 0.6], {"inputMin": [0.1, 0.0, 0.0],
                                "inputMax": [0.5, 1.0, 1.0]}),
            [[0.25, 0.4, 0.6]], atol=1e-15)
        np.testing.assert_allclose(p([0.25, 0.0, 0.04], {"gamma": 2.0}),
                                   [[0.5, 0.0, 0.2]], atol=1e-15)
        np.testing.assert_allclose(
            p([0.25, 0.0, 0.04], {"gamma": [2.0, 4.0, 1.0]}),
            [[0.5, 0.0, 0.04]], atol=1e-15)
        np.testing.assert_allclose(
            p([0.5, 1.0, 0.0], {"gamma": [0.0, 1.0, 1.0]}),
            [[0.0, 1.0, 0.0]], atol=0.0)
        # Contrast is a per-channel power curve around contrastPivot, not an S-curve.
        contrast_expected = (
            abs(0.28 / 0.2) ** (np.log(0.25) / renderman_model.F_LOGDOTFIVE)
            * 0.2)
        self.assertAlmostEqual(
            float(renderman_model.contrast_scalar(0.28, 0.5, 0.2)),
            float(contrast_expected), places=12)
        self.assertAlmostEqual(
            float(renderman_model.contrast_scalar(0.28003, 0.5, 0.2)),
            0.94230, places=5)
        np.testing.assert_allclose(
            p([0.4, 0.1, 0.2], {"contrast": [0.5, 0.0, -0.5]}),
            [[float(renderman_model.contrast_scalar(0.4, 0.5, 0.5)),
              0.1,
              float(renderman_model.contrast_scalar(0.2, -0.5, 0.5))]],
            atol=1e-15)
        # Gain, HSV hue/saturation/value multipliers with [0,1] S/V clamps,
        # and exposure stops.
        np.testing.assert_allclose(
            p([0.2, 0.3, 0.4], {"rgbGain": [1.2, 0.8, 0.5]}),
            [[0.24, 0.24, 0.2]], atol=1e-15)
        np.testing.assert_allclose(p([1.0, 0.0, 0.0], {"hsv": [0.25, 1.0, 1.0]}),
                                   [[0.5, 1.0, 0.0]], atol=1e-15)
        np.testing.assert_allclose(p([1.0, 0.0, 0.0], {"hsv": [-0.25, 1.0, 1.0]}),
                                   [[0.5, 0.0, 1.0]], atol=1e-15)
        np.testing.assert_allclose(p([1.0, 0.0, 0.0], {"hsv": [0.0, 0.5, 1.0]}),
                                   [[1.0, 0.5, 0.5]], atol=1e-15)
        np.testing.assert_allclose(p([0.5, 0.2, 0.1], {"hsv": [0.0, 1.0, 2.0]}),
                                   [[1.0, 0.4, 0.2]], atol=1e-15)
        np.testing.assert_allclose(p([0.5, 0.25, 0.25], {"hsv": [0.0, 2.0, 1.0]}),
                                   [[0.5, 0.0, 0.0]], atol=1e-15)
        np.testing.assert_allclose(p([0.1, 0.2, 0.3], {"exposure": 1.0}),
                                   [[0.2, 0.4, 0.6]], atol=1e-15)
        np.testing.assert_allclose(p([0.1, 0.2, 0.3], {"exposure": -1.0}),
                                   [[0.05, 0.1, 0.15]], atol=1e-15)
        # Output range then optional clamp.
        np.testing.assert_allclose(
            p([0.25, 0.5, 0.75], {"outputMin": [0.1, 0.0, 0.0],
                                   "outputMax": [1.1, 1.0, 1.0]}),
            [[0.35, 0.5, 0.75]], atol=1e-15)
        np.testing.assert_allclose(
            p([0.2, 0.3, 0.4], {"exposure": 2.0, "clampOutput": True,
                                "clampMin": [0.1, 0.1, 0.1],
                                "clampMax": [0.9, 0.9, 0.9]}),
            [[0.8, 0.9, 0.9]], atol=1e-15)
        np.testing.assert_allclose(
            p([0.2, 0.3, 0.4], {"exposure": 2.0}),
            [[0.8, 1.2, 1.6]], atol=1e-15)
        # Mask mix/invert combine as maskValue * mixMask and blend raw input.
        probe_attrs = {"hsv": [0.0, 0.7, 1.0], "exposure": 1.0}
        corrected = predict("renderman", np.array([rgb]), probe_attrs)[0]
        np.testing.assert_allclose(p(rgb, dict(probe_attrs, mixMask=0.0)),
                                   [rgb], atol=1e-15)
        np.testing.assert_allclose(
            p(rgb, dict(probe_attrs, mixMask=0.5)),
            [0.5 * np.array(rgb) + 0.5 * corrected], atol=1e-15)
        invert_attrs = dict(probe_attrs, inputMask=0.25, invertMask=True,
                            mixMask=0.6)
        np.testing.assert_allclose(
            p(rgb, invert_attrs),
            [np.array(rgb) + 0.45 * (corrected - np.array(rgb))], atol=1e-15)
        mask_attrs = dict(probe_attrs, inputMask=0.25, mixMask=0.6)
        np.testing.assert_allclose(
            p(rgb, mask_attrs),
            [np.array(rgb) + 0.15 * (corrected - np.array(rgb))], atol=1e-15)
        # Zero pivot with non-zero contrast is the measured native
        # division-by-zero edge (returns 0 in that channel); contrast=0 with
        # any pivot still passes through. Unknown keys ignored.
        np.testing.assert_allclose(
            p([0.2, 0.3, 0.4],
              {"contrast": [0.5, 0.0, 0.0],
               "contrastPivot": [0.0, 0.5, 0.5]}),
            [[0.0, 0.3, 0.4]], atol=1e-15)
        np.testing.assert_allclose(
            p([-0.125, 0.5, -0.25],
              {"contrast": [0.5, 0.0, 0.0],
               "contrastPivot": [0.0, 0.5, 0.5]}),
            [[1.0 / 6.0, 0.5, 0.0]], atol=1e-15)
        np.testing.assert_allclose(
            p(rgb, {"contrast": 0.0, "contrastPivot": 0.0}),
            [rgb], atol=0.0)
        # gamma <= 0 overflow on inputs > 1 raises instead of returning NaN.
        with self.assertRaises(ValueError):
            p([2.0, 1.0, 0.5], {"gamma": [-1.0, 0.0, 1.0]})
        np.testing.assert_allclose(
            p([0.5, 0.25, 0.1], {"gamma": [-1.0, 0.0, 1.0]}),
            [[0.0, 0.0, 0.1]], atol=1e-15)
        # texture_transfer saturates to half-float range and rounds to binary16.
        np.testing.assert_allclose(
            renderman_model.texture_transfer([0.4, 0.25, 0.1]),
            [[0.39990234375, 0.25, 0.0999755859375]], atol=0.0)
        np.testing.assert_allclose(
            renderman_model.texture_transfer([
                [70000.0, -70000.0, 1e6],
                [-1e10, 1e10, 65000.0],
                [1e-12, 1e-6, 65504.0],
            ]),
            [[65504.0, -65504.0, 65504.0],
             [-65504.0, 65504.0, 64992.0],
             [0.0, 1.0132789611816406e-06, 65504.0]], atol=0.0)
        self.assertEqual(
            renderman_model.texture_transfer([0.4, 0.25, 0.1]).shape, (1, 3))
        np.testing.assert_array_equal(
            p(rgb, {"unknown_attr": 123}), p(rgb, {}))
        with self.assertRaises(TypeError):
            p(rgb, {"exposure": "1.0"})
        with self.assertRaises(ValueError):
            p(rgb, {"gamma": [1.0, 2.0]})
        with self.assertRaises(ValueError):
            p(rgb, {"gamma": [float("inf"), 1.0, 1.0]})
        with self.assertRaises(ValueError):
            p(rgb, {"exposure": float("nan")})

    def test_cross_renderer_behavior_is_distinct(self):
        rgb = [0.25, 0.5, 0.75]
        a = predict("arnold", rgb, {"saturation": 0.0})
        rz = predict("redshift", rgb, {"saturation": 0.0})
        vr = predict("vray", rgb, {"saturation": 0.0})
        # Arnold and redshift updated sat=0 give HSV V gray; V-Ray neutral sat=0 is identity.
        np.testing.assert_allclose(a, [[0.75] * 3], atol=1e-12)
        np.testing.assert_allclose(rz, [[0.75] * 3], atol=5e-5)
        np.testing.assert_allclose(vr, [rgb], atol=1e-15)


if __name__ == "__main__":
    unittest.main()
