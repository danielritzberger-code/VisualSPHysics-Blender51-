"""Render several changing surface/foam frames to catch handler/depsgraph faults."""

from pathlib import Path
import math
import sys

import bpy

if "--" not in sys.argv:
    raise RuntimeError("Expected ADDON_ROOT, VTK_OUTPUT, FOAM_OUTPUT, RENDER_OUTPUT")
args = sys.argv[sys.argv.index("--") + 1 :]
addon_root, vtk_output, foam_output, render_output = args[:4]
start_frame = int(args[4]) if len(args) > 4 else 28
end_frame = int(args[5]) if len(args) > 5 else 31
sys.path.insert(0, addon_root)
import visualsphysics_51

visualsphysics_51.register()
try:
    result = bpy.ops.import_scene.visualsphysics_vtk_sequence(
        filepath=str(Path(vtk_output) / "surface" / "Surface_0000.vtk"),
        set_timeline_range=False,
    )
    if result != {"FINISHED"}:
        raise AssertionError("Surface import failed")
    result = bpy.ops.import_scene.visualsphysics_foam_sequence(
        filepath=str(Path(foam_output) / "Foam_0000.vtk"),
        set_timeline_range=False,
    )
    if result != {"FINISHED"}:
        raise AssertionError("Foam import failed")

    camera_data = bpy.data.cameras.new("RenderTestCamera")
    camera = bpy.data.objects.new("RenderTestCamera", camera_data)
    bpy.context.scene.collection.objects.link(camera)
    camera.location = (3.0, -3.0, 2.2)
    camera.rotation_euler = (math.radians(67), 0.0, math.radians(43))
    bpy.context.scene.camera = camera

    scene = bpy.context.scene
    scene.render.engine = "CYCLES"
    scene.cycles.samples = 1
    scene.cycles.use_denoising = False
    scene.render.resolution_x = 32
    scene.render.resolution_y = 32
    scene.render.resolution_percentage = 100
    scene.render.image_settings.file_format = "PNG"
    scene.render.filepath = str(Path(render_output) / "frame_")
    scene.frame_start = start_frame
    scene.frame_end = end_frame
    bpy.ops.render.render(animation=True)

    if not all(
        (Path(render_output) / f"frame_{frame:04d}.png").is_file()
        for frame in range(start_frame, end_frame + 1)
    ):
        raise AssertionError("One or more animation frames were not written")
    print("VISUALSPHYSICS_51_RENDER_ANIMATION_TEST_OK")
finally:
    visualsphysics_51.unregister()
