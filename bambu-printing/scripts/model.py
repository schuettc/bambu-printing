"""Measure STL sections in millimetres after orientation; optionally create a new STL."""
import argparse
import json
import math
from pathlib import Path

import numpy as np
import trimesh
from PIL import Image, ImageDraw


def load(path, units, rotation):
    mesh = trimesh.load_mesh(path, file_type='stl')
    mesh.apply_scale({'mm': 1, 'cm': 10, 'in': 25.4}[units])
    mesh.apply_transform(trimesh.transformations.euler_matrix(*np.radians(rotation)))
    mesh.apply_translation(-mesh.bounds[0])
    return mesh


def sections(mesh, z):
    cut = mesh.section(plane_origin=[0, 0, z], plane_normal=[0, 0, 1])
    if cut is None:
        return []
    loops = [path[:, :2] for path in cut.discrete]
    return sorted(loops, key=lambda p: np.prod(np.ptp(p, axis=0)), reverse=True)


def inspect(mesh, levels):
    return {
        'dimensions_mm': mesh.extents.tolist(),
        'components': int(mesh.body_count),
        'watertight': bool(mesh.is_watertight),
        'consistent_winding': bool(mesh.is_winding_consistent),
        'sections': {z: [[p.min(0).tolist(), p.max(0).tolist()] for p in sections(mesh, z)]
                     for z in levels},
    }


def measure(mesh, kind, z, loop):
    if kind == 'height':
        return mesh.extents[2]
    if z is None or loop is None or loop < 0:
        raise ValueError('Select --section-z and --loop from the oriented inspection')
    paths = sections(mesh, z)
    if loop >= len(paths) or not np.allclose(paths[loop][0], paths[loop][-1]):
        raise ValueError('Missing or open measurement contour')
    return np.ptp(paths[loop][:, 0 if kind == 'opening-x' else 1])


def prepare(mesh, output, kind, target, z=None, loop=None):
    if not math.isfinite(target) or target <= 0:
        raise ValueError('Target must be positive and finite')
    ratio = target / measure(mesh, kind, z, loop)
    if not math.isfinite(ratio):
        raise ValueError('Zero measurement')
    scaled = mesh.copy().apply_scale([ratio, ratio, ratio if kind == 'height' else 1])
    with output.open('xb') as f:
        f.write(scaled.export(file_type='stl'))
    result = load(output, 'mm', [0, 0, 0])
    if not math.isclose(measure(result, kind, z, loop), target, abs_tol=0.001):
        raise ValueError('Reloaded measurement differs; do not use this output')
    return result


def views(mesh, path):
    image = Image.new('RGB', (1500, 500), 'white')
    draw = ImageDraw.Draw(image)
    scale = 450 / mesh.extents.max()
    normals = mesh.face_normals
    for index, (title, u, v, depth, sign) in enumerate([
        ('Top XY', 0, 1, 2, 1), ('Front XZ', 0, 2, 1, -1), ('Right YZ', 1, 2, 0, 1)
    ]):
        offset = index * 500 + 25
        draw.text((offset, 5), title, fill='black')
        xy = np.rint(mesh.vertices[:, [u, v]] * [scale, -scale] + [offset, 480]).astype(int)
        faces = np.flatnonzero(sign * normals[:, depth] > 0)
        order = np.argsort(sign * mesh.triangles_center[faces, depth])
        for i in faces[order]:
            shade = int(60 + 150 * abs(normals[i, depth]))
            draw.polygon(xy[mesh.faces[i]].ravel().tolist(), fill=(30, shade, shade))
    with path.open('xb') as f:
        image.save(f, format='PNG')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    for name in ('inspect', 'prepare'):
        sub = commands.add_parser(name)
        sub.add_argument('source', type=Path)
        sub.add_argument('--units', choices=['mm', 'cm', 'in'], required=True)
        sub.add_argument('--rotate', type=float, nargs=3, default=[0, 0, 0],
                         metavar=('X', 'Y', 'Z'), help='fixed-axis rotations in degrees, XYZ order')
        sub.add_argument('--levels', nargs='+', type=float, default=[0.2, 0.4, 1.0])
        sub.add_argument('--views', type=Path, help='new orthographic PNG')
    sub.add_argument('--measure', choices=['height', 'opening-x', 'opening-y'], required=True)
    sub.add_argument('--target', type=float, required=True, help='millimetres')
    sub.add_argument('--section-z', type=float)
    sub.add_argument('--loop', type=int, help='zero-based section contour')
    sub.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    mesh = load(args.source, args.units, args.rotate)
    if args.action == 'prepare':
        mesh = prepare(mesh, args.output, args.measure, args.target, args.section_z, args.loop)
    print(json.dumps(inspect(mesh, args.levels)))
    if args.views:
        views(mesh, args.views)


if __name__ == '__main__':
    main()
