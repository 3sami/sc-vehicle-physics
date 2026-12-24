import time

import bpy
from bpy.props import (
    BoolProperty,
    FloatProperty,
    IntProperty,
    PointerProperty,
    StringProperty,
)
from bpy_extras.view3d_utils import (
    location_3d_to_region_2d,
    region_2d_to_origin_3d,
    region_2d_to_vector_3d,
)
from mathutils import Vector

from . import diagnostics as diag
from . import motion as m
from . import settings
from .preview import (
    damaged,
    endpoint,
    fragment,
    frame,
    hinge,
    keys,
    parts,
    project_motion,
    target,
)

hover = {}
tips = {
    "START": "Enable live hinge controls for the selected vehicle",
    "OPEN": "Open all supported hinges to their individual rotation limits",
    "CLOSE": "Close all supported hinges on this vehicle",
    "HALT": "Stop the animation and keep the current angles",
    "RESET": "Restore original poses, offsets and temporary visibility for this vehicle",
    "PART_RESET": "Restore only this panel to its original pose and remove its vertical offset",
    "STOP": "Restore all vehicles in this scene and disable live controls",
    "MESH": "Select the linked visual meshes in Object Mode",
    "COL": "Reveal and select the linked collision geometry in Object Mode",
    "BONE": "Select this hinge bone and enter Pose Mode",
    "DAMAGE": "Switch between intact and separate damaged geometry",
    "HIT": "Select the moving collision touching new chassis faces",
    "SCAN": "Check linked meshes for mixed, missing or non-unit weights",
    "SELECT": "Enter Edit Mode with flagged vertices selected",
    "NORMALIZE": "Scale selected flagged weights to sum to one while preserving their proportions",
    "ASSIGN": "Replace other deform weights on selected flagged vertices with full hinge weight",
    "SWEEP": "Sample the swing and find the first new chassis contact",
    "JUMP": "Move to the first sampled opening with new chassis contact",
    "DROP": "Return the panel to its normal height",
}
keymaps = []
face_pick = None
last = None
cache = {}
sweep = {}
issues = {}


def changed(s, c):
    settings.save(s)
    m.bump()


def resolution_changed(s, c):
    sweep.clear()
    changed(s, c)


def candidate(c):
    if c.object and c.object.select_get():
        a = fragment(c.object)
        if a:
            return a
    rigs = [o for o in c.scene.objects if o.type == "ARMATURE" and fragment(o) == o]
    return rigs[0] if len(rigs) == 1 else None


def vehicle(s, c):
    if s.rig and s.rig.mode != "EDIT":
        m.ensure(s.rig)
    global last
    last = signature(c)
    m.bump()


def poll_rig(s, o):
    return o.type == "ARMATURE" and fragment(o) == o and o.name in s.id_data.objects


class SCVP_Settings(bpy.types.PropertyGroup):
    rig: PointerProperty(type=bpy.types.Object, poll=poll_rig, update=vehicle)
    follow: BoolProperty(
        name="Also follow other vehicle parts",
        update=changed,
        default=True,
        description="Movable panels always select their vehicle. Also switch when selecting the body or rig",
    )
    drag: BoolProperty(
        name="Drag panels in viewport",
        description="Left-drag a movable panel in Object Mode and press Escape to cancel",
        default=False,
        update=changed,
    )
    highlight: BoolProperty(
        name="Highlight selected part",
        description="Show a cyan overlay on the selected hinged part",
        default=True,
        update=changed,
    )
    guides: BoolProperty(
        name="Hinge and travel",
        description="Display the hinge axis, opening arc and current angle",
        default=True,
        update=changed,
    )
    bounds: BoolProperty(
        name="Collision wireframes",
        description="Draw collision edges for this hinge and its child bones",
        update=changed,
    )
    interference: BoolProperty(
        name="Collision interference",
        description="Mark additional chassis faces touched compared with the closed pose",
        default=True,
        update=changed,
    )
    weights: BoolProperty(
        name="Weight diagnostics",
        description="Inspect missing, mixed or unnormalized skin weights",
        update=changed,
    )
    steps: IntProperty(
        name="Samples", min=4, max=120, default=32, update=resolution_changed
    )
    animate: BoolProperty(
        name="Animate",
        description="Ease Open All and Close All between the current position and the hinge limits",
        update=changed,
    )
    duration: FloatProperty(
        name="Duration",
        description="Approximate time in seconds for a full swing",
        min=0.25,
        max=6,
        default=1.4,
        precision=2,
        update=changed,
    )
    show_meshes: BoolProperty(
        name="Linked meshes",
        description="List and select individual visual objects",
        update=changed,
    )
    show_bounds: BoolProperty(
        name="Linked collisions",
        description="List and select individual collision objects",
        update=changed,
    )
    advanced: BoolProperty(
        name="Advanced",
        description="Inspect the bone, signed limits and vertical offset",
        update=changed,
    )
    doors_open: BoolProperty(name="Doors", default=True, update=changed)
    body_open: BoolProperty(name="Body Panels", default=True, update=changed)
    diagnostics_open: BoolProperty(name="Diagnostics", update=changed)
    display_open: BoolProperty(name="Display Settings", update=changed)
    detail: IntProperty(name="Vertex report", min=0)
    awake: BoolProperty(default=False, update=changed)


