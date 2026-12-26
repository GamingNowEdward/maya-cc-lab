"""Forward models for Maya color-correction nodes used on production faces.

Public API:
    predict(renderer, rgb, attrs=None, *, alpha=None) -> numpy.ndarray (N, 3)

Renderer ids, forward-model modules and alpha support are resolved from the
renderer configuration registry (``config/renderers.json``) for entries whose
``predict`` capability is enabled.  ``rgb`` is scene-linear RGB with shape
(N, 3) or a single (3,) color.  Missing attrs take native defaults; unknown
attributes are ignored.  When a renderer declares alpha support, ``alpha`` is
forwarded to its model function (for V-Ray rewire Alpha codes 3 and 7; when it
is omitted, the RGB-only file texture convention Alpha = 0.3 R + 0.59 G + 0.11 B
is used).

These are numerical forward predictions fitted/derived from accepted render
evidence or the installed shader logic plus real validation renders, not
claims about source-code implementation beyond documented evidence.  See
docs/MODELS.md and docs/MODELS_zh.md for equations, envelopes, evidence labels
and limitations.
"""

from __future__ import annotations

from cc_lab import registry

from ._common import as_nx3

_DEFAULT_REGISTRY = registry.get_registry()
SUPPORTED_RENDERERS = _DEFAULT_REGISTRY.predict_ids()


def predict(renderer, rgb, attrs=None, *, alpha=None):
    """Predict (N, 3) float64 linear RGB for the selected renderer's CC node."""
    current = registry.get_registry()
    supported = current.predict_ids()
    if not isinstance(renderer, str):
        raise ValueError("renderer must be one of %r" % (supported,))
    key = renderer.strip().lower()
    if key not in supported:
        raise ValueError(
            "unsupported renderer %r for prediction; expected one of %r" % (
                renderer, supported))
    supports_alpha = current.supports_alpha(key)
    if alpha is not None and not supports_alpha:
        raise ValueError(
            "alpha is only supported for renderers with alpha capability")
    function = current.model_function(key)
    arr = as_nx3(rgb)
    if supports_alpha:
        return function(arr, attrs, alpha=alpha)
    return function(arr, attrs)


__all__ = ["predict", "SUPPORTED_RENDERERS"]
