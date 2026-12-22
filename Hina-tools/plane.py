# SPDX-License-Identifier: GPL-3.0-or-later
"""Crée un plan indépendant, aligné sur la sélection en mode Édition."""

import bpy
import bmesh
from bpy.props import BoolProperty
from bpy.props import FloatProperty
from bpy.types import Operator
from bpy.types import PropertyGroup
from mathutils import Matrix
from mathutils import Vector

# En dessous de ça, une dimension projetée est considérée comme nulle
# (sommet isolé, ou arête vue dans sa longueur).
_MIN_EXTENT = 1e-6


def _newell_normal(coords):
    """Normale d'un polygone en monde, indépendante de l'origine."""
    normal = Vector((0.0, 0.0, 0.0))
    count = len(coords)
    for index, current in enumerate(coords):
        nxt = coords[(index + 1) % count]
        normal.x += (current.y - nxt.y) * (current.z + nxt.z)
        normal.y += (current.z - nxt.z) * (current.x + nxt.x)
        normal.z += (current.x - nxt.x) * (current.y + nxt.y)
    return normal


def _world_vertex_normal(matrix_world, normal):
    """Transforme une normale locale vers le monde (gère le scale non uniforme)."""
    return matrix_world.to_3x3().inverted_safe().transposed() @ normal


def _fallback_extent(obj):
    """Taille de repli quand la sélection n'a pas de surface (sommet ou arête)."""
    span = max(float(obj.dimensions.x), float(obj.dimensions.y), float(obj.dimensions.z))
    if span < _MIN_EXTENT:
        return 1.0
    return span * 0.25


def _perpendicular_to_edge(direction):
    """Une normale stable, perpendiculaire à l'arête, pour qu'elle reste dans le plan."""
    direction = direction.normalized()
    reference = Vector((0.0, 0.0, 1.0))
    if abs(direction.dot(reference)) > 0.99:
        reference = Vector((0.0, 1.0, 0.0))
    return direction.cross(reference).normalized()


def _unique_vertices(elements, kind):
    found = []
    seen = set()
    if kind == "FACE":
        sequence = (vert for face in elements for vert in face.verts)
    elif kind == "EDGE":
        sequence = (vert for edge in elements for vert in edge.verts)
    else:
        sequence = elements
    for vert in sequence:
        if vert in seen:
            continue
        seen.add(vert)
        found.append(vert)
    return found


def _normal_from_faces(matrix_world, faces):
    """Moyenne des normales, pondérée par l'aire monde de chaque face."""
    accumulated = Vector((0.0, 0.0, 0.0))
    first = None
    for face in faces:
        coords = [matrix_world @ vert.co for vert in face.verts]
        normal = _newell_normal(coords)
        if first is None and normal.length > _MIN_EXTENT:
            first = normal.normalized()
        accumulated += normal
    return accumulated, first


def _normal_from_edges(matrix_world, edges):
    accumulated = Vector((0.0, 0.0, 0.0))
    for edge in edges:
        linked = [face for face in edge.link_faces]
        if linked:
            normal, _first = _normal_from_faces(matrix_world, linked)
        else:
            # Arête sans face : moyenne des normales de sommets, sinon perpendiculaire.
            normal = Vector((0.0, 0.0, 0.0))
            for vert in edge.verts:
                normal += _world_vertex_normal(matrix_world, vert.normal)
            if normal.length <= _MIN_EXTENT:
                direction = matrix_world @ edge.verts[1].co - matrix_world @ edge.verts[0].co
                if direction.length <= _MIN_EXTENT:
                    continue
                normal = _perpendicular_to_edge(direction)
        accumulated += normal
    return accumulated


def _normal_from_vertices(matrix_world, verts):
    accumulated = Vector((0.0, 0.0, 0.0))
    for vert in verts:
        accumulated += _world_vertex_normal(matrix_world, vert.normal)
    return accumulated