def signature(c):
    o = c.object
    b = c.active_pose_bone if c.mode in {"POSE", "PAINT_WEIGHT"} else None
    return (
        c.scene.as_pointer(),
        o.as_pointer() if o else 0,
        b.name if b and selection_owner(b).select else "",
        c.mode,
        tuple(obj.session_uid for obj in c.selected_objects),
        tuple(pb.name for pb in (c.selected_pose_bones or []))
        if c.mode == "POSE"
        else (),
    )


def select_object(c, o, mode="OBJECT"):
    if c.mode != "OBJECT":
        bpy.ops.object.mode_set(mode="OBJECT")
    if o.name not in c.view_layer.objects:
        raise ValueError("Object excluded from this view layer")
    for old in c.selected_objects:
        old.select_set(False)
    if (o.hide_viewport or o.hide_get()) and "scvp_reveal" not in o:
        o["scvp_reveal"] = o.hide_get()
        o["scvp_viewport"] = o.hide_viewport
    o.hide_viewport = False
    o.hide_set(False)
    o.select_set(True)
    c.view_layer.objects.active = o
    if mode != "OBJECT":
        bpy.ops.object.mode_set(mode=mode)


def selection_owner(pose_bone):
    # Blender 4.2 stores selection on the underlying bone
    return pose_bone if hasattr(pose_bone, 'select') else pose_bone.bone


def focus(c, a, k, kind):
    meshes, bounds = parts(a, k)
    if kind == "BONE":
        select_object(c, a, "POSE")
        bpy.ops.pose.select_all(action="DESELECT")
        a.data.bones.active = a.data.bones[k]
        selection_owner(a.pose.bones[k]).select = True
    else:
        objects = bounds if kind == "COL" else meshes
        if not objects:
            raise ValueError("No matching objects")
        select_object(c, objects[0])
        for o in objects[1:]:
            if o.visible_get():
                o.select_set(True)
    m.activate(c.scene, a, k)


def ray(c, event):
    xy = Vector((event.mouse_region_x, event.mouse_region_y))
    r = c.region
    v = c.region_data
    if not v or r.type != "WINDOW":
        return None
    start = region_2d_to_origin_3d(r, v, xy)
    direction = region_2d_to_vector_3d(r, v, xy)
    hit, pt, _normal, i, o, _mat = c.scene.ray_cast(
        c.evaluated_depsgraph_get(), start, direction
    )
    if not hit or not o:
        return None
    o = o.original
    a = fragment(o)
    if not a or not o.visible_get() or o.hide_select:
        return None
    return a, o, target(a, o, i), pt, xy


