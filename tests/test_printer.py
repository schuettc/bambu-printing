import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'bambu-printing/scripts'))
import printer


class PrinterTest(unittest.TestCase):
    def test_partial_reports_and_loss(self):
        state = printer.State()
        preparing = state.update({'print': {'gcode_state': 'PREPARE', 'mc_percent': 100,
                                             'subtask_name': 'sample', 'layer_num': 80}})
        self.assertTrue(preparing['provisional'])
        running = state.update({'print': {'gcode_state': 'RUNNING', 'mc_percent': 1}})
        self.assertEqual((running['phase'], running['subtask_name']), ('running', 'sample'))
        self.assertNotIn('layer_num', running)
        self.assertEqual(state.unavailable('lost')['phase'], 'lost')
        self.assertEqual(state.unavailable('stale')['phase'], 'stale')

    def test_distinct_outcomes_and_recurring_alert(self):
        state = printer.State()
        for raw, expected in [('PAUSE', 'paused'), ('FAILED', 'stopped (cause unknown)'),
                              ('CANCELLED', 'cancelled'), ('FINISH', 'finished')]:
            result = state.update({'print': {'gcode_state': raw, 'print_error': 42}})
            self.assertEqual(result['phase'], expected)
            self.assertEqual(result['print_error'], 42)

    def test_ams_numbering_and_requests(self):
        ams = {'tray_now': '2', 'ams': [{'id': '0', 'tray': [{'id': '2', 'tray_type': 'PLA'}]}]}
        self.assertEqual(printer.State().update({'print': {'ams': ams}})['active_slot'], 3)
        self.assertEqual([next(iter(req.values()))['command'] for req in printer.requests()],
                         ['pushall', 'get_version'])

    def test_provider_value_is_consumed_not_inherited(self):
        import os
        from unittest.mock import patch
        with patch.dict(os.environ, BAMBU_CODE='synthetic'):
            self.assertEqual(printer.access_code(), 'synthetic')
            self.assertNotIn('BAMBU_CODE', os.environ)
