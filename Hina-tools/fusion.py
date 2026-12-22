# SPDX-License-Identifier: GPL-3.0-or-later
"""Booléen direct, sans laisser un modifier dans la pile."""

import bpy
from bpy.props import BoolProperty
from bpy.props import EnumProperty
from bpy.props import FloatProperty
from bpy.props import PointerProperty
from bpy.props import StringProperty
from bpy.types import Operator
from bpy.types import PropertyGroup

MOD_NAME = "Hina Fusion"

OPERATION_ITEMS = (
    ("UNION", "Union", "Fusionne les deux volumes"),
    ("DIFFERENCE", "Soustraction", "Retire l'objet 2 de l'objet 1"),
    ("INTERSECT", "Intersection", "Ne garde que le volume commun"),
)
SOLVER_ITEMS = (
    ("EXACT", "Exact", "Résultat fidèle, plus lent"),
    ("FLOAT", "Rapide", "Solveur approximatif, avec un seuil"),
    ("MANIFOLD", "Manifold", "Volumes fermés, souvent le plus robuste"),
)
MATERIAL_ITEMS = (
    ("INDEX", "Index des matériaux", "Garde les matériaux de l'objet 1"),
    ("TRANSFER", "Transférer", "Reprend les matériaux de l'objet 2 sur la coupe"),
)


def _mesh_poll(_self, obj):
    return obj.type == "MESH"


def _exclusive_delete(self, _context):
    if self.delete_residual and self.mark_residual:
        self.mark_residual = False


def _exclusive_mark(self, _context):
    if self.mark_residual and self.delete_residual:
        self.delete_residual = False


class HINA_PG_Fusion(PropertyGroup):
    operation: EnumProperty(name="Opération", items=OPERATION_ITEMS, default="UNION")
    solver: EnumProperty(name="Solveur", items=SOLVER_ITEMS, default="EXACT")
    object_a: PointerProperty(name="Objet 1", type=bpy.types.Object, poll=_mesh_poll)
    object_b: PointerProperty(name="Objet 2", type=bpy.types.Object, poll=_mesh_poll)
    use_self: BoolProperty(
        name="Auto-intersection",
        description="Traite les auto-intersections de chaque objet. Solveur Exact",
        default=False,
    )
    use_hole_tolerant: BoolProperty(
        name="Tolérant aux trous",
        description="Accepte des maillages non fermés. Solveur Exact",
        default=False,
    )
    double_threshold: FloatProperty(
        name="Seuil",
        description="Distance en dessous de laquelle deux faces sont considérées jointes. Solveur Rapide",
        default=0.000001,
        min=0.0,
        max=1.0,
        precision=6,
        subtype="DISTANCE",
    )
    material_mode: EnumProperty(name="Matériaux", items=MATERIAL_ITEMS, default="INDEX")
    delete_residual: BoolProperty(
        name="Supprimer l'objet résiduel après l'opération",
        description="Supprime l'objet 2 une fois la fusion appliquée",
        default=False,
        update=_exclusive_delete,
    )
    mark_residual: BoolProperty(
        name="Marquer l'objet résiduel après l'opération",
        description="Renomme l'objet 2 avec le préfixe _to_del et le masque dans la vue",
        default=False,
        update=_exclusive_mark,
    )
    preview_active: BoolProperty(default=False)
    preview_object: StringProperty(default="")
    preview_cutter: StringProperty(default="")
    preview_display: StringProperty(default="")


def _settings(context):
    return context.scene.hina_tools.fusion


def _pair(context, settings):
    target = settings.object_a
    cutter = settings.object_b
    if target is None and context.active_object is not None and context.active_object.type == "MESH":
        target = context.active_object
        settings.object_a = target
    if cutter is None:
        for obj in context.selected_objects:
            if obj.type == "MESH" and obj != target:
                cutter = obj
                settings.object_b = obj
                break
    if target is None or cutter is None:
        return "Choisissez l'objet 1 et l'objet 2."
    if target == cutter:
        return "L'objet 1 et l'objet 2 doivent être différents."
    if target.type != "MESH" or cutter.type != "MESH":
        return "Les deux objets doivent être des maillages."
    if target.library or target.data.library or cutter.library or cutter.data.library:
        return "Un objet lié ne peut pas recevoir la fusion."
    if target.data.shape_keys is not None:
        return "L'objet 1 a des shape keys."
    return target, cutter


def _configure(modifier, settings, cutter):
    modifier.operation = settings.operation
    modifier.operand_type = "OBJECT"
    modifier.object = cutter
    modifier.solver = settings.solver
    if settings.solver == "EXACT":
        if hasattr(modifier, "use_self"):
            modifier.use_self = settings.use_self
        if hasattr(modifier, "use_hole_tolerant"):
            modifier.use_hole_tolerant = settings.use_hole_tolerant
    elif settings.solver == "FLOAT" and hasattr(modifier, "double_threshold"):
        modifier.double_threshold = settings.double_threshold
    if hasattr(modifier, "material_mode"):
        modifier.material_mode = settings.material_mode


_RESIDUAL_PREFIX = "_to_del"


