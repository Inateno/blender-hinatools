# SPDX-License-Identifier: GPL-3.0-or-later
"""Orientation géométrique d'un nuage de points, sans miroir.

Le sens « métier » (avant de la voiture, face extérieure) n'est pas
devinable de façon fiable d'une pièce à l'autre. On aligne seulement
les axes : longueur, épaisseur, hauteur. Le sens se corrige ensuite
par une rotation de 90° ou 180°.
"""

import numpy as np

ANALYSIS_LIMIT = 120_000


def sample_rows(points, limit=ANALYSIS_LIMIT):
    count = len(points)
    if count <= limit:
        return points
    index = np.random.default_rng(0).choice(count, size=limit, replace=False)
    return points[index]


def unit(vector):
    vector = np.asarray(vector, dtype=np.float64)
    length = float(np.linalg.norm(vector))
    if length < 1e-12:
        return None
    return vector / length


def as_rotation(axes):
    """Ramène une base 3x3 à la rotation propre la plus proche."""
    u, _, vh = np.linalg.svd(axes)
    rotation = u @ vh
    if np.linalg.det(rotation) < 0.0:
        u = u.copy()
        u[:, -1] *= -1.0
        rotation = u @ vh
    return rotation


def pca_basis(points):
    centered = points - points.mean(axis=0)
    _values, vectors = np.linalg.eigh(centered.T @ centered)
    vectors = vectors[:, np.argsort(_values)[::-1]]
    if np.linalg.det(vectors) < 0.0:
        vectors = vectors.copy()
        vectors[:, 2] *= -1.0
    return vectors


def dominant_normal(normals, areas):
    """Normale du plan qui porte le plus de surface. Le signe est arbitraire."""
    if normals is None or len(normals) == 0:
        return None
    normals = np.asarray(normals, dtype=np.float64)
    areas = np.asarray(areas, dtype=np.float64)
    lengths = np.linalg.norm(normals, axis=1)
    valid = (lengths > 1e-8) & (areas > 0.0) & np.isfinite(areas)
    if not np.any(valid):
        return None
    normals = normals[valid] / lengths[valid, None]
    areas = areas[valid]
    if len(areas) >= 20:
        areas = np.minimum(areas, np.quantile(areas, 0.9))
    _values, vectors = np.linalg.eigh(normals.T @ (normals * areas[:, None]))
    return unit(vectors[:, -1])


def _rdp_keep(points, epsilon):
    count = len(points)
    keep = np.zeros(count, dtype=bool)
    keep[0] = True
    keep[-1] = True
    stack = [(0, count - 1)]
    steps = 0
    while stack and steps < 100_000:
        steps += 1
        start, end = stack.pop()
        if end <= start + 1:
            continue
        segment = points[end] - points[start]
        length = float(np.linalg.norm(segment))
        window = points[start + 1 : end]
        if len(window) == 0:
            continue
        if length < 1e-12:
            distances = np.linalg.norm(window - points[start], axis=1)
        else:
            rel = window - points[start]
            factor = np.clip((rel @ segment) / (length * length), 0.0, 1.0)
            projected = points[start] + factor[:, None] * segment
            distances = np.linalg.norm(window - projected, axis=1)
        peak = int(np.argmax(distances))
        if distances[peak] > epsilon:
            index = start + 1 + peak
            keep[index] = True
            stack.append((start, index))
            stack.append((index, end))
    return keep


def _longest_segment(points, epsilon):
    pts = np.asarray(points, dtype=np.float64)
    if len(pts) < 2:
        return None, 0.0
    if len(pts) > 80_000:
        pts = pts[:: int(np.ceil(len(pts) / 80_000.0))]
    start = int(np.argmax(np.linalg.norm(pts - pts.mean(axis=0), axis=1)))
    pts = np.roll(pts, -start, axis=0)
    closed = np.vstack((pts, pts[0]))
    indices = np.flatnonzero(_rdp_keep(closed, epsilon))
    best_length = 0.0
    best_direction = None
    for begin, end in zip(indices[:-1], indices[1:]):
        delta = closed[end] - closed[begin]
        length = float(np.linalg.norm(delta))
        if length > best_length:
            best_length = length
            best_direction = delta / length
    return best_direction, best_length


def longest_straight_direction(
    point_loops,
    cloud,
    tolerance_ratio=0.02,
    min_fraction=0.45,
):
    """Direction du plus long bord presque droit, sinon None.

    Sert surtout aux scans ouverts de bas de caisse : le tombé est
    souvent le plus long segment droit de la pièce.
    """
    if not point_loops:
        return None
    extent = cloud.max(axis=0) - cloud.min(axis=0)
    longest = float(np.max(extent))
    diagonal = float(np.linalg.norm(extent))
    if longest < 1e-8:
        return None
    epsilon = max(diagonal * tolerance_ratio, longest * 0.01, 1e-6)
    reference = pca_basis(sample_rows(cloud))[:, 0]
    best_length = 0.0
    best_direction = None
    for loop in point_loops:
        direction, seg_length = _longest_segment(loop, epsilon)
        if direction is None or seg_length < min_fraction * longest:
            continue
        if abs(float(np.dot(direction, reference))) < np.cos(np.deg2rad(50.0)):
            continue
        if seg_length > best_length:
            best_length = seg_length
            best_direction = direction
    return best_direction


