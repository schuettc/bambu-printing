"""Compare actual Bambu Studio plate G-code, never send it to a printer."""
import argparse
import json
import math
import re
from collections import defaultdict
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw
from scipy.spatial import cKDTree


@dataclass
class Slice:
    paths: dict  # (layer, Z, feature) -> rows of X0 Y0 X1 Y1 speed
    time: str | None
    mass_g: float | None


def arc(start, end, params, clockwise):
    if 'I' not in params and 'J' not in params:
        raise ValueError('Only XY arcs with relative I/J centers are supported')
    cx, cy = start[0] + params.get('I', 0), start[1] + params.get('J', 0)
    radius = math.dist(start, (cx, cy))
    angle = math.atan2(start[1] - cy, start[0] - cx)
    stop = math.atan2(end[1] - cy, end[0] - cx)
    sign = -1 if clockwise else 1
    sweep = sign * (((stop - angle) * sign) % math.tau or math.tau)
    steps = max(1, math.ceil(abs(sweep) * radius / 0.25))
    for step in range(1, steps):
        t = angle + sweep * step / steps
        yield cx + radius * math.cos(t), cy + radius * math.sin(t)
    yield end


def parse(lines):
    groups = defaultdict(list)
    layer, z, feature = 0, None, ''
    time = mass = None
    position = (0, 0)
    speed = extrusion = 0
    relative_xy = relative_e = False
    for line in lines:
        line = line.strip()
        if line.startswith(';'):
            if line.startswith('; CHANGE_LAYER'):
                layer += 1
                z, feature = None, ''
            elif line.startswith('; Z_HEIGHT:'):
                z = float(line.split(':')[1])
            elif line.startswith('; FEATURE:'):
                feature = line.split(':')[1].strip()
            elif 'total estimated time:' in line:
                time = line.split('total estimated time:')[1].strip()
            elif line.startswith('; total filament weight [g]'):
                mass = float(line.split(':')[1])
            continue
        code = line.partition(';')[0].strip()
        command = code.partition(' ')[0]
        if command in ('G90', 'G91'):
            relative_xy = command == 'G91'
        if command in ('M82', 'M83'):
            relative_e = command == 'M83'
        if command not in ('G0', 'G1', 'G2', 'G3', 'G92'):
            continue
        p = {k: float(v) for k, v in re.findall(r'([XYEFIJ])([-+.\d]+)', code)}
        if command == 'G92':
            extrusion = p.get('E', extrusion)
            position = p.get('X', position[0]), p.get('Y', position[1])
            continue
        if 'F' in p:
            speed = p['F'] / 60
        amount = p.get('E', 0) if relative_e else p.get('E', extrusion) - extrusion
        extrusion += amount
        end = tuple(old + p.get(k, 0) if relative_xy else p.get(k, old)
                    for k, old in zip('XY', position))
        if layer and feature and feature != 'Custom' and amount > 0:
            if z is None or not speed:
                raise ValueError('Missing Studio layer height or feed rate')
            points = arc(position, end, p, command == 'G2') if command in ('G2', 'G3') else [end]
            for point in points:
                if point != position:
                    groups[layer, z, feature].append((*position, *point, speed))
                position = point
        position = end
    if not groups:
        raise ValueError('No labelled Studio extrusion paths found')
    return Slice({k: np.asarray(v) for k, v in groups.items()}, time, mass)


def model_feature(name):
    return not name.lower().startswith(('support', 'raft', 'brim', 'skirt', 'prime tower', 'wipe tower'))


def stats(rows):
    xy = rows[:, :4].reshape(-1, 2)
    return {'bounds': [xy.min(0).tolist(), xy.max(0).tolist()],
            'speed_mm_s': [float(rows[:, 4].min()), float(rows[:, 4].max())],
            'length_mm': round(float(np.linalg.norm(rows[:, :2] - rows[:, 2:4], axis=1).sum()), 2)}


def samples(rows, box):
    # Sample entire paths, not just endpoints: a long line can cross a small box.
    lo, hi = np.array(box[:2]), np.array(box[3:5])
    a, b = rows[:, :2], rows[:, 2:4]
    nearby = ((np.maximum(a, b) >= lo) & (np.minimum(a, b) <= hi)).all(axis=1)
    a, b = a[nearby], b[nearby]
    steps = np.ceil(np.linalg.norm(b - a, axis=1) / 0.2).astype(int)
    index = np.repeat(np.arange(len(steps)), steps + 1)
    fraction = (np.arange(len(index)) - (np.cumsum(steps + 1) - steps - 1)[index]) / steps[index]
    points = a[index] + (b - a)[index] * fraction[:, None]
    return points[((points >= lo) & (points <= hi)).all(axis=1)]


