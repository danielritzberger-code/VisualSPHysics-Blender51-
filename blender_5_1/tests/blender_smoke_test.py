"""Run by Blender in background mode to exercise the 5.1 extension."""

from pathlib import Path
import sys

import bpy


def require(condition, message):
    if not condition:
        raise AssertionError(message)


if "--" not in sys.argv:
    raise RuntimeError("Expected addon root and VTK output paths after --")

args = sys.argv[sys.argv.index("--") + 1 :]
if len(args) != 3:
    raise RuntimeError(
        "Usage: blender_smoke_test.py -- ADDON_ROOT VTK_OUTPUT FOAM_OUTPUT"
    )

addon_root = Path(args[0])
vtk_output = Path(args[1])
foam_output = Path(args[2])
sys.path.insert(0, str(addon_root))

import visualsphysics_51


visualsphysics_51.register()
try:
    initial_surface = vtk_output / "surface" / "Surface_0000.vtk"
    result = bpy.ops.import_scene.visualsphysics_vtk_sequence(
        filepath=str(initial_surface),
        smooth_shading=True,
        validate_mesh=False,
        set_timeline_range=True,
    )
    require(result == {"FINISHED"}, f"Surface import failed: {result}")

    surface = bpy.context.active_object
    require(surface is not None, "Surface object was not selected")
    require(len(surface.data.vertices) == 16076, "Wrong initial vertex count")
    require(len(surface.data.polygons) == 32148, "Wrong initial polygon count")
    require(surface["vsp_index_start"] == 0, "Wrong sequence start")
    require(surface["vsp_index_end"] == 500, "Wrong sequence end")
    require(bpy.context.scene.frame_start == 0, "Timeline did not start at zero")
    require(bpy.context.scene.frame_end == 500, "Timeline did not end at 500")

    bpy.context.scene.frame_set(100)
    require(surface["vsp_loaded_index"] == 100, "Frame handler did not load 100")
    require(len(surface.data.vertices) == 43956, "Wrong frame-100 vertex count")
    require(len(surface.data.polygons) == 87924, "Wrong frame-100 polygon count")

    box_file = vtk_output / "CaseDambreak_5s_visco001_Box_Dp.vtk"
    result = bpy.ops.import_scene.visualsphysics_vtk_sequence(
        filepath=str(box_file),
        smooth_shading=False,
        validate_mesh=False,
        set_timeline_range=False,
    )
    require(result == {"FINISHED"}, f"Static import failed: {result}")
    box = bpy.context.active_object
    require(len(box.data.vertices) == 8, "Wrong static vertex count")
    require(len(box.data.polygons) == 5, "Wrong static polygon count")
    require(not box["vsp_sequence"], "Static mesh was treated as a sequence")

    foam_file = foam_output / "Foam_0000.vtk"
    result = bpy.ops.import_scene.visualsphysics_foam_sequence(
        filepath=str(foam_file),
        radius_scale=2.0,
        set_timeline_range=True,
    )
    require(result == {"FINISHED"}, f"Foam import failed: {result}")
    foam = bpy.context.active_object
    require(foam["vsp_kind"] == "FOAM", "Foam object kind was not assigned")
    require(len(foam.data.vertices) == 0, "Frame 0 foam should be empty")
    require(len(foam.modifiers) == 1, "Foam Geometry Nodes modifier missing")
    bpy.context.scene.frame_set(30)
    require(foam["vsp_loaded_index"] == 30, "Foam frame handler did not load 30")
    require(len(foam.data.vertices) == 73, "Wrong frame-30 foam point count")
    require(foam.data.attributes.get("vsp_size") is not None, "Size missing")
    require(
        foam.data.attributes.get("vsp_particle_type") is not None,
        "Particle type missing",
    )

    print("VISUALSPHYSICS_51_SMOKE_TEST_OK")
finally:
    visualsphysics_51.unregister()
