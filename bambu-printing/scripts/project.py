"""Edit an unsliced Studio project or check settings against a reopened export."""
import argparse
import hashlib
import json
import re
from pathlib import Path
from zipfile import ZipFile

import numpy as np

SETTINGS = 'Metadata/project_settings.config'
CHANGED = 'different_settings_to_system'
PROCESS_KEYS = {
    'enable_support', 'gap_infill_speed', 'initial_layer_infill_speed', 'initial_layer_speed',
    'raft_contact_distance', 'raft_first_layer_expansion', 'raft_layers', 'small_perimeter_speed',
    'small_perimeter_threshold', 'tree_support_branch_diameter', 'tree_support_wall_count',
}
PROFILES = ('curr_bed_type', 'printer_settings_id', 'nozzle_diameter',
            'filament_settings_id', 'filament_type', 'print_settings_id')
PAINT = re.compile(rb'\s+paint_supports="[^"]*"')


def drift(expected, actual):
    required = set(filter(None, expected[CHANGED][0].split(';')))
    recorded = set(filter(None, actual[CHANGED][0].split(';')))
    values = {k for k in required.union(PROFILES, PROCESS_KEYS) if expected.get(k) != actual.get(k)}
    return sorted(values | (required ^ recorded))


def coordinates(xml, tag, attributes, dtype):
    fields = b' '.join(name + rb'="([^"]+)"' for name in attributes)
    pattern = rb'<' + tag + b' ' + fields + rb'[^>]*/>'
    numbers, count = re.subn(pattern, rb'\1 \2 \3 ', xml)
    if not count or count != xml.count(b'<' + tag + b' '):
        raise ValueError('Expected Studio vertex/triangle attribute order')
    return np.fromstring(numbers, dtype=dtype, sep=' ').reshape(count, 3)


def geometry(xml):
    return hashlib.sha256(PAINT.sub(b'', xml)).hexdigest()


def paint(xml, regions):
    if xml.count(b'<mesh>') != 1:
        raise ValueError('Select a Studio object member with exactly one mesh')
    vertex_xml = xml.split(b'<vertices>')[1].split(b'</vertices>')[0]
    vertices = coordinates(vertex_xml, b'vertex', (b'x', b'y', b'z'), float)
    vertices -= vertices.min(0)
    head, rest = xml.split(b'<triangles>')
    face_xml, tail = rest.split(b'</triangles>')
    faces = coordinates(face_xml, b'triangle', (b'v1', b'v2', b'v3'), np.int32)
    selected = np.zeros(len(faces), dtype=bool)
    counts = np.zeros(len(regions), dtype=int)
    for start in range(0, len(faces), 100000):
        triangles = vertices[faces[start:start + 100000]]
        centers = triangles.mean(axis=1)
        normals = np.cross(triangles[:, 1] - triangles[:, 0], triangles[:, 2] - triangles[:, 0])
        lengths = np.linalg.norm(normals, axis=1)
        for index, box in enumerate(regions):
            inside = ((centers >= box[:3]) & (centers <= box[3:6])).all(axis=1)
            mask = inside & (lengths > 0) & (normals[:, 2] <= box[6] * lengths)
            counts[index] += mask.sum()
            selected[start:start + len(mask)] |= mask
    if not counts.all():
        raise ValueError(f'Empty selection; face counts by box: {counts.tolist()}')
    indices = iter(selected)

    def mark(match):
        face = match.group()
        if not next(indices):
            return face
        return PAINT.sub(b'', face[:-2]) + b' paint_supports="4"/>'

    updated = re.sub(rb'<triangle [^>]*/>', mark, face_xml)
    result = head + b'<triangles>' + updated + b'</triangles>' + tail
    if geometry(result) != geometry(xml):
        raise ValueError('Non-paint mesh content changed')
    return result, int(selected.sum())


def edit(source, output, overrides, member=None, regions=()):
    with ZipFile(source) as original:
        if any(name.lower().endswith('.gcode') for name in original.namelist()):
            raise ValueError('Start from an editable project without cached G-code')
        settings = json.loads(original.read(SETTINGS))
        keys = list(filter(None, settings[CHANGED][0].split(';')))
        for key, value in overrides.items():
            if key not in PROCESS_KEYS or not isinstance(value, str):
                raise ValueError(f'Unsupported process override: {key}')
            current = settings.get(key)
            if isinstance(current, str):
                settings[key] = value
            elif isinstance(current, list) and len(current) == 1 and isinstance(current[0], str):
                settings[key] = [value]
            else:
                raise ValueError(f'Expected one existing string value for {key}')
            if key not in keys:
                keys.append(key)
        settings[CHANGED][0] = ';'.join(keys)
        replacements = {SETTINGS: json.dumps(settings).encode()}
        count = 0
        if regions:
            if not member or not member.endswith('.model'):
                raise ValueError('Specify a mesh --member')
            replacements[member], count = paint(original.read(member), regions)
        with ZipFile(output, 'x') as target:
            for item in original.infolist():
                data = replacements.get(item.filename)
                target.writestr(item, original.read(item) if data is None else data)
    return count


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='action', required=True)
    change = commands.add_parser('edit')
    change.add_argument('source', type=Path)
    change.add_argument('output', type=Path)
    change.add_argument('--set', action='append', default=[], metavar='PROCESS_KEY=VALUE',
                        help='allowed keys: ' + ', '.join(sorted(PROCESS_KEYS)))
    change.add_argument('--member', help='Studio ZIP path of the mesh')
    change.add_argument('--box', type=float, nargs=7, action='append', default=[],
                        metavar=('X0', 'Y0', 'Z0', 'X1', 'Y1', 'Z1', 'MAX_NORMAL_Z'))
    check = commands.add_parser('verify')
    check.add_argument('expected')
    check.add_argument('reopened')
    check.add_argument('--member', help='also compare mesh bytes ignoring support paint')
    args = parser.parse_args()
    if args.action == 'edit':
        overrides = dict(item.split('=', 1) for item in args.set)
        print('Selected faces:', edit(args.source, args.output, overrides, args.member, args.box))
        return
    with ZipFile(args.expected) as before, ZipFile(args.reopened) as after:
        expected = json.loads(before.read(SETTINGS))
        changed = drift(expected, json.loads(after.read(SETTINGS)))
        if args.member and geometry(before.read(args.member)) != geometry(after.read(args.member)):
            changed.append('non-paint mesh content')
        print('Expected process overrides:', expected[CHANGED][0])
        if changed:
            raise SystemExit('Review drift: ' + ', '.join(changed))
        print('Checked settings match')


if __name__ == '__main__':
    main()
