import bmesh
import bpy
from mathutils import Matrix
from mathutils.bvhtree import BVHTree

from .preview import (
    branch,
    collision,
    damaged,
    owner,
    parts,
    rotation_angle,
    travel,
    turn,
)


def weights(o, a, k):
    if owner(o, a) or not any(
        m.type == "ARMATURE" and m.object == a for m in o.modifiers
    ):
        return {}
    names = branch(a, k)
    groups = {
        g.index: g.name
        for g in o.vertex_groups
        if g.name in a.pose.bones and a.pose.bones[g.name].bone.use_deform
    }
    if o.mode == "EDIT":
        o.update_from_editmode()
    result = {}
    for v in o.data.vertices:
        bones = [
            (groups[g.group], g.weight)
            for g in v.groups
            if g.group in groups and g.weight > 0.00001
        ]
        total = sum(w for _, w in bones)
        moving = sum(w for n, w in bones if n in names)
        if not total:
            result[v.index] = ("Unweighted", [])
        elif moving and (abs(total - 1) > 0.01 or moving < total - 0.0001):
            result[v.index] = (
                "Mixed" if moving < total - 0.0001 else "Unnormalised",
                bones,
            )
    return result


def scan(a, k):
    return {o.name: bad for o in parts(a, k)[0] if (bad := weights(o, a, k))}


def correct(o, a, k, mode, ids):
    if not ids or o.data.users > 1 or o.mode != "OBJECT":
        raise ValueError("Choose a single-user mesh in Object Mode")
    if any(g.lock_weight for g in o.vertex_groups if g.name in a.pose.bones):
        raise ValueError("Unlock bone groups before applying corrections")
    if k not in o.vertex_groups and mode == "ASSIGN":
        o.vertex_groups.new(name=k)
    n = 0
    for i in ids:
        v = o.data.vertices[i]
        groups = [
            (o.vertex_groups[g.group], g.weight)
            for g in v.groups
            if g.group < len(o.vertex_groups)
            and o.vertex_groups[g.group].name in a.pose.bones
            and a.pose.bones[o.vertex_groups[g.group].name].bone.use_deform
        ]
        total = sum(w for _, w in groups)
        if mode == "NORMALIZE":
            if not total or abs(total - 1) < 0.0001:
                continue
            for group, w in groups:
                group.add([i], w / total, "REPLACE")
        else:
            for group, w in groups:
                if group.name != k:
                    group.remove([i])
            o.vertex_groups[k].add([i], 1.0, "REPLACE")
        n += 1
    o.data.update()
    return n


def select_bad(o, ids):
    bm = bmesh.from_edit_mesh(o.data)
    bpy.ops.mesh.select_mode(type="VERT")
    bpy.ops.mesh.select_all(action="DESELECT")
    bm.verts.ensure_lookup_table()
    for i in ids:
        if i < len(bm.verts):
            bm.verts[i].select_set(True)
    bm.select_flush_mode()
    bmesh.update_edit_mesh(o.data, destructive=False)


def geometry(o):
    return (
        [o.matrix_world @ v.co for v in o.data.vertices],
        [p.vertices[:] for p in o.data.polygons],
    )


def tree(coords, faces):
    return BVHTree.FromPolygons(coords, faces)


def check(a, k, steps=0):
    b = a.pose.bones[k]
    moving = parts(a, k)[1]
    chassis = [
        o
        for o in a.children_recursive
        if o.type == "MESH"
        and collision(o)
        and not damaged(o)
        and owner(o, a) == "chassis"
        and o.data.polygons
    ]
    if not moving or not chassis:
        return None
    bodies = [geometry(o) for o in chassis]
    trees = [tree(*shape) for shape in bodies]
    raw = [geometry(o) for o in moving]
    back = turn(a, b, -rotation_angle(b))

    def contacts(delta):
        result = set()
        for i, (pts, faces) in enumerate(raw):
            part = tree([delta @ v for v in pts], faces)
            for j, body in enumerate(trees):
                result.update((i, j, face) for _, face in part.overlap(body))
        return result

    baseline = contacts(back)
    new = contacts(Matrix.Identity(4)) - baseline
    triangles = []
    for i, j, f in new:
        pts, faces = bodies[j]
        poly = faces[f]
        for n in range(1, len(poly) - 1):
            triangles.extend([pts[poly[t]] for t in (0, n, n + 1)])
    first = None
    if steps:
        for i in range(1, steps + 1):
            if contacts(turn(a, b, travel(b, i * 100 / steps)) @ back) - baseline:
                first = i * 100 / steps
                break
    return (
        len(baseline),
        len(new),
        triangles,
        first,
        [moving[i] for i in sorted({i for i, _, _ in new})],
    )


def wires(o):
    pts = [o.matrix_world @ v.co for v in o.data.vertices]
    return [pts[i] for e in o.data.edges for i in e.vertices]
