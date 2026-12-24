import sys
import time
from contextlib import contextmanager

import bpy
from bpy.app.handlers import persistent
from bpy.props import (
    BoolProperty,
    CollectionProperty,
    FloatProperty,
    FloatVectorProperty,
    StringProperty,
)
from mathutils import Quaternion, Vector

from .preview import frame, hinge, keys, parts, rotation_angle, travel

hooks = []
revision = 0


def blocked(a):
    if a.mode == "EDIT" or a.data.pose_position == "REST":
        return "Exit armature Edit Mode or Rest Position"
    if a.library or a.data.library:
        return "Linked rig is read-only"
    ad = a.animation_data
    if ad and (ad.action or ad.drivers or ad.nla_tracks):
        return "Animated rig protected"
    return ""


def bump():
    global revision
    revision += 1


animation = {}
stepping = False


def stop_animation():
    animation.clear()
    if bpy.app.timers.is_registered(advance):
        bpy.app.timers.unregister(advance)


def animate(a, opening, duration):
    stop_animation()
    items = {k: a.scvp.parts[k].value for k in keys(a) if travel(a.pose.bones[k], 100)}
    if not items:
        return
    animation.update(
        uid=a.session_uid,
        starts=items,
        start=time.monotonic(),
        duration=duration,
        end=100 if opening else 0,
    )
    bpy.app.timers.register(advance, first_interval=0.0)


def advance():
    global stepping
    scene = bpy.context.scene
    s = scene.scvp if scene else None
    a = s.rig if s else None
    if (
        not animation
        or not a
        or not s.awake
        or a.session_uid != animation["uid"]
        or blocked(a)
        or a.name not in scene.objects
    ):
        animation.clear()
        return None
    t = min(1.0, (time.monotonic() - animation["start"]) / animation["duration"])
    selected = a.scvp.key
    stepping = True
    try:
        for k, start in animation["starts"].items():
            if k not in a.pose.bones or k not in a.scvp.parts:
                continue
            # heavier panels take slightly longer than side doors
            fraction = min(1.0, t * (1.18 if k.startswith("door_") else 1.0))
            eased = fraction * fraction * (3 - 2 * fraction)
            value = start + (animation["end"] - start) * eased
            p = a.scvp.parts[k]
            if abs(p.value - value) > 0.0001 or t == 1:
                p.value = value
    finally:
        a.scvp.key = selected
        stepping = False
    for w in bpy.context.window_manager.windows:
        for ar in w.screen.areas:
            if ar.type == "VIEW_3D":
                ar.tag_redraw()
    if t >= 1:
        opening = bool(animation["end"])
        animation.clear()
        # timers finish after the launch operator has returned
        if not bpy.app.background and bpy.ops.ed.undo_push.poll():
            bpy.ops.ed.undo_push(message="Open All" if opening else "Close All")
        return None
    return 1 / 60


def apply(p, ctx):
    if animation and not stepping:
        stop_animation()
    a = p.id_data
    if not a.pose or p.name not in a.pose.bones or blocked(a):
        return
    b = a.pose.bones[p.name]
    if not p.live and not (p.value or p.drop):
        return
    first = not p.live
    if first:
        b["scvp_pose_source"] = p.name
        p.mode = b.rotation_mode
        p.rot = (
            tuple(b.rotation_quaternion)
            if p.mode == "QUATERNION"
            else tuple(b.rotation_axis_angle)
            if p.mode == "AXIS_ANGLE"
            else (*b.rotation_euler, 0.0)
        )
        p.loc = b.location
        p.live = True
    if p.value or p.drop:
        b.rotation_mode = "QUATERNION"
        b.rotation_quaternion = Quaternion(
            Vector(tuple(int(i == hinge(b)[0]) for i in range(3))), travel(b, p.value)
        )
        b.location = Vector(p.loc) + frame(a, b).to_3x3().inverted_safe() @ Vector(
            (0, 0, -p.drop)
        )
        for o in parts(a, p.name)[0] if first else []:
            for m in o.modifiers:
                if m.type == "ARMATURE" and m.object == a and not m.show_in_editmode:
                    m.show_in_editmode = True
                    o["scvp_edit_" + m.name] = True
    else:
        b.rotation_mode = p.mode
        if p.mode == "QUATERNION":
            b.rotation_quaternion = p.rot
        elif p.mode == "AXIS_ANGLE":
            b.rotation_axis_angle = p.rot
        else:
            b.rotation_euler = p.rot[:3]
        b.location = p.loc
        if "scvp_pose_source" in b:
            del b["scvp_pose_source"]
        p.live = False
        if not any(t.live for t in a.scvp.parts):
            for o in a.children_recursive:
                for m in o.modifiers:
                    if m.type == "ARMATURE" and o.get("scvp_edit_" + m.name):
                        m.show_in_editmode = False
                        del o["scvp_edit_" + m.name]
    a.scvp.key = p.name
    a.update_tag()
    bump()


