# SPDX-License-Identifier: GPL-3.0-or-later
"""Hina-tools : plan aligné, lissage, pose de scan, alignement 3 points, fusion et nettoyage."""

import bpy
from bpy.props import PointerProperty
from bpy.types import PropertyGroup

from . import align3
from . import autoplace
from . import cleanup
from . import fusion
from . import plane
from . import smoother
from . import ui


class HINA_PG_Settings(PropertyGroup):
    smoother: PointerProperty(type=smoother.MESHSMOOTHER_PG_Settings)
    autoplace: PointerProperty(type=autoplace.SCANAUTOPLACE_PG_Settings)
    plane: PointerProperty(type=plane.CREATEPLANE_PG_Settings)
    fusion: PointerProperty(type=fusion.HINA_PG_Fusion)
    cleanup: PointerProperty(type=cleanup.HINA_PG_Cleanup)
    align3: PointerProperty(type=align3.HINA_PG_Align3)


def register():
    smoother.register()
    plane.register()
    autoplace.register()
    fusion.register()
    cleanup.register()
    align3.register()
    bpy.utils.register_class(HINA_PG_Settings)
    bpy.types.Scene.hina_tools = PointerProperty(type=HINA_PG_Settings)
    ui.register()


def unregister():
    ui.unregister()
    del bpy.types.Scene.hina_tools
    bpy.utils.unregister_class(HINA_PG_Settings)
    align3.unregister()
    fusion.unregister()
    cleanup.unregister()
    autoplace.unregister()
    plane.unregister()
    smoother.unregister()