class SCVP_OT_drag(bpy.types.Operator):
    bl_idname = "scvp.drag"
    bl_label = "Drag vehicle hinge"
    bl_options = {"UNDO", "BLOCKING"}  # noqa: RUF012

    @classmethod
    def poll(cls, c):
        return (
            c.mode == "OBJECT"
            and c.area
            and c.area.type == "VIEW_3D"
            and c.scene.scvp.awake
        )

    def invoke(self, c, event):
        s = c.scene.scvp
        if event.shift or event.ctrl or event.alt:
            return {"PASS_THROUGH"}
        global face_pick
        face_pick = None
        hit = ray(c, event)
        if not hit:
            return {"PASS_THROUGH"}
        a, o, k, pt, xy = hit
        face_pick = (o.session_uid, k)
        if not k and not s.follow:
            return {"PASS_THROUGH"}
        m.activate(c.scene, a, k)
        if not k or not s.drag or m.blocked(a) or not endpoint(a.pose.bones[k]):
            return {"PASS_THROUGH"}
        select_object(c, o)
        self.rig = a
        self.key = k
        b = a.pose.bones[k]
        f = frame(a, b)
        self.pivot = f.translation.copy()
        self.axis = f.to_3x3().col[hinge(b)[0]].normalized()
        self.start = a.scvp.parts[k].value
        self.point = pt
        self.mouse = xy
        self.limit = endpoint(b)
        c.window_manager.modal_handler_add(self)
        c.window.cursor_modal_set("HAND")
        return {"RUNNING_MODAL"}

    def modal(self, c, e):
        if e.type in {"ESC", "RIGHTMOUSE", "WINDOW_DEACTIVATE"}:
            self.rig.scvp.parts[self.key].value = self.start
            c.window.cursor_modal_restore()
            return {"CANCELLED"}
        if e.type == "LEFTMOUSE" and e.value == "RELEASE":
            c.window.cursor_modal_restore()
            return {"FINISHED"}
        if e.type == "MOUSEMOVE":
            xy = Vector((e.mouse_region_x, e.mouse_region_y))

            def project(v):
                return location_3d_to_region_2d(c.region, c.region_data, v)

            p = self.rig.scvp.parts[self.key]
            p.value = project_motion(
                project,
                self.pivot,
                self.point,
                self.axis,
                self.limit,
                self.start,
                xy - self.mouse,
            )
            c.area.tag_redraw()
        return {"RUNNING_MODAL"}


def bind():
    config = bpy.context.window_manager.keyconfigs.addon
    if config:
        km = config.keymaps.new(name="3D View", space_type="VIEW_3D")
        keymaps.append(
            (km, km.keymap_items.new("scvp.drag", "LEFTMOUSE", "PRESS", head=True))
        )


def unbind():
    for km, item in keymaps:
        km.keymap_items.remove(item)
    keymaps.clear()


def report(a, k):
    issues.clear()
    issues.update(diag.scan(a, k))


def idkey(a, k):
    return (a.session_uid, k)


class SCVP_OT_animate(bpy.types.Operator):
    """Start playback without recording an undo step for the starting pose"""

    bl_idname = "scvp.animate"
    bl_label = "Animate vehicle panels"
    opening: BoolProperty(default=True)

    @classmethod
    def description(cls, context, props):
        return tips["OPEN" if props.opening else "CLOSE"]

    def execute(self, c):
        s = c.scene.scvp
        a = s.rig
        if not s.awake or not a or m.blocked(a):
            return {"CANCELLED"}
        m.ensure(a)
        m.animate(a, self.opening, s.duration)
        return {"FINISHED"}


