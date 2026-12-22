# SPDX-License-Identifier: GPL-3.0-or-later
"""Pose un scan sur les axes du monde, origine de l'objet en 0,0,0."""

import numpy as np
from mathutils import Matrix

import bpy
from bpy.props import BoolProperty
from bpy.props import EnumProperty
from bpy.props import IntProperty
from bpy.props import StringProperty
from bpy.types import Operator
from bpy.types import PropertyGroup

from . import orient

MAX_FACES = 40_000
MAX_BOUNDARY_EDGES = 250_000

PRESET_ITEMS = (
    (
        "ROCKER",
        "Bas de caisse",
        "Longueur en X, épaisseur en Y, hauteur en Z. Fait pour un bas de caisse ou une pièce longue",
    ),
    (
        "FLAT",
        "Grande face au sol",
        "Pose la plus grande surface plane sur le plan XY",
    ),
    (
        "PCA",
        "Axes d'inertie",
        "Aligne le volume sur ses axes principaux, sans hypothèse de pièce",
    ),
)
ANCHOR_ITEMS = (
    (
        "GROUND",
        "Au sol, centré",
        "Centre en X/Y, point le plus bas sur Z = 0",
    ),
    (
        "CENTER",
        "Centre à l'origine",
        "Centre de la boîte englobante en 0,0,0",
    ),
    (
        "MIN",
        "Coin min à l'origine",
        "Le coin minimum de la boîte englobante est en 0,0,0",
    ),
)
AXIS_ITEMS = (
    ("X", "X", "Axe X du monde"),
    ("Y", "Y", "Axe Y du monde"),
    ("Z", "Z", "Axe Z du monde"),
)


def _poll(cls, context):
    obj = context.active_object
    if context.mode != "OBJECT":
        cls.poll_message_set("Passez en mode Objet")
        return False
    if obj is None or obj.type != "MESH":
        cls.poll_message_set("L'objet actif doit être un maillage")
        return False
    return True


def _targets(context, use_selection):
    if not use_selection:
        active = context.active_object
        if active is not None and active.type == "MESH":
            return [active]
        return []
    objects = [obj for obj in context.selected_objects if obj.type == "MESH"]
    active = context.active_object
    if active is not None and active.type == "MESH" and active not in objects:
        objects.append(active)
    return objects


def _reject_reason(obj):
    if obj.library is not None or obj.data.library is not None:
        return "objet lié"
    if obj.constraints:
        return "contraintes actives"
    if obj.data.shape_keys is not None:
        return "shape keys présentes"
    if len(obj.data.vertices) < 3:
        return "pas assez de sommets"
    return None


def _world_matrix(obj):
    """Matrice 4x4 telle que p_monde = M @ p_local, calibrée sur un sommet."""
    matrix = np.array(obj.matrix_world, dtype=np.float64).reshape(4, 4)
    co = obj.data.vertices[0].co
    expected = np.array(obj.matrix_world @ co, dtype=np.float64)
    trial = matrix @ np.array((co.x, co.y, co.z, 1.0), dtype=np.float64)
    if np.linalg.norm(trial[:3] - expected) > 1e-4:
        matrix = np.array(obj.matrix_world.transposed(), dtype=np.float64).reshape(4, 4)
    return matrix


def _world_coordinates(obj, matrix):
    count = len(obj.data.vertices)
    local = np.empty(count * 3, dtype=np.float64)
    obj.data.vertices.foreach_get("co", local)
    local = local.reshape(-1, 3)
    ones = np.ones((count, 1), dtype=np.float64)
    packed = np.hstack((local, ones))
    return (matrix @ packed.T).T[:, :3]


def _world_face_normals(obj, matrix):
    polygons = obj.data.polygons
    count = len(polygons)
    if count == 0:
        return None, None
    normals = np.empty(count * 3, dtype=np.float64)
    areas = np.empty(count, dtype=np.float64)
    polygons.foreach_get("normal", normals)
    polygons.foreach_get("area", areas)
    normals = normals.reshape(-1, 3)
    if count > MAX_FACES:
        index = np.linspace(0, count - 1, MAX_FACES, dtype=np.int64)
        normals = normals[index]
        areas = areas[index]
    linear = matrix[:3, :3]
    try:
        # L'aire monde suit la comatrice : un scale objet ne doit pas
        # faire voter une petite face locale plus fort que la peau.
        cofactor = float(np.linalg.det(linear)) * np.linalg.inv(linear).T
    except np.linalg.LinAlgError:
        return None, None
    area_vectors = (normals * areas[:, None]) @ cofactor.T
    return area_vectors, np.linalg.norm(area_vectors, axis=1)


