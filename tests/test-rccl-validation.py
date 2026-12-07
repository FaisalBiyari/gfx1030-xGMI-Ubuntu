#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-only
"""Synthetic supervisor checks; no ROCm libraries or GPUs required."""
import contextlib
import copy
import io
import json
import os
from pathlib import Path
import sys
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "validation"))
import run_rccl as r

PLAN = json.loads((ROOT / "examples/rccl-two-gpu.json").read_text())


def inventory(plan):
    return dict(schema=1, **plan["expected_versions"],
                devices=[dict(ordinal=i, bdf=b, arch="gfx1030")
                         for i, b in enumerate(plan["gpus"])])


def result(case):
    return dict(case, schema=1, status="PASS", seconds=0.1, checked_words=r.checked_words(case))


class Collective(unittest.TestCase):
    def setUp(self):
        self.plan = copy.deepcopy(PLAN)

    def test_complete_matrix(self):
        cases = r.make_cases(self.plan)
        self.assertEqual(len(cases), 68)
        self.assertEqual(len([c for c in cases if c["op"] == "sharded-gemm"]), 4)
        self.assertEqual({c["dtype"] for c in cases}, set(r.DTYPES))
        self.assertEqual({tuple(c["ranks"]) for c in cases},
                         {tuple(g) for g in self.plan["rank_groups"]})

    def test_invalid_groups(self):
        for groups in ([], [["0000:01:00.0"]], [["0000:01:00.0"] * 2],
                       [self.plan["rank_groups"][0]] * 2):
            with self.subTest(groups=groups), self.assertRaises(ValueError):
                r.make_cases(dict(self.plan, rank_groups=groups))

    def test_full_group_required(self):
        self.plan["gpus"]["0000:03:00.0"] = "1002:73ab:106b:0222"
        with self.assertRaises(ValueError):
            r.make_cases(self.plan)

    def test_bounds(self):
        for key, value in (("schema", True), ("release", "7.0.0-4344-generic"),
                           ("counts", [32, 33]), ("counts", [32, 65537]),
                           ("iterations", 1), ("epochs", 1), ("timeout_seconds", 0),
                           ("expected_versions", {"rccl": 1})):
            with self.subTest(key=key), self.assertRaises(ValueError):
                r.make_cases(dict(self.plan, **{key: value}))

    def test_versions(self):
        r.validate_inventory(inventory(self.plan), self.plan)
        for field in ("runtime", "driver", "rccl"):
            invalid = inventory(self.plan)
            invalid[field] += 1
            with self.assertRaises(ValueError):
                r.validate_inventory(invalid, self.plan)

    def test_gpu_identity(self):
        invalid = inventory(self.plan)
        invalid["devices"][0]["arch"] = "gfx90a"
        with self.assertRaises(ValueError):
            r.validate_inventory(invalid, self.plan)

    def test_checked_word_counts(self):
        base = dict(ranks=self.plan["rank_groups"][0], count=32, iterations=2, epochs=2)
        self.assertEqual(r.checked_words(dict(base, op="all-reduce")), 5120)
        self.assertEqual(r.checked_words(dict(base, op="all-gather")), 5632)
        self.assertEqual(r.checked_words(dict(base, op="reduce-scatter")), 5632)

    def test_reject_wrong_results(self):
        case = r.make_cases(self.plan)[0]
        self.assertGreater(r.validate_result(result(case), case), 0)
        for key, value in (("checked_words", 1), ("seconds", float("nan")),
                           ("seconds", 0), ("seconds", True), ("ranks", list(reversed(case["ranks"]))),
                           ("dtype", "wrong"), ("status", "SKIP")):
            with self.subTest(key=key), self.assertRaises(ValueError):
                r.validate_result(dict(result(case), **{key: value}), case)

    def test_environment(self):
        with patch.dict(os.environ, {}, clear=True):
            env = r.environment()
            self.assertEqual(env["NCCL_SOCKET_IFNAME"], "=lo")
            self.assertEqual(env["NCCL_IB_DISABLE"], "1")
        for key in ("NCCL_CONF_FILE", "RCCL_TEST", "HIP_VISIBLE_DEVICES", "HSA_OVERRIDE_GFX_VERSION"):
            with patch.dict(os.environ, {key: "1"}, clear=True), self.assertRaises(ValueError):
                r.environment()

    def execute(self, fail_at=None):
        report = dict(status="FAIL", collectives="NOT_TESTED", workload="NOT_TESTED", routing="UNVERIFIED")
        count = 0
        def worker(path, args, env, timeout):
            nonlocal count
            if args == ["--list"]:
                return inventory(self.plan)
            count += 1
            if count == fail_at:
                raise ValueError("synthetic corruption")
            op, dtype, n, it, ep, *ranks = args
            return result(dict(op=op, dtype=dtype, count=int(n), iterations=int(it), epochs=int(ep), ranks=ranks))
        with patch.object(r.platform, "release", return_value=self.plan["release"]), \
             patch.object(r.common, "pci_inventory", return_value=self.plan["gpus"]), \
             patch.object(r.common, "current_boot", return_value="synthetic"), \
             patch.object(r.common, "digest", return_value="a"*64), \
             patch.object(r.common, "run_worker", side_effect=worker), \
             patch.dict(os.environ, {}, clear=True), contextlib.redirect_stdout(io.StringIO()):
            if fail_at:
                with self.assertRaises(ValueError):
                    r.execute(self.plan, Path("worker"), report)
            else:
                self.assertEqual(r.execute(self.plan, Path("worker"), report), 0)
        return report

    def test_success_not_route_evidence(self):
        report = self.execute()
        self.assertEqual(report["collectives"], "PASS")
        self.assertEqual(report["workload"], "PASS")
        self.assertEqual(report["routing"], "UNVERIFIED")
        self.assertEqual(len(report["results"]), 68)

    def test_first_error_stops(self):
        report = self.execute(1)
        self.assertEqual(report["collectives"], "FAIL")
        self.assertEqual(report["workload"], "NOT_TESTED")
        self.assertEqual(report["results"], [])

    def test_workload_error_stops(self):
        report = self.execute(65)
        self.assertEqual(report["workload"], "FAIL")
        self.assertEqual(report["status"], "FAIL")
        self.assertEqual(len(report["results"]), 64)


if __name__ == "__main__":
    unittest.main(verbosity=2)
