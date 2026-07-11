"""VisualSPHysics surface-sequence importer for Blender 5.1.

This is a compatibility port of the VisualSPHysics Blender integration.  It
keeps the original frame-driven mesh replacement workflow while replacing the
release-specific native VTK module with a self-contained Python reader.
"""

# VisualSPHysics
# Copyright (C) 2020 Orlando Garcia-Feal
# Blender 5.1 compatibility changes copyright (C) 2026 contributors
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

import os
from pathlib import Path
import re
import shlex
import subprocess

import bpy
from bpy.app.handlers import persistent
from bpy.props import BoolProperty, FloatProperty, IntProperty, StringProperty
from bpy_extras.io_utils import ImportHelper

from .vtk_legacy import VTKFormatError, load_point_data, load_polydata


_SEQUENCE_PATTERN = re.compile(r"^(.*?)(\d+)(\.vtk)$", re.IGNORECASE)
_UPDATE_IN_PROGRESS = False
_FOAM_PROCESS = None
_FOAM_LOG_HANDLE = None
_FOAM_SCENE_NAME = None


def _as_wsl_path(path_text, distribution=None):
    path_text = os.path.abspath(bpy.path.abspath(path_text))
    unc = re.match(
        r"^\\\\wsl(?:\.localhost)?\\([^\\]+)\\(.*)$",
        path_text,
        re.IGNORECASE,
    )
    if unc:
        distro = unc.group(1)
        return "/" + unc.group(2).replace("\\", "/"), distro
    if os.name != "nt":
        return path_text, distribution
    command = ["wsl.exe"]
    if distribution:
        command += ["-d", distribution]
    command += ["--", "wslpath", "-a", path_text]
    result = subprocess.run(command, check=True, capture_output=True, text=True)
    return result.stdout.strip(), distribution


def _foam_process_poll():
    global _FOAM_PROCESS, _FOAM_LOG_HANDLE, _FOAM_SCENE_NAME
    if _FOAM_PROCESS is None:
        return None
    code = _FOAM_PROCESS.poll()
    if code is None:
        return 1.0
    if _FOAM_LOG_HANDLE:
        _FOAM_LOG_HANDLE.close()
    scene = bpy.data.scenes.get(_FOAM_SCENE_NAME)
    if scene:
        scene.vsp_foam_status = (
            "Complete — import Foam_0000.vtk"
            if code == 0
            else f"Failed (exit {code}) — inspect foam_generator.log"
        )
    _FOAM_PROCESS = None
    _FOAM_LOG_HANDLE = None
    _FOAM_SCENE_NAME = None
    return None


def _discover_sequence(file_path):
    path = Path(file_path)
    match = _SEQUENCE_PATTERN.match(path.name)
    if not match:
        return {
            "directory": str(path.parent),
            "prefix": path.stem,
            "extension": path.suffix,
            "padding": 0,
            "start": 0,
            "end": 0,
            "is_sequence": False,
        }

    prefix, digits, extension = match.groups()
    padding = len(digits)
    sibling_pattern = re.compile(
        rf"^{re.escape(prefix)}(\d{{{padding}}}){re.escape(extension)}$",
        re.IGNORECASE,
    )
    indices = []
    with os.scandir(path.parent) as entries:
        for entry in entries:
            if not entry.is_file():
                continue
            sibling = sibling_pattern.match(entry.name)
            if sibling:
                indices.append(int(sibling.group(1)))

    if not indices:
        indices = [int(digits)]

    return {
        "directory": str(path.parent),
        "prefix": prefix,
        "extension": extension,
        "padding": padding,
        "start": min(indices),
        "end": max(indices),
        "is_sequence": len(indices) > 1,
    }


def _frame_path(obj, index):
    padding = int(obj.get("vsp_padding", 0))
    if padding:
        filename = (
            f"{obj['vsp_prefix']}{index:0{padding}d}{obj['vsp_extension']}"
        )
    else:
        filename = f"{obj['vsp_prefix']}{obj['vsp_extension']}"
    return os.path.join(obj["vsp_directory"], filename)


