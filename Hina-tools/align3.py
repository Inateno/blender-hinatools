# SPDX-License-Identifier: GPL-3.0-or-later
"""Aligne des objets sources sur une cible, à partir de trois paires de sommets."""

import bpy
import bmesh
import blf
import gpu
import numpy as np
from bpy.props import CollectionProperty
from bpy.props import EnumProperty
from bpy.props import FloatVectorProperty
from bpy.props import IntProperty
from bpy.props import StringProperty
from bpy.types import Operator
from bpy.types import PropertyGroup
from bpy_extras import view3d_utils
from gpu_extras.batch import batch_for_shader
from mathutils import Matrix
from mathutils import Vector

# En dessous, le triangle des trois points est considéré comme plat.
_MIN_AREA = 1e-8

_SOURCE_LABELS = ("A", "B", "C")
_TARGET_LABELS = ("DA", "DB", "DC")
_SOURCE_COLORS = (
    (1.0, 0.28, 0.22, 1.0),
    (0.25, 0.85, 0.35, 1.0),
    (0.30, 0.50, 1.0, 1.0),
)
_TARGET_COLORS = (
    (1.0, 0.72, 0.15, 1.0),
    (0.15, 0.85, 0.90, 1.0),
    (0.90, 0.35, 0.85, 1.0),
)

_DRAW_HANDLE = None


class HINA_PG_AlignObject(PropertyGroup):
    name: StringProperty()


class HINA_PG_AlignPoint(PropertyGroup):
    object_name: StringProperty()
    vertex_index: IntProperty(default=-1)
    world: FloatVectorProperty(size=3, subtype="XYZ")


class HINA_PG_AlignSaved(PropertyGroup):
    object_name: StringProperty()
    matrix: FloatVectorProperty(size=16)


class HINA_PG_Align3(PropertyGroup):
    stage: EnumProperty(
        items=(
            ("IDLE", "Repos", ""),
            ("PICK_SOURCE", "Points de départ", ""),
            ("SOURCE_READY", "Objets cibles", ""),
            ("PICK_TARGET", "Points cible", ""),
            ("DONE", "Aligné", ""),
        ),
        default="IDLE",
    )
    message: StringProperty(default="")
    source_objects: CollectionProperty(type=HINA_PG_AlignObject)
    target_objects: CollectionProperty(type=HINA_PG_AlignObject)
    source_points: CollectionProperty(type=HINA_PG_AlignPoint)
    target_points: CollectionProperty(type=HINA_PG_AlignPoint)
    saved_matrices: CollectionProperty(type=HINA_PG_AlignSaved)


def _settings(context):
    return context.scene.hina_tools.align3


def _tag_redraw(context, panel=True):
    window_manager = context.window_manager
    if window_manager is None:
        return
    for window in window_manager.windows:
        screen = window.screen
        if screen is None:
            continue
        for area in screen.areas:
            if area.type != "VIEW_3D":
                continue
            if panel:
                area.tag_redraw()
                continue
            # Le panneau ne doit pas être reconstruit à chaque mouvement de souris,
            # sinon les boutons X perdent le clic.
            for region in area.regions:
                if region.type == "WINDOW":
                    region.tag_redraw()


def _set_status(context, text):
    workspace = context.workspace
    if workspace is not None:
        workspace.status_text_set(text)


def _clear_status(context):
    workspace = context.workspace
    if workspace is not None:
        workspace.status_text_set(None)


def _named_objects(collection):
    objects = []
    for item in collection:
        obj = bpy.data.objects.get(item.name)
        if obj is not None and obj.type == "MESH":
            objects.append(obj)
    return objects


def _store_names(collection, objects):
    collection.clear()
    for obj in objects:
        item = collection.add()
        item.name = obj.name


def _point_world(point):
    obj = bpy.data.objects.get(point.object_name)
    if obj is not None and obj.type == "MESH" and point.vertex_index >= 0:
        if obj.mode == "EDIT":
            mesh = bmesh.from_edit_mesh(obj.data)
            mesh.verts.ensure_lookup_table()
            if point.vertex_index < len(mesh.verts):
                local = mesh.verts[point.vertex_index].co.copy()
                return obj.matrix_world @ local
        elif point.vertex_index < len(obj.data.vertices):
            local = obj.data.vertices[point.vertex_index].co.copy()
            return obj.matrix_world @ local
    return Vector(point.world)


