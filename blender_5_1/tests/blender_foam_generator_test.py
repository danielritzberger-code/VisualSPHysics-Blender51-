"""Exercise Blender -> WSL foam generation from the 5.1 addon."""

from pathlib import Path
import sys
import time

import bpy

if "--" not in sys.argv:
    raise RuntimeError("Expected ADDON_ROOT, PARTICLES, XML, and OUTPUT")

addon_root, particles, xml_file, output = sys.argv[sys.argv.index("--") + 1 :]
sys.path.insert(0, addon_root)
import visualsphysics_51

visualsphysics_51.register()
try:
    scene = bpy.context.scene
    scene.vsp_foam_input_directory = particles
    scene.vsp_foam_xml_file = xml_file
    scene.vsp_foam_output_directory = output
    scene.vsp_foam_start = 0
    scene.vsp_foam_end = 1
    scene.vsp_foam_spray_velocity_scale = 0.4
    scene.vsp_foam_spray_air_drag = 0.1
    result = bpy.ops.visualsphysics.generate_foam()
    if result != {"FINISHED"}:
        raise AssertionError(f"Generator did not start: {result}")
    deadline = time.time() + 30
    while visualsphysics_51._FOAM_PROCESS.poll() is None and time.time() < deadline:
        time.sleep(0.25)
    code = visualsphysics_51._FOAM_PROCESS.poll()
    if code is None:
        visualsphysics_51._FOAM_PROCESS.terminate()
        raise AssertionError("Generator timed out")
    if visualsphysics_51._FOAM_LOG_HANDLE:
        visualsphysics_51._FOAM_LOG_HANDLE.flush()
    if code != 0:
        raise AssertionError(f"Generator failed with exit {code}")
    if not (Path(output) / "Foam_0001.vtk").is_file():
        raise AssertionError("Foam_0001.vtk was not generated")
    config_text = (Path(output) / "visualsphysics_foam.ini").read_text()
    if "SprayVelocityScale = 0.4" not in config_text:
        raise AssertionError("Spray velocity scale was not written")
    if "SprayAirDrag = 0.1" not in config_text:
        raise AssertionError("Spray air drag was not written")
    visualsphysics_51._foam_process_poll()
    print("VISUALSPHYSICS_51_GENERATOR_TEST_OK")
finally:
    visualsphysics_51.unregister()