def _load_surface_into_mesh(mesh, file_path, smooth, validate):
    points, faces = load_polydata(file_path)
    mesh.clear_geometry()
    mesh.from_pydata(points, [], faces, shade_flat=not smooth)
    if validate:
        mesh.validate(verbose=False, clean_customdata=True)
    mesh.update(calc_edges=False)


def _build_mesh(name, file_path, smooth, validate):
    mesh = bpy.data.meshes.new(name)
    _load_surface_into_mesh(mesh, file_path, smooth, validate)
    return mesh


def _load_foam_into_mesh(mesh, file_path):
    points, arrays = load_point_data(file_path)
    for attribute_name in ("vsp_size", "vsp_particle_type", "vsp_velocity"):
        attribute = mesh.attributes.get(attribute_name)
        if attribute is not None:
            mesh.attributes.remove(attribute)
    mesh.clear_geometry()
    mesh.from_pydata(points, [], [])

    sizes = arrays.get("Size", [0.0015] * len(points))
    types = arrays.get("ParticleType", [1] * len(points))
    velocities = arrays.get("Velocity", [(0.0, 0.0, 0.0)] * len(points))
    if len(sizes) != len(points) or len(types) != len(points):
        raise VTKFormatError("Foam attribute length does not match POINTS")

    size_attribute = mesh.attributes.new("vsp_size", "FLOAT", "POINT")
    size_attribute.data.foreach_set("value", sizes)
    type_attribute = mesh.attributes.new("vsp_particle_type", "INT", "POINT")
    type_attribute.data.foreach_set("value", types)
    velocity_attribute = mesh.attributes.new("vsp_velocity", "FLOAT_VECTOR", "POINT")
    flat_velocities = [component for velocity in velocities for component in velocity]
    velocity_attribute.data.foreach_set("vector", flat_velocities)
    mesh.update(calc_edges=False)


def _build_foam_mesh(name, file_path):
    mesh = bpy.data.meshes.new(name)
    _load_foam_into_mesh(mesh, file_path)
    return mesh


def _foam_material():
    material = bpy.data.materials.get("VisualSPHysics Foam")
    if material is None:
        material = bpy.data.materials.new("VisualSPHysics Foam")
        material.diffuse_color = (0.92, 0.97, 1.0, 1.0)
        material.use_nodes = True
        principled = material.node_tree.nodes.get("Principled BSDF")
        if principled:
            principled.inputs["Base Color"].default_value = (0.92, 0.97, 1.0, 1.0)
            principled.inputs["Roughness"].default_value = 0.28
            if "Coat Weight" in principled.inputs:
                principled.inputs["Coat Weight"].default_value = 0.2
    return material


def _add_foam_geometry_nodes(obj, radius_scale):
    modifier = obj.modifiers.new("VisualSPHysics Foam Points", "NODES")
    group = bpy.data.node_groups.new(f"{obj.name}_FoamGeometry", "GeometryNodeTree")
    modifier.node_group = group
    group.interface.new_socket(
        name="Geometry", in_out="INPUT", socket_type="NodeSocketGeometry"
    )
    group.interface.new_socket(
        name="Geometry", in_out="OUTPUT", socket_type="NodeSocketGeometry"
    )

    nodes = group.nodes
    links = group.links
    group_input = nodes.new("NodeGroupInput")
    group_input.location = (-620, 160)
    group_output = nodes.new("NodeGroupOutput")
    group_output.location = (380, 160)
    named_size = nodes.new("GeometryNodeInputNamedAttribute")
    named_size.data_type = "FLOAT"
    named_size.inputs["Name"].default_value = "vsp_size"
    named_size.location = (-620, -100)
    scale = nodes.new("ShaderNodeMath")
    scale.operation = "MULTIPLY"
    scale.inputs[1].default_value = radius_scale
    scale.location = (-390, -100)
    sphere = nodes.new("GeometryNodeMeshIcoSphere")
    sphere.inputs["Radius"].default_value = 1.0
    sphere.inputs["Subdivisions"].default_value = 1
    sphere.location = (-390, -260)
    set_material = nodes.new("GeometryNodeSetMaterial")
    set_material.inputs["Material"].default_value = _foam_material()
    set_material.location = (-120, -220)
    instances = nodes.new("GeometryNodeInstanceOnPoints")
    instances.location = (100, 160)

    links.new(named_size.outputs["Attribute"], scale.inputs[0])
    links.new(group_input.outputs["Geometry"], instances.inputs["Points"])
    links.new(sphere.outputs["Mesh"], set_material.inputs["Geometry"])
    links.new(set_material.outputs["Geometry"], instances.inputs["Instance"])
    links.new(scale.outputs[0], instances.inputs["Scale"])
    links.new(instances.outputs["Instances"], group_output.inputs["Geometry"])


