"""Small reader for legacy binary VTK POLYDATA geometry.

VisualSPHysics originally delegated this work to a native extension linked
against VTK and Blender's bundled Python.  That extension is tied to the ABI
of the Blender release it was compiled for.  DualSPHysics IsoSurface and
GenCase files use a compact subset of legacy VTK, so reading that subset in
Python keeps the Blender extension portable.
"""

# VisualSPHysics
# Copyright (C) 2020 Orlando Garcia-Feal
# Blender 5.1 compatibility changes copyright (C) 2026 contributors
# SPDX-License-Identifier: GPL-3.0-or-later

from __future__ import annotations

from array import array
from pathlib import Path
import struct
import sys
from typing import BinaryIO


class VTKFormatError(ValueError):
    """Raised when a file is outside the supported legacy VTK subset."""


def _read_ascii_line(stream: BinaryIO) -> str:
    raw = stream.readline()
    if not raw:
        return ""
    try:
        return raw.decode("ascii").strip()
    except UnicodeDecodeError as exc:
        raise VTKFormatError("Expected an ASCII VTK section header") from exc


def _consume_binary_newline(stream: BinaryIO) -> None:
    marker = stream.read(1)
    if marker == b"\r":
        marker2 = stream.read(1)
        if marker2 != b"\n" and marker2:
            stream.seek(-1, 1)
    elif marker != b"\n" and marker:
        stream.seek(-1, 1)


def _read_exact(stream: BinaryIO, size: int) -> bytes:
    data = stream.read(size)
    if len(data) != size:
        raise VTKFormatError(
            f"Unexpected end of file: wanted {size} bytes, got {len(data)}"
        )
    return data


def _read_points(stream: BinaryIO, count: int, data_type: str):
    formats = {
        "float": (">fff", 12),
        "double": (">ddd", 24),
    }
    try:
        unpack_format, point_size = formats[data_type.lower()]
    except KeyError as exc:
        raise VTKFormatError(f"Unsupported POINTS type: {data_type}") from exc

    raw = _read_exact(stream, count * point_size)
    points = list(struct.iter_unpack(unpack_format, raw))
    _consume_binary_newline(stream)
    return points


def _read_polygons(stream: BinaryIO, cell_count: int, integer_count: int):
    raw = _read_exact(stream, integer_count * 4)
    values = array("i")
    values.frombytes(raw)
    if values.itemsize != 4:
        raise VTKFormatError("This platform does not provide 32-bit integer arrays")
    if sys.byteorder == "little":
        values.byteswap()
    _consume_binary_newline(stream)

    faces = []
    cursor = 0
    for _ in range(cell_count):
        if cursor >= len(values):
            raise VTKFormatError("POLYGONS data ended before all cells were read")
        vertex_count = values[cursor]
        cursor += 1
        end = cursor + vertex_count
        if vertex_count < 3 or end > len(values):
            raise VTKFormatError("Invalid polygon in POLYGONS data")
        faces.append(tuple(values[cursor:end]))
        cursor = end

    if cursor != integer_count:
        raise VTKFormatError(
            f"POLYGONS header declares {integer_count} integers, read {cursor}"
        )
    return faces


_NUMERIC_TYPES = {
    "float": ("f", 4),
    "double": ("d", 8),
    "int": ("i", 4),
    "unsigned_int": ("I", 4),
    "short": ("h", 2),
    "unsigned_short": ("H", 2),
    "char": ("b", 1),
    "unsigned_char": ("B", 1),
}


def _read_numeric_values(stream: BinaryIO, count: int, data_type: str):
    try:
        format_code, item_size = _NUMERIC_TYPES[data_type.lower()]
    except KeyError as exc:
        raise VTKFormatError(f"Unsupported numeric type: {data_type}") from exc
    raw = _read_exact(stream, count * item_size)
    values = [item[0] for item in struct.iter_unpack(f">{format_code}", raw)]
    _consume_binary_newline(stream)
    return values


def _skip_cells(stream: BinaryIO, integer_count: int):
    _read_exact(stream, integer_count * 4)
    _consume_binary_newline(stream)


