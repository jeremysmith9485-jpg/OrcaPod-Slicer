"""Pure-Python .stl and .3mf geometry inspection and 2D minimum enclosing circle computation."""

from __future__ import annotations

import math
import random
import struct
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from pathlib import Path

Point2D = tuple[float, float]
Point3D = tuple[float, float, float]
Matrix3x4 = tuple[
    float, float, float, float,
    float, float, float, float,
    float, float, float, float,
]

IDENTITY_MATRIX: Matrix3x4 = (
    1.0, 0.0, 0.0, 0.0,
    0.0, 1.0, 0.0, 0.0,
    0.0, 0.0, 1.0, 0.0,
)


@dataclass(frozen=True, slots=True)
class MeshGeometry:
    """Bounding box, circular footprint diameter, and triangle count of a 3D model."""

    bbox_x: float
    bbox_y: float
    bbox_z: float
    bounding_circle_diameter: float
    triangle_count: int


def _cross_2d(o: Point2D, a: Point2D, b: Point2D) -> float:
    return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])


def _convex_hull_2d(points: list[Point2D]) -> list[Point2D]:
    """Andrew's monotone chain 2D convex hull in O(N log N)."""
    pts = sorted(set(points))
    if len(pts) <= 2:
        return pts

    lower: list[Point2D] = []
    for p in pts:
        while len(lower) >= 2 and _cross_2d(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)

    upper: list[Point2D] = []
    for p in reversed(pts):
        while len(upper) >= 2 and _cross_2d(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)

    return lower[:-1] + upper[:-1]


def _dist_sq(a: Point2D, b: Point2D) -> float:
    dx = a[0] - b[0]
    dy = a[1] - b[1]
    return dx * dx + dy * dy


def _circle_from_2(a: Point2D, b: Point2D) -> tuple[Point2D, float]:
    cx = (a[0] + b[0]) * 0.5
    cy = (a[1] + b[1]) * 0.5
    r_sq = _dist_sq((cx, cy), a)
    return (cx, cy), r_sq


def _circle_from_3(a: Point2D, b: Point2D, c: Point2D) -> tuple[Point2D, float] | None:
    ax, ay = a
    bx, by = b
    cx, cy = c
    d = 2.0 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-12:
        return None
    a_sq = ax * ax + ay * ay
    b_sq = bx * bx + by * by
    c_sq = cx * cx + cy * cy
    ux = (a_sq * (by - cy) + b_sq * (cy - ay) + c_sq * (ay - by)) / d
    uy = (a_sq * (cx - bx) + b_sq * (ax - cx) + c_sq * (bx - ax)) / d
    center = (ux, uy)
    return center, _dist_sq(center, a)


def _in_circle(center: Point2D, r_sq: float, p: Point2D) -> bool:
    return _dist_sq(center, p) <= r_sq + 1e-7 * max(1.0, r_sq)


def compute_min_enclosing_circle_diameter(points_xy: list[Point2D]) -> float:
    """Compute exact 2D minimum enclosing circle diameter via convex hull + Welzl scan."""
    rounded = [(round(x, 4), round(y, 4)) for x, y in points_xy]
    hull = _convex_hull_2d(rounded)
    n = len(hull)
    if n <= 1:
        return 0.0
    if n == 2:
        return math.sqrt(_dist_sq(hull[0], hull[1]))

    # Deterministic randomized incremental Welzl (iterative outer loops -> O(n) expected, no recursion limit)
    pts = list(hull)
    rng = random.Random(42)
    rng.shuffle(pts)

    center, r_sq = _circle_from_2(pts[0], pts[1])
    for i in range(2, n):
        p = pts[i]
        if _in_circle(center, r_sq, p):
            continue
        center = p
        r_sq = 0.0
        for j in range(i):
            q = pts[j]
            if _in_circle(center, r_sq, q):
                continue
            center, r_sq = _circle_from_2(p, q)
            for k in range(j):
                r = pts[k]
                if _in_circle(center, r_sq, r):
                    continue
                c3 = _circle_from_3(p, q, r)
                if c3 is not None:
                    center, r_sq = c3

    return 2.0 * math.sqrt(max(0.0, r_sq))


def _summarize_vertices(vertices: list[Point3D], triangle_count: int) -> MeshGeometry:
    if not vertices:
        raise ValueError("Model contains no valid mesh vertices.")

    xs = [v[0] for v in vertices]
    ys = [v[1] for v in vertices]
    zs = [v[2] for v in vertices]

    bbox_x = max(xs) - min(xs)
    bbox_y = max(ys) - min(ys)
    bbox_z = max(zs) - min(zs)

    diameter = compute_min_enclosing_circle_diameter([(v[0], v[1]) for v in vertices])
    return MeshGeometry(
        bbox_x=round(bbox_x, 3),
        bbox_y=round(bbox_y, 3),
        bbox_z=round(bbox_z, 3),
        bounding_circle_diameter=round(diameter, 3),
        triangle_count=triangle_count,
    )


