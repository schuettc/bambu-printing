import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import trimesh

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'bambu-printing/scripts'))
import project

SETTINGS = {'printer_settings_id': 'Example printer', 'nozzle_temperature': ['220'],
            'printable_area': ['0x0', '200x0', '200x200', '0x200'], 'printable_height': '250',
            'layer_height': '0.2', 'different_settings_to_system': ['', '', '']}
HEADER = ('<?xml version="1.0" encoding="UTF-8"?>\n<model unit="millimeter" xmlns="x" xmlns:p="y">'
          '<metadata name="Application">Studio</metadata><resources><object id="9"/></resources>'
          '<build><item objectid="9"/></build></model>')


def template(folder, sliced=False):
    path = Path(folder) / 'template.3mf'
    with ZipFile(path, 'w') as z:
        z.writestr('Metadata/project_settings.config', json.dumps(SETTINGS))
        z.writestr('3D/3dmodel.model', HEADER)
        z.writestr('3D/Objects/object_1.model', '<old mesh/>')
        z.writestr('Metadata/model_settings.config', '<config><object id="9"/><plate>'
                   '<metadata key="plater_id" value="1"/><metadata key="locked" value="true"/>'
                   '<model_instance/></plate></config>')
        z.writestr('Metadata/slice_info.config', '<config/>')
        if sliced:
            z.writestr('Metadata/plate_1.gcode', '; sliced')
    return path


def box(folder, name, size):
    path = Path(folder) / name
    trimesh.creation.box(size).export(path)
    return path


def gcode(objects, labelled=True):
    """Studio-style plate G-code: each object is (label, layers of (z, x0, y0, x1, y1)).

    A travel lift above the layer comes before each object, as on a real plate. Studio
    leaves out the object labels when the plate holds one object; the start and end
    code around the model still extrude."""
    lines = ['G90', 'M83', '; FEATURE: Custom', 'G1 X1 Y1 E5', '; MACHINE_START_GCODE_END']
    for label, layers in objects:
        for z, x0, y0, x1, y1 in layers:
            lines += ['; CHANGE_LAYER', f'; Z_HEIGHT: {z}', f'G1 Z{z + 0.4:.1f} F600', f'G1 Z{z}']
            lines += [f'; start printing object, unique label id: {label}'] * labelled
            lines += ['; FEATURE: Outer wall', f'G1 X{x0} Y{y0} F600', f'G1 X{x1} Y{y0} E1',
                      f'G1 X{x1} Y{y1} E1', f'G1 X{x0} Y{y1} E1', f'G1 X{x0} Y{y0} E1']
            lines += [f'; stop printing object, unique label id: {label}'] * labelled
    lines += ['; MACHINE_END_GCODE_START', 'G1 X300 Y300 E2']
    return '\n'.join(lines)


QUARTER = '0 1 0 -1 0 0 0 0 1'  # Studio's arrange turned this part 90 degrees about Z


def sliced(folder, objects, settings=SETTINGS, names=('a.stl', 'b.stl'), turns=(), matrix=QUARTER,
           labelled=True):
    path = Path(folder) / 'sliced.3mf'
    model = '<model><build>' + ''.join(
        f'<item objectid="{2 * i + 2}" transform="{matrix if i in turns else "1 0 0 0 1 0 0 0 1"} 50 50 1"/>'
        for i in range(len(names))) + '</build></model>'
    config = '<config>' + ''.join(
        f'<object id="{2 * i + 2}"><metadata key="name" value="{name}"/></object>' for i, name in enumerate(names))
    config += '<plate>' + ''.join(
        f'<model_instance><metadata key="object_id" value="{2 * i + 2}"/>'
        f'<metadata key="identify_id" value="{100 + i}"/></model_instance>' for i in range(len(names)))
    with ZipFile(path, 'w') as z:
        z.writestr('Metadata/project_settings.config', json.dumps(settings))
        z.writestr('Metadata/model_settings.config', config + '</plate></config>')
        z.writestr('Metadata/plate_1.gcode', gcode(objects, labelled))
        z.writestr('3D/3dmodel.model', model)
    return path


def tower(label, x, y, width, depth, height):
    """Walls offset half a 0.4 mm line inside the part, every 0.2 mm."""
    return label, [(round(0.2 * k, 2), x + .2, y + .2, x + width - .2, y + depth - .2)
                   for k in range(1, round(height / 0.2) + 1)]


