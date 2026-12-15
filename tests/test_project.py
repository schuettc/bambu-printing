import json
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'bambu-printing/scripts'))
import project
import preview


class ProjectTest(unittest.TestCase):
    def test_paint_only_downward_region_and_keep_overrides(self):
        mesh = b'''<model><mesh><vertices>
<vertex x="-1" y="0" z="0"/><vertex x="-1" y="1" z="0"/>
<vertex x="0" y="0" z="0"/><vertex x="6" y="0" z="0"/>
</vertices><triangles>
<triangle v1="0" v2="1" v3="2"/>
<triangle v1="0" v2="2" v3="1"/>
<triangle v1="0" v2="1" v3="3"/>
</triangles></mesh></model>'''
        settings = {'different_settings_to_system': ['raft_layers', 'other', ''],
                    'raft_layers': '2', 'enable_support': '0', 'curr_bed_type': 'PEI'}
        with TemporaryDirectory() as folder:
            source = Path(folder) / 'source.3mf'
            output = source.with_name('new.3mf')
            member = '3D/Objects/test.model'
            with ZipFile(source, 'w') as z:
                z.writestr(member, mesh)
                z.writestr('Metadata/project_settings.config', json.dumps(settings))
            project.edit(source, output, {'enable_support': '1'}, member, [[0, 0, 0, 1, 1, 1, -0.2]])
            with ZipFile(output) as z:
                self.assertEqual(z.read(member), mesh.replace(b'v3="2"/>', b'v3="2" paint_supports="4"/>'))
                actual = json.loads(z.read('Metadata/project_settings.config'))
            self.assertEqual(actual, settings | {'enable_support': '1', 'different_settings_to_system':
                                                ['raft_layers;enable_support', 'other', '']})
            self.assertIn('enable_support', project.drift(actual, settings))
            self.assertIn('enable_support', project.drift(actual, settings | {'enable_support': '1'}))

    def test_unregistered_support_changes_survive_comparison(self):
        saved = {project.CHANGED: ['', '', ''], 'enable_support': '1', 'raft_layers': '3',
                 'initial_layer_speed': ['20']}
        reopened = saved | {'enable_support': '0', 'raft_layers': '0', 'initial_layer_speed': ['50']}
        self.assertEqual(project.drift(saved, reopened),
                         ['enable_support', 'initial_layer_speed', 'raft_layers'])
        self.assertEqual(project.drift(saved, saved | {project.CHANGED: ['raft_layers', '', '']}),
                         ['raft_layers'])

    def test_missing_contact_and_different_first_model_speed(self):
        lines = '''; total estimated time: 5m
; total filament weight [g] : 2.1
G90
M83
; CHANGE_LAYER
; Z_HEIGHT: 0.2
; FEATURE: Support
G1 X10 Y10
G1 X20 E1 F600
; CHANGE_LAYER
; Z_HEIGHT: 0.4
; FEATURE: Support interface
G1 X10 E1 F720
; CHANGE_LAYER
; Z_HEIGHT: 0.6
; FEATURE: Outer wall
G1 X20 E1 F1800
G1 X35 F9000
'''
        paths = preview.parse(lines.splitlines())
        region = [14, 9, 0.3, 16, 11, 0.5]
        result = preview.summary(paths, [region])
        self.assertEqual(result['first_layer']['Support']['speed_mm_s'], [10, 10])
        self.assertEqual(result['first_model_layer']['Outer wall']['speed_mm_s'], [30, 30])
        self.assertEqual(result['first_model_layer']['Outer wall']['bounds'][1], [20, 10])
        self.assertEqual(result['missing'], [])
        self.assertEqual(result['layers'], 3)
        self.assertEqual(result['mass_g'], 2.1)
        self.assertEqual(result['time'], '5m')
        without = preview.parse(lines.replace('X10 E1', 'X10 E0').splitlines())
        self.assertEqual(preview.summary(without, [region])['missing'], [1])

    def test_process_edits_keep_singleton_shape_and_exclude_machine_fields(self):
        with TemporaryDirectory() as folder:
            source = Path(folder) / 'base.3mf'
            output = source.with_name('revised.3mf')
            settings = {'different_settings_to_system': ['', '', ''],
                        'initial_layer_speed': ['25'], 'small_perimeter_threshold': ['3'],
                        'machine_start_gcode': '', 'printer_model': 'example'}
            with ZipFile(source, 'w') as z:
                z.writestr('Metadata/project_settings.config', json.dumps(settings))
            for key in ('machine_start_gcode', 'printer_model'):
                with self.subTest(key=key), self.assertRaises(ValueError):
                    project.edit(source, source.with_name(key + '.3mf'), {key: 'changed'})
            project.edit(source, output, {'initial_layer_speed': '18', 'small_perimeter_threshold': '5'})
            with ZipFile(output) as z:
                actual = json.loads(z.read('Metadata/project_settings.config'))
            self.assertEqual(actual['initial_layer_speed'], ['18'])
            self.assertEqual(actual['small_perimeter_threshold'], ['5'])
            self.assertEqual(actual['different_settings_to_system'][0],
                             'initial_layer_speed;small_perimeter_threshold')
