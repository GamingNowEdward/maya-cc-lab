"""Renderer-specific Maya build adapters.

Each render-capable renderer config names an importable adapter module that
defines:

* ``create_material(cmds, key, spec) -> (material, input_attr, output_attr, readback)``
* ``configure_renderer(cmds, mel, width, height) -> settings_report``
* optional ``prepare_scene(cmds, mel, report) -> None`` for plugin setup
* optional ``license_guard(settings_report) -> license guard value``
* optional ``license_report(settings_report) -> dict`` for adapter-specific
  license evidence (replaces the generic report dictionary)
* optional ``render_environment``/camera/settings entries inside
  ``settings_report`` are merged into CLI build results for RenderMan-style
  local plugin environment requirements

Adapters contain the plugin-specific Maya operations only; generic scene
layout, connections, color management and output safety stay in
:mod:`cc_lab.render.maya_build`.  Adapter modules must be importable without
Maya; they import ``maya`` only inside functions called during a build.
"""