def _replace_object_mesh(obj, file_path, index):
    mesh = obj.data
    if mesh is None:
        raise RuntimeError(f"{obj.name} has no mesh datablock")
    if obj.get("vsp_kind") == "FOAM":
        _load_foam_into_mesh(mesh, file_path)
    else:
        _load_surface_into_mesh(
            mesh,
            file_path,
            bool(obj.get("vsp_smooth", True)),
            bool(obj.get("vsp_validate", False)),
        )
    obj["vsp_loaded_index"] = index


def _source_index_for_frame(obj, blender_frame):
    blender_start = int(obj.get("vsp_blender_start", 0))
    source_start = int(obj.get("vsp_index_start", 0))
    return source_start + (int(blender_frame) - blender_start)


@persistent
def visualsphysics_frame_change(scene, _depsgraph=None):
    global _UPDATE_IN_PROGRESS
    if _UPDATE_IN_PROGRESS:
        return

    _UPDATE_IN_PROGRESS = True
    try:
        for obj in tuple(scene.objects):
            if not obj.get("vsp_sequence", False):
                continue

            index = _source_index_for_frame(obj, scene.frame_current)
            start = int(obj["vsp_index_start"])
            end = int(obj["vsp_index_end"])
            if index < start or index > end:
                continue
            if int(obj.get("vsp_loaded_index", -1)) == index:
                continue

            file_path = _frame_path(obj, index)
            if not os.path.isfile(file_path):
                print(f"VisualSPHysics: missing frame {file_path}")
                continue
            try:
                _replace_object_mesh(obj, file_path, index)
            except Exception as exc:
                print(f"VisualSPHysics: failed to load {file_path}: {exc}")
    finally:
        _UPDATE_IN_PROGRESS = False