def _selection_frame(obj):
    """Centre, normale et sommets monde de la sélection.

    Retourne (center, normal, points, used_fallback_normal) ou un message d'erreur.
    """
    bm = bmesh.from_edit_mesh(obj.data)
    bm.verts.ensure_lookup_table()
    bm.edges.ensure_lookup_table()
    bm.faces.ensure_lookup_table()
    bm.normal_update()

    faces = [face for face in bm.faces if face.select]
    edges = [edge for edge in bm.edges if edge.select]
    verts = [vert for vert in bm.verts if vert.select]
    if faces:
        kind = "FACE"
        elements = faces
    elif edges:
        kind = "EDGE"
        elements = edges
    elif verts:
        kind = "VERT"
        elements = verts
    else:
        return "Sélection vide : sélectionnez au moins un sommet, une arête ou une face."

    chosen = _unique_vertices(elements, kind)
    if not chosen:
        return "Sélection vide : aucun sommet à mesurer."

    matrix_world = obj.matrix_world
    points = [matrix_world @ vert.co for vert in chosen]
    center = sum(points, Vector()) / len(points)
    directions = _edge_directions(matrix_world, elements, kind)

    first = None
    if kind == "FACE":
        accumulated, first = _normal_from_faces(matrix_world, faces)
    elif kind == "EDGE":
        accumulated = _normal_from_edges(matrix_world, edges)
    else:
        accumulated = _normal_from_vertices(matrix_world, verts)

    used_fallback = False
    if accumulated.length <= _MIN_EXTENT:
        used_fallback = True
        if first is not None:
            normal = first
        else:
            normal = Vector((0.0, 0.0, 1.0))
    else:
        normal = accumulated.normalized()
    return center, normal, points, directions, used_fallback


def _axis_key(direction):
    """Même clé pour un axe et son opposé, afin de ne tester qu'une fois."""
    axis = direction.normalized()
    if axis.x < -1e-8 or (abs(axis.x) <= 1e-8 and axis.y < -1e-8) or (
        abs(axis.x) <= 1e-8 and abs(axis.y) <= 1e-8 and axis.z < 0.0
    ):
        axis = -axis
    return (round(axis.x, 4), round(axis.y, 4), round(axis.z, 4))


def _edge_directions(matrix_world, elements, kind):
    if kind == "FACE":
        edges = {edge for face in elements for edge in face.edges}
    elif kind == "EDGE":
        edges = elements
    else:
        return []
    directions = []
    for edge in edges:
        direction = matrix_world @ edge.verts[1].co - matrix_world @ edge.verts[0].co
        if direction.length > _MIN_EXTENT:
            directions.append(direction)
    return directions


