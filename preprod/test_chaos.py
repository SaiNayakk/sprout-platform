import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import chaos  # noqa: E402


class ChaosSlowServiceTests(unittest.TestCase):
    def test_chaos_27_registered_before_settlement_and_recons(self):
        keys = list(chaos.EXPERIMENTS)
        self.assertIn("CHAOS-27", keys)
        self.assertLess(keys.index("CHAOS-27"), keys.index("SETTLE-01"))
        self.assertLess(keys.index("CHAOS-27"), keys.index("RECON-01"))

    def test_chaos_27_passes_on_timeout_breaker_open_unrelated_ok_recovery_and_invariants(self):
        actions = []
        recovery_polls = {"n": 0}

        def fake_compose(*args, check=True):
            actions.append(args)
            return mock.Mock(stdout="", returncode=0)

        def fake_call(method, path, body=None, token=None, ip="198.19.200.1", timeout=10, key=None, headers=None):
            if path == "/api/identity/v1/sessions":
                return 200, {"tokens": {"accessToken": "tok"}}, {}, 0.05
            if path == "/api/bank/v1/accounts" or path == "/api/accounts/v1/accounts":
                return 201, {"vpa": "test@sproutbank"}, {}, 0.05
            if path == "/api/payments/v1/deposits":
                return 201, {"id": "dep-1"}, {}, 0.05
            if path == "/api/payments/v1/deposits/dep-1":
                return 200, {"status": "COMPLETED"}, {}, 0.05
            if path == "/api/bank/v1/requests?status=PENDING":
                return 200, {"requests": [{"id": "req-1"}]}, {}, 0.05
            if path == "/api/bank/v1/requests/req-1/approve":
                return 200, {"status": "APPROVED"}, {}, 0.05
            if path == "/api/payments/v1/balance":
                return 200, {"available": "1000.00", "withdrawing": "0.00"}, {}, 0.05
            if path == "/api/bank/v1/accounts/me":
                if ("pause", "street") in actions and ("unpause", "street") not in actions:
                    # First 12 concurrent calls time out at ~5 s; subsequent probes fail fast via open circuit.
                    if ip.startswith("198.19.209.1") or ip.startswith("198.19.209.2"):
                        return 504, {"code": "UPSTREAM_UNAVAILABLE"}, {}, 5.05
                    return 503, {"code": "UPSTREAM_UNAVAILABLE", "retryAfterSeconds": 10}, {"retry-after": "10"}, 0.02
                if ("unpause", "street") in actions and ip == "198.19.209.50":
                    recovery_polls["n"] += 1
                    if recovery_polls["n"] < 2:
                        return 503, {"code": "UPSTREAM_UNAVAILABLE"}, {"retry-after": "10"}, 0.01
                return 200, {"balance": "99000.00"}, {}, 0.03
            return 200, {}, {}, 0.03

        with mock.patch.object(chaos, "compose", side_effect=fake_compose), \
             mock.patch.object(chaos, "call", side_effect=fake_call), \
             mock.patch.object(chaos, "all_healthy", return_value=True), \
             mock.patch.object(chaos, "_ledger_bank_invariants", return_value=(100000, 100000, 100000, 100000, 0)), \
             mock.patch.object(chaos.time, "sleep"):
            res = chaos.chaos_27()

        self.assertTrue(res["pass"], res)
        self.assertIn(("pause", "street"), actions)
        self.assertIn(("unpause", "street"), actions)
        self.assertEqual(len(res["checks"]), 6)

    def test_chaos_27_unpauses_even_if_probe_raises(self):
        actions = []

        def fake_compose(*args, check=True):
            actions.append(args)
            return mock.Mock(stdout="", returncode=0)

        def fake_call(method, path, body=None, token=None, ip="198.19.200.1", timeout=10, key=None, headers=None):
            if ("pause", "street") in actions:
                raise RuntimeError("boom")
            if path == "/api/identity/v1/sessions":
                return 200, {"tokens": {"accessToken": "tok"}}, {}, 0.01
            if path == "/api/bank/v1/accounts":
                return 201, {"vpa": "test@sproutbank"}, {}, 0.01
            if path == "/api/payments/v1/deposits":
                return 201, {"id": "dep-1"}, {}, 0.01
            if path == "/api/payments/v1/deposits/dep-1":
                return 200, {"status": "COMPLETED"}, {}, 0.01
            if path == "/api/bank/v1/requests?status=PENDING":
                return 200, {"requests": [{"id": "req-1"}]}, {}, 0.01
            return 200, {}, {}, 0.01

        with mock.patch.object(chaos, "compose", side_effect=fake_compose), \
             mock.patch.object(chaos, "call", side_effect=fake_call), \
             mock.patch.object(chaos.time, "sleep"):
            with self.assertRaises(RuntimeError):
                chaos.chaos_27()

        self.assertIn(("unpause", "street"), actions)


if __name__ == "__main__":
    unittest.main()