def _planarity(points):
    if len(points) < 6:
        return None
    centered = points - points.mean(axis=0)
    values = np.linalg.eigvalsh(centered.T @ centered)
    total = float(values.sum())
    if total < 1e-18:
        return 0.0
    return float(values[0] / total)


def put_flatter_side_down(points):
    """180° autour de X si le haut est nettement plus plat que le bas."""
    height = points[:, 2]
    count = len(height)
    band = min(max(int(count * 0.08), 12), count // 5)
    if band < 6:
        return points
    bottom = points[np.argpartition(height, band - 1)[:band]]
    top = points[np.argpartition(height, count - band)[count - band :]]
    bottom_score = _planarity(bottom)
    top_score = _planarity(top)
    if bottom_score is None or top_score is None:
        return points
    if bottom_score > top_score * 1.25:
        turned = points.copy()
        turned[:, 1] *= -1.0
        turned[:, 2] *= -1.0
        return turned
    return points


def _rocker_basis(sample, normal, length_hint):
    if length_hint is not None:
        length = unit(length_hint)
        label = "bas de caisse, bord droit"
    else:
        length = None
        label = "bas de caisse, volume"
    if length is None:
        length = pca_basis(sample)[:, 0]
    if normal is not None and abs(float(np.dot(normal, length))) < 0.95:
        thickness = unit(normal - length * float(np.dot(normal, length)))
        if thickness is not None:
            up = unit(np.cross(length, thickness))
            if up is not None:
                thickness = unit(np.cross(up, length))
                basis = np.column_stack((length, thickness, up))
                return as_rotation(basis), label
    axes = pca_basis(sample)
    if float(np.dot(axes[:, 0], length)) < 0.0:
        axes = axes.copy()
        axes[:, 0] *= -1.0
    # X = longueur, Y = épaisseur (plus petit axe), Z = hauteur.
    basis = np.column_stack((axes[:, 0], axes[:, 2], axes[:, 1]))
    if length_hint is None:
        label = "bas de caisse, volume"
    return as_rotation(basis), label


def _flat_basis(sample, normal):
    if normal is None:
        return as_rotation(pca_basis(sample)), "axes d'inertie (pas de face)"
    centered = sample - sample.mean(axis=0)
    projected = centered - np.outer(centered @ normal, normal)
    _values, vectors = np.linalg.eigh(projected.T @ projected)
    length = unit(vectors[:, -1] - normal * float(np.dot(vectors[:, -1], normal)))
    if length is None:
        return as_rotation(pca_basis(sample)), "axes d'inertie (pas de face)"
    side = unit(np.cross(normal, length))
    if side is None:
        return as_rotation(pca_basis(sample)), "axes d'inertie (pas de face)"
    length = unit(np.cross(side, normal))
    basis = np.column_stack((length, side, normal))
    return as_rotation(basis), "grande face au sol"


def align_to_world(points, preset, normal=None, length_hint=None):
    """Tourne le nuage pour l'amener sur les axes du monde. Pas de translation finale."""
    points = np.asarray(points, dtype=np.float64)
    sample = sample_rows(points)
    if preset == "PCA":
        rotation = as_rotation(pca_basis(sample))
        label = "axes d'inertie"
    elif preset == "FLAT":
        rotation, label = _flat_basis(sample, None if normal is None else unit(normal))
    else:
        rotation, label = _rocker_basis(
            sample,
            None if normal is None else unit(normal),
            length_hint,
        )
    aligned = (points - points.mean(axis=0)) @ rotation
    if preset == "ROCKER":
        aligned = put_flatter_side_down(aligned)
    return aligned, label


def apply_anchor(points, anchor):
    lows = points.min(axis=0)
    highs = points.max(axis=0)
    center = (lows + highs) * 0.5
    if anchor == "CENTER":
        shift = -center
    elif anchor == "MIN":
        shift = -lows
    else:
        shift = np.array((-center[0], -center[1], -lows[2]), dtype=np.float64)
    return points + shift


def rotate_world(points, axis, degrees):
    """Rotation droite autour du centre de la boîte englobante."""
    points = np.asarray(points, dtype=np.float64)
    center = (points.min(axis=0) + points.max(axis=0)) * 0.5
    radians = np.deg2rad(float(degrees))
    cosine = float(np.cos(radians))
    sine = float(np.sin(radians))
    local = points - center
    x = local[:, 0]
    y = local[:, 1]
    z = local[:, 2]
    if axis == "X":
        rotated = np.column_stack((x, cosine * y - sine * z, sine * y + cosine * z))
    elif axis == "Y":
        rotated = np.column_stack((cosine * x + sine * z, y, -sine * x + cosine * z))
    else:
        rotated = np.column_stack((cosine * x - sine * y, sine * x + cosine * y, z))
    return rotated + center


def dimensions_text(points):
    size = points.max(axis=0) - points.min(axis=0)
    return f"{size[0]:.3f} × {size[1]:.3f} × {size[2]:.3f}"
