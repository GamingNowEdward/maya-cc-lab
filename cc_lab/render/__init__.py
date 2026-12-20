# -*- coding: utf-8 -*-
"""Portable Maya 2024 color-correction render experiment toolkit.

Dry-run planning is pure Python and needs neither Maya nor a renderer.
Real scene building is explicit (see :mod:`cc_lab.render.maya_build`).
"""

__all__ = ["RENDERERS", "RENDERER_SPECS", "cases_for_renderer", "make_plan"]

from .specs import RENDERER_SPECS, RENDERERS, cases_for_renderer, make_plan
