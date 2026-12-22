# SPDX-License-Identifier: GPL-3.0-or-later
"""Nettoyage de maillage et contrôle manifold, sans casser un volume fermé."""

import bpy
import bmesh
from bpy.props import BoolProperty
from bpy.props import FloatProperty
from bpy.props import IntProperty
from bpy.props import StringProperty
from bpy.types import Operator
from bpy.types import PropertyGroup

# 0,5 degré : ne dissout que les faces vraiment coplanaires.
_DEFAULT_ANGLE = 0.00872665


def _active_mesh(context):
    obj = context.edit_object if context.mode == "EDIT_MESH" else context.active_object
    if obj is None or obj.type != "MESH":
        return None
    if context.mode not in {"OBJECT", "EDIT_MESH"}:
        return None
    return obj


def _edit_bmesh(obj):
    """BMesh de l'édition en cours. Ne pas appeler free() dessus."""
    bm = bmesh.from_edit_mesh(obj.data)
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    return bm


def _is_manifold(bm):
    """Vrai si aucune arête ni aucun sommet n'est non-manifold ou à normale inversée."""
    for edge in bm.edges:
        if not edge.is_manifold or not edge.is_contiguous:
            return False
    for vert in bm.verts:
        if not vert.is_manifold:
            return False
    return True


def _faults(bm):
    edges = [edge for edge in bm.edges if (not edge.is_manifold) or (not edge.is_contiguous)]
    verts = [vert for vert in bm.verts if not vert.is_manifold]
    return edges, verts


def _write_status(context, obj, is_manifold):
    settings = context.scene.hina_tools.cleanup
    settings.manifold_checked = True
    settings.is_mesh_manifold = is_manifold
    settings.checked_object = obj.name


def _repair_holed_ngons(bm):
    """Triangule les N-gons qui touchent une arête non-manifold, puis recolle les tris plans.

    Limited Dissolve peut percer un trou dans une grande face : le N-gon devient
    non-manifold. Le redécouper rétablit un volume fermé sans toucher le reste.
    """
    bad_edges = [edge for edge in bm.edges if not edge.is_manifold]
    faces = []
    seen = set()
    for edge in bad_edges:
        for face in edge.link_faces:
            if len(face.verts) > 4 and face not in seen:
                seen.add(face)
                faces.append(face)
    if not faces:
        return False
    result = bmesh.ops.triangulate(bm, faces=faces, quad_method="BEAUTY", ngon_method="BEAUTY")
    triangles = [face for face in result.get("faces", []) if len(face.verts) == 3]
    if triangles:
        bmesh.ops.join_triangles(
            bm,
            faces=triangles,
            cmp_seam=False,
            cmp_sharp=False,
            cmp_uvs=False,
            cmp_vcols=False,
            cmp_materials=False,
            angle_face_threshold=_DEFAULT_ANGLE,
            angle_shape_threshold=0.698132,
        )
    bm.normal_update()
    return True


def _select_faults(context, obj):
    """Passe en édition et allume en orange les arêtes et sommets fautifs."""
    if context.mode != "EDIT_MESH":
        bpy.ops.object.mode_set(mode="EDIT")
    context.tool_settings.mesh_select_mode = (True, True, False)
    bm = _edit_bmesh(obj)
    for vert in bm.verts:
        vert.select_set(False)
    for edge in bm.edges:
        edge.select_set(False)
    for face in bm.faces:
        face.select_set(False)
    edges, verts = _faults(bm)
    for edge in edges:
        edge.select_set(True)
        edge.verts[0].select_set(True)
        edge.verts[1].select_set(True)
    for vert in verts:
        vert.select_set(True)
    bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
    return len(edges), len(verts)


class HINA_PG_Cleanup(PropertyGroup):
    angle_limit: FloatProperty(
        name="Angle",
        description="Angle maximum dissous. 0,5° par défaut, pour ne pas manger les chanfreins",
        default=_DEFAULT_ANGLE,
        min=0.0,
        max=3.14159,
        subtype="ANGLE",
    )
    planar_repeat: IntProperty(
        name="Répétitions",
        description="Nombre de passes d'aplanissement",
        default=5,
        min=1,
        max=100,
    )
    is_mesh_manifold: BoolProperty(name="Manifold", default=False)
    manifold_checked: BoolProperty(name="Déjà vérifié", default=False)
    checked_object: StringProperty(name="Objet vérifié", default="")


