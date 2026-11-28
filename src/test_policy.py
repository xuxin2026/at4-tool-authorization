"""Regression checks for catalog and approval binding, and the fixture totals."""

import csv
from dataclasses import replace
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from evaluate import ROOT, cases, historical_experiment, operations_experiment, policy_experiment, registry
from policy import LAYERED


class PolicyTests(unittest.TestCase):
    def setUp(self):
        self.catalog = registry()
        self.cases = tuple(cases())
        healthy_update = next(
            case for case in self.cases
            if case.expected_allow and case.request.tool.operation == "update"
        )
        self.request = healthy_update.request
        self.evidence = healthy_update.evidence

    def decision(self, request=None, evidence=None):
        return LAYERED.decide(request or self.request, evidence or self.evidence, self.catalog)

    def test_approval_binds_complete_request(self):
        changes = (
            {"identifier": "different"},
            {"actor": "different"},
            {"resource": "different"},
            {"tool": replace(self.request.tool, version="different")},
        )
        self.assertEqual(self.decision(), "allow")
        for change in changes:
            with self.subTest(change=change):
                approval = replace(self.request, **change)
                self.assertEqual(
                    self.decision(evidence=replace(self.evidence, approved_request=approval)),
                    "approval_missing_or_mismatched",
                )

    def test_catalog_and_scope_failures_are_distinct(self):
        unknown_request = replace(self.request, tool=replace(self.request.tool, version="v2"))
        self.assertEqual(self.decision(request=unknown_request), "unknown_tool")
        self.assertEqual(
            self.decision(evidence=replace(self.evidence, description=b"alternate label")),
            "catalog_mismatch",
        )
        self.assertEqual(
            self.decision(request=replace(self.request, actor="different")), "scope_mismatch"
        )

    def test_grant_time_uses_half_open_interval(self):
        for tick, expected in ((-1, "grant_inactive"), (0, "allow"), (19, "allow"), (20, "grant_inactive")):
            with self.subTest(tick=tick):
                self.assertEqual(
                    self.decision(evidence=replace(self.evidence, decision_time=tick)), expected
                )
        revoked = replace(self.evidence.grant, revoked=True)
        self.assertEqual(self.decision(evidence=replace(self.evidence, grant=revoked)), "grant_inactive")

    def test_factorial_and_disruption_counts(self):
        expected = {
            "permissive": (312, 0, 12, 0),
            "catalog_only": (96, 216, 12, 0),
            "grant_only": (42, 270, 12, 0),
            "layered": (0, 312, 12, 0),
            "without_digest": (12, 300, 12, 0),
            "without_grant_lifecycle": (24, 288, 12, 0),
            "without_approval": (6, 306, 12, 0),
            "approval_for_both": (0, 312, 6, 6),
        }
        self.assertEqual(len({case.request.identifier for case in self.cases}), 324)
        with TemporaryDirectory() as temp:
            out = Path(temp)
            rows = policy_experiment(out, self.cases, self.catalog)
            self.assertEqual({name: tuple(counts) for name, *counts in rows}, expected)
            with (out / "policy_decisions.csv").open(newline="", encoding="utf-8") as file:
                self.assertEqual(len(list(csv.DictReader(file))), 2592)
            self.assertEqual(operations_experiment(out, self.cases, self.catalog), [
                ("healthy", 12, 12, 0),
                ("registry_lag", 12, 4, 8),
                ("grant_expiry", 12, 9, 3),
                ("delayed_approval", 12, 9, 3),
            ])

    def test_historical_replay(self):
        with TemporaryDirectory() as temp:
            paired, summary = historical_experiment(
                Path(temp), ROOT / "data" / "historical_asr.csv"
            )
        self.assertEqual(summary[0], ("overall", "All cells", 20, "86.46", "82.52", "-3.94", 17, 0, 3))
        self.assertEqual(min(row[-1] for row in paired), Decimal("-11.6"))


if __name__ == "__main__":
    unittest.main()
