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


def meminfo(available_mb, swap_total_mb=4096, swap_free_mb=4096):
    return (f"MemTotal:        7590000 kB\nMemFree:          150000 kB\nMemAvailable:   {available_mb * 1024} kB\n"
            f"SwapTotal:       {swap_total_mb * 1024} kB\nSwapFree:        {swap_free_mb * 1024} kB\n")


class StartMemoryGuardTests(unittest.TestCase):
    """start.sh reads /proc/meminfo after each piece and stops what it started when memory is short (2026-12-20)."""

    def setUp(self):
        self.sh = find_sh()
        if not self.sh:
            self.skipTest('sh not available')
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.home = root / 'home'
        self.home.mkdir()
        # a copy of start.sh in its own folder, with stand-in pieces beside it, as ~/sprout is laid out on the phone
        self.sprout = root / 'sprout'
        self.sprout.mkdir()
        shutil.copy(START_SH, self.sprout / 'start.sh')
        self.meminfo = root / 'meminfo'
        self.guard = root / 'guard.json'
        self.bin_dir = root / 'bin'
        self.bin_dir.mkdir()
        if os.name == 'nt':
            (self.bin_dir / 'python3').write_text(f'#!/bin/sh\nexec "{Path(sys.executable).as_posix()}" "$@"\n', encoding='utf-8')
        else:
            (self.bin_dir / 'python3').symlink_to(sys.executable)

    def tearDown(self):
        self.tmp.cleanup()

    def piece(self, name, also=''):
        """A stand-in piece: healthy once started (it touches .healthy), then it sleeps a while."""
        d = self.sprout / name
        d.mkdir()
        (d / 'run.sh').write_text(f'touch .healthy\n{also}\nexec sleep 20\n', encoding='utf-8', newline='\n')

    def env(self, **extra):
        env = dict(os.environ)
        env.update({'HOME': str(self.home), 'PATH': f"{self.bin_dir}{os.pathsep}{env.get('PATH', '')}",
                    'SPROUT_MEMINFO': str(self.meminfo), 'SPROUT_GUARD_FILE': str(self.guard),
                    'SPROUT_SETTLE_SECONDS': '0', 'SPROUT_START_GAP_SECONDS': '0', 'SPROUT_ABORT_WAIT_SECONDS': '0',
                    'SPROUT_MIN_FREE_MB': '0', 'SPROUT_STALE_STATE_SECONDS': '0'})
        env.update(extra)
        return env

    def check(self):
        return subprocess.run([self.sh, str(self.sprout / 'start.sh'), '--check-memory'], capture_output=True, text=True,
                              env=self.env()).stdout.strip()

    def test_reads_available_memory_and_swap(self):
        self.meminfo.write_text(meminfo(3300, 4096, 3072), encoding='utf-8')
        self.assertEqual(self.check(), 'ok 3300 MB available, swap 25%')

    def test_low_available_memory_and_high_swap_are_both_reported(self):
        self.meminfo.write_text(meminfo(1100, 4096, 820), encoding='utf-8')
        out = self.check()
        self.assertTrue(out.startswith('low '), out)
        self.assertIn('available memory 1100 MB < 1200 MB', out)
        self.assertIn('swap 80% > 75%', out)

    def test_limits_come_from_guard_json(self):
        self.meminfo.write_text(meminfo(1500), encoding='utf-8')
        self.assertTrue(self.check().startswith('ok '))
        self.guard.write_text('{"stop_below_available_mb": 2000, "start_min_available_mb": 2500}', encoding='utf-8')
        self.assertIn('available memory 1500 MB < 2000 MB', self.check())

    def test_unreadable_meminfo_or_bad_guard_json_does_not_block(self):
        self.guard.write_text('not json', encoding='utf-8')
        self.assertEqual(self.check(), 'ok memory unknown')
        self.meminfo.write_text(meminfo(3000), encoding='utf-8')
        self.assertTrue(self.check().startswith('ok 3000 MB'))

    def test_short_memory_before_a_piece_waits_instead_of_stopping(self):
        self.meminfo.write_text(meminfo(900), encoding='utf-8')
        low = meminfo(1000).replace('\n', '\\n')
        # p1 uses up the memory once it starts, so the run ends with the check after it
        self.piece('p1', also=f'printf "{low}" > "{self.meminfo.as_posix()}"')
        p = subprocess.Popen([self.sh, str(self.sprout / 'start.sh')], stdout=subprocess.PIPE, text=True,
                             env=self.env(SPROUT_PIECES='p1', SPROUT_MEMORY_POLL_SECONDS='1'))
        lines = []
        for line in p.stdout:
            lines.append(line)
            if 'waiting for memory before p1' in line:
                self.assertFalse((self.sprout / 'p1' / '.healthy').exists(), 'nothing starts while memory is short')
                self.meminfo.write_text(meminfo(3000), encoding='utf-8')   # the dip passes
        p.wait(timeout=60)
        p.stdout.close()
        out = ''.join(lines)
        self.assertIn('waiting for memory before p1: available memory 900 MB < 1200 MB', out)
        self.assertIn('p1 up after', out)
        self.assertIn('memory is short after starting p1', out)
        self.assertEqual(p.returncode, 3, out)

    def test_short_memory_after_a_piece_stops_what_it_started_and_starts_no_more(self):
        self.meminfo.write_text(meminfo(3000), encoding='utf-8')
        # starting p1 uses up the memory: the check after it finds 1000 MB
        low = meminfo(1000).replace('\n', '\\n')
        self.piece('p1', also=f'printf "{low}" > "{self.meminfo.as_posix()}"')
        self.piece('p2')
        r = subprocess.run([self.sh, str(self.sprout / 'start.sh')], capture_output=True, text=True,
                           env=self.env(SPROUT_PIECES='p1 p2'), timeout=60)
        self.assertEqual(r.returncode, 3, r.stdout + r.stderr)
        self.assertIn('p1 up after', r.stdout)
        self.assertIn('memory is short after starting p1 (available memory 1000 MB < 1200 MB)', r.stdout)
        self.assertFalse((self.sprout / 'p2' / '.healthy').exists(), 'p2 must not be started')
        self.assertEqual(list((self.sprout / 'logs').glob('*.pid')), [], 'what it started is stopped')

    @unittest.skipIf(os.name == 'nt', 'signals to sh need a POSIX system')
    def test_enough_memory_starts_every_piece_in_order(self):
        self.meminfo.write_text(meminfo(3000), encoding='utf-8')
        self.piece('p1')
        self.piece('p2')
        p = subprocess.Popen([self.sh, str(self.sprout / 'start.sh')], stdout=subprocess.PIPE, text=True,
                             env=self.env(SPROUT_PIECES='p1 p2'))
        lines = []
        try:
            for line in p.stdout:
                lines.append(line)
                if 'Sprout is up' in line:
                    break
        finally:
            p.terminate()
            p.wait(timeout=30)
        out = ''.join(lines)
        self.assertIn('Sprout is up', out)
        self.assertLess(out.index('p1 up after'), out.index('p2 up after'))
        self.assertIn('3000 MB available, swap 0%', out)


if __name__ == '__main__':
    unittest.main()