class HINA_OT_safe_limited_dissolve(Operator):
    bl_idname = "hina.safe_limited_dissolve"
    bl_label = "Dissolution limitée sécurisée"
    bl_description = (
        "Dissout seulement les faces coplanaires. Si le volume était fermé et que "
        "la dissolution perce un N-gon, les faces trouées sont redécoupées"
    )
    bl_options = {"REGISTER", "UNDO"}

    angle_limit: FloatProperty(
        name="Angle",
        description="Seuil de dissolution, en radians dans les données, affiché en degrés",
        default=_DEFAULT_ANGLE,
        min=0.0,
        max=3.14159,
        subtype="ANGLE",
    )

    @classmethod
    def poll(cls, context):
        if _active_mesh(context) is None:
            cls.poll_message_set("Maillage actif, en mode Objet ou Édition")
            return False
        return True

    def invoke(self, context, event):
        self.angle_limit = context.scene.hina_tools.cleanup.angle_limit
        return self.execute(context)

    def execute(self, context):
        obj = _active_mesh(context)
        if obj is None:
            self.report({"WARNING"}, "Aucun maillage actif.")
            return {"CANCELLED"}

        started_in_object = context.mode == "OBJECT"
        if started_in_object:
            bpy.ops.object.mode_set(mode="EDIT")
            bpy.ops.mesh.select_all(action="SELECT")
        else:
            bm = _edit_bmesh(obj)
            if not any(vert.select for vert in bm.verts):
                bpy.ops.mesh.select_all(action="SELECT")

        was_manifold = _is_manifold(_edit_bmesh(obj))
        bpy.ops.mesh.dissolve_limited(
            angle_limit=self.angle_limit,
            use_dissolve_boundaries=False,
            delimit=set(),
        )

        bm = _edit_bmesh(obj)
        repaired = False
        if was_manifold and not _is_manifold(bm):
            repaired = _repair_holed_ngons(bm)
            bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=True)
            bm = _edit_bmesh(obj)

        is_manifold = _is_manifold(bm)
        if started_in_object:
            bpy.ops.object.mode_set(mode="OBJECT")
        _write_status(context, obj, is_manifold)

        if repaired and is_manifold:
            self.report({"INFO"}, "Dissolution terminée. Des N-gons troués ont été réparés.")
        elif is_manifold:
            self.report({"INFO"}, "Dissolution terminée. Le maillage est manifold.")
        else:
            self.report({"WARNING"}, "Dissolution terminée. Le maillage n'est pas manifold.")
        return {"FINISHED"}


class HINA_OT_make_planar(Operator):
    bl_idname = "hina.make_planar"
    bl_label = "Aplanir la sélection"
    bl_description = "Aplatit les faces sélectionnées pour enlever les micro-marches"
    bl_options = {"REGISTER", "UNDO"}

    repeat: IntProperty(
        name="Répétitions",
        default=5,
        min=1,
        max=100,
    )

    @classmethod
    def poll(cls, context):
        obj = context.edit_object
        if obj is None or obj.type != "MESH" or context.mode != "EDIT_MESH":
            cls.poll_message_set("Mode Édition requis")
            return False
        bm = _edit_bmesh(obj)
        if any(face.select for face in bm.faces) or any(vert.select for vert in bm.verts):
            return True
        cls.poll_message_set("Sélectionnez des faces ou des sommets")
        return False

    def invoke(self, context, event):
        self.repeat = context.scene.hina_tools.cleanup.planar_repeat
        return self.execute(context)

    def execute(self, context):
        obj = context.edit_object
        if obj is None or obj.type != "MESH" or context.mode != "EDIT_MESH":
            self.report({"WARNING"}, "Passez en mode Édition.")
            return {"CANCELLED"}
        bm = _edit_bmesh(obj)
        if not any(face.select for face in bm.faces):
            # L'opérateur n'agit que sur les faces : on prend celles des sommets sélectionnés.
            for face in bm.faces:
                if all(vert.select for vert in face.verts):
                    face.select_set(True)
            bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)
            bm = _edit_bmesh(obj)
            if not any(face.select for face in bm.faces):
                self.report({"WARNING"}, "Aucune face à aplanir.")
                return {"CANCELLED"}

        bpy.ops.mesh.face_make_planar(repeat=self.repeat)
        is_manifold = _is_manifold(_edit_bmesh(obj))
        _write_status(context, obj, is_manifold)
        self.report({"INFO"}, "Sélection aplanie.")
        return {"FINISHED"}


class HINA_OT_verify_manifold(Operator):
    bl_idname = "hina.verify_manifold"
    bl_label = "Vérifier Manifold"
    bl_description = "Contrôle les arêtes et sommets non-manifold, et les sélectionne s'il y en a"
    bl_options = {"REGISTER", "UNDO"}

    @classmethod
    def poll(cls, context):
        if _active_mesh(context) is None:
            cls.poll_message_set("Maillage actif, en mode Objet ou Édition")
            return False
        return True

    def execute(self, context):
        obj = _active_mesh(context)
        if obj is None:
            self.report({"WARNING"}, "Aucun maillage actif.")
            return {"CANCELLED"}

        if context.mode == "EDIT_MESH":
            is_manifold = _is_manifold(_edit_bmesh(obj))
        else:
            bm = bmesh.new()
            bm.from_mesh(obj.data)
            try:
                is_manifold = _is_manifold(bm)
            finally:
                bm.free()

        _write_status(context, obj, is_manifold)
        if is_manifold:
            self.report({"INFO"}, "L'objet est manifold.")
            return {"FINISHED"}

        edge_count, vert_count = _select_faults(context, obj)
        self.report(
            {"WARNING"},
            f"L'objet n'est pas manifold ({edge_count} arêtes, {vert_count} sommets).",
        )
        return {"FINISHED"}


classes = (
    HINA_PG_Cleanup,
    HINA_OT_safe_limited_dissolve,
    HINA_OT_make_planar,
    HINA_OT_verify_manifold,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
