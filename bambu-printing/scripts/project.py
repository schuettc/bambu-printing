"""Edit an unsliced Studio project, check settings against a reopened export, or
prepare a sliced plate from STLs and a Studio template project."""
import argparse
import hashlib
import json
import re
import subprocess
import uuid
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.sax.saxutils import quoteattr
from zipfile import ZIP_DEFLATED, ZipFile

import numpy as np
import trimesh

from preview import arc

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
STUDIO = '/Applications/BambuStudio.app/Contents/MacOS/BambuStudio'
# Settings Studio rewrites on every slice or arrangement, whatever the template says.
VOLATILE = {CHANGED, 'filament_map_2', 'inherits_group', 'wipe_tower_x', 'wipe_tower_y'}
CORE = 'http://schemas.microsoft.com/3dmanufacturing'
LINE_MM = 0.4  # one wall line: G-code bounds follow line centres, half a line inside the part
UNLABELLED = 'unlabelled'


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


def unsliced(source):
    if any(name.lower().endswith('.gcode') for name in source.namelist()):
        raise ValueError('Start from an editable project without cached G-code')


def build(template, output, parts):
    """Write OUTPUT: TEMPLATE's settings and files, with one object per STL in place of its objects."""
    with ZipFile(template) as source:
        unsliced(source)
        settings = json.loads(source.read(SETTINGS))
        header = source.read('3D/3dmodel.model').decode().split('<resources>')[0]
        plate = re.findall(r'<plate>\s*((?:<metadata [^>]*/>\s*)*)', source.read('Metadata/model_settings.config').decode())
        plate = ''.join(f'    {line}\n' for line in re.findall(r'<metadata [^>]*/>', plate[0] if plate else ''))
        plate = plate or '    <metadata key="plater_id" value="1"/>\n'
        kept = [item for item in source.infolist() if not item.filename.startswith('3D/') and item.filename not in (
            'Metadata/model_settings.config', 'Metadata/cut_information.xml')]
        corners = np.array([[float(n) for n in point.split('x')] for point in settings['printable_area']])
        centre = (corners.min(0) + corners.max(0)) / 2
        objects, items, rels, config, instances, cuts = {}, [], [], [], [], []
        for index, path in enumerate(parts, 1):
            mesh = trimesh.load_mesh(path, force='mesh')
            if not len(mesh.faces):
                raise ValueError(f'{path}: no triangles')
            low, high = mesh.bounds
            vertices = mesh.vertices - (low + high) / 2
            member, mesh_id, object_id = f'3D/Objects/object_{index}.model', 2 * index - 1, 2 * index
            name = quoteattr(Path(path).name)
            objects[member] = (
                f'<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xml:lang="en-US" '
                f'xmlns="{CORE}/core/2015/02" xmlns:BambuStudio="http://schemas.bambulab.com/package/2021" '
                f'xmlns:p="{CORE}/production/2015/06" requiredextensions="p">\n'
                '<metadata name="BambuStudio:3mfVersion">1</metadata>\n<resources>\n'
                f'<object id="{mesh_id}" p:UUID="{uuid.uuid4()}" type="model">\n<mesh>\n<vertices>\n'
                + ''.join(f'<vertex x="{x:.7g}" y="{y:.7g}" z="{z:.7g}"/>\n' for x, y, z in vertices)
                + '</vertices>\n<triangles>\n'
                + ''.join(f'<triangle v1="{a}" v2="{b}" v3="{c}"/>\n' for a, b, c in mesh.faces)
                + '</triangles>\n</mesh>\n</object>\n</resources>\n<build/>\n</model>\n')
            items.append((object_id, member, mesh_id, (high[2] - low[2]) / 2, index))
            rels.append(f' <Relationship Target="/{member}" Id="rel-{index}" Type="{CORE}/2013/01/3dmodel"/>\n')
            config.append(f'  <object id="{object_id}">\n    <metadata key="name" value={name}/>\n'
                          '    <metadata key="extruder" value="1"/>\n'
                          f'    <part id="{mesh_id}" subtype="normal_part">\n'
                          f'      <metadata key="name" value={name}/>\n'
                          '      <metadata key="matrix" value="1 0 0 0 0 1 0 0 0 0 1 0 0 0 0 1"/>\n'
                          '    </part>\n  </object>\n')
            instances.append(f'    <model_instance>\n      <metadata key="object_id" value="{object_id}"/>\n'
                             '      <metadata key="instance_id" value="0"/>\n'
                             f'      <metadata key="identify_id" value="{100 + index}"/>\n    </model_instance>\n')
            cuts.append(f' <object id="{object_id}">\n  <cut_id id="0" check_sum="1" connectors_cnt="0"/>\n </object>\n')
        model = header + '<resources>\n' + ''.join(
            f'  <object id="{object_id}" p:UUID="{uuid.uuid4()}" type="model">\n   <components>\n'
            f'    <component p:path="/{member}" objectid="{mesh_id}" p:UUID="{uuid.uuid4()}" '
            'transform="1 0 0 0 1 0 0 0 1 0 0 0"/>\n   </components>\n  </object>\n'
            for object_id, member, mesh_id, _, _ in items) + f' </resources>\n <build p:UUID="{uuid.uuid4()}">\n' + ''.join(
            f'  <item objectid="{object_id}" p:UUID="{uuid.uuid4()}" transform="1 0 0 0 1 0 0 0 1 '
            f'{centre[0] + index:.7g} {centre[1]:.7g} {half:.7g}" printable="1"/>\n'
            for object_id, _, _, half, index in items) + ' </build>\n</model>\n'
        with ZipFile(output, 'x', ZIP_DEFLATED) as target:
            for item in kept:
                target.writestr(item, source.read(item))
            target.writestr('3D/3dmodel.model', model)
            target.writestr('3D/_rels/3dmodel.model.rels', '<?xml version="1.0" encoding="UTF-8"?>\n<Relationships '
                            'xmlns="http://schemas.openxmlformats.org/package/2006/relationships">\n'
                            + ''.join(rels) + '</Relationships>\n')
            for member, text in objects.items():
                target.writestr(member, text)
            target.writestr('Metadata/model_settings.config', '<?xml version="1.0" encoding="UTF-8"?>\n<config>\n'
                            + ''.join(config) + '  <plate>\n' + plate
                            + ''.join(instances) + '  </plate>\n</config>\n')
            target.writestr('Metadata/cut_information.xml', '<?xml version="1.0" encoding="utf-8"?>\n<objects>\n'
                            + ''.join(cuts) + '</objects>\n')


