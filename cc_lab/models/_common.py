"""Small shared helpers for the forward models."""

from __future__ import annotations

import numpy as np


def as_nx3(rgb, name="rgb"):
    """Return a float64 (N, 3) array; a single (3,) RGB vector becomes (1, 3)."""
    arr = np.asarray(rgb, dtype=np.float64)
    if arr.ndim == 1:
        if arr.shape[0] != 3:
            raise ValueError("%s must have shape (N, 3) or (3,), got %r" % (name, arr.shape))
        arr = arr.reshape(1, 3)
    elif arr.ndim == 2:
        if arr.shape[1] != 3:
            raise ValueError("%s must have shape (N, 3) or (3,), got %r" % (name, arr.shape))
    else:
        raise ValueError("%s must have shape (N, 3) or (3,), got %r" % (name, arr.shape))
    return arr