def _basis_matrix(p1, p2, p3):
    """Repère orthonormé : X vers p2, Z normal au plan, origine p1."""
    x_axis = p2 - p1
    if x_axis.length < _MIN_AREA:
        return None
    x_axis.normalize()
    z_axis = x_axis.cross(p3 - p1)
    if z_axis.length < _MIN_AREA:
        return None
    z_axis.normalize()
    y_axis = z_axis.cross(x_axis)
    if y_axis.length < _MIN_AREA:
        return None
    y_axis.normalize()
    return Matrix((
        (x_axis.x, y_axis.x, z_axis.x, p1.x),
        (x_axis.y, y_axis.y, z_axis.y, p1.y),
        (x_axis.z, y_axis.z, z_axis.z, p1.z),
        (0.0, 0.0, 0.0, 1.0),
    ))


_DISTANCE_PAIRS = (
    (0, 1, "A-B", "DA-DB"),
    (0, 2, "A-C", "DA-DC"),
    (1, 2, "B-C", "DB-DC"),
)
# Écart accepté : 0,2 % de la distance, avec un plancher pour les très petites longueurs.
_DISTANCE_REL_TOL = 0.002
_DISTANCE_ABS_TOL = 1e-4


def _pair_distances(points):
    coords = [_point_world(point) for point in points]
    return [
        (coords[i] - coords[j]).length
        for i, j, _src, _dst in _DISTANCE_PAIRS
    ]


def distance_rows(settings):
    """Lignes de contrôle : distances source, distances cible, écart."""
    if len(settings.source_points) != 3:
        return []
    source = _pair_distances(settings.source_points)
    if len(settings.target_points) != 3:
        return [
            f"{_DISTANCE_PAIRS[i][2]}  {source[i]:.4f}"
            for i in range(3)
        ]
    target = _pair_distances(settings.target_points)
    rows = []
    for i, (_a, _b, src_label, dst_label) in enumerate(_DISTANCE_PAIRS):
        gap = abs(source[i] - target[i])
        rows.append(
            f"{src_label} {source[i]:.4f}   {dst_label} {target[i]:.4f}   écart {gap:.4f}"
        )
    return rows


def distance_mismatch(settings):
    """Message si les triangles n'ont pas les mêmes distances, sinon chaîne vide."""
    if len(settings.source_points) != 3 or len(settings.target_points) != 3:
        return ""
    source = _pair_distances(settings.source_points)
    target = _pair_distances(settings.target_points)
    problems = []
    for i, (_a, _b, src_label, dst_label) in enumerate(_DISTANCE_PAIRS):
        gap = abs(source[i] - target[i])
        limit = max(_DISTANCE_ABS_TOL, _DISTANCE_REL_TOL * max(source[i], target[i]))
        if gap > limit:
            problems.append(
                f"{src_label} {source[i]:.4f} / {dst_label} {target[i]:.4f} (écart {gap:.4f})"
            )
    if not problems:
        return ""
    return "Les distances ne correspondent pas : " + " ; ".join(problems)


def _points_collinear(points):
    if len(points) != 3:
        return True
    coords = [_point_world(point) for point in points]
    return _basis_matrix(coords[0], coords[1], coords[2]) is None


def _matrix_to_flat(matrix):
    flat = []
    for row in matrix:
        flat.extend(row)
    return flat


def _flat_to_matrix(flat):
    return Matrix((flat[0:4], flat[4:8], flat[8:12], flat[12:16]))


def _depth(obj):
    depth = 0
    parent = obj.parent
    while parent is not None:
        depth += 1
        parent = parent.parent
    return depth


def _ensure_object_mode(context):
    if context.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")


def _enter_vertex_edit(context, objects):
    _ensure_object_mode(context)
    for obj in context.view_layer.objects:
        obj.select_set(False)
    for obj in objects:
        obj.hide_set(False)
        obj.select_set(True)
    context.view_layer.objects.active = objects[0]
    bpy.ops.object.mode_set(mode="EDIT")
    bpy.ops.mesh.select_mode(use_extend=False, use_expand=False, type="VERT")
    bpy.ops.mesh.select_all(action="DESELECT")