def footprints(lines):
    """Per Studio object label: XY bounds of every extrusion and the highest Z it extrudes at.

    Height comes from the nozzle's G1 Z moves while the object prints, so lifts and
    timelapse moves between objects don't count. Studio labels no objects on a plate
    with one object: then every model feature between the machine's start and end
    code goes under UNLABELLED."""
    found = {}
    label = z = None
    position, relative_e = (0.0, 0.0), False
    labelled = any(line.startswith('; start printing object') for line in lines)
    model = False
    for line in lines:
        line = line.strip()
        if line.startswith(';'):
            if line.startswith('; start printing object'):
                label = line.rsplit(':', 1)[1].strip()
            elif line.startswith('; stop printing object'):
                label = None
            elif line.startswith('; MACHINE_START_GCODE_END'):
                model = True
            elif line.startswith('; MACHINE_END_GCODE_START'):
                model = False
            elif line.startswith('; FEATURE:') and not labelled:
                label = UNLABELLED if model and line.split(':', 1)[1].strip() != 'Custom' else None
            if not labelled and not model:
                label = None
            continue
        code = line.partition(';')[0].strip()
        command = code.partition(' ')[0]
        if command in ('M82', 'M83'):
            relative_e = command == 'M83'
        if command not in ('G0', 'G1', 'G2', 'G3'):
            continue
        p = {k: float(v) for k, v in re.findall(r'([XYZEIJ])([-+.\d]+)', code)}
        z = p.get('Z', z)
        end = p.get('X', position[0]), p.get('Y', position[1])
        if label and z is not None and relative_e and p.get('E', 0) > 0:
            points = list(arc(position, end, p, command == 'G2')) if command in ('G2', 'G3') else [end]
            low, high, top = found.get(label, ([np.inf] * 2, [-np.inf] * 2, 0))
            xy = np.array([position, *points])
            found[label] = (np.minimum(low, xy.min(0)), np.maximum(high, xy.max(0)), max(top, z))
        position = end
    return found


