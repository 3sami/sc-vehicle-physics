import math
import time

import bpy
import bpy.utils.previews

from . import controls as ct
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
    label,
    owner,
    parts,
    resolve,
    rotation_angle,
    target,
    travel,
    turn,
    warnings,
)

previous = None
scanned = None
handle = None


icons = None


def make_icon():
    global icons
    # 4.2 keeps the old popover icons alive on reload
    if bpy.app.version < (4, 3, 0):
        return
    icons = bpy.utils.previews.new()
    check = icons.new("ok")
    check.icon_size = (32, 32)
    pixels = []
    for y in range(32):
        for x in range(32):
            distance = min(
                math.hypot(x - (4 + 8 * i / 40), y - (16 - 8 * i / 40))
                for i in range(41)
            )
            distance = min(
                distance,
                min(
                    math.hypot(x - (12 + 16 * i / 40), y - (8 + 17 * i / 40))
                    for i in range(41)
                ),
            )
            alpha = min(1, max(0, 2.7 - distance))
            pixels.extend((0.16 * alpha, 0.91 * alpha, 0.42 * alpha, alpha))
    check.icon_pixels_float = pixels
    warn = icons.new("warning")
    warn.icon_size = (32, 32)
    pixels = []
    for y in range(32):
        for x in range(32):
            dx = abs(x - 15.5)
            alpha = max(0, min(1, 15.5 - dx - y * 0.51, y - 1.0))
            mark = dx < 1.8 and (11 <= y <= 21 or 6 <= y <= 8)
            pixels.extend(
                (0.05 * alpha, 0.025 * alpha, 0, alpha)
                if mark
                else (alpha, 0.49 * alpha, 0.035 * alpha, alpha)
            )
    warn.icon_pixels_float = pixels


def free_icon():
    global icons
    if icons:
        bpy.utils.previews.remove(icons)
        icons = None


def redraw():
    for w in bpy.context.window_manager.windows:
        for ar in w.screen.areas:
            if ar.type == "VIEW_3D":
                ar.tag_redraw()


def selected_hinge(c, sig):
    if c.mode == "POSE":
        a = fragment(c.object)
        if a:
            for name in (sig[2], *sig[5]):
                k = resolve(a, name)
                if k:
                    return a, k
        return None, ""
    if c.mode == "OBJECT":
        objects = list(c.selected_objects)
        if c.object in objects:
            objects.remove(c.object)
            objects.insert(0, c.object)
    else:
        objects = [c.object] if c.object else []
    if not objects or not c.object or not c.object.select_get():
        ct.face_pick = None
    for obj in objects:
        a = fragment(obj)
        if not a or a.mode == "EDIT":
            continue
        if (
            c.mode == "OBJECT"
            and obj == c.object
            and ct.face_pick
            and ct.face_pick[0] == obj.session_uid
        ):
            k = ct.face_pick[1]
        else:
            k = target(a, obj)
        if k:
            return a, k
    return None, ""