def _select_vertex(obj, index, selected):
    if obj.mode != "EDIT" or index < 0:
        return
    mesh = bmesh.from_edit_mesh(obj.data)
    mesh.verts.ensure_lookup_table()
    if index >= len(mesh.verts):
        return
    vert = mesh.verts[index]
    vert.select = selected
    if selected:
        mesh.select_history.add(vert)
    else:
        mesh.select_history.discard(vert)
    bmesh.update_edit_mesh(obj.data, loop_triangles=False, destructive=False)


def _ensure_draw():
    global _DRAW_HANDLE
    if _DRAW_HANDLE is None:
        _DRAW_HANDLE = bpy.types.SpaceView3D.draw_handler_add(
            _draw_points, (), "WINDOW", "POST_PIXEL"
        )


def _remove_draw():
    global _DRAW_HANDLE
    if _DRAW_HANDLE is not None:
        bpy.types.SpaceView3D.draw_handler_remove(_DRAW_HANDLE, "WINDOW")
        _DRAW_HANDLE = None


def _draw_disk(shader, center, radius, color):
    segments = 16
    coords = [center]
    for step in range(segments + 1):
        angle = (step / segments) * 6.283185307179586
        coords.append((center[0] + radius * np.cos(angle), center[1] + radius * np.sin(angle)))
    indices = [(0, step, step + 1) for step in range(1, segments + 1)]
    batch = batch_for_shader(shader, "TRIS", {"pos": coords}, indices=indices)
    shader.uniform_float("color", color)
    batch.draw(shader)


def _draw_points():
    context = bpy.context
    region = context.region
    region_data = context.region_data
    scene = context.scene
    if region is None or region_data is None or scene is None:
        return
    settings = getattr(getattr(scene, "hina_tools", None), "align3", None)
    if settings is None or settings.stage == "IDLE":
        return
    try:
        gpu.state.blend_set("ALPHA")
        shader = gpu.shader.from_builtin("UNIFORM_COLOR")
        shader.bind()
    except Exception:
        return
    groups = (
        (settings.source_points, _SOURCE_LABELS, _SOURCE_COLORS),
        (settings.target_points, _TARGET_LABELS, _TARGET_COLORS),
    )
    font_id = 0
    blf.size(font_id, 16.0)
    for points, labels, colors in groups:
        for index, point in enumerate(points):
            if index >= 3:
                break
            world = _point_world(point)
            screen = view3d_utils.location_3d_to_region_2d(region, region_data, world)
            if screen is None:
                continue
            color = colors[index]
            _draw_disk(shader, (screen.x, screen.y), 8.0, (0.05, 0.05, 0.05, 0.85))
            _draw_disk(shader, (screen.x, screen.y), 6.0, color)
            blf.color(font_id, color[0], color[1], color[2], 1.0)
            blf.position(font_id, screen.x + 10.0, screen.y + 8.0, 0.0)
            blf.draw(font_id, labels[index])
    gpu.state.blend_set("NONE")


def _reset(context):
    settings = _settings(context)
    settings.source_objects.clear()
    settings.target_objects.clear()
    settings.source_points.clear()
    settings.target_points.clear()
    settings.saved_matrices.clear()
    settings.stage = "IDLE"
    settings.message = ""
    _stop_timer()
    _remove_draw()
    _clear_status(context)
    _tag_redraw(context)


def _current_points(settings):
    if settings.stage == "PICK_SOURCE":
        return settings.source_points, _SOURCE_LABELS, _named_objects(settings.source_objects)
    if settings.stage == "PICK_TARGET":
        return settings.target_points, _TARGET_LABELS, _named_objects(settings.target_objects)
    return None, None, None


def _trim_points(points):
    while len(points) > 3:
        points.remove(len(points) - 1)


def _write_point(item, obj, index, world):
    item.object_name = obj.name
    item.vertex_index = index
    item.world = world