def _looks_like_ascii_stl(data: bytes) -> bool:
    if not data.lstrip().startswith(b"solid"):
        return False
    sample = data[:4096]
    if b"\x00" in sample:
        return False
    return b"facet normal" in sample or b"vertex " in sample


def parse_stl(path: Path) -> MeshGeometry:
    """Parse an ASCII or Binary STL file and compute its bounding dimensions."""
    data = path.read_bytes()
    file_size = len(data)
    if file_size < 15:
        raise ValueError("STL file is too small or empty.")

    # Check exact binary STL size match first unless it clearly contains ASCII facet keywords
    if file_size >= 84 and not _looks_like_ascii_stl(data):
        tri_count = struct.unpack_from("<I", data, 80)[0]
        if 84 + tri_count * 50 == file_size:
            vertices: list[Point3D] = []
            for vals in struct.iter_unpack("<12fH", data[84:]):
                # vals[0:3] is normal, [3:6] v1, [6:9] v2, [9:12] v3
                vertices.append((vals[3], vals[4], vals[5]))
                vertices.append((vals[6], vals[7], vals[8]))
                vertices.append((vals[9], vals[10], vals[11]))
            return _summarize_vertices(vertices, tri_count)

    # Parse ASCII STL
    text = data.decode("utf-8", errors="replace")
    vertices = []
    for raw_line in text.splitlines():
        line = raw_line.strip()
        if line.lower().startswith("vertex "):
            parts = line.split()
            if len(parts) >= 4:
                try:
                    vertices.append((float(parts[1]), float(parts[2]), float(parts[3])))
                except ValueError as exc:
                    raise ValueError(f"Malformed STL vertex line: {line}") from exc

    if not vertices:
        raise ValueError("Model contains no valid mesh vertices.")

    tri_count = len(vertices) // 3
    return _summarize_vertices(vertices, tri_count)


