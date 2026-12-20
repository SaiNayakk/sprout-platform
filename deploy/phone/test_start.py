"""Tests for deploy/phone/start.sh pre-fence check on stale saved cell state."""
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path

START_SH = Path(__file__).resolve().parent / 'start.sh'


def find_sh():
    for candidate in (shutil.which('sh'), r'C:\Program Files\Git\bin\sh.exe'):
        if candidate and Path(candidate).exists():
            return candidate
    return None


class StartPreFenceTests(unittest.TestCase):
    def setUp(self):
        self.sh = find_sh()
        if not self.sh:
            self.skipTest('sh not available')
        self.tmp = tempfile.TemporaryDirectory()
        self.home = Path(self.tmp.name) / 'home'
        self.cells = self.home / 'sprout' / 'cells'
        self.journal = self.home / 'sprout' / 'journal'
        self.cells.mkdir(parents=True)
        self.bin_dir = Path(self.tmp.name) / 'bin'
        self.bin_dir.mkdir()
        # Ensure python3 resolves to the running Python interpreter (needed on Windows where only python.exe exists).
        if os.name == 'nt':
            shim = self.bin_dir / 'python3'
            py_posix = Path(sys.executable).as_posix()
            shim.write_text(f'#!/bin/sh\nexec "{py_posix}" "$@"\n', encoding='utf-8')
        else:
            (self.bin_dir / 'python3').symlink_to(sys.executable)

    def tearDown(self):
        self.tmp.cleanup()

    def run_check(self, extra_env=None):
        env = dict(os.environ)
        env['HOME'] = str(self.home)
        env['PATH'] = f"{self.bin_dir}{os.pathsep}{env.get('PATH', '')}"
        if extra_env:
            env.update(extra_env)
        return subprocess.run([self.sh, str(START_SH), '--fence-if-stale'], capture_output=True, text=True, env=env)

    def test_no_saved_state_does_not_fence(self):
        r = self.run_check()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse((self.journal / 'fenced').exists())
        self.assertFalse((self.cells / 'routes.conf').exists())

    def test_fresh_saved_state_does_not_fence(self):
        status = self.cells / 'status.json'
        status.write_text('{"state":"NORMAL"}', encoding='utf-8')
        routes = self.cells / 'routes.conf'
        routes.write_text('map $http_x_sprout_cell $sprout_route {\n    default local;\n    a local;\n    b peer;\n}\n', encoding='utf-8')
        r = self.run_check()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse((self.journal / 'fenced').exists())
        self.assertIn('a local;', routes.read_text(encoding='utf-8'))

    def test_stale_status_fences_and_forwards_all_cells_to_peer(self):
        status = self.cells / 'status.json'
        status.write_text('{"state":"NORMAL"}', encoding='utf-8')
        old = time.time() - 19 * 86400
        os.utime(status, (old, old))
        r = self.run_check()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((self.journal / 'fenced').exists())
        routes = (self.cells / 'routes.conf').read_text(encoding='utf-8')
        self.assertIn('default peer;', routes)
        self.assertIn('a peer;', routes)
        self.assertIn('b peer;', routes)
        self.assertIn('starting fenced and forwarding to peer', r.stdout)

    def test_missing_status_with_stale_state_json_also_fences(self):
        state = self.cells / 'state.json'
        state.write_text('{"state":"NORMAL"}', encoding='utf-8')
        old = time.time() - 700
        os.utime(state, (old, old))
        r = self.run_check()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue((self.journal / 'fenced').exists())
        self.assertIn('a peer;', (self.cells / 'routes.conf').read_text(encoding='utf-8'))

    def test_stale_holding_state_does_not_fence(self):
        # 2026-12-18: the laptop held both cells, the phone was away, and the laptop was down for 2 h. Fencing the holder on
        # its return would have refused every write until the phone came back.
        state = self.cells / 'state.json'
        state.write_text('{"state":"HOLDING"}', encoding='utf-8')
        old = time.time() - 7200
        os.utime(state, (old, old))
        r = self.run_check()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse((self.journal / 'fenced').exists())
        self.assertFalse((self.cells / 'routes.conf').exists())

    def test_threshold_is_env_overridable_and_zero_disables(self):
        status = self.cells / 'status.json'
        status.write_text('{"state":"NORMAL"}', encoding='utf-8')
        old = time.time() - 45
        os.utime(status, (old, old))
        r0 = self.run_check({'SPROUT_STALE_STATE_SECONDS': '0'})
        self.assertEqual(r0.returncode, 0, r0.stderr)
        self.assertFalse((self.journal / 'fenced').exists())
        r1 = self.run_check({'SPROUT_STALE_STATE_SECONDS': '30'})
        self.assertEqual(r1.returncode, 0, r1.stderr)
        self.assertTrue((self.journal / 'fenced').exists())


if __name__ == '__main__':
    unittest.main()
