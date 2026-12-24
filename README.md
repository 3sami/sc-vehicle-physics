# SC Vehicle Physics

Open doors, bonnets and boots directly on a Sollumz vehicle rig in Blender. Drag one panel to check its hinge or animate all of them together, then check collisions and vertex weights without loading into FiveM.

[Download the 1.0.0 ZIP](https://github.com/3sami/sc-vehicle-physics/releases/download/v1.0.0/sc_vehicle_physics-1.0.0.zip) · [Watch the Blender demo](https://github.com/3sami/sc-vehicle-physics/releases/download/v1.0.0/SC-Vehicle-Physics-1.0-Interior.mp4)

You can save or export with panels open. The add-on closes them first, then puts them back where they were.

## Getting started

1. Enable Sollumz. Install the ZIP in Blender through Preferences → Add-ons → Install from Disk.
2. Import a YFT, select the car and press N in the viewport. Open **SC Physics** and enable controls for your vehicle.
3. Turn on **Drag panels in viewport**. Drag near the edge of a door, away from its hinge. Press Esc to cancel a drag.
4. Try **Animate** and **Open All**, or use the sliders to open one panel at a time.

**Updating from a version before 1.0.0?** Reset your vehicles, save and restart Blender before installing the new ZIP. Older versions can crash if they reload with a details popup open.

## Checking a panel

Click the icon beside a slider to see the panel's opening angle, linked meshes and collisions. A warning icon means something in the hinge, collision, physics or mesh setup needs a look. Click it for the reason and a suggested fix. Right-click a slider for quick reset and select options.

In the viewport, cyan marks the hinge and its travel. Amber marks the current angle.

## Diagnostics

- **Collision interference** marks in red where a panel's collision newly touches the chassis as it opens. **Check swing** tests the whole opening range. Overlapping or shared surfaces can give false results, so treat it as a guide.
- **Weight diagnostics** finds unweighted vertices and vertices only partly weighted to a panel. Mixed weights can be intentional. **Normalize** keeps their proportions. **Assign to hinge** replaces the other weights on the selected flagged vertices.

Reset Vehicle does not undo weight edits. Use Blender's Undo for those.

## Limits

- Requires Blender 4.2 or newer. Version 1.0.0 was tested on Windows with Blender 4.2.23 LTS and 5.1.1, using Sollumz 2.9.0.
- The car needs a normal vehicle rig with rotation limits set on its hinges.
- Rigs with drivers, actions or NLA are left alone.
- Panels close automatically for normal Blender saves and Sollumz YFT exports. Other exporters are not covered, so click **Reset Vehicle** first. Hinges you posed by hand still block the YFT export.
- Animation timing is only illustrative. The add-on does not simulate FiveM handling, latches, damage or breakage.

Found a problem? Include your Blender and Sollumz versions, the panel name, the steps to reproduce it and a screenshot.

## Credits

Made to work with [Sollumz](https://github.com/Sollumz/Sollumz), the GTA V modding add-on for Blender by the Sollumz team. SC Vehicle Physics is a separate add-on and is not affiliated with them.

Licensed under [GPL-3.0-or-later](LICENSE).
