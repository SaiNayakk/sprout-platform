import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import run as cap_run  # noqa: E402


class CapacityTests(unittest.TestCase):
    def test_processes_and_containers_include_standby(self):
        self.assertIn('standby', cap_run.PROCESSES)
        self.assertEqual(cap_run.LAPTOP_CONTAINERS['standby'], 'standby')
        self.assertIn('edge', cap_run.PREPROD_CONTAINERS)

    def test_k6_steps_passes_one_cell_lost_and_preprod_network(self):
        args = mock.Mock(test='one_cell_lost', steps='50,100', step_seconds=30, users=20, cells='a:35,b:65', target='preprod')
        summary = {
            'state': {'testRunDurationMs': 60000},
            'metrics': {
                'http_req_duration{scenario:step_00_50}': {'values': {'med': 20.0, 'p(95)': 120.0, 'p(99)': 240.0, 'max': 300.0}},
                'http_req_failed{scenario:step_00_50}': {'values': {'rate': 0.0}},
                'checks{scenario:step_00_50}': {'values': {'rate': 1.0}},
                'responses{scenario:step_00_50,code:200}': {'values': {'count': 600}},
                'http_req_duration{scenario:step_01_100}': {'values': {'med': 30.0, 'p(95)': 220.0, 'p(99)': 400.0, 'max': 500.0}},
                'http_req_failed{scenario:step_01_100}': {'values': {'rate': 0.0}},
                'checks{scenario:step_01_100}': {'values': {'rate': 1.0}},
                'responses{scenario:step_01_100,code:200}': {'values': {'count': 1200}},
            },
        }
        tmp = Path(__file__).resolve().parent / '.tmp_test_out'
        (tmp / 'out').mkdir(parents=True, exist_ok=True)
        try:
            import json
            (tmp / 'out' / 'summary.json').write_text(json.dumps(summary), encoding='utf-8')
            with mock.patch.object(cap_run.subprocess, 'run', return_value=mock.Mock(returncode=0)) as mrun:
                per_step, windows, code = cap_run.k6_steps(args, [50, 100], tmp, 'http://edge:8100')
            cmd = mrun.call_args[0][0]
            self.assertIn(cap_run.PREPROD_NETWORK, cmd)
            self.assertIn('TEST=one_cell_lost', cmd)
            self.assertIn('CELL_WEIGHTS=a:35,b:65', cmd)
            self.assertEqual(code, 0)
            self.assertEqual(len(per_step), 2)
            self.assertEqual(len(windows), 2)
            self.assertEqual(per_step[0]['asked'], 50)
            self.assertEqual(per_step[1]['requests_per_s'], 40.0)
        finally:
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)


if __name__ == '__main__':
    unittest.main()
