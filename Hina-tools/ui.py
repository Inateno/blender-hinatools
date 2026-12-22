# SPDX-License-Identifier: GPL-3.0-or-later
"""Sections de la barre latérale Hina-tools."""

import bpy
from bpy.types import Panel

from . import align3
from . import autoplace
from . import cleanup
from . import fusion
from . import plane
from . import smoother

CATEGORY = "Hina-tools"


class HINA_PT_plane(Panel):
    bl_label = "Plan aligné"
    bl_idname = "HINA_PT_plane"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = CATEGORY
    bl_order = 10

    def draw(self, context):
        layout = self.layout
        obj = context.edit_object
        if obj is None or obj.type != "MESH" or context.mode != "EDIT_MESH":
            layout.label(text="Mode Édition, maillage actif", icon="INFO")
            return
        settings = context.scene.hina_tools.plane
        col = layout.column(align=True)
        col.prop(settings, "scale_multiplier")
        col.prop(settings, "select_new")
        col.separator()
        op = col.operator(plane.CREATEPLANE_OT_create.bl_idname, icon="MESH_PLANE")
        op.scale_multiplier = settings.scale_multiplier
        op.select_new = settings.select_new


class HINA_PT_smoother(Panel):
    bl_label = "Mesh Smoother"
    bl_idname = "HINA_PT_smoother"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = CATEGORY
    bl_order = 20

    def draw(self, context):
        layout = self.layout
        obj = context.active_object
        if context.mode != "EDIT_MESH" or obj is None or obj.type != "MESH":
            layout.label(text="Mode Édition, maillage actif", icon="INFO")
            return
        settings = context.scene.hina_tools.smoother
        col = layout.column(align=True)
        col.prop(settings, "iterations")
        col.prop(settings, "strength")
        col.prop(settings, "expand_rings")
        col.prop(settings, "falloff_power")
        col.prop(settings, "preserve_volume")
        col.prop(settings, "lock_selection_boundary")
        col.separator()
        op = col.operator(
            smoother.MESHSMOOTHER_OT_smart_smooth_selection.bl_idname,
            text="Lisser la sélection",
            icon="MOD_SMOOTH",
        )
        op.iterations = settings.iterations
        op.strength = settings.strength
        op.expand_rings = settings.expand_rings
        op.falloff_power = settings.falloff_power
        op.preserve_volume = settings.preserve_volume
        op.lock_selection_boundary = settings.lock_selection_boundary


class HINA_PT_autoplace(Panel):
    bl_label = "Scan Autoplace"
    bl_idname = "HINA_PT_autoplace"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = CATEGORY
    bl_order = 30

    def draw(self, context):
        layout = self.layout
        obj = context.active_object
        if context.mode != "OBJECT" or obj is None or obj.type != "MESH":
            layout.label(text="Mode Objet, maillage actif", icon="INFO")
            return
        settings = context.scene.hina_tools.autoplace
        col = layout.column(align=True)
        col.prop(settings, "preset")
        col.prop(settings, "anchor")
        col.prop(settings, "use_selection")
        col.separator()
        col.operator(autoplace.SCANAUTOPLACE_OT_align.bl_idname, icon="ORIENTATION_GLOBAL")
        layout.separator()
        layout.label(text="Sens (rotation, pas un miroir)")
        row = layout.row(align=True)
        for axis in ("X", "Y", "Z"):
            op = row.operator(autoplace.SCANAUTOPLACE_OT_rotate.bl_idname, text=f"90° {axis}")
            op.axis = axis
            op.angle = 90
        row = layout.row(align=True)
        end_for_end = row.operator(autoplace.SCANAUTOPLACE_OT_rotate.bl_idname, text="Bout à bout")
        end_for_end.axis = "Z"
        end_for_end.angle = 180
        upside = row.operator(autoplace.SCANAUTOPLACE_OT_rotate.bl_idname, text="Dessus-dessous")
        upside.axis = "X"
        upside.angle = 180
        layout.operator(
            autoplace.SCANAUTOPLACE_OT_reseat.bl_idname,
            text="Reposer à l'origine",
            icon="OBJECT_ORIGIN",
        )
        if settings.last_report:
            box = layout.box()
            for line in settings.last_report.splitlines():
                box.label(text=line)


class HINA_PT_fusion(Panel):
    bl_label = "Fusion"
    bl_idname = "HINA_PT_fusion"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = CATEGORY
    bl_order = 40

    def draw(self, context):
        layout = self.layout
        if context.mode != "OBJECT":
            layout.label(text="Mode Objet", icon="INFO")
            return
        settings = context.scene.hina_tools.fusion
        col = layout.column(align=True)
        col.prop(settings, "operation")
        col.prop(settings, "solver")
        if settings.solver == "EXACT":
            col.prop(settings, "use_self")
            col.prop(settings, "use_hole_tolerant")
        elif settings.solver == "FLOAT":
            col.prop(settings, "double_threshold")
        col.prop(settings, "material_mode")
        col.separator()
        col.prop(settings, "object_a")
        col.prop(settings, "object_b")
        col.prop(settings, "delete_residual")
        col.prop(settings, "mark_residual")
        col.separator()
        row = col.row(align=True)
        row.operator(fusion.HINA_OT_fusion_preview.bl_idname, icon="HIDE_OFF")
        row.operator(fusion.HINA_OT_fusion_apply.bl_idname, icon="CHECKMARK")
        row.operator(fusion.HINA_OT_fusion_cancel.bl_idname, icon="X")
        if settings.preview_active:
            layout.label(text="Prévisualisation en cours", icon="MOD_BOOLEAN")


