"""Tests for cellwatch startup fencing and route publishing (deploy/cells/cellwatch.py)."""
import importlib
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

CELLS_DIR = str(Path(__file__).resolve().parent)


class StartupFenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.status = root / 'status.json'
        self.state = root / 'state.json'
        self.routes = root / 'routes.conf'
        self.cells = root / 'cells.json'
        self.fence = root / 'fenced'
        self.journal = root / 'journal'
        self.journal.mkdir()
        self.log = root / 'cellwatch.log'
        self.env_patch = {
            'CELL': 'a',
            'PEER': 'b',
            'PREFERRED_SURVIVOR': 'b',
            'SELF_URL': 'http://127.0.0.1:9',
            'PEER_URL': 'http://127.0.0.1:9',
            'LOCAL_CHECK': 'http://127.0.0.1:9/health',
            'STATUS_FILE': str(self.status),
            'STATE_FILE': str(self.state),
            'ROUTES_FILE': str(self.routes),
            'CELLS_FILE': str(self.cells),
            'FENCE_FILE': str(self.fence),
            'JOURNAL_DIR': str(self.journal),
            'LOG_FILE': str(self.log),
            'PSQL_BASE': 'true',
            'RELOAD_ROUTES': 'true',
            'WEIGHTS': 'a=35,b=65',
            'STALE_STATE_SECONDS': '600',
        }
        self._old_env = {k: os.environ.get(k) for k in self.env_patch}
        os.environ.update(self.env_patch)
        if CELLS_DIR not in sys.path:
            sys.path.insert(0, CELLS_DIR)
        for mod in ('cellwatch', 'cw_env', 'cw_ops', 'cw_failback', 'cw_witness'):
            sys.modules.pop(mod, None)
        self.cw = importlib.import_module('cellwatch')
        self.cw_env = importlib.import_module('cw_env')
        self.cw_logic = importlib.import_module('cw_logic')

    def tearDown(self):
        for k, old in self._old_env.items():
            if old is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = old
        for mod in ('cellwatch', 'cw_env', 'cw_ops', 'cw_failback', 'cw_witness'):
            sys.modules.pop(mod, None)
        self.tmp.cleanup()

    def test_existing_fence_file_puts_normal_state_into_startup_fenced_and_forwards_to_peer(self):
        self.state.write_text(json.dumps({'state': 'NORMAL', 'peer_seen': True}), encoding='utf-8')
        self.fence.touch()
        self.cw.load_state()
        self.cw.startup_fence_check()
        self.assertEqual(self.cw_env.S['state'], 'FENCED')
        self.assertTrue(self.cw_env.S.get('startup_fenced'))
        self.cw.publish_routes(self.cw_env.S['state'])
        routes = self.routes.read_text(encoding='utf-8')
        self.assertIn('default peer;', routes)
        self.assertIn('a peer;', routes)
        self.assertIn('b peer;', routes)

    def test_stale_saved_status_creates_fence_and_blocks_blind_unfence(self):
        self.state.write_text(json.dumps({'state': 'NORMAL', 'peer_seen': True}), encoding='utf-8')
        self.status.write_text(json.dumps({'state': 'NORMAL'}), encoding='utf-8')
        old = time.time() - 19 * 86400
        os.utime(self.status, (old, old))
        os.utime(self.state, (old, old))
        self.cw.load_state()
        self.cw.startup_fence_check()
        self.assertTrue(self.fence.exists())
        self.assertEqual(self.cw_env.S['state'], 'FENCED')
        self.assertTrue(self.cw_env.S.get('startup_fenced'))
        d = self.cw_logic.decide('FENCED', self.cw_logic.Obs(good_for=999, peer_seen=True, startup_fenced=True), self.cw.CFG)
        self.assertIsNone(d)

    def test_fresh_saved_state_without_fence_stays_normal(self):
        self.state.write_text(json.dumps({'state': 'NORMAL', 'peer_seen': True}), encoding='utf-8')
        self.status.write_text(json.dumps({'state': 'NORMAL'}), encoding='utf-8')
        self.cw.load_state()
        self.cw.startup_fence_check()
        self.assertFalse(self.fence.exists())
        self.assertEqual(self.cw_env.S['state'], 'NORMAL')
        self.assertFalse(self.cw_env.S.get('startup_fenced'))
        self.cw.publish_routes(self.cw_env.S['state'])
        self.assertIn('a local;', self.routes.read_text(encoding='utf-8'))

    def test_unfence_clears_startup_fenced_and_restores_local_routes(self):
        self.state.write_text(json.dumps({'state': 'NORMAL', 'peer_seen': True}), encoding='utf-8')
        self.fence.touch()
        self.cw.load_state()
        self.cw.startup_fence_check()
        self.cw.publish_routes(self.cw_env.S['state'])
        self.cw.act(self.cw_logic.Decision('UNFENCE', 'peer sees it'), self.cw_logic.Obs())
        self.assertFalse(self.fence.exists())
        self.assertEqual(self.cw_env.S['state'], 'NORMAL')
        self.assertFalse(self.cw_env.S.get('startup_fenced'))
        self.assertIn('a local;', self.routes.read_text(encoding='utf-8'))

    def test_taken_over_clears_startup_fenced_flag_and_keeps_fence_and_peer_routes(self):
        self.state.write_text(json.dumps({'state': 'NORMAL', 'peer_seen': True}), encoding='utf-8')
        self.fence.touch()
        self.cw.load_state()
        self.cw.startup_fence_check()
        self.cw.act(self.cw_logic.Decision('TAKEN_OVER', 'held'), self.cw_logic.Obs())
        self.assertTrue(self.fence.exists())
        self.assertEqual(self.cw_env.S['state'], 'TAKEN_OVER')
        self.assertFalse(self.cw_env.S.get('startup_fenced'))
        self.assertIn('a peer;', self.routes.read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