class VISUALSPHYSICS_OT_import_vtk_sequence(bpy.types.Operator, ImportHelper):
    bl_idname = "import_scene.visualsphysics_vtk_sequence"
    bl_label = "DualSPHysics VTK Surface Sequence"
    bl_description = "Import a DualSPHysics legacy VTK surface or sequence"
    bl_options = {"REGISTER", "UNDO"}

    filename_ext = ".vtk"
    filter_glob: StringProperty(default="*.vtk", options={"HIDDEN"})
    smooth_shading: BoolProperty(
        name="Smooth Shading",
        description="Use smooth polygon shading for the imported surface",
        default=True,
    )
    validate_mesh: BoolProperty(
        name="Validate Mesh",
        description="Check and repair invalid topology after each frame is loaded",
        default=False,
    )
    set_timeline_range: BoolProperty(
        name="Set Timeline Range",
        description="Set the scene start/end frames to the detected VTK sequence",
        default=True,
    )

    def execute(self, context):
        file_path = bpy.path.abspath(self.filepath)
        if not os.path.isfile(file_path):
            self.report({"ERROR"}, f"File does not exist: {file_path}")
            return {"CANCELLED"}

        try:
            sequence = _discover_sequence(file_path)
            mesh = _build_mesh(
                f"{Path(file_path).stem}_Mesh",
                file_path,
                self.smooth_shading,
                self.validate_mesh,
            )
        except (OSError, VTKFormatError, ValueError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}

        object_name = sequence["prefix"].rstrip("_- ") or Path(file_path).stem
        obj = bpy.data.objects.new(object_name, mesh)
        context.collection.objects.link(obj)

        obj["vsp_directory"] = sequence["directory"]
        obj["vsp_prefix"] = sequence["prefix"]
        obj["vsp_extension"] = sequence["extension"]
        obj["vsp_padding"] = sequence["padding"]
        obj["vsp_index_start"] = sequence["start"]
        obj["vsp_index_end"] = sequence["end"]
        obj["vsp_blender_start"] = sequence["start"]
        obj["vsp_loaded_index"] = int(
            _SEQUENCE_PATTERN.match(Path(file_path).name).group(2)
        ) if sequence["is_sequence"] else sequence["start"]
        obj["vsp_sequence"] = sequence["is_sequence"]
        obj["vsp_smooth"] = self.smooth_shading
        obj["vsp_validate"] = self.validate_mesh
        obj["vsp_kind"] = "SURFACE"

        context.view_layer.objects.active = obj
        obj.select_set(True)

        if sequence["is_sequence"] and self.set_timeline_range:
            context.scene.frame_start = sequence["start"]
            context.scene.frame_end = sequence["end"]
            context.scene.frame_set(obj["vsp_loaded_index"])

        if sequence["is_sequence"]:
            self.report(
                {"INFO"},
                f"Imported VTK sequence {sequence['start']}–{sequence['end']}",
            )
        else:
            self.report({"INFO"}, "Imported static VTK surface")
        return {"FINISHED"}


class VISUALSPHYSICS_OT_import_foam_sequence(bpy.types.Operator, ImportHelper):
    bl_idname = "import_scene.visualsphysics_foam_sequence"
    bl_label = "DualSPHysics Foam Point Sequence"
    bl_description = "Import generated spray, foam, and bubble points"
    bl_options = {"REGISTER", "UNDO"}

    filename_ext = ".vtk"
    filter_glob: StringProperty(default="*.vtk", options={"HIDDEN"})
    radius_scale: FloatProperty(
        name="Particle Radius Scale",
        description="Multiplier applied to the physical diffuse-particle size",
        default=1.0,
        min=0.01,
        soft_max=10.0,
    )
    set_timeline_range: BoolProperty(
        name="Set Timeline Range", default=True
    )

    def execute(self, context):
        file_path = bpy.path.abspath(self.filepath)
        if not os.path.isfile(file_path):
            self.report({"ERROR"}, f"File does not exist: {file_path}")
            return {"CANCELLED"}
        try:
            sequence = _discover_sequence(file_path)
            mesh = _build_foam_mesh(f"{Path(file_path).stem}_Points", file_path)
        except (OSError, VTKFormatError, ValueError) as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}

        object_name = sequence["prefix"].rstrip("_- ") or "Foam"
        obj = bpy.data.objects.new(f"{object_name}_Foam", mesh)
        context.collection.objects.link(obj)
        obj["vsp_directory"] = sequence["directory"]
        obj["vsp_prefix"] = sequence["prefix"]
        obj["vsp_extension"] = sequence["extension"]
        obj["vsp_padding"] = sequence["padding"]
        obj["vsp_index_start"] = sequence["start"]
        obj["vsp_index_end"] = sequence["end"]
        obj["vsp_blender_start"] = sequence["start"]
        obj["vsp_loaded_index"] = int(
            _SEQUENCE_PATTERN.match(Path(file_path).name).group(2)
        ) if sequence["is_sequence"] else sequence["start"]
        obj["vsp_sequence"] = sequence["is_sequence"]
        obj["vsp_kind"] = "FOAM"
        obj["vsp_radius_scale"] = self.radius_scale
        _add_foam_geometry_nodes(obj, self.radius_scale)

        context.view_layer.objects.active = obj
        obj.select_set(True)
        if sequence["is_sequence"] and self.set_timeline_range:
            context.scene.frame_start = sequence["start"]
            context.scene.frame_end = sequence["end"]
            context.scene.frame_set(obj["vsp_loaded_index"])
        self.report(
            {"INFO"},
            f"Imported foam sequence {sequence['start']}–{sequence['end']}",
        )
        return {"FINISHED"}