def _add_picked_point(context, picked):
    settings = _settings(context)
    points, labels, _objects = _current_points(settings)
    if points is None:
        return "Aucun point n'est attendu."
    _trim_points(points)
    obj, index, world = picked
    for slot, point in enumerate(points):
        if point.object_name == obj.name and point.vertex_index == index:
            if slot < 2 or len(points) < 3:
                return "Ce sommet est déjà dans la liste."
            return ""
    if len(points) >= 3:
        # A et B restent fixes. Chaque nouveau clic remplace C, ou DC.
        previous = points[2]
        previous_obj = bpy.data.objects.get(previous.object_name)
        if previous_obj is not None:
            _select_vertex(previous_obj, previous.vertex_index, False)
        _write_point(points[2], obj, index, world)
    else:
        item = points.add()
        _write_point(item, obj, index, world)
    _select_vertex(obj, index, True)
    label = labels[min(len(points), 3) - 1]
    settings.message = f"Point {label} enregistré."
    _tag_redraw(context)
    return ""


def _snapshot_vert(vert):
    """Copie index et position avant tout recalcul qui invaliderait le BMVert."""
    return vert.index, vert.co.copy()


def _chosen_vertex(obj, already):
    """Dernier sommet cliqué, ou le seul sommet nouvellement sélectionné."""
    if obj.mode != "EDIT" or obj.type != "MESH":
        return None
    mesh = bmesh.from_edit_mesh(obj.data)
    mesh.verts.ensure_lookup_table()
    for elem in reversed(list(mesh.select_history)):
        if isinstance(elem, bmesh.types.BMVert) and elem.select:
            if (obj.name, elem.index) not in already:
                return _snapshot_vert(elem)
            return None
    fresh = [
        vert for vert in mesh.verts
        if vert.select and (obj.name, vert.index) not in already
    ]
    if len(fresh) == 1:
        return _snapshot_vert(fresh[0])
    return None


def _sync_from_selection(context):
    """Ajoute le sommet cliqué. Les boutons du panneau restent cliquables."""
    settings = _settings(context)
    points, _labels, objects = _current_points(settings)
    if points is None:
        return
    _trim_points(points)
    already = {(point.object_name, point.vertex_index) for point in points}
    ordered = []
    active = context.view_layer.objects.active if context.view_layer else None
    if active is not None:
        ordered.append(active)
    for obj in objects:
        if obj not in ordered:
            ordered.append(obj)
    for obj in ordered:
        chosen = _chosen_vertex(obj, already)
        if chosen is None:
            continue
        index, local = chosen
        _add_picked_point(context, (obj, index, obj.matrix_world @ local))
        for point in points:
            recorded = bpy.data.objects.get(point.object_name)
            if recorded is not None:
                _select_vertex(recorded, point.vertex_index, True)
        return


def _timer_tick():
    context = bpy.context
    scene = getattr(context, "scene", None)
    settings = getattr(getattr(scene, "hina_tools", None), "align3", None)
    if settings is None or settings.stage not in {"PICK_SOURCE", "PICK_TARGET"}:
        return None
    try:
        _sync_from_selection(context)
    except (AttributeError, ReferenceError, RuntimeError):
        pass
    return 0.1


def _ensure_timer():
    if not bpy.app.timers.is_registered(_timer_tick):
        bpy.app.timers.register(_timer_tick, first_interval=0.05)


def _stop_timer():
    if bpy.app.timers.is_registered(_timer_tick):
        bpy.app.timers.unregister(_timer_tick)


def begin_source(context):
    settings = _settings(context)
    if settings.stage != "IDLE":
        return "Une opération d'alignement est déjà en cours."
    _ensure_object_mode(context)
    meshes = [
        obj for obj in context.selected_objects
        if obj.type == "MESH" and obj.visible_get() and not obj.library
    ]
    if not meshes:
        return "Sélectionnez au moins un maillage à déplacer."
    _store_names(settings.source_objects, meshes)
    settings.source_points.clear()
    settings.target_points.clear()
    settings.target_objects.clear()
    settings.saved_matrices.clear()
    settings.stage = "PICK_SOURCE"
    settings.message = "Cliquez les points A, B puis C."
    _ensure_draw()
    _ensure_timer()
    _enter_vertex_edit(context, meshes)
    _set_status(context, "Alignement 3 points : cliquez A, B, C")
    _tag_redraw(context)
    return ""


