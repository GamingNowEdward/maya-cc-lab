"""Forward models for Maya color-correction nodes used on production faces.

Public API:
    predict(renderer, rgb, attrs=None, *, alpha=None) -> numpy.ndarray (N, 3)

renderer is one of ``arnold`` (aiColorCorrect), ``redshift``
(RedshiftColorCorrection), or ``vray`` (VRayColorCorrection).  ``rgb`` is
scene-linear RGB with shape (N, 3) or a single (3,) color.  Missing attrs take
native defaults; unknown attributes are ignored.  ``alpha`` is accepted only
for V-Ray rewire Alpha codes (3 and 7); when it is omitted, the RGB-only file
texture convention Alpha = 0.3 R + 0.59 G + 0.11 B is used.

These are numerical forward predictions fitted/derived from accepted render
evidence, not claims about native shader source code.  See docs/MODELS_zh.md for
equations, envelopes, evidence labels and limitations.
"""

from __future__ import annotations

from . import arnold, redshift, vray
from ._common import as_nx3

SUPPORTED_RENDERERS = ("arnold", "redshift", "vray")

_RENDERERS = {
    "arnold": arnold.predict,
    "redshift": redshift.predict,
    "vray": vray.predict,
}


def predict(renderer, rgb, attrs=None, *, alpha=None):
    """Predict (N, 3) float64 linear RGB for the selected renderer's CC node."""
    if not isinstance(renderer, str):
        raise ValueError("renderer must be one of %r" % (SUPPORTED_RENDERERS,))
    key = renderer.strip().lower()
    if key not in _RENDERERS:
        raise ValueError("unsupported renderer %r; expected one of %r" % (renderer, SUPPORTED_RENDERERS))
    if alpha is not None and key != "vray":
        raise ValueError("alpha is only supported for renderer 'vray'")
    arr = as_nx3(rgb)
    if key == "vray":
        return _RENDERERS[key](arr, attrs, alpha=alpha)
    return _RENDERERS[key](arr, attrs)


__all__ = ["predict", "SUPPORTED_RENDERERS"]