def _boundary_polylines(mesh, world_points):
    loop_count = len(mesh.loops)
    edge_count = len(mesh.edges)
    if loop_count == 0 or edge_count == 0:
        return []
    loop_edges = np.empty(loop_count, dtype=np.int32)
    mesh.loops.foreach_get("edge_index", loop_edges)
    boundary = np.flatnonzero(np.bincount(loop_edges, minlength=edge_count) == 1)
    if len(boundary) < 4 or len(boundary) > MAX_BOUNDARY_EDGES:
        return []
    edge_verts = np.empty(edge_count * 2, dtype=np.int32)
    mesh.edges.foreach_get("vertices", edge_verts)
    edge_verts = edge_verts.reshape(-1, 2)[boundary]

    adjacency = {}
    unused = set()
    for raw_a, raw_b in edge_verts.tolist():
        a = int(raw_a)
        b = int(raw_b)
        adjacency.setdefault(a, []).append(b)
        adjacency.setdefault(b, []).append(a)
        unused.add((a, b) if a < b else (b, a))

    polylines = []
    while unused:
        start, nxt = unused.pop()
        chain = [start, nxt]
        previous, current = start, nxt
        for _ in range(len(boundary) + 2):
            follower = None
            for candidate in adjacency[current]:
                if candidate == previous:
                    continue
                key = (current, candidate) if current < candidate else (candidate, current)
                if key in unused:
                    follower = candidate
                    unused.discard(key)
                    break
            if follower is None or follower == chain[0]:
                break
            chain.append(follower)
            previous, current = current, follower
        if len(chain) >= 4:
            polylines.append(world_points[chain])

    if not polylines:
        return []

    def length_of(polyline):
        return float(np.linalg.norm(np.diff(polyline, axis=0), axis=1).sum())

    lengths = [length_of(polyline) for polyline in polylines]
    longest = max(lengths)
    if longest < 1e-8:
        return []
    return [
        polyline
        for polyline, length in zip(polylines, lengths)
        if length >= longest * 0.25
    ]


def _commit(obj, world_points):
    obj.delta_location = (0.0, 0.0, 0.0)
    obj.delta_rotation_euler = (0.0, 0.0, 0.0)
    obj.delta_scale = (1.0, 1.0, 1.0)
    obj.matrix_world = Matrix.Identity(4)
    mesh = obj.data
    flat = np.ascontiguousarray(world_points, dtype=np.float32).ravel()
    mesh.vertices.foreach_set("co", flat)
    mesh.update()


def _prepare(obj):
    reason = _reject_reason(obj)
    if reason is not None:
        return reason
    if obj.data.users > 1:
        obj.data = obj.data.copy()
    return None


def _load_world(obj):
    matrix = _world_matrix(obj)
    return _world_coordinates(obj, matrix), matrix


def _align_world(obj, world, matrix, preset):
    normal = None
    length_hint = None
    if preset in {"ROCKER", "FLAT"}:
        normals, areas = _world_face_normals(obj, matrix)
        normal = orient.dominant_normal(normals, areas)
    if preset == "ROCKER":
        try:
            loops = _boundary_polylines(obj.data, world)
            if loops:
                length_hint = orient.longest_straight_direction(loops, world)
        except (RuntimeError, ValueError, IndexError, KeyError):
            length_hint = None
    aligned, label = orient.align_to_world(world, preset, normal, length_hint)
    return aligned, label


def _run(context, operation):
    done = []
    skipped = []
    for obj in _targets(context, operation["use_selection"]):
        reason = _prepare(obj)
        if reason is not None:
            skipped.append(f"{obj.name}: {reason}")
            continue
        world, matrix = _load_world(obj)
        if not np.isfinite(world).all():
            skipped.append(f"{obj.name}: coordonnées invalides")
            continue
        if operation["kind"] == "align":
            world, label = _align_world(obj, world, matrix, operation["preset"])
        elif operation["kind"] == "rotate":
            world = orient.rotate_world(world, operation["axis"], operation["angle"])
            if operation["angle"] == 180 and operation["axis"] == "Z":
                label = "bout à bout"
            elif operation["angle"] == 180 and operation["axis"] == "X":
                label = "dessus-dessous"
            else:
                label = f"rotation {operation['angle']}° {operation['axis']}"
        else:
            label = "reposé"
        world = orient.apply_anchor(world, operation["anchor"])
        _commit(obj, world)
        done.append(f"{obj.name}: {label}, {orient.dimensions_text(world)}")
    return done, skipped


def _finish(operator, context, done, skipped):
    lines = done + skipped
    context.scene.hina_tools.autoplace.last_report = "\n".join(lines[:8])
    if not done:
        operator.report({"WARNING"}, skipped[0] if skipped else "Rien à aligner")
        return {"CANCELLED"}
    level = "WARNING" if skipped else "INFO"
    operator.report({level}, " | ".join(lines)[:240])
    return {"FINISHED"}