def _strip_ns(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _parse_3mf_transform(raw: str | None) -> Matrix3x4:
    if not raw:
        return IDENTITY_MATRIX
    nums = [float(x) for x in raw.strip().split()]
    if len(nums) != 12:
        return IDENTITY_MATRIX
    return (
        nums[0], nums[1], nums[2], nums[3],
        nums[4], nums[5], nums[6], nums[7],
        nums[8], nums[9], nums[10], nums[11],
    )


def _compose_3mf(outer: Matrix3x4, inner: Matrix3x4) -> Matrix3x4:
    """Compose outer * inner for 3MF row-vector affine matrices."""
    # Row-vector convention: p' = p * inner * outer
    a00, a01, a02, a10, a11, a12, a20, a21, a22, a30, a31, a32 = inner
    b00, b01, b02, b10, b11, b12, b20, b21, b22, b30, b31, b32 = outer
    return (
        a00 * b00 + a01 * b10 + a02 * b20,
        a00 * b01 + a01 * b11 + a02 * b21,
        a00 * b02 + a01 * b12 + a02 * b22,
        a10 * b00 + a11 * b10 + a12 * b20,
        a10 * b01 + a11 * b11 + a12 * b21,
        a10 * b02 + a11 * b12 + a12 * b22,
        a20 * b00 + a21 * b10 + a22 * b20,
        a20 * b01 + a21 * b11 + a22 * b21,
        a20 * b02 + a21 * b12 + a22 * b22,
        a30 * b00 + a31 * b10 + a32 * b20 + b30,
        a30 * b01 + a31 * b11 + a32 * b21 + b31,
        a30 * b02 + a31 * b12 + a32 * b22 + b32,
    )


def _apply_3mf(pt: Point3D, m: Matrix3x4) -> Point3D:
    x, y, z = pt
    return (
        x * m[0] + y * m[3] + z * m[6] + m[9],
        x * m[1] + y * m[4] + z * m[7] + m[10],
        x * m[2] + y * m[5] + z * m[8] + m[11],
    )


def _normalize_zip_path(path: str) -> str:
    return path.lstrip("/").replace("\\", "/")


def parse_3mf(path: Path) -> MeshGeometry:
    """Parse a .3mf archive (meshes, components, and build transforms) for footprint & size."""
    if not zipfile.is_zipfile(path):
        raise ValueError("Invalid .3mf file (not a ZIP archive).")

    objects_by_file_and_id: dict[tuple[str, str], tuple[list[Point3D], int, list[tuple[str, str, Matrix3x4]]]] = {}
    build_items: list[tuple[str, str, Matrix3x4]] = []
    root_model_paths: list[str] = []

    with zipfile.ZipFile(path, "r") as zf:
        model_names = [
            name for name in zf.namelist() if name.lower().endswith(".model")
        ]
        if not model_names:
            raise ValueError(".3mf archive contains no .model geometry files.")

        for model_name in model_names:
            norm_file = _normalize_zip_path(model_name)
            xml_bytes = zf.read(model_name)
            try:
                root = ET.fromstring(xml_bytes)
            except ET.ParseError as exc:
                raise ValueError(f"Malformed XML in .3mf model '{model_name}': {exc}") from exc

            if norm_file.lower() == "3d/3dmodel.model":
                root_model_paths.append(norm_file)

            for elem in root:
                tag = _strip_ns(elem.tag)
                if tag == "resources":
                    for obj in elem:
                        if _strip_ns(obj.tag) != "object":
                            continue
                        obj_id = obj.attrib.get("id", "")
                        verts: list[Point3D] = []
                        tri_count = 0
                        comps: list[tuple[str, str, Matrix3x4]] = []

                        for child in obj:
                            ctag = _strip_ns(child.tag)
                            if ctag == "mesh":
                                for mchild in child:
                                    mtag = _strip_ns(mchild.tag)
                                    if mtag == "vertices":
                                        for v in mchild:
                                            if _strip_ns(v.tag) == "vertex":
                                                verts.append(
                                                    (
                                                        float(v.attrib["x"]),
                                                        float(v.attrib["y"]),
                                                        float(v.attrib["z"]),
                                                    )
                                                )
                                    elif mtag == "triangles":
                                        tri_count += sum(
                                            1 for t in mchild if _strip_ns(t.tag) == "triangle"
                                        )
                            elif ctag == "components":
                                for comp in child:
                                    if _strip_ns(comp.tag) == "component":
                                        comp_obj_id = comp.attrib.get("objectid", "")
                                        comp_path = norm_file
                                        for k, v in comp.attrib.items():
                                            if k == "path" or k.endswith("}path"):
                                                comp_path = _normalize_zip_path(v)
                                                break
                                        comps.append(
                                            (
                                                comp_path,
                                                comp_obj_id,
                                                _parse_3mf_transform(comp.attrib.get("transform")),
                                            )
                                        )
                        objects_by_file_and_id[(norm_file, obj_id)] = (verts, tri_count, comps)

                elif tag == "build":
                    for item in elem:
                        if _strip_ns(item.tag) == "item":
                            item_id = item.attrib.get("objectid", "")
                            item_path = norm_file
                            for k, v in item.attrib.items():
                                if k == "path" or k.endswith("}path"):
                                    item_path = _normalize_zip_path(v)
                                    break
                            build_items.append(
                                (
                                    item_path,
                                    item_id,
                                    _parse_3mf_transform(item.attrib.get("transform")),
                                )
                            )

    all_vertices: list[Point3D] = []
    total_triangles = 0

    def _collect(file_key: str, obj_id: str, matrix: Matrix3x4, depth: int = 0) -> None:
        nonlocal total_triangles
        if depth > 16:
            return
        entry = objects_by_file_and_id.get((file_key, obj_id))
        if entry is None:
            # Fallback match by object ID across files if path differed
            for (fkey, oid), val in objects_by_file_and_id.items():
                if oid == obj_id:
                    entry = val
                    break
        if entry is None:
            return

        verts, tris, comps = entry
        if verts:
            for pt in verts:
                all_vertices.append(_apply_3mf(pt, matrix))
            total_triangles += tris
        for comp_file, comp_id, comp_mat in comps:
            _collect(comp_file, comp_id, _compose_3mf(matrix, comp_mat), depth + 1)

    if build_items:
        for item_file, item_id, item_mat in build_items:
            _collect(item_file, item_id, item_mat)
    else:
        for (fkey, oid), (verts, tris, _comps) in objects_by_file_and_id.items():
            if verts:
                all_vertices.extend(verts)
                total_triangles += tris

    return _summarize_vertices(all_vertices, total_triangles)


def inspect_model_geometry(path: Path) -> MeshGeometry:
    """Inspect an .stl or .3mf model file and return its bounding geometry."""
    suffix = path.suffix.lower()
    if suffix == ".stl":
        return parse_stl(path)
    if suffix == ".3mf":
        return parse_3mf(path)
    raise ValueError(f"Unsupported model file type '{suffix}'. Upload .stl or .3mf.")
