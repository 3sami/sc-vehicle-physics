"""User-wide control preferences, independent of the current car and blend file."""

import json
import os
from pathlib import Path

import bpy

FIELDS = (
    "awake",
    "follow",
    "drag",
    "highlight",
    "guides",
    "bounds",
    "interference",
    "weights",
    "steps",
    "animate",
    "duration",
    "show_meshes",
    "show_bounds",
    "advanced",
    "doors_open",
    "body_open",
    "diagnostics_open",
    "display_open",
)
restoring = False
active = None
error = ""


def path():
    return (
        Path(bpy.utils.user_resource("CONFIG", create=True)) / "sc_vehicle_physics.json"
    )


def save(s):
    global error, active
    if restoring:
        return
    try:
        dest = path()
        tmp = dest.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(
            json.dumps({k: getattr(s, k) for k in FIELDS}, indent=2), encoding="utf8"
        )
        tmp.replace(dest)
        active = s.id_data.session_uid
        error = ""
    except OSError as exc:
        error = f"Cannot save settings: {exc}"


def restore(scene):
    global active, restoring, error
    if not scene or scene.library or active == scene.session_uid:
        return
    active = scene.session_uid
    try:
        values = json.loads(path().read_text(encoding="utf8"))
        if not isinstance(values, dict):
            raise TypeError("Invalid settings")
        restoring = True
        for key in FIELDS:
            value = values.get(key)
            if (
                type(value)
                is (int if key == "steps" else float if key == "duration" else bool)
                and getattr(scene.scvp, key) != value
            ):
                setattr(scene.scvp, key, value)
        error = ""
    except FileNotFoundError:
        pass
    except (OSError, ValueError, TypeError, OverflowError) as exc:
        error = f"Cannot load settings: {exc}"
    finally:
        restoring = False