class SCVP_Part(bpy.types.PropertyGroup):
    value: FloatProperty(
        name="Opening", min=0, max=100, subtype="PERCENTAGE", precision=0, update=apply
    )
    drop: FloatProperty(
        name="Vertical offset",
        description="Move the hinge down in world space without breaking its attachment",
        min=0,
        max=3,
        subtype="DISTANCE",
        update=apply,
    )
    live: BoolProperty()
    loc: FloatVectorProperty(size=3)
    rot: FloatVectorProperty(size=4)
    mode: StringProperty()


class SCVP_Rig(bpy.types.PropertyGroup):
    key: StringProperty()
    parts: CollectionProperty(type=SCVP_Part)


def reconcile(a):
    data = a.scvp
    for b in a.pose.bones:
        original = b.get("scvp_pose_source")
        if not original or original == b.name:
            continue
        p = data.parts.get(original)
        if p and p.live and b.name not in data.parts:
            p.name = b.name
            b["scvp_pose_source"] = b.name
            if data.key == original:
                data.key = b.name


def ensure(a):
    reconcile(a)
    data = a.scvp
    names = keys(a)
    for k in names:
        if k not in data.parts:
            p = data.parts.add()
            p.name = k
    if data.key not in names:
        data.key = names[0] if names else ""
    return data


def activate(scene, a, k=""):
    if not a or a.mode == "EDIT":
        return
    d = ensure(a)
    if k and k in d.parts and k in a.pose.bones:
        d.key = k
    if scene.scvp.rig != a:
        scene.scvp.rig = a
    bump()


def reset(a):
    reconcile(a)
    for o in [a, *a.children_recursive]:
        if "scvp_reveal" in o and o.name in bpy.context.view_layer.objects:
            o.hide_set(bool(o["scvp_reveal"]))
            o.hide_viewport = bool(o.get("scvp_viewport", False))
            del o["scvp_reveal"]
            if "scvp_viewport" in o:
                del o["scvp_viewport"]
        if "scvp_hide" in o and o.name in bpy.context.view_layer.objects:
            o.hide_set(bool(o["scvp_hide"]))
            del o["scvp_hide"]
    for p in a.scvp.parts:
        if p.live:
            p.drop = 0
            p.value = 0
    bump()


def unsafe(a):
    if not a or not hasattr(a, "scvp") or not a.pose:
        return False
    if any(p.live for p in a.scvp.parts):
        return True
    if not a.scvp.parts or a.mode == "EDIT":
        return False
    return any(abs(rotation_angle(a.pose.bones[k])) > 0.0001 for k in keys(a))


def close_panels(rigs):
    """Return rigs to their original pose and remember what was open"""
    global stepping
    saved = []
    # keep a running animation from treating this as a manual slider change
    previous, stepping = stepping, True
    try:
        for a in rigs:
            if not a.pose or blocked(a):
                continue
            reconcile(a)
            items = [(p.name, p.value, p.drop) for p in a.scvp.parts if p.live]
            if not items:
                continue
            saved.append((a, a.scvp.key, items))
            for k, _, _ in items:
                a.scvp.parts[k].drop = 0
                a.scvp.parts[k].value = 0
            a.scvp.key = saved[-1][1]
    finally:
        stepping = previous
    if saved:
        bpy.context.view_layer.update()
    return saved


def reopen_panels(saved):
    global stepping
    previous, stepping = stepping, True
    try:
        for a, key, items in saved:
            for k, value, drop in items:
                p = a.scvp.parts.get(k)
                if p:
                    p.value = value
                    p.drop = drop
            a.scvp.key = key
    finally:
        stepping = previous
    if saved:
        bpy.context.view_layer.update()


@contextmanager
def closed(a):
    saved = close_panels([a]) if a and hasattr(a, "scvp") else []
    try:
        yield
    finally:
        reopen_panels(saved)


saving = []


@persistent
def before_save(*args):
    after_save()
    saving.extend(close_panels([o for o in bpy.data.objects if o.type == "ARMATURE"]))


@persistent
def after_save(*args):
    saved = saving[:]
    saving.clear()
    reopen_panels(saved)


def protect():
    import importlib

    for name in tuple(sys.modules):
        if (name == "sollumz" or name.endswith(".sollumz")) and hasattr(
            sys.modules[name], "__path__"
        ):
            try:
                importlib.import_module(name + ".yft.yftexport")
            except ImportError:
                pass
    for name, module in tuple(sys.modules.items()):
        if not name.endswith("sollumz.yft.yftexport") or not hasattr(
            module, "export_yft"
        ):
            continue
        if any(m is module for m, _, _ in hooks):
            continue
        old = module.export_yft

        def checked(obj, *args, _old=old, **kw):
            with closed(obj):
                # poses made by hand or on a protected rig are left for the user
                if unsafe(obj):
                    raise RuntimeError(
                        "SC Vehicle Physics • Clear posed hinges before exporting "
                        + obj.name
                    )
                return _old(obj, *args, **kw)

        hooks.append((module, old, checked))
        module.export_yft = checked


def unprotect():
    for module, old, checked in hooks:
        if module.export_yft is checked:
            module.export_yft = old
    hooks.clear()