def confirm_source(context):
    settings = _settings(context)
    if settings.stage != "PICK_SOURCE":
        return "Les points de départ ne sont pas en cours de sélection."
    if len(settings.source_points) != 3:
        return "Choisissez les 3 points A, B et C."
    if _points_collinear(settings.source_points):
        return "Les points A, B et C sont alignés. Choisissez trois points non colinéaires."
    _ensure_object_mode(context)
    for obj in context.view_layer.objects:
        obj.select_set(False)
    settings.stage = "SOURCE_READY"
    _stop_timer()
    settings.message = (
        "Vérifiez votre sélection, si elle est bonne veuillez sélectionner "
        "les prochains objets sur lesquels choisir les points cible, "
        "sinon cliquez sur Éditer pour corriger vos points."
    )
    _set_status(context, settings.message)
    _tag_redraw(context)
    return ""


def edit_source(context):
    """Revient à l'étape 1 pour corriger A, B et C."""
    settings = _settings(context)
    if settings.stage != "SOURCE_READY":
        return "L'édition des points de départ n'est pas disponible."
    sources = _named_objects(settings.source_objects)
    if not sources:
        return "Les objets sources sont introuvables."
    settings.target_objects.clear()
    settings.target_points.clear()
    settings.stage = "PICK_SOURCE"
    settings.message = "Cliquez les points A, B puis C."
    _ensure_draw()
    _ensure_timer()
    _enter_vertex_edit(context, sources)
    for point in settings.source_points:
        obj = bpy.data.objects.get(point.object_name)
        if obj is not None:
            _select_vertex(obj, point.vertex_index, True)
    _set_status(context, "Alignement 3 points : cliquez A, B, C")
    _tag_redraw(context)
    return ""


def begin_target(context):
    settings = _settings(context)
    if settings.stage != "SOURCE_READY":
        return "Validez d'abord les 3 points de départ."
    _ensure_object_mode(context)
    source_names = {item.name for item in settings.source_objects}
    selected = [
        obj for obj in context.selected_objects
        if obj.type == "MESH" and obj.visible_get()
    ]
    if any(obj.name in source_names for obj in selected):
        return "Les objets sources ne peuvent pas servir de cible."
    targets = [obj for obj in selected if not obj.library]
    if not targets:
        return "Sélectionnez les objets cibles."
    _store_names(settings.target_objects, targets)
    settings.target_points.clear()
    settings.stage = "PICK_TARGET"
    settings.message = "Veuillez sélectionner 3 points cible"
    _ensure_timer()
    _enter_vertex_edit(context, targets)
    _set_status(context, "Alignement 3 points : cliquez DA, DB, DC")
    _tag_redraw(context)
    return ""


def apply_alignment(context):
    settings = _settings(context)
    if settings.stage != "PICK_TARGET":
        return "Les points cible ne sont pas en cours de sélection."
    if len(settings.target_points) != 3:
        return "Choisissez les 3 points DA, DB et DC."
    if _points_collinear(settings.source_points):
        return "Les points A, B et C sont alignés. Choisissez trois points non colinéaires."
    if _points_collinear(settings.target_points):
        return "Les points DA, DB et DC sont alignés. Choisissez trois points non colinéaires."
    mismatch = distance_mismatch(settings)
    if mismatch:
        return mismatch

    source_coords = [_point_world(point) for point in settings.source_points]
    target_coords = [_point_world(point) for point in settings.target_points]
    source_matrix = _basis_matrix(*source_coords)
    target_matrix = _basis_matrix(*target_coords)
    if source_matrix is None or target_matrix is None:
        return "Les trois points sont alignés. Le repère ne peut pas être construit."

    sources = _named_objects(settings.source_objects)
    if not sources:
        return "Les objets sources sont introuvables."
    targets = {obj.name for obj in _named_objects(settings.target_objects)}
    if any(obj.name in targets for obj in sources):
        return "L'objet cible ne doit pas être déplacé."

    transform = target_matrix @ source_matrix.inverted()
    settings.saved_matrices.clear()
    for obj in sources:
        saved = settings.saved_matrices.add()
        saved.object_name = obj.name
        saved.matrix = _matrix_to_flat(obj.matrix_world)

    _ensure_object_mode(context)
    # Les parents d'abord : un enfant suit son parent, puis reçoit sa matrice monde finale.
    ordered = sorted(sources, key=_depth)
    for obj in ordered:
        obj.matrix_world = transform @ obj.matrix_world
    context.view_layer.update()

    for obj in context.view_layer.objects:
        obj.select_set(False)
    for obj in sources:
        obj.select_set(True)
    context.view_layer.objects.active = sources[0]
    settings.stage = "DONE"
    settings.message = "Alignement appliqué. Validez, ou annulez pour tout remettre en place."
    _set_status(context, settings.message)
    _tag_redraw(context)
    return ""


