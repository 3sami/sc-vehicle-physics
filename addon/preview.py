"""Resolve vehicle links and read rig limits directly from Sollumz."""

import math

from mathutils import Matrix, Vector

STANDARD = (
    "door_dside_f",
    "door_pside_f",
    "door_dside_r",
    "door_pside_r",
    "bonnet",
    "boot",
)
LABELS = dict(
    zip(
        STANDARD,
        (
            "Driver front",
            "Passenger front",
            "Driver rear",
            "Passenger rear",
            "Bonnet",
            "Boot",
        ),
    )
)


LABELS["cargodoor"] = "Cargo Door"


def label(name):
    return LABELS.get(name, name.replace("_", " ").title())


def fragment(o):
    while o:
        if o.type == "ARMATURE" and getattr(o, "sollum_type", "") == "sollumz_fragment":
            return o
        o = o.parent


def owner(o, a):
    while o and o != a:
        if o.parent == a and o.parent_type == "BONE":
            return o.parent_bone
        for c in o.constraints:
            if (
                c.type in {"COPY_TRANSFORMS", "CHILD_OF"}
                and c.target == a
                and c.subtarget
                and not c.mute
                and c.influence
            ):
                return c.subtarget
        o = o.parent
    return ""


def hinge(b):
    options = []
    for c in b.constraints:
        if (
            c.type != "LIMIT_ROTATION"
            or c.owner_space != "LOCAL"
            or c.mute
            or not c.influence
        ):
            continue
        for i, x in enumerate("xyz"):
            if getattr(c, "use_limit_" + x):
                lo, hi = getattr(c, "min_" + x), getattr(c, "max_" + x)
                if hi - lo > 0.001:
                    options.append((hi - lo, i, lo, hi))
    if not options:
        return 2, 0.0, 0.0
    _, axis, lo, hi = max(options)
    return axis, lo, hi


def keys(a):
    fixed = [k for k in STANDARD if k in a.pose.bones]
    return fixed + [
        b.name
        for b in a.pose.bones
        if b.name not in fixed
        and (
            b.name.startswith(("door_dside_", "door_pside_", "door_hatch_"))
            or (
                getattr(b.bone, "sollumz_use_physics", False)
                and hinge(b)[1:] != (0.0, 0.0)
            )
        )
    ]


def endpoint(b):
    _, lo, hi = hinge(b)
    return hi if abs(hi) >= abs(lo) else lo


def travel(b, value):
    _, lo, hi = hinge(b)
    start = min(hi, max(lo, 0.0))
    return start + (endpoint(b) - start) * value / 100


def frame(a, b):
    m = b.bone.matrix_local
    if b.parent:
        m = b.parent.matrix @ b.parent.bone.matrix_local.inverted_safe() @ m
    return a.matrix_world @ m


def turn(a, b, angle):
    f = frame(a, b)
    return f @ Matrix.Rotation(angle, 4, "XYZ"[hinge(b)[0]]) @ f.inverted_safe()


def branch(a, k):
    return {k, *(b.name for b in a.pose.bones[k].children_recursive)}


def resolve(a, name):
    choices = set(keys(a))
    b = a.pose.bones.get(name)
    while b:
        if b.name in choices:
            return b.name
        b = b.parent
    return ""


def target(a, o, face=None):
    if o.type != "MESH":
        return resolve(a, owner(o, a))
    link = owner(o, a)
    if link:
        return resolve(a, link)
    if face is not None and 0 <= face < len(o.data.polygons):
        scores = {}
        for i in o.data.polygons[face].vertices:
            for g in o.data.vertices[i].groups:
                if g.group < len(o.vertex_groups):
                    name = o.vertex_groups[g.group].name
                    scores[name] = scores.get(name, 0) + g.weight
        if scores:
            return resolve(a, max(scores, key=scores.get))
    names = {resolve(a, g.name) for g in o.vertex_groups} - {""}
    return next(iter(names)) if len(names) == 1 else ""


def collision(o):
    return getattr(o, "sollum_type", "").startswith("sollumz_bound")


def damaged(o):
    while o and o.type != "ARMATURE":
        if ".damaged" in o.name:
            return True
        o = o.parent
    return False


def parts(a, k):
    names = branch(a, k)
    meshes = []
    bounds = []
    for o in a.children_recursive:
        if o.type != "MESH" or damaged(o):
            continue
        link = owner(o, a)
        if collision(o):
            if link in names and len(o.data.polygons):
                bounds.append(o)
        elif link in names or (
            not link and any(g.name in names for g in o.vertex_groups)
        ):
            meshes.append(o)
    meshes.sort(key=lambda o: (o.name.split(".")[0] != k, -len(o.data.vertices)))
    bounds.sort(key=lambda o: owner(o, a) != k)
    return meshes, bounds


def warnings(a, k, bounds):
    b = a.pose.bones[k]
    axis, lo, hi = hinge(b)
    if not getattr(b.bone, "sollumz_use_physics", False):
        yield "Physics disabled"
    if hi == lo:
        yield "Missing local hinge limit"
    if not any(owner(o, a) == k for o in bounds):
        yield "Missing collision link"
    other = k.replace("dside", "pside") if "dside" in k else k.replace("pside", "dside")
    if other != k:
        if other not in a.pose.bones:
            yield "Opposite door missing"
        else:
            ax, l, h = hinge(a.pose.bones[other])
            if ax != axis or max(abs(l + hi), abs(h + lo)) > math.radians(1):
                yield "Hinges are not mirrored"
            if (
                b.bone.sollumz_use_physics
                != a.pose.bones[other].bone.sollumz_use_physics
            ):
                yield "Physics flags differ"
            if any(owner(o, a) == k for o in bounds) != any(
                owner(o, a) == other for o in parts(a, other)[1]
            ):
                yield "Collision links differ"


def rotation_angle(b):
    return b.matrix_basis.to_quaternion().to_euler()[hinge(b)[0]]


def project_motion(project, pivot, point, axis, limit, start, mouse_delta):
    # project a small local tangent so the pointer follows the visible swing
    tangent = axis.cross(point - pivot) * limit
    p = project(point)
    q = project(point + tangent * 0.01)
    if p is None or q is None:
        return start
    direction = (q - p) * 100
    if direction.length < 12:
        direction = Vector((160.0, 0.0))
    return max(
        0.0,
        min(100.0, start + 100 * mouse_delta.dot(direction) / direction.length_squared),
    )