class SCANAUTOPLACE_PG_Settings(PropertyGroup):
    preset: EnumProperty(name="Lecture", items=PRESET_ITEMS, default="ROCKER")
    anchor: EnumProperty(name="Ancrage", items=ANCHOR_ITEMS, default="GROUND")
    use_selection: BoolProperty(
        name="Toute la sélection",
        description="Aligne chaque maillage sélectionné séparément",
        default=False,
    )
    last_report: StringProperty(name="Dernier résultat", default="")


class SCANAUTOPLACE_OT_align(Operator):
    bl_idname = "scan_autoplace.align"
    bl_label = "Aligner le scan sur le monde"
    bl_description = (
        "Pose le maillage sur les axes du monde et met l'origine de l'objet en 0,0,0. "
        "La position, la rotation et l'échelle sont intégrées au maillage"
    )
    bl_options = {"REGISTER", "UNDO"}

    preset: EnumProperty(name="Lecture", items=PRESET_ITEMS, default="ROCKER")
    anchor: EnumProperty(name="Ancrage", items=ANCHOR_ITEMS, default="GROUND")
    use_selection: BoolProperty(name="Toute la sélection", default=False)

    @classmethod
    def poll(cls, context):
        return _poll(cls, context)

    def invoke(self, context, event):
        settings = context.scene.hina_tools.autoplace
        self.preset = settings.preset
        self.anchor = settings.anchor
        self.use_selection = settings.use_selection
        return self.execute(context)

    def execute(self, context):
        done, skipped = _run(
            context,
            {
                "kind": "align",
                "preset": self.preset,
                "anchor": self.anchor,
                "use_selection": self.use_selection,
            },
        )
        return _finish(self, context, done, skipped)


class SCANAUTOPLACE_OT_rotate(Operator):
    bl_idname = "scan_autoplace.rotate"
    bl_label = "Tourner le scan"
    bl_description = "Tourne la pièce autour d'un axe du monde, sans en faire un miroir, puis la repose"
    bl_options = {"REGISTER", "UNDO"}

    axis: EnumProperty(name="Axe", items=AXIS_ITEMS, default="Z")
    angle: IntProperty(name="Angle", default=90, min=-360, max=360)
    anchor: EnumProperty(name="Ancrage", items=ANCHOR_ITEMS, default="GROUND")
    use_selection: BoolProperty(name="Toute la sélection", default=False)

    @classmethod
    def poll(cls, context):
        return _poll(cls, context)

    def invoke(self, context, event):
        settings = context.scene.hina_tools.autoplace
        self.anchor = settings.anchor
        self.use_selection = settings.use_selection
        return self.execute(context)

    def execute(self, context):
        done, skipped = _run(
            context,
            {
                "kind": "rotate",
                "axis": self.axis,
                "angle": self.angle,
                "anchor": self.anchor,
                "use_selection": self.use_selection,
            },
        )
        return _finish(self, context, done, skipped)


class SCANAUTOPLACE_OT_reseat(Operator):
    bl_idname = "scan_autoplace.reseat"
    bl_label = "Reposer le scan à l'origine"
    bl_description = "Garde l'orientation actuelle et replace l'objet selon l'ancrage, origine en 0,0,0"
    bl_options = {"REGISTER", "UNDO"}

    anchor: EnumProperty(name="Ancrage", items=ANCHOR_ITEMS, default="GROUND")
    use_selection: BoolProperty(name="Toute la sélection", default=False)

    @classmethod
    def poll(cls, context):
        return _poll(cls, context)

    def invoke(self, context, event):
        settings = context.scene.hina_tools.autoplace
        self.anchor = settings.anchor
        self.use_selection = settings.use_selection
        return self.execute(context)

    def execute(self, context):
        done, skipped = _run(
            context,
            {
                "kind": "reseat",
                "anchor": self.anchor,
                "use_selection": self.use_selection,
            },
        )
        return _finish(self, context, done, skipped)


def draw_object_menu(self, context):
    self.layout.operator(
        SCANAUTOPLACE_OT_align.bl_idname,
        text="Aligner le scan sur le monde",
        icon="ORIENTATION_GLOBAL",
    )


classes = (
    SCANAUTOPLACE_PG_Settings,
    SCANAUTOPLACE_OT_align,
    SCANAUTOPLACE_OT_rotate,
    SCANAUTOPLACE_OT_reseat,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.VIEW3D_MT_object.append(draw_object_menu)


def unregister():
    bpy.types.VIEW3D_MT_object.remove(draw_object_menu)
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
