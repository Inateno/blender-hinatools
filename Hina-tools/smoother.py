import bmesh
import bpy
from bpy.props import BoolProperty
from bpy.props import FloatProperty
from bpy.props import IntProperty
from bpy.types import Operator
from bpy.types import PropertyGroup


def _other_vert(edge, vert):
    v0 = edge.verts[0]
    return edge.verts[1] if v0 == vert else v0


def _collect_ring_distances(selected_verts, max_distance):
    distances = {vert: 0 for vert in selected_verts}
    frontier = list(selected_verts)

    for distance in range(1, max_distance + 1):
        next_frontier = []
        for vert in frontier:
            for edge in vert.link_edges:
                neighbor = _other_vert(edge, vert)
                if neighbor in distances:
                    continue
                distances[neighbor] = distance
                next_frontier.append(neighbor)
        if not next_frontier:
            break
        frontier = next_frontier
    return distances


def _compute_boundary(selected_verts):
    selected_set = set(selected_verts)
    boundary = set()
    for vert in selected_set:
        for edge in vert.link_edges:
            if _other_vert(edge, vert) not in selected_set:
                boundary.add(vert)
                break
    return boundary


class MESHSMOOTHER_PG_Settings(PropertyGroup):
    iterations: IntProperty(
        name="Iterations",
        description="Nombre de passes de lissage",
        min=1,
        max=200,
        default=24,
    )
    strength: FloatProperty(
        name="Force",
        description="Intensite de lissage a chaque passe",
        min=0.0,
        max=1.0,
        default=0.28,
        subtype="FACTOR",
    )
    expand_rings: IntProperty(
        name="Anneaux autour",
        description="Nombre d'anneaux topologiques autour de la selection a inclure",
        min=0,
        max=20,
        default=2,
    )
    falloff_power: FloatProperty(
        name="Courbe de chute",
        description="Plus eleve = impact plus localise autour de la zone selectionnee",
        min=0.1,
        max=8.0,
        default=1.8,
    )
    preserve_volume: FloatProperty(
        name="Conserver la forme",
        description="Rappelle partiellement chaque sommet vers sa position initiale pour eviter de trop aplatir",
        min=0.0,
        max=1.0,
        default=0.15,
        subtype="FACTOR",
    )
    lock_selection_boundary: BoolProperty(
        name="Fixer bord selection",
        description="Ne deplace pas les sommets de bord de la selection pour garder la transition",
        default=False,
    )


class MESHSMOOTHER_OT_smart_smooth_selection(Operator):
    bl_idname = "mesh.smart_smooth_selection"
    bl_label = "Smart Smooth Selection"
    bl_options = {"REGISTER", "UNDO"}

    iterations: IntProperty(min=1, max=200, default=24)
    strength: FloatProperty(min=0.0, max=1.0, default=0.28)
    expand_rings: IntProperty(min=0, max=20, default=2)
    falloff_power: FloatProperty(min=0.1, max=8.0, default=1.8)
    preserve_volume: FloatProperty(min=0.0, max=1.0, default=0.15)
    lock_selection_boundary: BoolProperty(default=False)

    @classmethod
    def poll(cls, context):
        obj = context.active_object
        return (
            obj is not None
            and obj.type == "MESH"
            and context.mode == "EDIT_MESH"
        )

    def invoke(self, context, event):
        settings = context.scene.hina_tools.smoother
        self.iterations = settings.iterations
        self.strength = settings.strength
        self.expand_rings = settings.expand_rings
        self.falloff_power = settings.falloff_power
        self.preserve_volume = settings.preserve_volume
        self.lock_selection_boundary = settings.lock_selection_boundary
        return self.execute(context)

    def execute(self, context):
        obj = context.active_object
        mesh = obj.data
        bm = bmesh.from_edit_mesh(mesh)
        bm.verts.ensure_lookup_table()

        selected_verts = [vert for vert in bm.verts if vert.select]
        if not selected_verts:
            self.report({"WARNING"}, "Selection vide: selectionnez des sommets/arretes/faces.")
            return {"CANCELLED"}

        distances = _collect_ring_distances(selected_verts, self.expand_rings)
        zone_verts = list(distances.keys())
        if not zone_verts:
            self.report({"WARNING"}, "Impossible de definir une zone de lissage.")
            return {"CANCELLED"}

        original_positions = {vert: vert.co.copy() for vert in zone_verts}
        boundary = _compute_boundary(selected_verts) if self.lock_selection_boundary else set()

        max_distance = max(self.expand_rings, 0) + 1.0

        for _ in range(self.iterations):
            updates = {}

            for vert in zone_verts:
                if vert in boundary:
                    continue

                neighbors = [_other_vert(edge, vert) for edge in vert.link_edges]
                if len(neighbors) < 2:
                    continue

                avg = neighbors[0].co.copy()
                for neigh in neighbors[1:]:
                    avg += neigh.co
                avg /= len(neighbors)

                distance = distances.get(vert, 0)
                falloff = max(0.0, 1.0 - (distance / max_distance))
                falloff = pow(falloff, self.falloff_power)

                if falloff <= 0.0:
                    continue

                step = self.strength * falloff
                new_pos = vert.co.lerp(avg, step)

                if self.preserve_volume > 0.0:
                    keep = self.preserve_volume * falloff
                    new_pos = new_pos.lerp(original_positions[vert], keep)

                updates[vert] = new_pos

            if not updates:
                break

            for vert, new_pos in updates.items():
                vert.co = new_pos

        bm.normal_update()
        bmesh.update_edit_mesh(mesh, loop_triangles=False, destructive=False)
        self.report({"INFO"}, f"Lissage termine ({len(selected_verts)} sommets selectionnes).")
        return {"FINISHED"}


classes = (
    MESHSMOOTHER_PG_Settings,
    MESHSMOOTHER_OT_smart_smooth_selection,
)


def register():
    for cls in classes:
        bpy.utils.register_class(cls)


def unregister():
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
