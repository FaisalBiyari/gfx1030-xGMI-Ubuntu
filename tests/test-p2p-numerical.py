#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Host-only regression tests; no actual GPU or privileged operation."""
import contextlib
import copy
import io
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "validation"))
import run_p2p as p

PLAN = json.loads((ROOT / "examples/p2p-two-gpu.json").read_text())
A, B = sorted(PLAN["gpus"])


def inventory():
    return {"schema": 1, "runtime": 70100000, "driver": 70100000,
            "devices": [{"ordinal": i, "bdf": b, "arch": "gfx1030"}
                        for i, b in enumerate((A, B))]}


def result(case):
    return dict(case, schema=1, status="PASS", seconds=0.01,
                checked_words=(case["words"] + 128) * case["iterations"] *
                (8 if case["direction"] == "bi" else 4))


class Validation(unittest.TestCase):
    def setUp(self):
        self.plan = copy.deepcopy(PLAN)
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_matrix_complete(self):
        cases = p.make_cases(self.plan)
        self.assertEqual(len(cases), 42)
        self.assertEqual(len([c for c in cases if c["direction"] == "bi"]), 4)
        self.assertEqual({(c["src"], c["dst"]) for c in cases if c["direction"] == "uni"},
                         {(A, B), (B, A)})
        self.assertEqual({c["mode"] for c in cases}, set(p.MODES))

    def test_missing_or_duplicate_pair(self):
        self.plan["directed_pairs"].pop()
        with self.assertRaises(ValueError):
            p.make_cases(self.plan)
        self.plan["directed_pairs"].append(self.plan["directed_pairs"][0])
        with self.assertRaises(ValueError):
            p.make_cases(self.plan)

    def test_skip_requires_reason_and_no_bidirectional_for_asymmetric(self):
        self.plan["directed_pairs"][0]["expect"] = "skip"
        with self.assertRaises(ValueError):
            p.make_cases(self.plan)
        self.plan["directed_pairs"][0]["reason"] = "Not qualified"
        cases = p.make_cases(self.plan)
        self.assertEqual(len(cases), 19)
        self.assertFalse(any(c["direction"] == "bi" for c in cases))

    def test_bad_sizes_iterations_and_release(self):
        for key, value in (("sizes_bytes", [3, 1048576]), ("sizes_bytes", [4096, 4096]),
                           ("sizes_bytes", [8192, 1048576]), ("iterations", True),
                           ("sustained_iterations", 2), ("release", "7.0.0-4344-generic"),
                           ("bidirectional", 1), ("case_timeout_seconds", 0)):
            invalid = dict(self.plan, **{key: value})
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                p.make_cases(invalid)

    def test_duplicate_keys_and_nonfinite_json(self):
        for raw in ('{"schema":1,"schema":1}', '{"seconds":NaN}', '{"seconds":Infinity}'):
            with self.assertRaises(ValueError):
                p.decode(raw)

    def test_inventory_identity_and_ordinal(self):
        p.validate_inventory(inventory(), self.plan["gpus"])
        for field, value in (("bdf", A), ("ordinal", 0), ("arch", "gfx90a")):
            invalid = inventory()
            invalid["devices"][1][field] = value
            with self.assertRaises(ValueError):
                p.validate_inventory(invalid, self.plan["gpus"])

    def test_result_checks_and_timing(self):
        for direction in ("uni", "bi"):
            case = dict(p.make_cases(self.plan)[0], direction=direction)
            correct = result(case)
            self.assertGreater(p.validate_result(correct, case), 0)
            for key, value in (("checked_words", correct["checked_words"] - 1),
                               ("words", 0), ("mode", "staged"),
                               ("seconds", 0), ("seconds", float("inf")), ("seconds", True),
                               ("status", "SKIP")):
                with self.subTest(direction=direction, key=key), self.assertRaises(ValueError):
                    p.validate_result(dict(correct, **{key: value}), case)

    def test_environment_controls(self):
        with patch.dict(os.environ, {}, clear=True):
            env = p.environment()
            self.assertEqual(p.case_environment(env, "copy")["HSA_ENABLE_PEER_SDMA"], "1")
            self.assertEqual(p.case_environment(env, "copy-nosdma")["HSA_ENABLE_PEER_SDMA"], "0")
        for key in ("HIP_VISIBLE_DEVICES", "ROCR_VISIBLE_DEVICES", "HSA_OVERRIDE_GFX_VERSION",
                    "HSA_OVERRIDE_GFX_VERSION_0"):
            with patch.dict(os.environ, {key: "0"}, clear=True), self.assertRaises(ValueError):
                p.environment()

    def mock_worker(self, code):
        worker = self.root / "worker"
        worker.write_text("#!" + sys.executable + "\n" + code + "\n")
        worker.chmod(0o700)
        return worker

    def test_worker_rejects_nonzero_and_invalid_json(self):
        for source in ("print('{}'); raise SystemExit(1)", "print('not json')",
                       "print('x' * 70000)", "import sys; print('x' * 70000, file=sys.stderr)"):
            with self.subTest(source=source), self.assertRaises(ValueError):
                p.run_worker(self.mock_worker(source), [], dict(os.environ), 2)

    def test_worker_timeout(self):
        with self.assertRaisesRegex(ValueError, "timeout"):
            p.run_worker(self.mock_worker("import time; time.sleep(10)"), [], dict(os.environ), 0.2)

    def test_worker_valid_json(self):
        self.assertEqual(p.run_worker(self.mock_worker("print('{\"schema\":1}')"), [],
                                      dict(os.environ), 2), {"schema": 1})

    def execute(self, plan=None, fail=False, drift=False):
        report = {"status": "FAIL", "numerical": "NOT_TESTED"}
        plan = self.plan if plan is None else plan
        def worker(_path, args, env, timeout):
            if args == ["--list"]:
                return inventory()
            if fail:
                raise ValueError("worker reported corruption")
            a, b, mode, words, iterations, direction = args
            self.assertEqual(env["HSA_ENABLE_PEER_SDMA"], "0" if mode == "copy-nosdma" else "1")
            return result(dict(src=a, dst=b, mode=mode, words=int(words),
                               iterations=int(iterations), direction=direction))
        identities = [plan["gpus"], {}] if drift else None
        with patch.object(p.platform, "release", return_value=plan["release"]), \
             patch.object(p, "pci_inventory", side_effect=identities,
                          return_value=plan["gpus"]), \
             patch.object(p, "current_boot", return_value="synthetic"), \
             patch.object(p, "digest", return_value="a" * 64), \
             patch.object(p, "run_worker", side_effect=worker), \
             patch.dict(os.environ, {}, clear=True), contextlib.redirect_stdout(io.StringIO()):
            if fail or drift:
                with self.assertRaises(ValueError):
                    p.execute(plan, self.root / "worker", report)
                return report
            code = p.execute(plan, self.root / "worker", report)
            return code, report

    def test_complete_numerical_not_route_pass(self):
        code, report = self.execute()
        self.assertEqual(code, 0)
        self.assertEqual(report["numerical"], "PASS")
        self.assertEqual(report["routing"], "UNVERIFIED")
        self.assertEqual(len(report["results"]), 42)

    def test_incomplete_skipped_matrix(self):
        self.plan["directed_pairs"][0].update(expect="skip", reason="outside scope")
        code, report = self.execute()
        self.assertEqual(code, 2)
        self.assertEqual(report["numerical"], "INCOMPLETE")

    def test_attempted_first_failure_is_not_untested(self):
        report = self.execute(fail=True)
        self.assertEqual(report["numerical"], "FAIL")
        self.assertIn("active_case", report)
        self.assertEqual(report["results"], [])

    def test_inventory_drift_stops_before_transfer(self):
        report = self.execute(drift=True)
        self.assertEqual(report["numerical"], "NOT_TESTED")
        self.assertEqual(report["results"], [])

    def test_report_no_overwrite(self):
        path = self.root / "report.json"
        p.write_report(path, {"status": "FAIL"})
        with self.assertRaises(FileExistsError):
            p.write_report(path, {"status": "PASS"})
        self.assertEqual(json.loads(path.read_text())["status"], "FAIL")


if __name__ == "__main__":
    unittest.main(verbosity=2)