def contacts(paths, box, gap, radius):
    # Require nearby model extrusion *above* each interface, not just a support in the box.
    trees = {}
    result = []
    for (layer, z, feature), rows in paths.items():
        if feature != 'Support interface' or not box[2] <= z <= box[5]:
            continue
        points = samples(rows, box)
        if not len(points):
            continue
        matched = np.zeros(len(points), dtype=bool)
        for key, other in paths.items():
            _, height, name = key
            if not (z < height <= z + gap) or not model_feature(name):
                continue
            if key not in trees:
                trees[key] = cKDTree(samples(other, box))
            distances, _ = trees[key].query(points, distance_upper_bound=radius)
            matched |= np.isfinite(distances)
        if matched.any():
            xy = points[matched]
            result.append({'layer': layer, 'z': z, 'bounds': [xy.min(0).tolist(), xy.max(0).tolist()]})
    return result


def summary(data, regions, gap=0.6, radius=0.5):
    paths = data.paths
    first = min(layer for layer, _, _ in paths)
    model = min(layer for layer, _, name in paths if model_feature(name))
    hits = [contacts(paths, box, gap, radius) for box in regions]
    return {'layers': max(layer for layer, _, _ in paths), 'time': data.time, 'mass_g': data.mass_g,
            'first_layer': {f: stats(v) for (i, z, f), v in paths.items() if i == first},
            'first_model_number': model,
            'first_model_layer': {f: stats(v) for (i, z, f), v in paths.items() if i == model and model_feature(f)},
            'contacts': hits, 'missing': [i for i, group in enumerate(hits, 1) if not group]}


def render(slices, regions, output):
    image = Image.new('RGB', (1400, 740), 'white')
    draw = ImageDraw.Draw(image)
    boxes = np.array(regions)
    lower, upper = boxes[:, :3].min(0), boxes[:, 3:].max(0)
    scale = 630 / max(upper[:2] - lower[:2])
    for column, data in enumerate(slices):
        offset = 35 + 700 * column
        draw.text((offset, 10), ['Baseline', 'Revised'][column], fill='black')
        panel = Image.new('RGB', (650, 650), 'white')
        ink = ImageDraw.Draw(panel)
        for (_, z, name), rows in sorted(data.paths.items(), key=lambda item: item[0][2] == 'Support interface'):
            if not lower[2] <= z <= upper[2]:
                continue
            color = '#bc197b' if name == 'Support interface' else '#9c8066' if model_feature(name) else '#0b978b'
            pixels = (rows[:, :4].reshape(-1, 2) - lower[:2]) * [scale, -scale] + [10, 640]
            for segment in pixels.reshape(-1, 4).tolist():
                ink.line(segment, fill=color, width=2)
        for box in boxes:
            left, bottom = (box[:2] - lower[:2]) * scale
            right, top = (box[3:5] - lower[:2]) * scale
            ink.rectangle((10 + left, 640 - top, 10 + right, 640 - bottom), outline='black')
        image.paste(panel, (offset, 40))
    draw.text((35, 705), 'XY projection: brown model / teal support & adhesion / pink interface', fill='black')
    with output.open('xb') as f:
        image.save(f, format='PNG')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('baseline', type=Path)
    parser.add_argument('revised', type=Path)
    parser.add_argument('--box', type=float, nargs=6, action='append', required=True,
                        metavar=('X0', 'Y0', 'Z0', 'X1', 'Y1', 'Z1'))
    parser.add_argument('--gap', type=float, default=0.6, help='maximum vertical separation in mm')
    parser.add_argument('--radius', type=float, default=0.5, help='XY path proximity in mm')
    parser.add_argument('--image', type=Path, required=True)
    parser.add_argument('--details', type=Path, help='new per-layer feature JSON file')
    args = parser.parse_args()
    if any(np.any(np.array(b[:3]) >= b[3:]) for b in args.box):
        parser.error('box minima must be below maxima')
    slices, reports = [], {}
    for label, file in [('baseline', args.baseline), ('revised', args.revised)]:
        with file.open() as f:
            data = parse(f)
        slices.append(data)
        reports[label] = summary(data, args.box, args.gap, args.radius)
    render(slices, args.box, args.image)
    if args.details:
        with args.details.open('x') as f:
            json.dump({label: [dict(layer=i, z=z, feature=name, **stats(rows))
                               for (i, z, name), rows in data.paths.items()]
                       for label, data in zip(reports, slices)}, f)
    print(json.dumps(reports))
    if reports['revised']['missing']:
        raise SystemExit('No nearby support interface under model in one or more revised boxes')


if __name__ == '__main__':
    main()
