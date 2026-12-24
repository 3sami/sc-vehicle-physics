import bpy
from bpy.app.handlers import persistent

from . import controls as ct
from . import motion as m
from . import settings, view

classes = (
    m.SCVP_Part,
    m.SCVP_Rig,
    ct.SCVP_Settings,
    ct.SCVP_OT_action,
    ct.SCVP_OT_drag,
    ct.SCVP_OT_animate,
    view.SCVP_PT_details,
    view.SCVP_PT_panel,
)


@persistent
def invalidate(*args):
    settings.active = None
    m.stop_animation()
    ct.hover.clear()
    ct.last = None
    ct.face_pick = None
    ct.cache.clear()
    ct.issues.clear()
    ct.sweep.clear()
    view.reset_info()
    view.previous = None
    view.scanned = None
    m.bump()


def save_handlers():
    h = bpy.app.handlers
    yield h.save_pre, m.before_save
    yield h.save_post, m.after_save
    if hasattr(h, "save_post_fail"):
        yield h.save_post_fail, m.after_save


@persistent
def on_load(*args):
    invalidate()
    settings.restore(bpy.context.scene)


def register():
    settings.active = None
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Object.scvp = bpy.props.PointerProperty(type=m.SCVP_Rig)
    bpy.types.Scene.scvp = bpy.props.PointerProperty(type=ct.SCVP_Settings)
    for handlers in (
        bpy.app.handlers.undo_post,
        bpy.app.handlers.redo_post,
    ):
        handlers.append(invalidate)
    bpy.app.handlers.load_post.append(on_load)
    for handlers, fn in save_handlers():
        handlers.append(fn)
    m.protect()
    if getattr(bpy.context, "scene", None):
        settings.restore(bpy.context.scene)
    if not bpy.app.background:
        ct.bind()
        bpy.types.UI_MT_button_context_menu.prepend(view.part_menu)
        view.make_icon()
        view.handle = bpy.types.SpaceView3D.draw_handler_add(
            view.overlay, (), "WINDOW", "POST_VIEW"
        )
        bpy.app.timers.register(view.timer, persistent=True)


def unregister(keep_pose=False):
    if not keep_pose and hasattr(bpy.context, "scene") and bpy.context.scene:
        for rig in bpy.context.scene.objects:
            if rig.type == "ARMATURE" and not m.blocked(rig):
                m.reset(rig)
    if bpy.app.timers.is_registered(view.timer):
        bpy.app.timers.unregister(view.timer)
    if view.handle:
        bpy.types.SpaceView3D.draw_handler_remove(view.handle, "WINDOW")
        view.handle = None
    if not bpy.app.background:
        bpy.types.UI_MT_button_context_menu.remove(view.part_menu)
    ct.unbind()
    view.free_icon()
    bpy.app.handlers.load_post.remove(on_load)
    for handlers, fn in save_handlers():
        handlers.remove(fn)
    m.unprotect()
    for handlers in (
        bpy.app.handlers.undo_post,
        bpy.app.handlers.redo_post,
    ):
        handlers.remove(invalidate)
    invalidate()
    del bpy.types.Scene.scvp
    del bpy.types.Object.scvp
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
