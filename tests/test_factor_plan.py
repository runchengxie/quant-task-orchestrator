import sys
import tempfile
import unittest
from pathlib import Path

from quant_task_orchestrator.contracts import build_factor_plan, verify_bindings


class FactorPlanTest(unittest.TestCase):
    def test_independent_proposals_pin_inputs(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "fixture"
            path.write_text("fixture")
            config = {
                "schema": "quant.orchestrator_config.v1",
                "catalog": [],
                "adapters": {
                    name: {"kind": "research", "proposal_id": name, "config": str(path),
                           "command": [sys.executable]}
                    for name in ("daily", "fusion")
                },
            }
            plan = build_factor_plan(config, "batch1", ["daily", "fusion"])
            verify_bindings(plan)
            self.assertEqual(len(plan["workflow"]["steps"]), 2)
            with self.assertRaisesRegex(ValueError, "DUPLICATE_FACTOR_PROPOSAL"):
                build_factor_plan(config, "x", ["daily", "daily"])
            with self.assertRaisesRegex(ValueError, "RESEARCH_ADAPTER_REQUIRED"):
                build_factor_plan(config, "x", ["missing"])
            path.write_text("changed")
            with self.assertRaisesRegex(ValueError, "OWNER_BINDING_CHANGED"):
                verify_bindings(plan)