class SCVP_OT_action(bpy.types.Operator):
    bl_idname = "scvp.action"
    bl_label = "Vehicle physics"
    bl_options = {"UNDO"}  # noqa: RUF012
    action: StringProperty()
    key: StringProperty()
    linked: StringProperty()

    @classmethod
    def description(cls, context, properties):
        if properties.action == "LINK":
            if hover.get("name") != properties.linked:
                hover.clear()
            hover.update(name=properties.linked, until=time.monotonic() + 1.8)
            return (
                "Select only "
                + properties.linked
                + " in Object Mode and reveal it if hidden"
            )
        return tips.get(properties.action, "Vehicle hinge controls")

    def invoke(self, c, e):
        if self.action in {"NORMALIZE", "ASSIGN"}:
            return c.window_manager.invoke_confirm(
                self,
                e,
                title="Change selected flagged vertices?",
                message="Assign rigidly to this hinge"
                if self.action == "ASSIGN"
                else "Normalize deform weights",
            )
        return self.execute(c)

    def execute(self, c):
        global last
        s = c.scene.scvp
        a = s.rig
        cmd = self.action
        if cmd == "START":
            a = candidate(c)
            if not a or a.mode == "EDIT":
                self.report({"WARNING"}, "Select a vehicle outside armature Edit Mode")
                return {"CANCELLED"}
            m.protect()
            s.awake = True
            m.activate(
                c.scene,
                a,
                target(a, c.object) if c.object and fragment(c.object) == a else "",
            )
            last = None
            return {"FINISHED"}
        if cmd == "STOP":
            rigs = [
                rig
                for rig in c.scene.objects
                if rig.type == "ARMATURE"
                and (
                    any(p.live for p in rig.scvp.parts)
                    or any(
                        "scvp_hide" in o or "scvp_reveal" in o
                        for o in [rig, *rig.children_recursive]
                    )
                )
            ]
            for rig in rigs:
                if m.blocked(rig):
                    self.report(
                        {"WARNING"}, "Cannot reset " + rig.name + ": " + m.blocked(rig)
                    )
                    return {"CANCELLED"}
            m.stop_animation()
            for rig in rigs:
                m.reset(rig)
            s.awake = False
            cache.clear()
            sweep.clear()
            return {"FINISHED"}
        if not a or a.mode == "EDIT":
            return {"CANCELLED"}
        d = m.ensure(a)
        k = self.key or d.key
        try:
            if cmd in {"STOP", "RESET", "PART_RESET", "HALT", "OPEN", "CLOSE"}:
                m.stop_animation()
            if cmd in {
                "STOP",
                "PART_RESET",
                "RESET",
                "OPEN",
                "CLOSE",
                "JUMP",
                "DROP",
            } and m.blocked(a):
                raise ValueError(m.blocked(a))
            if cmd == "HALT":
                pass
            elif cmd == "PART_RESET":
                d.parts[k].drop = 0
                d.parts[k].value = 0
            elif cmd == "LINK":
                o = bpy.data.objects.get(self.linked)
                if not o or not any(o in group for group in parts(a, k)):
                    raise ValueError("Object is no longer attached to this hinge")
                select_object(c, o)
                hover.clear()
            elif cmd in {"OPEN", "CLOSE"} and s.animate:
                m.animate(a, cmd == "OPEN", s.duration)
            elif cmd in {"RESET", "CLOSE"}:
                m.reset(a)
            elif cmd == "OPEN":
                for name in keys(a):
                    if endpoint(a.pose.bones[name]):
                        d.parts[name].value = 100
            elif cmd in {"MESH", "COL", "BONE"}:
                focus(c, a, k, cmd)
            elif cmd == "HIT":
                hit = diag.check(a, k)
                if not hit or not hit[4]:
                    raise ValueError("No new contact at this angle")
                select_object(c, hit[4][0])
                for o in hit[4][1:]:
                    if o.hide_get() and "scvp_reveal" not in o:
                        o["scvp_reveal"] = True
                    o.hide_set(False)
                    o.select_set(True)
            elif cmd == "SCAN":
                report(a, k)
                s.weights = True
                s.detail = 0
            elif cmd == "SELECT":
                report(a, k)
                if not issues:
                    raise ValueError("No suspect vertices")
                name = list(issues)[min(s.detail, len(issues) - 1)]
                o = bpy.data.objects[name]
                select_object(c, o, "EDIT")
                diag.select_bad(o, issues[name])
            elif cmd in {"NORMALIZE", "ASSIGN"}:
                o = c.object
                if (
                    c.mode != "EDIT_MESH"
                    or o not in parts(a, k)[0]
                    or len(c.objects_in_mode) != 1
                ):
                    raise ValueError("Select flagged vertices on one matching mesh")
                bad = diag.weights(o, a, k)
                ids = [v.index for v in o.data.vertices if v.select and v.index in bad]
                if not ids or o.data.users > 1:
                    raise ValueError("Select flagged vertices on a single-user mesh")
                bpy.ops.object.mode_set(mode="OBJECT")
                try:
                    n = diag.correct(o, a, k, cmd, ids)
                finally:
                    bpy.ops.object.mode_set(mode="EDIT")
                report(a, k)
                self.report({"INFO"}, f"Updated {n} vertices")
            elif cmd == "SWEEP":
                if d.parts[k].drop or not endpoint(a.pose.bones[k]):
                    raise ValueError("Use an attached panel with a hinge")
                c.view_layer.update()
                result = diag.check(a, k, s.steps)
                if not result:
                    raise ValueError("Need chassis and panel collision meshes")
                sweep[idkey(a, k)] = result[3]
                s.interference = True
            elif cmd == "JUMP":
                d.parts[k].value = sweep[idkey(a, k)]
            elif cmd == "DROP":
                d.parts[k].drop = 0
            elif cmd == "DAMAGE":
                models = [
                    o
                    for o in a.children_recursive
                    if o.type == "MESH"
                    and not getattr(o, "sollum_type", "").startswith("sollumz_bound")
                ]
                for o in models:
                    if o.name in c.view_layer.objects:
                        if "scvp_hide" in o:
                            o.hide_set(bool(o["scvp_hide"]))
                            del o["scvp_hide"]
                        else:
                            o["scvp_hide"] = o.hide_get()
                            o.hide_set(not damaged(o))
            else:
                return {"CANCELLED"}
            d.key = k
            last = signature(c)
            m.bump()
            return {"FINISHED"}
        except (ValueError, RuntimeError, KeyError) as exc:
            self.report({"WARNING"}, str(exc))
            return {"CANCELLED"}