def _finish_residual(settings, cutter):
    """Après application : supprime l'objet 2, ou le marque et le masque."""
    if cutter is None:
        return ""
    if settings.preview_display:
        cutter.display_type = settings.preview_display
    if settings.delete_residual:
        mesh = cutter.data if cutter.type == "MESH" else None
        if settings.object_b == cutter:
            settings.object_b = None
        bpy.data.objects.remove(cutter, do_unlink=True)
        if mesh is not None and mesh.users == 0:
            bpy.data.meshes.remove(mesh)
        return "L'objet 2 a été supprimé."
    if settings.mark_residual:
        if not cutter.name.startswith(_RESIDUAL_PREFIX):
            cutter.name = _RESIDUAL_PREFIX + cutter.name
        cutter.hide_set(True)
        return f"{cutter.name} est masqué."
    return ""


def _stop_preview(settings):
    target = bpy.data.objects.get(settings.preview_object) if settings.preview_object else None
    if target is not None:
        modifier = target.modifiers.get(MOD_NAME)
        if modifier is not None:
            target.modifiers.remove(modifier)
    cutter = bpy.data.objects.get(settings.preview_cutter) if settings.preview_cutter else None
    if cutter is not None and settings.preview_display:
        cutter.display_type = settings.preview_display
    settings.preview_active = False
    settings.preview_object = ""
    settings.preview_cutter = ""
    settings.preview_display = ""


def _ensure_modifier(target, settings, cutter):
    modifier = target.modifiers.get(MOD_NAME)
    if modifier is None:
        modifier = target.modifiers.new(MOD_NAME, "BOOLEAN")
    _configure(modifier, settings, cutter)
    return modifier


class HINA_OT_fusion_preview(Operator):
    bl_idname = "hina.fusion_preview"
    bl_label = "Prévisualiser"
    bl_description = "Montre le booléen sur l'objet 1, sans l'appliquer. L'objet 2 passe en filaire"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        if context.mode != "OBJECT":
            cls.poll_message_set("Passez en mode Objet")
            return False
        return True

    def execute(self, context):
        settings = _settings(context)
        _stop_preview(settings)
        pair = _pair(context, settings)
        if isinstance(pair, str):
            self.report({"WARNING"}, pair)
            return {"CANCELLED"}
        target, cutter = pair
        _ensure_modifier(target, settings, cutter)
        settings.preview_display = cutter.display_type
        settings.preview_cutter = cutter.name
        settings.preview_object = target.name
        settings.preview_active = True
        cutter.display_type = "WIRE"
        self.report({"INFO"}, f"Prévisualisation : {target.name} ← {cutter.name}.")
        return {"FINISHED"}


class HINA_OT_fusion_apply(Operator):
    bl_idname = "hina.fusion_apply"
    bl_label = "Appliquer"
    bl_description = "Applique le booléen dans le maillage de l'objet 1 et retire le modifier"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        if context.mode != "OBJECT":
            cls.poll_message_set("Passez en mode Objet")
            return False
        return True

    def execute(self, context):
        settings = _settings(context)
        if settings.preview_active and settings.preview_object:
            target = bpy.data.objects.get(settings.preview_object)
            cutter = bpy.data.objects.get(settings.preview_cutter)
            if target is None or cutter is None:
                _stop_preview(settings)
                self.report({"WARNING"}, "La prévisualisation ne pointe plus vers les objets.")
                return {"CANCELLED"}
        else:
            pair = _pair(context, settings)
            if isinstance(pair, str):
                self.report({"WARNING"}, pair)
                return {"CANCELLED"}
            target, cutter = pair
        _ensure_modifier(target, settings, cutter)
        for other in context.selected_objects:
            other.select_set(False)
        target.select_set(True)
        context.view_layer.objects.active = target
        try:
            bpy.ops.object.modifier_apply(modifier=MOD_NAME)
        except RuntimeError as exc:
            self.report({"ERROR"}, f"La fusion a échoué : {exc}")
            return {"CANCELLED"}
        note = _finish_residual(settings, cutter)
        settings.preview_active = False
        settings.preview_object = ""
        settings.preview_cutter = ""
        settings.preview_display = ""
        message = f"Fusion appliquée sur {target.name}."
        if note:
            message = f"{message} {note}"
        self.report({"INFO"}, message)
        return {"FINISHED"}


class HINA_OT_fusion_cancel(Operator):
    bl_idname = "hina.fusion_cancel"
    bl_label = "Annuler"
    bl_description = "Retire la prévisualisation et rend à l'objet 2 son affichage d'origine"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        return context.mode == "OBJECT"

    def execute(self, context):
        settings = _settings(context)
        if not settings.preview_active:
            self.report({"WARNING"}, "Aucune prévisualisation à annuler.")
            return {"CANCELLED"}
        _stop_preview(settings)
        self.report({"INFO"}, "Prévisualisation annulée.")
        return {"FINISHED"}


classes = (
    HINA_PG_Fusion,
    HINA_OT_fusion_preview,
    HINA_OT_fusion_apply,
    HINA_OT_fusion_cancel,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