def tick():
    global previous, scanned
    c = bpy.context
    if ct.hover:
        if time.monotonic() >= ct.hover["until"]:
            ct.hover.clear()
        elif "points" not in ct.hover:
            name = ct.hover["name"]
            o = bpy.data.objects.get(name)
            if o and o.type == "MESH" and c.scene and fragment(o) == c.scene.scvp.rig:
                ev = o.evaluated_get(c.evaluated_depsgraph_get())
                ct.hover["points"] = diag.wires(ev)
        redraw()
    settings.restore(c.scene)
    if not c.scene or not c.scene.scvp.awake:
        return 0.18
    s = c.scene.scvp
    sig = ct.signature(c)
    if ct.last != sig:
        ct.last = sig
        a, k = selected_hinge(c, sig)
        if a:
            m.activate(c.scene, a, k)
        elif c.object and c.object.select_get() and (s.follow or not s.rig):
            a = fragment(c.object)
            if a and a.mode != "EDIT":
                m.activate(c.scene, a)
    if not s.rig and sig != previous:
        previous = sig
        candidate = next(
            (
                o
                for o in c.scene.objects
                if o.type == "ARMATURE" and o.mode != "EDIT" and fragment(o) == o
            ),
            None,
        )
        if candidate:
            m.activate(c.scene, candidate)
    a = s.rig
    if not a or a.mode == "EDIT" or a.name not in c.scene.objects:
        ct.cache.clear()
        return 0.15
    refresh_alerts(a)
    d = a.scvp
    if not d.key or d.key not in a.pose.bones:
        m.ensure(a)
    k = d.key
    if not k:
        return 0.2
    b = a.pose.bones[k]
    token = (
        a.session_uid,
        k,
        m.revision,
        sig,
        tuple(v for row in b.matrix for v in row),
        tuple(v for row in a.matrix_world for v in row),
        hinge(b),
    )
    if token == previous:
        return 0.055
    previous = token
    state = ct.cache
    state.clear()
    selected, key = selected_hinge(c, sig)
    if selected != a or key != k:
        scanned = None
        redraw()
        return 0.055
    state["id"] = ct.idkey(a, k)
    meshes, bounds = parts(a, k)
    state["meshes"] = meshes
    state["bounds"] = bounds
    state["notes"] = list(warnings(a, k, bounds))
    if not meshes:
        state["notes"].append("No attached visual mesh")
    if s.weights and scanned != (a.session_uid, k):
        ct.report(a, k)
        scanned = (a.session_uid, k)
    if not s.weights:
        scanned = None
    if s.interference and not d.parts[k].drop:
        state["contact"] = diag.check(a, k)
    if s.bounds:
        state["wires"] = [p for o in bounds for p in diag.wires(o)]
    if s.highlight:
        state["outline"] = []
        for o in meshes:
            if not o.visible_get():
                continue
            ev = o.evaluated_get(c.evaluated_depsgraph_get())
            if len(o.vertex_groups) > 1 and not owner(o, a):
                continue
            verts = ev.data.vertices
            mat = ev.matrix_world
            stride = max(1, len(ev.data.edges) // 1600)
            state["outline"].extend(
                mat @ verts[i].co
                for j in range(0, len(ev.data.edges), stride)
                for i in ev.data.edges[j].vertices
            )
    if s.weights:
        state["dots"] = []
        for name, items in ct.issues.items():
            o = bpy.data.objects.get(name)
            if o and o.visible_get():
                ev = o.evaluated_get(c.evaluated_depsgraph_get())
                state["dots"].extend(
                    ev.matrix_world @ ev.data.vertices[i].co
                    for i in items
                    if i < len(ev.data.vertices)
                )
    redraw()
    return 0.045


def timer():
    try:
        return tick()
    except (
        ReferenceError,
        AttributeError,
        RuntimeError,
        KeyError,
        IndexError,
        TypeError,
    ):
        import traceback

        traceback.print_exc()
        return 0.5


def overlay():
    c = bpy.context
    s = c.scene.scvp
    a = s.rig
    if (
        not s.awake
        or not a
        or a.mode == "EDIT"
        or not c.space_data.overlay.show_overlays
    ):
        return
    k = a.scvp.key
    data = ct.cache
    focused = bool(k and data.get("id") == ct.idkey(a, k) and k in a.pose.bones)
    if not focused:
        if not ct.hover.get("points"):
            return
        data = {}
    import gpu
    from gpu_extras.batch import batch_for_shader

    shader = gpu.shader.from_builtin("UNIFORM_COLOR")

    def draw(kind, pts, color):
        if pts:
            batch = batch_for_shader(shader, kind, {"pos": pts})
            shader.bind()
            shader.uniform_float("color", color)
            batch.draw(shader)

    depth = gpu.state.depth_test_get()
    blend = gpu.state.blend_get()
    try:
        gpu.state.blend_set("ALPHA")
        gpu.state.depth_test_set("LESS_EQUAL")
        draw("LINES", data.get("outline"), (0.05, 0.8, 1, 0.28))
        gpu.state.depth_test_set("NONE")
        draw("LINES", data.get("wires"), (0, 0.86, 1, 0.85))
        if ct.hover.get("points"):
            draw("LINES", ct.hover["points"], (1, 0.55, 0.03, 0.88))
        if data.get("contact"):
            draw("TRIS", data["contact"][2], (1, 0.04, 0.02, 0.58))
        if s.guides and focused:
            b = a.pose.bones[k]
            f = frame(a, b)
            axis = hinge(b)[0]
            center = f.translation
            v = f.to_3x3().col[axis].normalized() * 0.28
            radial = f.to_3x3().col[(axis + 1) % 3].normalized() * 0.32
            arc = [
                turn(a, b, travel(b, i * 2.5)) @ (center + radial) for i in range(41)
            ]
            draw(
                "LINES",
                [center - v, center + v, center, arc[0], center, arc[-1]],
                (0, 1, 0.85, 1),
            )
            draw("LINE_STRIP", arc, (0, 1, 0.85, 1))
            draw(
                "LINES",
                [center, turn(a, b, rotation_angle(b)) @ (center + radial)],
                (1, 0.6, 0.05, 1),
            )
        if data.get("dots"):
            gpu.state.point_size_set(6)
            draw("POINTS", data["dots"], (1, 0.05, 0.25, 1))
    finally:
        gpu.state.depth_test_set(depth)
        gpu.state.blend_set(blend)
        gpu.state.point_size_set(1)


def button(ui, cmd, label, key="", active=False):
    op = ui.operator("scvp.action", text=label, depress=active)
    op.action = cmd
    op.key = key
    return op


class SCVP_PT_panel(bpy.types.Panel):
    bl_label = "Vehicle Physics"
    bl_idname = "SCVP_PT_panel"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "SC Physics"

    def draw(self, c):
        ui = self.layout
        s = c.scene.scvp
        a = s.rig
        if settings.error:
            ui.label(text=settings.error, icon="ERROR")
        if not s.awake:
            vehicle = ct.candidate(c)
            if not vehicle:
                ui.label(text="Select a vehicle mesh or rig", icon="INFO")
                if not any(
                    o.type == "ARMATURE" and fragment(o) for o in c.scene.objects
                ):
                    ui.label(text="Import a YFT with Sollumz first")
            elif vehicle.mode == "EDIT":
                ui.label(text="Exit armature Edit Mode to start", icon="INFO")
            else:
                ui.label(text="Live controls are off", icon="INFO")
                button(ui, "START", "Enable for " + vehicle.name)
            return
        ui.prop(s, "rig", text="Vehicle")
        ui.prop(s, "follow")
        ui.prop(s, "drag", toggle=True, icon="HAND")
        if not m.hooks:
            ui.label(text="Reset before YFT export • automatic close unavailable", icon="ERROR")
        if not a or a.name not in c.scene.objects:
            ui.label(text="Choose a vehicle")
            button(ui, "STOP", "Disable live controls")
            return
        if a.mode == "EDIT":
            ui.label(text="Paused while editing bones", icon="INFO")
            return
        d = a.scvp
        k = d.key
        if not k or k not in a.pose.bones or k not in d.parts:
            ui.label(text="No supported hinges")
            button(ui, "STOP", "Disable")
            return
        reason = m.blocked(a)
        if reason:
            ui.label(text=reason, icon="LOCKED")
        row = ui.row(align=True)
        row.enabled = not reason
        if s.animate:
            row.operator("scvp.animate", text="Open All").opening = True
            row.operator("scvp.animate", text="Close All").opening = False
        else:
            button(row, "OPEN", "Open All")
            button(row, "CLOSE", "Close All")
        row = ui.row(align=True)
        row.prop(s, "animate", toggle=True, icon="PLAY")
        if m.animation:
            button(row, "HALT", "Stop")
        elif s.animate:
            row.prop(s, "duration", text="Seconds")
        names = keys(a)
        focused = ct.cache.get("id") == ct.idkey(a, k)
        for prop, group in [
            ("doors_open", [n for n in names if n.startswith("door")]),
            ("body_open", [n for n in names if not n.startswith("door")]),
        ]:
            if not group:
                continue
            box = ui.box()
            if not section(box, s, prop):
                continue
            col = box.column(align=True)
            for name in group:
                if name not in d.parts:
                    continue
                row = col.row(align=True)
                row.context_pointer_set("scvp_part", d.parts[name])
                split = row.split(factor=0.49, align=True)
                button(split, "MESH", label(name), name, focused and name == k)
                slider = split.row(align=True)
                slider.enabled = not reason and bool(endpoint(a.pose.bones[name]))
                slider.prop(d.parts[name], "value", slider=True, text="")
                warning = alerts.get(ct.idkey(a, name))
                icon = (
                    {"icon_value": icons["warning"].icon_id}
                    if warning and icons
                    else {"icon": "ERROR" if warning else "INFO"}
                )
                row.popover(panel="SCVP_PT_details", text="", **icon)
        if section(ui, s, "diagnostics_open"):
            if focused:
                self.diagnostics(ui, c, s, a, k, ct.cache)
            else:
                ui.label(text="Select a movable part for details")
                ui.prop(s, "interference")
                ui.prop(s, "weights")
        if section(ui, s, "display_open"):
            for prop in ["highlight", "guides", "bounds"]:
                ui.prop(s, prop)
        row = ui.row(align=True)
        button(row, "RESET", "Reset Vehicle")
        button(row, "STOP", "Reset All & Disable")

    def diagnostics(self, ui, c, s, a, k, cache):
        box = ui.box()
        box.prop(s, "interference")
        if s.interference:
            hit = cache.get("contact")
            if hit:
                if hit[1]:
                    button(box, "HIT", "Select interfering collision")
                box.label(
                    text=f"{hit[1]} new chassis faces   ·   {hit[0]} at rest",
                    icon="ERROR" if hit[1] else "CHECKMARK",
                )
            elif cache:
                box.label(text="Needs attached panel and chassis")
            row = box.row(align=True)
            row.prop(s, "steps", text="Steps")
            button(row, "SWEEP", "Check swing")
            tok = ct.idkey(a, k)
            if tok in ct.sweep:
                angle = ct.sweep[tok]
                if angle is not None:
                    button(box, "JUMP", f"First new contact at {angle:.1f}%")
                else:
                    box.label(text="No new contact sampled")
        box = ui.box()
        box.prop(s, "weights")
        if s.weights:
            button(box, "SCAN", "Rescan weights")
            if cache and ct.issues:
                box.label(text=f"{sum(map(len, ct.issues.values()))} flagged vertices")
                if len(ct.issues) > 1:
                    box.prop(s, "detail", text="Mesh index")
                name = list(ct.issues)[min(s.detail, len(ct.issues) - 1)]
                box.label(text=name)
                bad = ct.issues[name]
                idx = next(iter(bad))
                if c.mode == "EDIT_MESH" and c.object.name == name:
                    import bmesh

                    v = bmesh.from_edit_mesh(c.object.data).select_history.active
                    if isinstance(v, bmesh.types.BMVert) and v.index in bad:
                        idx = v.index
                reason_text, groups = bad[idx]
                box.label(text=f"Vertex {idx} · {reason_text}")
                for n, w in groups:
                    box.label(text=f"{n}   {w:.2%}")
                button(box, "SELECT", "Select flagged vertices")
                if c.mode == "EDIT_MESH":
                    row = box.row(align=True)
                    button(row, "NORMALIZE", "Normalize")
                    button(row, "ASSIGN", "Assign to hinge")
            elif cache:
                box.label(text="No flagged vertices on linked meshes")


alerts = {}
next_check = 0
checked_rig = None


def reset_info():
    global next_check, checked_rig
    alerts.clear()
    next_check = 0
    checked_rig = None


def inspect_part(a, k):
    meshes, bounds = parts(a, k)
    notes = list(warnings(a, k, bounds))
    if not meshes:
        notes.append("No attached visual mesh")
    return meshes, bounds, notes


def refresh_alerts(a):
    global next_check, checked_rig
    now = time.monotonic()
    if checked_rig == a.session_uid and now < next_check:
        return
    checked_rig = a.session_uid
    next_check = now + 0.8
    updated = {}
    for k in keys(a):
        notes = inspect_part(a, k)[2]
        if notes:
            updated[ct.idkey(a, k)] = notes
    if updated != alerts:
        alerts.clear()
        alerts.update(updated)
        redraw()


def section(ui, s, prop):
    opened = getattr(s, prop)
    ui.prop(s, prop, emboss=False, icon="TRIA_DOWN" if opened else "TRIA_RIGHT")
    return opened


def part_menu(self, c):
    s = getattr(c.scene, "scvp", None)
    if not s or not s.awake or not s.rig:
        return
    part = getattr(c, "scvp_part", None)
    op = getattr(c, "button_operator", None)
    ptr = getattr(c, "button_pointer", None)
    k = ""
    if isinstance(part, m.SCVP_Part) and part.id_data == s.rig:
        k = part.name
    elif isinstance(ptr, m.SCVP_Part) and ptr.id_data == s.rig:
        k = ptr.name
    elif op and op.bl_rna.identifier == "SCVP_OT_action":
        k = getattr(op, "key", "")
    if not k or k not in s.rig.scvp.parts or k not in s.rig.pose.bones:
        return
    ui = self.layout
    ui.label(text=label(k), icon="BONE_DATA")
    for cmd, title in (
        ("PART_RESET", "Reset Part"),
        ("BONE", "Select Bone"),
        ("COL", "Select Collision"),
    ):
        button(ui, cmd, title, k)
    ui.separator()


class SCVP_PT_details(bpy.types.Panel):
    bl_idname = "SCVP_PT_details"
    bl_label = "Part details"
    bl_description = "Inspect this hinge, its linked objects, limits and setup warnings"
    bl_region_type = "HEADER"
    bl_space_type = "VIEW_3D"
    bl_ui_units_x = 17

    def draw(self, c):
        ui = self.layout
        s = c.scene.scvp
        a = s.rig
        part = getattr(c, "scvp_part", None)
        if not a or not part or part.id_data != a or a.mode == "EDIT":
            ui.label(text="Choose a vehicle part")
            return
        k = part.name
        d = a.scvp
        if k not in d.parts or k not in a.pose.bones:
            ui.label(text="Part no longer available")
            return
        reason = m.blocked(a)
        b = a.pose.bones[k]
        axis, lo, hi = hinge(b)
        meshes, bounds, notes = inspect_part(a, k)
        box = ui.box()
        row = box.row(align=True)
        row.label(text=label(k), icon="BONE_DATA")
        button(row, "PART_RESET", "Reset Part", k)
        angle = abs(math.degrees(rotation_angle(b)))
        limit = abs(math.degrees(endpoint(b)))
        box.label(text=f"Opening angle     {angle:.1f}° / {limit:.1f}°")
        button(box, "MESH", "Select Meshes", k)
        row = box.row(align=True)
        button(row, "BONE", "Select Bone", k)
        button(row, "COL", "Select Collision", k)

        def status(ok, title, problem, fix):
            if ok:
                if icons:
                    box.label(text=title, icon_value=icons["ok"].icon_id)
                else:
                    box.label(text=title, icon="CHECKMARK")
            else:
                box.label(text=problem, icon="ERROR")
                box.label(text=fix, icon="INFO")

        status(
            b.bone.sollumz_use_physics,
            "Physics Enabled",
            "Physics disabled",
            "Enable physics on this bone",
        )
        status(
            any(owner(o, a) == k for o in bounds),
            "Collision Linked",
            "Missing direct collision",
            "Link a bound to this bone",
        )
        status(
            hi != lo,
            "Rotation Limits Set",
            "Missing rotation limits",
            "Set a local Limit Rotation range",
        )
        advice = {
            "Opposite door missing": "Check the opposite bone name",
            "Hinges are not mirrored": "Compare local axes and limits",
            "Physics flags differ": "Compare both physics flags",
            "Collision links differ": "Check the opposite bound",
            "No attached visual mesh": "Check weights and rig modifier",
        }
        for note in notes:
            if note in advice:
                status(False, "", note, advice[note])
        for prop, title, objects in (
            ("show_meshes", "Linked Meshes", meshes),
            ("show_bounds", "Linked Collisions", bounds),
        ):
            opened = getattr(s, prop)
            box.prop(
                s,
                prop,
                text=f"{title} ({len(objects)})",
                emboss=False,
                icon="TRIA_DOWN" if opened else "TRIA_RIGHT",
            )
            if opened:
                for obj in objects:
                    button(
                        box,
                        "LINK",
                        obj.name,
                        k,
                        obj.select_get() if obj.name in c.view_layer.objects else False,
                    ).linked = obj.name
        box.prop(
            s,
            "advanced",
            emboss=False,
            icon="TRIA_DOWN" if s.advanced else "TRIA_RIGHT",
        )
        if s.advanced:
            for title, value in (
                ("Bone", k),
                ("Rotation axis", "XYZ"[axis]),
                ("Minimum rotation", f"{math.degrees(lo):.1f}°"),
                ("Maximum rotation", f"{math.degrees(hi):.1f}°"),
            ):
                row = box.split(factor=0.55)
                row.label(text=title)
                row.label(text=value)
            row = box.row()
            row.enabled = not reason
            row.prop(d.parts[k], "drop", slider=True)
            if any(damaged(o) for o in a.children_recursive):
                button(box, "DAMAGE", "Toggle damaged geometry")