def _longest_chord(points):
    """Plus grand écart entre sommets. Sert quand aucune arête n'est sélectionnée."""
    if len(points) > 64:
        step = max(len(points) // 32, 1)
        points = points[::step]
    best = None
    best_length = 0.0
    for index, origin in enumerate(points):
        for other in points[index + 1 :]:
            delta = other - origin
            length = delta.length
            if length > best_length:
                best_length = length
                best = delta
    return best


def _projected_size(center, normal, points, directions, fallback):
    """Largeur, hauteur et rotation du plus petit rectangle qui contient la sélection.

    Z reste la normale. Dans le plan, on essaie les directions des arêtes
    (et, à défaut, l'axe X de to_track_quat) et on garde le rectangle le plus
    serré. Un cadre arbitraire élargirait un simple carré au-delà de « 2 fois ».
    """
    z_axis = normal.normalized()
    candidates = []
    seen = set()

    def add_candidate(direction):
        flat = direction - z_axis * direction.dot(z_axis)
        if flat.length <= _MIN_EXTENT:
            return
        axis = flat.normalized()
        key = _axis_key(axis)
        if key in seen:
            return
        seen.add(key)
        candidates.append(axis)

    for direction in directions:
        add_candidate(direction)
    if not candidates:
        chord = _longest_chord(points)
        if chord is not None:
            add_candidate(chord)
    track_x = normal.to_track_quat("Z", "Y").to_matrix() @ Vector((1.0, 0.0, 0.0))
    add_candidate(track_x)
    if not candidates:
        # Normale parallèle au hint de to_track_quat : on force un axe du monde.
        add_candidate(Vector((1.0, 0.0, 0.0)))
        add_candidate(Vector((0.0, 1.0, 0.0)))

    best = None
    best_area = None
    for axis_x in candidates:
        axis_y = z_axis.cross(axis_x).normalized()
        axis_x = axis_y.cross(z_axis).normalized()
        xs = [(point - center).dot(axis_x) for point in points]
        ys = [(point - center).dot(axis_y) for point in points]
        width = max(xs) - min(xs)
        height = max(ys) - min(ys)
        score_w = width if width >= _MIN_EXTENT else fallback
        score_h = height if height >= _MIN_EXTENT else fallback
        area = score_w * score_h
        if best_area is None or area < best_area:
            best_area = area
            best = (axis_x, axis_y, width, height)

    axis_x, axis_y, width, height = best
    if width < _MIN_EXTENT:
        width = fallback
    if height < _MIN_EXTENT:
        height = fallback
    # Colonnes = axes locaux exprimés dans le monde. Local +Z devient la normale.
    rotation = Matrix((axis_x, axis_y, z_axis)).transposed()
    return width, height, rotation


def _link_object(source, mesh):
    plane = bpy.data.objects.new("Plan aligné", mesh)
    collection = source.users_collection[0] if source.users_collection else bpy.context.scene.collection
    collection.objects.link(plane)
    return plane


def _activate_plane(context, plane):
    bpy.ops.object.mode_set(mode="OBJECT")
    for other in context.selected_objects:
        other.select_set(False)
    plane.select_set(True)
    context.view_layer.objects.active = plane


class CREATEPLANE_PG_Settings(PropertyGroup):
    scale_multiplier: FloatProperty(
        name="Multiplicateur",
        description="Le plan est élargi de ce facteur par rapport à la sélection. 2 = deux fois plus grand",
        min=0.01,
        soft_max=10.0,
        default=2.0,
        precision=2,
    )
    select_new: BoolProperty(
        name="Sélectionner le plan",
        description="Passe en mode Objet et sélectionne le nouveau plan. Sinon, vous restez sur le maillage d'origine",
        default=True,
    )


class CREATEPLANE_OT_create(Operator):
    bl_idname = "mesh.create_aligned_plane"
    bl_label = "Créer un plan aligné (x2)"
    bl_description = (
        "Crée un nouvel objet plan, plaqué sur la sélection, "
        "orienté selon sa normale et au moins deux fois plus grand"
    )
    bl_options = {"REGISTER", "UNDO"}

    scale_multiplier: FloatProperty(
        name="Multiplicateur",
        description="Facteur appliqué à la largeur et à la hauteur de la sélection",
        min=0.01,
        soft_max=10.0,
        default=2.0,
        precision=2,
    )
    select_new: BoolProperty(
        name="Sélectionner le plan",
        description="Passe en mode Objet et sélectionne le nouveau plan",
        default=True,
    )

    @classmethod
    def poll(cls, context):
        obj = context.edit_object
        if obj is None or obj.type != "MESH" or context.mode != "EDIT_MESH":
            cls.poll_message_set("Passez en mode Édition sur un maillage")
            return False
        bm = bmesh.from_edit_mesh(obj.data)
        if any(vert.select for vert in bm.verts):
            return True
        cls.poll_message_set("Sélectionnez au moins un sommet, une arête ou une face")
        return False

    def invoke(self, context, event):
        settings = context.scene.hina_tools.plane
        self.scale_multiplier = settings.scale_multiplier
        self.select_new = settings.select_new
        return self.execute(context)

    def execute(self, context):
        obj = context.edit_object
        if obj is None or obj.type != "MESH" or context.mode != "EDIT_MESH":
            self.report({"WARNING"}, "Passez en mode Édition sur un maillage.")
            return {"CANCELLED"}

        frame = _selection_frame(obj)
        if isinstance(frame, str):
            self.report({"WARNING"}, frame)
            return {"CANCELLED"}
        center, normal, points, directions, used_fallback = frame

        width, height, rotation = _projected_size(
            center,
            normal,
            points,
            directions,
            _fallback_extent(obj),
        )
        # Le quad est centré sur l'origine locale : la matrice porte la position et l'orientation.
        half_x = width * self.scale_multiplier * 0.5
        half_y = height * self.scale_multiplier * 0.5
        mesh = bpy.data.meshes.new("Plan aligné")
        mesh.from_pydata(
            [
                (-half_x, -half_y, 0.0),
                (half_x, -half_y, 0.0),
                (half_x, half_y, 0.0),
                (-half_x, half_y, 0.0),
            ],
            [],
            [(0, 1, 2, 3)],
        )
        mesh.update()

        plane = _link_object(obj, mesh)
        matrix = rotation.to_4x4()
        matrix.translation = center
        plane.matrix_world = matrix

        if self.select_new:
            _activate_plane(context, plane)

        full_width = width * self.scale_multiplier
        full_height = height * self.scale_multiplier
        if used_fallback:
            self.report(
                {"WARNING"},
                f"{plane.name} créé ({full_width:.3f} × {full_height:.3f}), normale de repli.",
            )
        else:
            self.report(
                {"INFO"},
                f"{plane.name} créé ({full_width:.3f} × {full_height:.3f}).",
            )
        return {"FINISHED"}


def draw_edit_context_menu(self, context):
    self.layout.separator()
    self.layout.operator(CREATEPLANE_OT_create.bl_idname, text="Créer un plan aligné (x2)")


def _edit_context_menu():
    return getattr(bpy.types, "VIEW3D_MT_edit_mesh_context_menu", None)


classes = (
    CREATEPLANE_PG_Settings,
    CREATEPLANE_OT_create,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    menu = _edit_context_menu()
    if menu is not None:
        menu.append(draw_edit_context_menu)


def unregister():
    menu = _edit_context_menu()
    if menu is not None:
        menu.remove(draw_edit_context_menu)
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