class BuildTest(unittest.TestCase):
    def test_build_puts_each_stl_in_its_own_object_and_keeps_settings(self):
        with TemporaryDirectory() as folder:
            parts = [box(folder, 'a.stl', [10, 20, 3]), box(folder, 'b.stl', [30, 5, 8])]
            output = Path(folder) / 'built.3mf'
            project.build(template(folder), output, parts)
            with ZipFile(output) as z:
                names = z.namelist()
                self.assertEqual(json.loads(z.read('Metadata/project_settings.config')), SETTINGS)
                self.assertEqual(z.read('Metadata/slice_info.config'), b'<config/>')
                model = z.read('3D/3dmodel.model').decode()
                config = z.read('Metadata/model_settings.config').decode()
                meshes = [z.read(f'3D/Objects/object_{i}.model').decode() for i in (1, 2)]
                rels = z.read('3D/_rels/3dmodel.model.rels').decode()
            self.assertIn('<metadata name="Application">Studio</metadata>', model)
            self.assertNotIn('objectid="9"', model)
            self.assertEqual(model.count('<item '), 2)
            self.assertEqual([config.count(f'value="{p.name}"') for p in parts], [2, 2])
            self.assertEqual(config.count('<model_instance>'), 2)
            self.assertIn('<metadata key="locked" value="true"/>', config)
            self.assertEqual([m.count('<triangle ') for m in meshes], [12, 12])
            self.assertEqual(rels.count('/3D/Objects/object_'), 2)
            self.assertNotIn('<old mesh/>', ''.join(meshes))
            self.assertFalse(any(n.endswith('.gcode') for n in names))

    def test_build_refuses_a_sliced_template(self):
        with TemporaryDirectory() as folder:
            with self.assertRaises(ValueError):
                project.build(template(folder, sliced=True), Path(folder) / 'out.3mf',
                              [box(folder, 'a.stl', [1, 1, 1])])


class CheckTest(unittest.TestCase):
    def setUp(self):
        self.folder = TemporaryDirectory()
        folder = self.folder.name
        self.parts = [box(folder, 'a.stl', [10, 20, 3]), box(folder, 'b.stl', [30, 5, 8])]
        self.template = template(folder)

    def tearDown(self):
        self.folder.cleanup()

    def check(self, objects, **kwargs):
        return project.check(self.template, sliced(self.folder.name, objects, **kwargs), self.parts)

    def test_matching_slice_passes(self):
        report = self.check([tower(100, 20, 20, 10, 20, 3), tower(101, 60, 20, 30, 5, 8)])
        self.assertEqual(report['problems'], [])
        self.assertEqual(sorted(report['objects']), ['a.stl', 'b.stl'])
        self.assertEqual(report['objects']['b.stl']['top_mm'], 8)

    def test_one_part_without_object_labels_passes(self):
        report = project.check(self.template, sliced(self.folder.name, [tower(100, 60, 20, 30, 5, 8)],
                                                     names=('b.stl',), labelled=False), self.parts[1:])
        self.assertEqual(report['problems'], [])
        self.assertEqual(report['objects']['b.stl'], {'footprint_mm': [30, 5], 'top_mm': 8})

    def test_part_turned_by_arrange_passes(self):
        report = self.check([tower(100, 20, 20, 10, 20, 3), tower(101, 60, 20, 5, 30, 8)], turns=(1,))
        self.assertEqual(report['problems'], [])

    def test_problems_are_reported(self):
        cases = {
            'missing': ([tower(100, 20, 20, 10, 20, 3)], {'names': ('a.stl',)}, 'b.stl: not on the plate'),
            'unprinted': ([tower(100, 20, 20, 10, 20, 3)], {}, 'b.stl: no extrusion in the G-code'),
            'twice': ([tower(100, 20, 20, 10, 20, 3), tower(101, 60, 20, 30, 5, 8)],
                      {'names': ('a.stl', 'a.stl')}, 'a.stl: on the plate 2 times'),
            'short': ([tower(100, 20, 20, 10, 20, 3), tower(101, 60, 20, 30, 5, 6)], {},
                      'b.stl: top at 6.0 mm, expected 8.0'),
            'scaled': ([tower(100, 20, 20, 10, 20, 3), tower(101, 60, 20, 30, 8, 8)], {},
                       'b.stl: footprint 30.0 x 8.0 mm, expected 30.0 x 5.0'),
            'turned but not marked': ([tower(100, 20, 20, 10, 20, 3), tower(101, 60, 20, 5, 30, 8)], {},
                                      'b.stl: footprint 5.0 x 30.0 mm, expected 30.0 x 5.0'),
            'scaled in Studio': ([tower(100, 20, 20, 10, 20, 3), tower(101, 60, 20, 60, 10, 8)],
                                 {'turns': (1,), 'matrix': '2 0 0 0 2 0 0 0 1'},
                                 'b.stl: scaled, mirrored or tilted on the plate'),
            'mirrored': ([tower(100, 20, 20, 10, 20, 3), tower(101, 60, 20, 30, 5, 8)],
                         {'turns': (1,), 'matrix': '-1 0 0 0 1 0 0 0 1'},
                         'b.stl: scaled, mirrored or tilted on the plate'),
            'off plate': ([tower(100, 195, 20, 10, 20, 3), tower(101, 60, 20, 30, 5, 8)], {},
                          'a.stl: outside the printable area'),
            'settings': ([tower(100, 20, 20, 10, 20, 3), tower(101, 60, 20, 30, 5, 8)],
                         {'settings': SETTINGS | {'nozzle_temperature': ['200']}},
                         'setting changed from template: nozzle_temperature'),
        }
        for name, (objects, kwargs, problem) in cases.items():
            with self.subTest(name):
                self.assertIn(problem, self.check(objects, **kwargs)['problems'])


if __name__ == '__main__':
    unittest.main()