def check(template, sliced, parts):
    """Compare a sliced plate with its template's settings and the STLs it should hold."""
    problems = []
    with ZipFile(template) as before, ZipFile(sliced) as after:
        expected, actual = json.loads(before.read(SETTINGS)), json.loads(after.read(SETTINGS))
        config = after.read('Metadata/model_settings.config').decode()
        plates = [n for n in after.namelist() if re.fullmatch(r'Metadata/plate_\d+\.gcode', n)]
        if len(plates) != 1:
            raise ValueError(f'Expected one sliced plate, found {len(plates)}')
        shapes = footprints(after.read(plates[0]).decode().splitlines())
        turns = {object_id: np.array(numbers.split()[:9], dtype=float).reshape(3, 3) for object_id, numbers in
                 re.findall(r'<item objectid="(\d+)"[^>]*?transform="([^"]+)"', after.read('3D/3dmodel.model').decode())}
    problems += [f'setting changed from template: {key}' for key in sorted(set(expected) | set(actual))
                 if key not in VOLATILE and expected.get(key) != actual.get(key)]
    names = dict(re.findall(r'<object id="(\d+)">\s*<metadata key="name" value="([^"]*)"', config))
    ids = {name: object_id for object_id, name in names.items()}
    labels = {names[o]: [] for o in names}
    for object_id, label in re.findall(r'"object_id" value="(\d+)".*?"identify_id" value="(\d+)"', config, re.S):
        labels[names[object_id]].append(label)
    corners = np.array([[float(n) for n in point.split('x')] for point in actual['printable_area']])
    layer = float(actual['layer_height'])
    report = {}
    counts = Counter(names.values())
    for path in parts:
        name = Path(path).name
        count = counts.get(name, 0)
        if count != 1:
            problems.append(f'{name}: not on the plate' if not count else f'{name}: on the plate {count} times')
            continue
        (label,) = labels[name]
        if label not in shapes and len(names) == 1:
            label = UNLABELLED
        if label not in shapes:
            problems.append(f'{name}: no extrusion in the G-code')
            continue
        low, high, top = shapes[label]
        size = high - low + LINE_MM
        mesh = trimesh.load_mesh(path, force='mesh')
        turn = turns.get(ids[name], np.eye(3))
        flat = np.allclose(turn[2], [0, 0, 1], atol=1e-4) and np.allclose(turn[:2, 2], 0, atol=1e-4)
        if not (flat and np.allclose(turn[:2, :2] @ turn[:2, :2].T, np.eye(2), atol=1e-4)
                and np.linalg.det(turn[:2, :2]) > 0):
            problems.append(f'{name}: scaled, mirrored or tilted on the plate')
        placed = mesh.vertices @ turn  # 3MF: row vector times matrix
        want = placed.max(0) - placed.min(0)
        report[name] = {'footprint_mm': [round(float(v), 1) for v in size], 'top_mm': round(top, 2)}
        if (low < corners.min(0)).any() or (high > corners.max(0)).any():
            problems.append(f'{name}: outside the printable area')
        if not np.allclose(size, want[:2], atol=1):
            problems.append(f'{name}: footprint {size[0]:.1f} x {size[1]:.1f} mm, '
                            f'expected {want[0]:.1f} x {want[1]:.1f}')
        if abs(top - want[2]) > layer / 2:
            problems.append(f'{name}: top at {top:.1f} mm, expected {want[2]:.1f}')
    return {'objects': report, 'problems': problems}


def prepare(template, folder, parts, studio=STUDIO):
    """Build a project from TEMPLATE and PARTS in a new FOLDER, slice it with Studio and check it."""
    folder.mkdir()
    built, sliced = folder / 'plate.3mf', folder / 'plate-sliced.3mf'
    build(template, built, parts)
    with TemporaryDirectory() as work:
        run = subprocess.run([studio, '--orient', '0', '--arrange', '1', '--slice', '0', '--outputdir', work,
                              '--export-3mf', sliced.name, str(built.resolve())], capture_output=True, text=True)
        result = Path(work) / 'result.json'
        outcome = json.loads(result.read_text()) if result.exists() else {}
        if run.returncode or outcome.get('return_code'):
            raise SystemExit(f"Studio could not slice: {outcome.get('error_string') or run.stderr[-500:]}")
        (Path(work) / sliced.name).rename(sliced)
    report = check(template, sliced, parts)
    with ZipFile(sliced) as z:
        plate = z.read('Metadata/plate_1.gcode').decode(errors='replace')
    for key, pattern in (('time', r'; total estimated time: (.+)'), ('mass_g', r'; total filament weight \[g\] : (.+)')):
        match = re.search(pattern, plate)
        report[key] = match and match.group(1).strip()
    report['sliced'] = str(sliced)
    return report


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
    reopen = commands.add_parser('verify')
    reopen.add_argument('expected')
    reopen.add_argument('reopened')
    reopen.add_argument('--member', help='also compare mesh bytes ignoring support paint')
    ready = commands.add_parser('prepare', help='build, slice and check a plate from a template project')
    ready.add_argument('template', type=Path)
    ready.add_argument('folder', type=Path, help='new folder for the project and its slice')
    ready.add_argument('parts', type=Path, nargs='+', help='STL files in mm, already oriented')
    ready.add_argument('--studio', default=STUDIO, help='Bambu Studio executable')
    again = commands.add_parser('check', help='check a sliced plate against its template and STLs')
    again.add_argument('template', type=Path)
    again.add_argument('sliced', type=Path)
    again.add_argument('parts', type=Path, nargs='+')
    args = parser.parse_args()
    if args.action in ('prepare', 'check'):
        report = (prepare(args.template, args.folder, args.parts, args.studio) if args.action == 'prepare'
                  else check(args.template, args.sliced, args.parts))
        print(json.dumps(report, indent=1))
        if report['problems']:
            raise SystemExit('Do not print: ' + '; '.join(report['problems']))
        return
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