def load_point_data(file_path):
    """Return points and named point arrays from diffuse-particle POLYDATA.

    The return value is ``(points, arrays)``. Each array maps to a list of
    scalars or tuples. VisualSPHysics foam output provides ``Velocity``,
    ``Size``, and ``ParticleType``.
    """

    path = Path(file_path)
    with path.open("rb") as stream:
        version = _read_ascii_line(stream)
        if not version.lower().startswith("# vtk datafile version"):
            raise VTKFormatError(f"Not a legacy VTK file: {path}")
        _read_ascii_line(stream)
        encoding = _read_ascii_line(stream).upper()
        if encoding != "BINARY":
            raise VTKFormatError("Only legacy BINARY VTK is supported")
        dataset = _read_ascii_line(stream).split()
        if len(dataset) != 2 or dataset[1].upper() != "POLYDATA":
            raise VTKFormatError("Only DATASET POLYDATA is supported")

        points = None
        point_count = None
        arrays = {}
        while True:
            line = _read_ascii_line(stream)
            if not line:
                break
            parts = line.split()
            keyword = parts[0].upper()
            if keyword == "POINTS" and len(parts) == 3:
                point_count = int(parts[1])
                points = _read_points(stream, point_count, parts[2])
            elif keyword in {"VERTICES", "POLYGONS", "LINES", "TRIANGLE_STRIPS"}:
                _skip_cells(stream, int(parts[2]))
            elif keyword == "POINT_DATA":
                declared = int(parts[1])
                if point_count is not None and declared != point_count:
                    raise VTKFormatError("POINT_DATA count does not match POINTS")
                point_count = declared
            elif keyword == "FIELD" and len(parts) == 3:
                if point_count is None:
                    raise VTKFormatError("FIELD encountered before point count")
                for _ in range(int(parts[2])):
                    array_header = _read_ascii_line(stream).split()
                    if len(array_header) != 4:
                        raise VTKFormatError("Invalid FIELD array header")
                    name, components_text, tuples_text, data_type = array_header
                    components = int(components_text)
                    tuples = int(tuples_text)
                    values = _read_numeric_values(
                        stream, components * tuples, data_type
                    )
                    if components == 1:
                        arrays[name] = values
                    else:
                        arrays[name] = [
                            tuple(values[i : i + components])
                            for i in range(0, len(values), components)
                        ]
            elif keyword == "SCALARS":
                if point_count is None:
                    raise VTKFormatError("SCALARS encountered before point count")
                components = int(parts[3]) if len(parts) > 3 else 1
                lookup = _read_ascii_line(stream)
                if not lookup.upper().startswith("LOOKUP_TABLE"):
                    raise VTKFormatError("Missing LOOKUP_TABLE after SCALARS")
                values = _read_numeric_values(
                    stream, point_count * components, parts[2]
                )
                arrays[parts[1]] = values if components == 1 else [
                    tuple(values[i : i + components])
                    for i in range(0, len(values), components)
                ]
            else:
                raise VTKFormatError(f"Unsupported point-data section: {line}")

    if points is None:
        raise VTKFormatError("VTK file contains no POINTS")
    return points, arrays


def load_polydata(file_path):
    """Return ``(points, faces)`` from legacy binary VTK POLYDATA.

    The supported geometry is exactly what current DualSPHysics GenCase and
    IsoSurface emit: big-endian float/double points and legacy POLYGONS cells.
    Point and cell attributes are intentionally skipped because Blender only
    needs topology for the animated surface workflow.
    """

    path = Path(file_path)
    with path.open("rb") as stream:
        version = _read_ascii_line(stream)
        if not version.lower().startswith("# vtk datafile version"):
            raise VTKFormatError(f"Not a legacy VTK file: {path}")

        _read_ascii_line(stream)  # title
        encoding = _read_ascii_line(stream).upper()
        if encoding != "BINARY":
            raise VTKFormatError(
                f"Only legacy BINARY VTK is supported, found {encoding or 'unknown'}"
            )

        dataset = _read_ascii_line(stream).split()
        if len(dataset) != 2 or dataset[0].upper() != "DATASET":
            raise VTKFormatError("Missing DATASET declaration")
        if dataset[1].upper() != "POLYDATA":
            raise VTKFormatError(
                f"Only DATASET POLYDATA is supported, found {dataset[1]}"
            )

        points = None
        faces = None
        while points is None or faces is None:
            line = _read_ascii_line(stream)
            if not line:
                raise VTKFormatError("VTK file ended before POINTS and POLYGONS")
            parts = line.split()
            keyword = parts[0].upper()

            if keyword == "POINTS" and len(parts) == 3:
                points = _read_points(stream, int(parts[1]), parts[2])
            elif keyword == "POLYGONS" and len(parts) == 3:
                faces = _read_polygons(stream, int(parts[1]), int(parts[2]))
            else:
                raise VTKFormatError(
                    f"Unsupported geometry section before POLYGONS: {line}"
                )

    return points, faces