class VISUALSPHYSICS_OT_reload_frame(bpy.types.Operator):
    bl_idname = "visualsphysics.reload_frame"
    bl_label = "Reload Current Frame"
    bl_description = "Reload the VTK file for the current Blender frame"

    @classmethod
    def poll(cls, context):
        return context.object is not None and "vsp_directory" in context.object

    def execute(self, context):
        obj = context.object
        index = (
            _source_index_for_frame(obj, context.scene.frame_current)
            if obj.get("vsp_sequence", False)
            else int(obj.get("vsp_index_start", 0))
        )
        file_path = _frame_path(obj, index)
        try:
            _replace_object_mesh(obj, file_path, index)
        except Exception as exc:
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}
        return {"FINISHED"}


class VISUALSPHYSICS_OT_generate_foam(bpy.types.Operator):
    bl_idname = "visualsphysics.generate_foam"
    bl_label = "Generate Foam"
    bl_description = "Run the VisualSPHysics diffuse-particle solver through WSL"

    def execute(self, context):
        global _FOAM_PROCESS, _FOAM_LOG_HANDLE, _FOAM_SCENE_NAME
        scene = context.scene
        if _FOAM_PROCESS is not None and _FOAM_PROCESS.poll() is None:
            self.report({"WARNING"}, "A foam generation is already running")
            return {"CANCELLED"}

        input_dir = bpy.path.abspath(scene.vsp_foam_input_directory)
        output_dir = bpy.path.abspath(scene.vsp_foam_output_directory)
        xml_file = bpy.path.abspath(scene.vsp_foam_xml_file)
        binary = Path(__file__).parent / "bin" / "visualsphysics_foam"
        if not os.path.isdir(input_dir):
            self.report({"ERROR"}, "Input particle directory does not exist")
            return {"CANCELLED"}
        if not os.path.isfile(xml_file):
            self.report({"ERROR"}, "DualSPHysics XML file does not exist")
            return {"CANCELLED"}
        if not binary.is_file():
            self.report({"ERROR"}, "Bundled foam generator is missing")
            return {"CANCELLED"}
        if scene.vsp_foam_start > scene.vsp_foam_end:
            self.report({"ERROR"}, "Foam start frame is after end frame")
            return {"CANCELLED"}

        try:
            os.makedirs(output_dir, exist_ok=True)
            input_wsl, distro = _as_wsl_path(input_dir)
            output_wsl, output_distro = _as_wsl_path(output_dir, distro)
            xml_wsl, xml_distro = _as_wsl_path(xml_file, distro)
            binary_wsl, binary_distro = _as_wsl_path(str(binary), distro)
            distros = {item for item in (distro, output_distro, xml_distro, binary_distro) if item}
            if len(distros) > 1:
                raise ValueError("Input, output, XML, and addon must use one WSL distribution")

            config_path = os.path.join(output_dir, "visualsphysics_foam.ini")
            config_wsl, _ = _as_wsl_path(config_path, distro)
            config = f"""[PATHS]
InputDataPath = {input_wsl}
InputFilesPrefix = {scene.vsp_foam_input_prefix}
ZeroPadding = 4
OutputDataPath = {output_wsl}
FilesOutputPrefix = {scene.vsp_foam_output_prefix}
ExclusionZoneFile =
XmlFile = {xml_wsl}

[OUTPUT]
TextFiles = false
VtkFiles = true
VtkDiffuseData = false
VtkFluidData = false

[TIMESTEPS]
StartingTimeStep = {scene.vsp_foam_start}
EndingTimeStep = {scene.vsp_foam_end}

[FOAMPARAMETERS]
MinTrappedAirThreshold = {scene.vsp_foam_min_ta}
MaxTrappedAirThreshold = {scene.vsp_foam_max_ta}
MinWaveCrestsThreshold = {scene.vsp_foam_min_wc}
MaxWaveCrestsThreshold = {scene.vsp_foam_max_wc}
MinKineticEnergyThreshold = {scene.vsp_foam_min_energy}
MaxKineticEnergyThreshold = {scene.vsp_foam_max_energy}
DiffuseTrappedAirMultiplier = {scene.vsp_foam_ta_multiplier}
DiffuseWaveCrestsMultiplier = {scene.vsp_foam_wc_multiplier}
SprayDensity = {scene.vsp_foam_spray_density}
BubblesDensity = {scene.vsp_foam_bubble_density}
SprayVelocityScale = {scene.vsp_foam_spray_velocity_scale}
SprayAirDrag = {scene.vsp_foam_spray_air_drag}
LifefimeMultiplier = {scene.vsp_foam_lifetime}
BuoyancyControl = {scene.vsp_foam_buoyancy}
DragControl = {scene.vsp_foam_drag}

[DOMAIN]
CustomDomain = false
"""
            with open(config_path, "w", encoding="utf-8", newline="\n") as stream:
                stream.write(config)

            log_path = os.path.join(output_dir, "foam_generator.log")
            _FOAM_LOG_HANDLE = open(log_path, "w", encoding="utf-8")
            command = f"exec {shlex.quote(binary_wsl)} {shlex.quote(config_wsl)}"
            wsl_command = ["wsl.exe"]
            if distro:
                wsl_command += ["-d", distro]
            wsl_command += ["--", "bash", "-lc", command]
            _FOAM_PROCESS = subprocess.Popen(
                wsl_command,
                stdout=_FOAM_LOG_HANDLE,
                stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            _FOAM_SCENE_NAME = scene.name
            scene.vsp_foam_status = "Running — see foam_generator.log"
            if not bpy.app.timers.is_registered(_foam_process_poll):
                bpy.app.timers.register(_foam_process_poll, first_interval=1.0)
        except Exception as exc:
            if _FOAM_LOG_HANDLE:
                _FOAM_LOG_HANDLE.close()
                _FOAM_LOG_HANDLE = None
            _FOAM_PROCESS = None
            self.report({"ERROR"}, str(exc))
            return {"CANCELLED"}

        self.report({"INFO"}, "Foam generation started in WSL")
        return {"FINISHED"}


class VISUALSPHYSICS_PT_foam_generator(bpy.types.Panel):
    bl_label = "Foam / Spray Generator"
    bl_idname = "VISUALSPHYSICS_PT_foam_generator"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "VisualSPHysics"

    def draw(self, context):
        layout = self.layout
        scene = context.scene
        layout.prop(scene, "vsp_foam_input_directory")
        layout.prop(scene, "vsp_foam_input_prefix")
        layout.prop(scene, "vsp_foam_xml_file")
        layout.prop(scene, "vsp_foam_output_directory")
        layout.prop(scene, "vsp_foam_output_prefix")
        row = layout.row(align=True)
        row.prop(scene, "vsp_foam_start")
        row.prop(scene, "vsp_foam_end")

        thresholds = layout.box()
        thresholds.label(text="Dam-break emission preset")
        row = thresholds.row(align=True)
        row.prop(scene, "vsp_foam_min_ta")
        row.prop(scene, "vsp_foam_max_ta")
        row = thresholds.row(align=True)
        row.prop(scene, "vsp_foam_min_wc")
        row.prop(scene, "vsp_foam_max_wc")
        row = thresholds.row(align=True)
        row.prop(scene, "vsp_foam_min_energy")
        row.prop(scene, "vsp_foam_max_energy")
        row = thresholds.row(align=True)
        row.prop(scene, "vsp_foam_ta_multiplier")
        row.prop(scene, "vsp_foam_wc_multiplier")

        advanced = layout.box()
        advanced.label(text="Classification and motion")
        row = advanced.row(align=True)
        row.prop(scene, "vsp_foam_spray_density")
        row.prop(scene, "vsp_foam_bubble_density")
        row = advanced.row(align=True)
        row.prop(scene, "vsp_foam_spray_velocity_scale")
        row.prop(scene, "vsp_foam_spray_air_drag")
        advanced.prop(scene, "vsp_foam_lifetime")
        row = advanced.row(align=True)
        row.prop(scene, "vsp_foam_buoyancy")
        row.prop(scene, "vsp_foam_drag")

        running = _FOAM_PROCESS is not None and _FOAM_PROCESS.poll() is None
        button = layout.row()
        button.enabled = not running
        button.operator("visualsphysics.generate_foam", icon="MOD_FLUIDSIM")
        layout.label(text=scene.vsp_foam_status, icon="TIME" if running else "INFO")


class VISUALSPHYSICS_PT_object(bpy.types.Panel):
    bl_label = "VisualSPHysics"
    bl_idname = "VISUALSPHYSICS_PT_object"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "VisualSPHysics"

    @classmethod
    def poll(cls, context):
        return context.object is not None and "vsp_directory" in context.object

    def draw(self, context):
        layout = self.layout
        obj = context.object
        is_foam = obj.get("vsp_kind") == "FOAM"
        layout.label(text=obj.name, icon="PARTICLES" if is_foam else "MESH_DATA")
        layout.label(text=f"Source: {obj.get('vsp_prefix', '')}…vtk")
        if obj.get("vsp_sequence", False):
            layout.label(
                text=(
                    f"Frames: {obj['vsp_index_start']}–{obj['vsp_index_end']}  "
                    f"Loaded: {obj.get('vsp_loaded_index', '?')}"
                )
            )
        else:
            layout.label(text="Static foam points" if is_foam else "Static VTK surface")
        layout.operator("visualsphysics.reload_frame", icon="FILE_REFRESH")
        if is_foam:
            layout.separator()
            layout.label(text="Types: spray 0, foam 1, bubbles 2", icon="INFO")


def _menu_import(self, _context):
    self.layout.operator(
        VISUALSPHYSICS_OT_import_vtk_sequence.bl_idname,
        text="DualSPHysics VTK Surface Sequence (.vtk)",
    )
    self.layout.operator(
        VISUALSPHYSICS_OT_import_foam_sequence.bl_idname,
        text="DualSPHysics Foam Point Sequence (.vtk)",
    )


_CLASSES = (
    VISUALSPHYSICS_OT_import_vtk_sequence,
    VISUALSPHYSICS_OT_import_foam_sequence,
    VISUALSPHYSICS_OT_reload_frame,
    VISUALSPHYSICS_OT_generate_foam,
    VISUALSPHYSICS_PT_foam_generator,
    VISUALSPHYSICS_PT_object,
)


def _register_properties():
    scene = bpy.types.Scene
    scene.vsp_foam_input_directory = StringProperty(
        name="PartFluid Folder", subtype="DIR_PATH"
    )
    scene.vsp_foam_input_prefix = StringProperty(
        name="Input Prefix", default="PartFluid_"
    )
    scene.vsp_foam_xml_file = StringProperty(
        name="Case XML", subtype="FILE_PATH"
    )
    scene.vsp_foam_output_directory = StringProperty(
        name="Foam Output", subtype="DIR_PATH"
    )
    scene.vsp_foam_output_prefix = StringProperty(
        name="Output Prefix", default="Foam_"
    )
    scene.vsp_foam_start = IntProperty(name="Start", default=0, min=0)
    scene.vsp_foam_end = IntProperty(name="End", default=500, min=0)
    scene.vsp_foam_min_ta = FloatProperty(name="Air Min", default=0.25, min=0)
    scene.vsp_foam_max_ta = FloatProperty(name="Air Max", default=5.0, min=0)
    scene.vsp_foam_min_wc = FloatProperty(name="Crest Min", default=0.25, min=0)
    scene.vsp_foam_max_wc = FloatProperty(name="Crest Max", default=4.0, min=0)
    scene.vsp_foam_min_energy = FloatProperty(
        name="Energy Min", default=0.0001, min=0, precision=6
    )
    scene.vsp_foam_max_energy = FloatProperty(
        name="Energy Max", default=0.01, min=0, precision=6
    )
    scene.vsp_foam_ta_multiplier = FloatProperty(
        name="Air Amount", default=200.0, min=0
    )
    scene.vsp_foam_wc_multiplier = FloatProperty(
        name="Crest Amount", default=200.0, min=0
    )
    scene.vsp_foam_spray_density = FloatProperty(
        name="Spray", default=6.0, min=0
    )
    scene.vsp_foam_bubble_density = FloatProperty(
        name="Bubbles", default=9.0, min=0
    )
    scene.vsp_foam_spray_velocity_scale = FloatProperty(
        name="Spray Velocity", default=1.0, min=0, soft_max=1.0,
        description="Initial velocity multiplier for newly emitted spray",
    )
    scene.vsp_foam_spray_air_drag = FloatProperty(
        name="Air Drag/Frame", default=0.0, min=0, max=1,
        description="Fraction of spray velocity removed on every output frame",
    )
    scene.vsp_foam_lifetime = FloatProperty(
        name="Lifetime", default=10.0, min=0
    )
    scene.vsp_foam_buoyancy = FloatProperty(
        name="Buoyancy", default=0.8, min=0, max=1
    )
    scene.vsp_foam_drag = FloatProperty(
        name="Drag", default=0.5, min=0, max=1
    )
    scene.vsp_foam_status = StringProperty(name="Status", default="Ready")


def _unregister_properties():
    for name in (
        "vsp_foam_input_directory", "vsp_foam_input_prefix", "vsp_foam_xml_file",
        "vsp_foam_output_directory", "vsp_foam_output_prefix", "vsp_foam_start",
        "vsp_foam_end", "vsp_foam_min_ta", "vsp_foam_max_ta", "vsp_foam_min_wc",
        "vsp_foam_max_wc", "vsp_foam_min_energy", "vsp_foam_max_energy",
        "vsp_foam_ta_multiplier", "vsp_foam_wc_multiplier",
        "vsp_foam_spray_density", "vsp_foam_bubble_density",
        "vsp_foam_spray_velocity_scale", "vsp_foam_spray_air_drag",
        "vsp_foam_lifetime",
        "vsp_foam_buoyancy", "vsp_foam_drag", "vsp_foam_status",
    ):
        if hasattr(bpy.types.Scene, name):
            delattr(bpy.types.Scene, name)


def register():
    for cls in _CLASSES:
        bpy.utils.register_class(cls)
    _register_properties()
    bpy.types.TOPBAR_MT_file_import.append(_menu_import)
    if visualsphysics_frame_change not in bpy.app.handlers.frame_change_pre:
        bpy.app.handlers.frame_change_pre.append(visualsphysics_frame_change)


def unregister():
    if visualsphysics_frame_change in bpy.app.handlers.frame_change_pre:
        bpy.app.handlers.frame_change_pre.remove(visualsphysics_frame_change)
    bpy.types.TOPBAR_MT_file_import.remove(_menu_import)
    _unregister_properties()
    for cls in reversed(_CLASSES):
        bpy.utils.unregister_class(cls)
