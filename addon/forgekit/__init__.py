"""Forge Kit — parametric generators, spline sweeps and volumetric merge for Blender.

Importable two ways: as an installed extension (register() adds the sidebar
panel) or as a plain package in headless scripts (`import forgekit as fk`).
"""
from .api import (generate, regenerate, sweep, merge, rebuild, label, info,  # noqa: F401
                  generators_available, svg, pushpull, modify, shape, rect, circle,
                  polygon, offset)

try:
    from . import ui
except ImportError:  # no bpy.types context (unlikely inside Blender)
    ui = None


def register():
    if ui:
        ui.register()


def unregister():
    if ui:
        ui.unregister()