def validate_alignment(context):
    settings = _settings(context)
    if settings.stage != "DONE":
        return "Aucun alignement à valider."
    _reset(context)
    return ""


def cancel_alignment(context):
    settings = _settings(context)
    if settings.stage == "IDLE":
        return "Aucune opération à annuler."
    if settings.stage == "DONE":
        _ensure_object_mode(context)
        saved_objects = []
        for item in settings.saved_matrices:
            obj = bpy.data.objects.get(item.object_name)
            if obj is not None:
                saved_objects.append((obj, _flat_to_matrix(item.matrix)))
        for obj, matrix in sorted(saved_objects, key=lambda pair: _depth(pair[0])):
            obj.matrix_world = matrix
        context.view_layer.update()
    _reset(context)
    return ""


def remove_point(context, side, index):
    settings = _settings(context)
    if side == "SOURCE":
        if settings.stage != "PICK_SOURCE":
            return "Les points de départ ne peuvent plus être modifiés."
        points = settings.source_points
        labels = _SOURCE_LABELS
    elif side == "TARGET":
        if settings.stage != "PICK_TARGET":
            return "Les points cible ne peuvent plus être modifiés."
        points = settings.target_points
        labels = _TARGET_LABELS
    else:
        return "Liste de points inconnue."
    if index < 0 or index >= len(points):
        return "Ce point n'est plus dans la liste."
    point = points[index]
    object_name = point.object_name
    vertex_index = point.vertex_index
    points.remove(index)
    obj = bpy.data.objects.get(object_name)
    if obj is not None:
        try:
            _select_vertex(obj, vertex_index, False)
        except (ReferenceError, RuntimeError):
            pass
    if len(points) < 3:
        settings.message = f"Cliquez le point {labels[len(points)]}."
    _tag_redraw(context)
    return ""


class HINA_OT_align3_start(Operator):
    bl_idname = "hina.align3_start"
    bl_label = "Sélectionner 3 points de départ"
    bl_description = "Passe en mode Édition et enregistre les sommets A, B et C des objets à déplacer"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        error = begin_source(context)
        if error:
            self.report({"WARNING"}, error)
            return {"CANCELLED"}
        return {"FINISHED"}

    def invoke(self, context, event):
        result = self.execute(context)
        if result == {"FINISHED"}:
            bpy.ops.hina.align3_pick("INVOKE_DEFAULT")
        return result


class HINA_OT_align3_pick(Operator):
    bl_idname = "hina.align3_pick"
    bl_label = "Choisir un sommet"
    bl_description = "Cliquez un sommet pour l'ajouter à la liste"
    bl_options = {"INTERNAL"}

    def invoke(self, context, event):
        context.window_manager.modal_handler_add(self)
        return {"RUNNING_MODAL"}

    def modal(self, context, event):
        settings = _settings(context)
        if settings.stage not in {"PICK_SOURCE", "PICK_TARGET"}:
            _clear_status(context)
            return {"FINISHED"}
        if event.type == "ESC" and event.value == "PRESS":
            cancel_alignment(context)
            return {"CANCELLED"}
        # Ne pas avaler le clic : OK, Abandonner et les croix doivent le recevoir.
        # Le sommet est lu ensuite dans l'historique de sélection.
        try:
            _sync_from_selection(context)
        except ReferenceError:
            pass
        if event.type in {"MOUSEMOVE", "INBETWEEN_MOUSEMOVE"}:
            _tag_redraw(context, panel=False)
        return {"PASS_THROUGH"}