class HINA_PT_align3(Panel):
    bl_label = "Alignement 3 points"
    bl_idname = "HINA_PT_align3"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = CATEGORY
    bl_order = 35

    def draw(self, context):
        layout = self.layout
        settings = context.scene.hina_tools.align3
        if settings.stage == "IDLE":
            layout.operator(align3.HINA_OT_align3_start.bl_idname, icon="VERTEXSEL")
            layout.label(text="Sélectionnez les objets à déplacer, puis les 3 points.")
            return

        if settings.stage == "SOURCE_READY":
            col = layout.column(align=True)
            col.label(text="Vérifiez votre sélection, si elle est bonne")
            col.label(text="veuillez sélectionner les prochains objets")
            col.label(text="sur lesquels choisir les points cible,")
            col.label(text="sinon cliquez sur Éditer pour corriger vos points.")
        elif settings.message:
            layout.label(text=settings.message)

        if settings.stage in {"PICK_SOURCE", "SOURCE_READY", "PICK_TARGET", "DONE"}:
            self._draw_points(layout, settings.source_points, ("A", "B", "C"), "SOURCE", settings.stage == "PICK_SOURCE")
        if settings.stage in {"PICK_TARGET", "DONE"}:
            self._draw_points(layout, settings.target_points, ("DA", "DB", "DC"), "TARGET", settings.stage == "PICK_TARGET")

        rows = align3.distance_rows(settings)
        if rows:
            box = layout.box()
            box.label(text="Contrôle des distances")
            for row in rows:
                box.label(text=row)
            if len(settings.target_points) == 3:
                box.label(text="l'écart doit être à 0")

        if settings.stage == "PICK_SOURCE":
            layout.operator(align3.HINA_OT_align3_confirm.bl_idname, icon="CHECKMARK")
            layout.operator(align3.HINA_OT_align3_abort.bl_idname, icon="X")
        elif settings.stage == "SOURCE_READY":
            layout.operator(align3.HINA_OT_align3_next.bl_idname, icon="FORWARD")
            layout.operator(align3.HINA_OT_align3_edit.bl_idname, icon="EDITMODE_HLT")
            layout.operator(align3.HINA_OT_align3_abort.bl_idname, icon="X")
        elif settings.stage == "PICK_TARGET":
            layout.operator(align3.HINA_OT_align3_apply.bl_idname, icon="CHECKMARK")
            layout.operator(align3.HINA_OT_align3_abort.bl_idname, icon="X")
        elif settings.stage == "DONE":
            row = layout.row(align=True)
            row.operator(align3.HINA_OT_align3_validate.bl_idname, icon="CHECKMARK")
            row.operator(align3.HINA_OT_align3_cancel.bl_idname, icon="LOOP_BACK")

    def _draw_points(self, layout, points, labels, side, editable):
        box = layout.box()
        for index in range(3):
            row = box.row(align=True)
            if index < len(points):
                point = points[index]
                row.label(text=f"{labels[index]}  {point.object_name}  sommet {point.vertex_index}")
                if editable:
                    remove = row.operator(align3.HINA_OT_align3_remove.bl_idname, text="", icon="X")
                    remove.side = side
                    remove.index = index
            else:
                row.label(text=f"{labels[index]}  —")


class HINA_PT_cleanup(Panel):
    bl_label = "Nettoyage fusion"
    bl_idname = "HINA_PT_cleanup"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = CATEGORY
    bl_order = 50

    def draw(self, context):
        layout = self.layout
        settings = context.scene.hina_tools.cleanup
        obj = context.edit_object if context.mode == "EDIT_MESH" else context.active_object
        col = layout.column(align=True)
        col.prop(settings, "angle_limit")
        op = col.operator(cleanup.HINA_OT_safe_limited_dissolve.bl_idname, icon="XRAY")
        op.angle_limit = settings.angle_limit
        col.separator()
        col.prop(settings, "planar_repeat")
        op = col.operator(cleanup.HINA_OT_make_planar.bl_idname, icon="MOD_DECIM")
        op.repeat = settings.planar_repeat
        col.separator()
        col.operator(cleanup.HINA_OT_verify_manifold.bl_idname, icon="VIEWZOOM")

        checked = (
            obj is not None
            and obj.type == "MESH"
            and settings.manifold_checked
            and settings.checked_object == obj.name
        )
        if not checked:
            layout.label(text="Cliquez pour vérifier le maillage")
        elif settings.is_mesh_manifold:
            layout.label(text="L'objet est manifold", icon="CHECKMARK")
        else:
            layout.label(text="L'objet n'est pas manifold", icon="ERROR")
        layout.label(text="Utiliser le plugin 3D Print pour des vérifications additionnelles")


classes = (
    HINA_PT_plane,
    HINA_PT_smoother,
    HINA_PT_autoplace,
    HINA_PT_align3,
    HINA_PT_fusion,
    HINA_PT_cleanup,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