class HINA_OT_align3_confirm(Operator):
    bl_idname = "hina.align3_confirm"
    bl_label = "OK"
    bl_description = "Valide les points de départ et demande les objets cibles"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        error = confirm_source(context)
        if error:
            self.report({"ERROR"}, error)
            return {"CANCELLED"}
        return {"FINISHED"}


class HINA_OT_align3_edit(Operator):
    bl_idname = "hina.align3_edit"
    bl_label = "Éditer"
    bl_description = "Revient à la sélection des points A, B et C"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        error = edit_source(context)
        if error:
            self.report({"WARNING"}, error)
            return {"CANCELLED"}
        return {"FINISHED"}

    def invoke(self, context, event):
        result = self.execute(context)
        if result == {"FINISHED"}:
            bpy.ops.hina.align3_pick("INVOKE_DEFAULT")
        return result


class HINA_OT_align3_next(Operator):
    bl_idname = "hina.align3_next"
    bl_label = "Suivant"
    bl_description = "Passe en mode Édition sur les objets cibles pour choisir DA, DB et DC"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        error = begin_target(context)
        if error:
            self.report({"WARNING"}, error)
            return {"CANCELLED"}
        return {"FINISHED"}

    def invoke(self, context, event):
        result = self.execute(context)
        if result == {"FINISHED"}:
            bpy.ops.hina.align3_pick("INVOKE_DEFAULT")
        return result


class HINA_OT_align3_apply(Operator):
    bl_idname = "hina.align3_apply"
    bl_label = "Aligner !"
    bl_description = "Déplace les objets sources pour faire coïncider A-B-C avec DA-DB-DC"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        error = apply_alignment(context)
        if error:
            self.report({"ERROR"}, error)
            return {"CANCELLED"}
        self.report({"INFO"}, "Objets sources alignés.")
        return {"FINISHED"}


class HINA_OT_align3_validate(Operator):
    bl_idname = "hina.align3_validate"
    bl_label = "Valider"
    bl_description = "Garde l'alignement, efface les aides visuelles et réinitialise l'outil"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        error = validate_alignment(context)
        if error:
            self.report({"WARNING"}, error)
            return {"CANCELLED"}
        return {"FINISHED"}


class HINA_OT_align3_cancel(Operator):
    bl_idname = "hina.align3_cancel"
    bl_label = "Annuler"
    bl_description = "Annule l'alignement et réinitialise l'outil"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        error = cancel_alignment(context)
        if error:
            self.report({"WARNING"}, error)
            return {"CANCELLED"}
        self.report({"INFO"}, "Alignement annulé.")
        return {"FINISHED"}


class HINA_OT_align3_remove(Operator):
    bl_idname = "hina.align3_remove"
    bl_label = "Retirer le point"
    bl_description = "Retire ce point. Les suivants remontent, et le point manquant doit être recliqué"
    bl_options = {"INTERNAL"}

    side: StringProperty(default="SOURCE")
    index: IntProperty(default=0)

    def execute(self, context):
        error = remove_point(context, self.side, self.index)
        if error:
            self.report({"WARNING"}, error)
            return {"CANCELLED"}
        return {"FINISHED"}


class HINA_OT_align3_abort(Operator):
    bl_idname = "hina.align3_abort"
    bl_label = "Abandonner"
    bl_description = "Quitte l'alignement en cours sans déplacer les objets"
    bl_options = {"REGISTER", "UNDO"}

    def execute(self, context):
        settings = _settings(context)
        if settings.stage in {"IDLE", "DONE"}:
            self.report({"WARNING"}, "Rien à abandonner.")
            return {"CANCELLED"}
        _ensure_object_mode(context)
        _reset(context)
        return {"FINISHED"}


classes = (
    HINA_PG_AlignObject,
    HINA_PG_AlignPoint,
    HINA_PG_AlignSaved,
    HINA_PG_Align3,
    HINA_OT_align3_start,
    HINA_OT_align3_pick,
    HINA_OT_align3_confirm,
    HINA_OT_align3_edit,
    HINA_OT_align3_next,
    HINA_OT_align3_apply,
    HINA_OT_align3_validate,
    HINA_OT_align3_cancel,
    HINA_OT_align3_remove,
    HINA_OT_align3_abort,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    _stop_timer()
    _remove_draw()
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
